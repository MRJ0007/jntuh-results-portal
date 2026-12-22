import asyncio
from contextlib import asynccontextmanager
import logging
import shutil
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from aggregator import (
    build_all_results,
    build_backlogs,
    build_credits_report,
    build_result_contrast,
    format_student_details,
    get_class_prefixes,
    is_bpharmacy_r22,
    process_results,
)
from config import (
    ADMIN_KEY,
    API_ACCESS_KEY,
    DB_PATH,
    ENABLE_BACKGROUND_POLLING,
    NOTIFICATION_POLL_INTERVAL_SECONDS,
)
from db import (
    get_class_students_with_marks,
    get_student_with_marks,
    init_db,
    list_notifications,
    save_exam_codes,
    upsert_student_and_marks,
)
from queue_worker import BackgroundScrapeQueue, TTLCache
from scraper import (
    close_http_session,
    fetch_notifications_from_mirrors,
    get_working_mirror_url,
    init_http_session,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("jntuh_portal.api")
def restore_production_seed():
    db_path = Path(DB_PATH)
    seed_path = Path("/app/production_seed.db")

    if not db_path.exists() and seed_path.exists():
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(seed_path, db_path)
        logger.info("Production seed database restored.")

cache = TTLCache()
worker_queue = BackgroundScrapeQueue(cache)


async def _poll_notifications_loop() -> None:
    while True:
        try:
            entries = await asyncio.to_thread(fetch_notifications_from_mirrors)
            if entries:
                new_items = await save_exam_codes(entries)
                if new_items:
                    # Clear cached views so new semester links are fetched and merged immediately.
                    cache.clear()
                    logger.info(
                        "Stored %d new exam link(s) from index (cleared cache)",
                        len(new_items),
                    )
                else:
                    logger.info("Notification poll checked %d items (0 new)", len(entries))
        except Exception as exc:
            logger.exception("Notification poll error: %s", exc)
        await asyncio.sleep(NOTIFICATION_POLL_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    restore_production_seed()
    await init_db()
    await init_http_session()
    worker_queue.start()
    poll_task: asyncio.Task[Any] | None = None
    if ENABLE_BACKGROUND_POLLING:
        poll_task = asyncio.create_task(_poll_notifications_loop(), name="notification-poller")
    yield
    if poll_task:
        poll_task.cancel()
        try:
            await poll_task
        except asyncio.CancelledError:
            pass
    await worker_queue.stop()
    await close_http_session()


app = FastAPI(title="JNTUH Results API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://jntuh-results-portal-frontend.vercel.app"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def validate_roll_no(rollNumber: str = Query(..., min_length=10, max_length=10)) -> str:
    clean = rollNumber.strip().upper()
    if not clean.isalnum():
        raise HTTPException(status_code=400, detail="Roll number must be 10 alphanumeric characters.")
    return clean


def require_api_key(x_api_key: str | None = Header(default=None, alias="X-Api-Key")) -> None:
    if API_ACCESS_KEY and x_api_key != API_ACCESS_KEY:
        raise HTTPException(status_code=403, detail="Invalid or missing X-Api-Key header.")


def require_admin_key(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")) -> None:
    if x_admin_key != ADMIN_KEY:
        raise HTTPException(status_code=401, detail="Invalid X-Admin-Key.")


class ManualExamCodePayload(BaseModel):
    title: str = Field(..., min_length=3)
    link: str = Field(..., min_length=5)
    degree: str = Field(..., pattern="^(btech|bpharmacy|mtech|mpharmacy|mba|mca)$")
    regulation: str = Field(..., min_length=2, max_length=10)
    semesterCode: str = Field(..., pattern="^[1-4]-[1-2]$")
    examCode: str = Field(..., min_length=2, max_length=10)
    rcrv: bool = False
    releaseDate: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    date: str = Field(default="manual")


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "studentQueueDepth": worker_queue.student_queue.qsize(),
        "classQueueDepth": worker_queue.class_queue.qsize(),
        "backgroundPolling": ENABLE_BACKGROUND_POLLING,
    }


@app.get("/api/getAcademicResult", dependencies=[Depends(require_api_key)])
async def get_academic_result(roll_no: str = Depends(validate_roll_no)):
    cache_key = f"{roll_no}:Results"
    cached = cache.get(cache_key)
    if cached:
        return cached

    found = await get_student_with_marks(roll_no)
    if found:
        student, marks = found
        payload = {
            "details": format_student_details(student, include_father_name=False),
            "results": process_results(marks, is_bpharmacy_r22(roll_no)),
        }
        cache.set(cache_key, payload)
        # Only refresh in background if there are genuinely un-checked exam codes.
        if ENABLE_BACKGROUND_POLLING and await worker_queue.has_pending_targets(roll_no):
            worker_queue.enqueue_student(roll_no)
        return payload

    # Fast-path inline scrape (singleflight) so most first-time searches return 200 immediately.
    outcome = await worker_queue.fetch_student_with_inline_wait(roll_no)
    if outcome == "done":
        found = await get_student_with_marks(roll_no)
        if found:
            student, marks = found
            payload = {
                "details": format_student_details(student, include_father_name=False),
                "results": process_results(marks, is_bpharmacy_r22(roll_no)),
            }
            cache.set(cache_key, payload)
            return payload

    if outcome == "pending":
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={
                "status": "success",
                "message": "Fetching your results from the server…",
                "retryAfterMs": 800,
            },
        )

    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={
            "status": "failure",
            "message": "No results found for this hall ticket number. Please check the number and try again.",
        },
    )


@app.get("/api/getAllResult", dependencies=[Depends(require_api_key)])
async def get_all_result(roll_no: str = Depends(validate_roll_no)):
    cache_key = f"{roll_no}:ALL"
    cached = cache.get(cache_key)
    if cached:
        return cached

    found = await get_student_with_marks(roll_no)
    if not found:
        outcome = await worker_queue.fetch_student_with_inline_wait(roll_no)
        if outcome == "pending":
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content={"status": "success", "message": "Fetching your results…", "retryAfterMs": 800},
            )
        found = await get_student_with_marks(roll_no)

    if found:
        student, marks = found
        payload = {
            "details": format_student_details(student, include_father_name=False),
            "results": build_all_results(marks),
        }
        cache.set(cache_key, payload)
        return payload

    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"status": "failure", "message": "No results found for this hall ticket number."},
    )


@app.get("/api/getBacklogs", dependencies=[Depends(require_api_key)])
async def get_backlogs(roll_no: str = Depends(validate_roll_no)):
    cache_key = f"{roll_no}:Backlogs"
    cached = cache.get(cache_key)
    if cached:
        return cached

    found = await get_student_with_marks(roll_no)
    if not found:
        outcome = await worker_queue.fetch_student_with_inline_wait(roll_no)
        if outcome == "pending":
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content={"status": "success", "message": "Fetching your results…", "retryAfterMs": 800},
            )
        found = await get_student_with_marks(roll_no)

    if found:
        student, marks = found
        payload = {
            "details": format_student_details(student, include_father_name=False),
            "results": build_backlogs(marks, is_bpharmacy_r22(roll_no)),
        }
        cache.set(cache_key, payload)
        return payload

    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"status": "failure", "message": "No results found for this hall ticket number."},
    )


@app.get("/api/getCreditsChecker", dependencies=[Depends(require_api_key)])
async def get_credits_checker(roll_no: str = Depends(validate_roll_no)):
    found = await get_student_with_marks(roll_no)
    if not found:
        worker_queue.enqueue_student(roll_no)
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={"status": "success", "message": "Roll number queued for fetching."},
        )
    student, marks = found
    report = build_credits_report(roll_no, marks)
    if report is None:
        return JSONResponse(
            status_code=400,
            content={"status": "failure", "message": "Credit checker currently supports B.Tech R18/R22 only."},
        )
    return {
        "details": format_student_details(student, include_father_name=False),
        "results": report,
    }


@app.get("/api/getResultContrast", dependencies=[Depends(require_api_key)])
async def get_result_contrast(
    rollNumber1: str = Query(..., min_length=10, max_length=10),
    rollNumber2: str = Query(..., min_length=10, max_length=10),
):
    r1, r2 = rollNumber1.strip().upper(), rollNumber2.strip().upper()
    if r1 == r2:
        raise HTTPException(status_code=400, detail="Please enter two different roll numbers.")
    f1 = await get_student_with_marks(r1)
    f2 = await get_student_with_marks(r2)
    if not f1 or not f2:
        if not f1:
            worker_queue.enqueue_student(r1)
        if not f2:
            worker_queue.enqueue_student(r2)
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={"status": "success", "message": "One or both students queued for fetching."},
        )
    res1 = {"details": format_student_details(f1[0]), "results": process_results(f1[1], is_bpharmacy_r22(r1))}
    res2 = {"details": format_student_details(f2[0]), "results": process_results(f2[1], is_bpharmacy_r22(r2))}
    return build_result_contrast(res1, res2)


@app.get("/api/getClassResults", dependencies=[Depends(require_api_key)])
async def get_class_results(
    roll_no: str = Depends(validate_roll_no),
    type: str = Query(default="academicresult", pattern="^(academicresult|allresult|backlog)$"),
):
    prefix1, prefix2 = get_class_prefixes(roll_no)
    cache_key = f"class:{prefix1}:{type}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    rows = await get_class_students_with_marks(prefix1, prefix2)
    results = []
    for student, marks in rows:
        is_bph = is_bpharmacy_r22(student["roll_number"])
        if type == "academicresult":
            rendered = process_results(marks, is_bph)
        elif type == "allresult":
            rendered = build_all_results(marks)
        else:
            rendered = build_backlogs(marks, is_bph)
        results.append(
            {
                "details": format_student_details(student, include_father_name=False),
                "results": rendered,
            }
        )

    if results and ENABLE_BACKGROUND_POLLING:
        worker_queue.enqueue_class(roll_no)

    cache.set(cache_key, results, ttl_seconds=600)
    return results


@app.get("/api/notifications", dependencies=[Depends(require_api_key)])
async def get_notifications(
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=50),
    degree: str = Query(default=""),
    regulation: str = Query(default=""),
    search: str = Query(default=""),
):
    return await list_notifications(page, pageSize, degree, regulation, search)


@app.post("/api/admin/exam-codes", dependencies=[Depends(require_admin_key)])
async def admin_add_exam_code(payload: ManualExamCodePayload):
    entry = {**payload.model_dump(), "source": "manual"}
    new_items = await save_exam_codes([entry])
    if new_items:
        cache.clear()
    return {"status": "ok", "inserted": len(new_items), "examCode": payload.examCode}


@app.post("/api/admin/refresh-notifications", dependencies=[Depends(require_admin_key)])
async def admin_refresh_notifications():
    entries = await asyncio.to_thread(fetch_notifications_from_mirrors)
    new_items = await save_exam_codes(entries) if entries else []
    if new_items:
        cache.clear()
    return {"status": "ok", "found": len(entries), "inserted": len(new_items)}


@app.get("/api/admin/mirror-status", dependencies=[Depends(require_admin_key)])
async def admin_mirror_status():
    mirror = await asyncio.to_thread(get_working_mirror_url)
    return {"workingMirror": mirror}


@app.post("/api/demo/seed", dependencies=[Depends(require_admin_key)])
async def seed_demo_data():
    """Insert synthetic demo records so you can test the UI without hitting JNTUH servers."""
    demo_exams = [
        {
            "title": "I B.Tech I Semester (R22) Regular Results",
            "link": "http://results.jntuh.ac.in/resultAction?examCode=1901",
            "degree": "btech",
            "regulation": "R22",
            "semesterCode": "1-1",
            "examCode": "1901",
            "rcrv": False,
            "releaseDate": "2026-03-10",
            "date": "10-MAR-2026",
            "source": "demo",
        },
        {
            "title": "I B.Tech I Semester (R22) Supplementary Results",
            "link": "http://results.jntuh.ac.in/resultAction?examCode=1951",
            "degree": "btech",
            "regulation": "R22",
            "semesterCode": "1-1",
            "examCode": "1951",
            "rcrv": False,
            "releaseDate": "2026-08-18",
            "date": "18-AUG-2026",
            "source": "demo",
        },
    ]
    await save_exam_codes(demo_exams)

    demo_students = [
        {
            "details": {
                "rollNo": "22XX1A0501",
                "name": "AARAV RAO",
                "collegeCode": "XX",
                "fatherName": "HIDDEN",
            },
            "results": [
                {
                    "examCode": "1901",
                    "semesterCode": "1-1",
                    "rcrv": False,
                    "subjects": [
                        {"subjectCode": "MA101BS", "subjectName": "Matrices and Calculus", "subjectInternal": "28", "subjectExternal": "42", "subjectTotal": "70", "subjectGrade": "A", "subjectCredits": "4"},
                        {"subjectCode": "CS102ES", "subjectName": "Programming for Problem Solving", "subjectInternal": "22", "subjectExternal": "18", "subjectTotal": "40", "subjectGrade": "F", "subjectCredits": "3"},
                        {"subjectCode": "PH103BS", "subjectName": "Applied Physics", "subjectInternal": "35", "subjectExternal": "50", "subjectTotal": "85", "subjectGrade": "A+", "subjectCredits": "4"},
                    ],
                },
                {
                    "examCode": "1951",
                    "semesterCode": "1-1",
                    "rcrv": False,
                    "subjects": [
                        {"subjectCode": "CS102ES", "subjectName": "Programming for Problem Solving", "subjectInternal": "22", "subjectExternal": "48", "subjectTotal": "70", "subjectGrade": "A", "subjectCredits": "3"},
                    ],
                },
                {
                    "examCode": "1980",
                    "semesterCode": "1-2",
                    "rcrv": False,
                    "subjects": [
                        {"subjectCode": "DS201CS", "subjectName": "Data Structures", "subjectInternal": "36", "subjectExternal": "56", "subjectTotal": "92", "subjectGrade": "O", "subjectCredits": "4"},
                        {"subjectCode": "EE202ES", "subjectName": "Basic Electrical Engineering", "subjectInternal": "24", "subjectExternal": "28", "subjectTotal": "52", "subjectGrade": "B", "subjectCredits": "3"},
                    ],
                },
            ],
        },
        {
            "details": {
                "rollNo": "22XX1A0502",
                "name": "DIVYA SHARMA",
                "collegeCode": "XX",
                "fatherName": "HIDDEN",
            },
            "results": [
                {
                    "examCode": "1901",
                    "semesterCode": "1-1",
                    "rcrv": False,
                    "subjects": [
                        {"subjectCode": "MA101BS", "subjectName": "Matrices and Calculus", "subjectInternal": "36", "subjectExternal": "55", "subjectTotal": "91", "subjectGrade": "O", "subjectCredits": "4"},
                        {"subjectCode": "CS102ES", "subjectName": "Programming for Problem Solving", "subjectInternal": "34", "subjectExternal": "52", "subjectTotal": "86", "subjectGrade": "A+", "subjectCredits": "3"},
                        {"subjectCode": "PH103BS", "subjectName": "Applied Physics", "subjectInternal": "18", "subjectExternal": "14", "subjectTotal": "32", "subjectGrade": "F", "subjectCredits": "4"},
                    ],
                },
                {
                    "examCode": "1980",
                    "semesterCode": "1-2",
                    "rcrv": False,
                    "subjects": [
                        {"subjectCode": "DS201CS", "subjectName": "Data Structures", "subjectInternal": "32", "subjectExternal": "49", "subjectTotal": "81", "subjectGrade": "A+", "subjectCredits": "4"},
                    ],
                },
            ],
        },
    ]

    for s in demo_students:
        await upsert_student_and_marks(s)
        cache.invalidate_roll(s["details"]["rollNo"])

    return {"status": "seeded", "rollNumbers": ["22XX1A0501", "22XX1A0502"]}


# Serve static frontend from ../frontend if present.
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
