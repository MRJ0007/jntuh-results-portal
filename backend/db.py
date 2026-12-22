from datetime import datetime, timezone
from typing import Any
import aiosqlite
from config import DB_PATH

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS students (
    roll_number TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    college_code TEXT NOT NULL,
    father_name TEXT DEFAULT '',
    last_updated TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subjects (
    subject_code TEXT PRIMARY KEY,
    subject_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    roll_number TEXT NOT NULL,
    subject_code TEXT NOT NULL,
    semester_code TEXT NOT NULL,
    exam_code TEXT NOT NULL,
    internal_marks TEXT DEFAULT '0',
    external_marks TEXT DEFAULT '0',
    total_marks TEXT DEFAULT '0',
    grades TEXT DEFAULT '',
    credits REAL DEFAULT 0,
    rcrv INTEGER NOT NULL DEFAULT 0,
    grace_marks INTEGER NOT NULL DEFAULT 0,
    UNIQUE(roll_number, semester_code, exam_code, subject_code, rcrv, grace_marks),
    FOREIGN KEY (roll_number) REFERENCES students(roll_number),
    FOREIGN KEY (subject_code) REFERENCES subjects(subject_code)
);

CREATE INDEX IF NOT EXISTS idx_marks_roll ON marks(roll_number);
CREATE INDEX IF NOT EXISTS idx_marks_exam ON marks(exam_code, rcrv);

CREATE TABLE IF NOT EXISTS exam_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    link TEXT NOT NULL,
    degree TEXT NOT NULL,
    regulation TEXT,
    semester_code TEXT,
    exam_code TEXT NOT NULL,
    rcrv INTEGER NOT NULL DEFAULT 0,
    release_date TEXT NOT NULL,
    date_text TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'scraper',
    UNIQUE(exam_code, rcrv, date_text)
);

CREATE INDEX IF NOT EXISTS idx_exam_codes_lookup ON exam_codes(degree, regulation);
CREATE INDEX IF NOT EXISTS idx_exam_codes_release ON exam_codes(release_date DESC);

CREATE TABLE IF NOT EXISTS class_sweeps (
    class_prefix TEXT PRIMARY KEY,
    last_swept_epoch REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS empty_exam_checks (
    roll_number TEXT NOT NULL,
    exam_code TEXT NOT NULL,
    rcrv INTEGER NOT NULL DEFAULT 0,
    checked_at_epoch REAL NOT NULL,
    release_date TEXT DEFAULT '',
    PRIMARY KEY (roll_number, exam_code, rcrv)
);
"""


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.execute("PRAGMA synchronous=NORMAL;")
        await db.execute("PRAGMA busy_timeout=5000;")
        await db.executescript(SCHEMA_SQL)
        await db.commit()


async def upsert_student_and_marks(payload: dict[str, Any], grace_marks: bool = False) -> int:
    """Persist scraped student details and mark rows; return count of newly inserted marks."""
    details = payload["details"]
    roll_number = details["rollNo"].strip().upper()
    now_iso = datetime.now(timezone.utc).isoformat()
    inserted_count = 0

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO students (roll_number, name, college_code, father_name, last_updated)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(roll_number) DO UPDATE SET
                name = excluded.name,
                college_code = excluded.college_code,
                father_name = excluded.father_name,
                last_updated = excluded.last_updated
            """,
            (
                roll_number,
                details.get("name", ""),
                details.get("collegeCode", ""),
                details.get("fatherName", ""),
                now_iso,
            ),
        )

        for exam in payload.get("results", []):
            exam_code = str(exam["examCode"])
            semester_code = str(exam["semesterCode"])
            rcrv = 1 if exam.get("rcrv") else 0
            grace = 1 if (grace_marks or exam.get("graceMarks")) else 0

            for subj in exam.get("subjects", []):
                subject_code = str(subj["subjectCode"]).strip()
                subject_name = str(subj.get("subjectName", "")).strip()

                await db.execute(
                    """
                    INSERT INTO subjects (subject_code, subject_name)
                    VALUES (?, ?)
                    ON CONFLICT(subject_code) DO UPDATE SET
                        subject_name = CASE
                            WHEN subjects.subject_name = '' THEN excluded.subject_name
                            ELSE subjects.subject_name
                        END
                    """,
                    (subject_code, subject_name),
                )

                cur = await db.execute(
                    """
                    INSERT OR IGNORE INTO marks (
                        roll_number, subject_code, semester_code, exam_code,
                        internal_marks, external_marks, total_marks,
                        grades, credits, rcrv, grace_marks
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        roll_number,
                        subject_code,
                        semester_code,
                        exam_code,
                        str(subj.get("subjectInternal", "0")),
                        str(subj.get("subjectExternal", "0")),
                        str(subj.get("subjectTotal", "0")),
                        str(subj.get("subjectGrade", "")).strip(),
                        float(subj.get("subjectCredits", 0) or 0),
                        rcrv,
                        grace,
                    ),
                )
                if cur.rowcount and cur.rowcount > 0:
                    inserted_count += 1

        await db.commit()

    return inserted_count


async def get_student_with_marks(roll_number: str) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    roll_number = roll_number.strip().upper()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM students WHERE roll_number = ?",
            (roll_number,),
        )
        student_row = await cur.fetchone()
        if not student_row:
            return None

        cur = await db.execute(
            """
            SELECT m.*, s.subject_name
            FROM marks m
            JOIN subjects s ON s.subject_code = m.subject_code
            WHERE m.roll_number = ?
            ORDER BY m.semester_code ASC, m.exam_code ASC, m.rcrv ASC, m.grace_marks ASC
            """,
            (roll_number,),
        )
        mark_rows = [dict(r) for r in await cur.fetchall()]
        return dict(student_row), mark_rows


async def get_class_students_with_marks(prefix1: str, prefix2: str) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT * FROM students
            WHERE roll_number LIKE ? OR roll_number LIKE ?
            ORDER BY roll_number ASC
            """,
            (f"{prefix1}%", f"{prefix2}%"),
        )
        students = [dict(r) for r in await cur.fetchall()]
        if not students:
            return []

        roll_numbers = [s["roll_number"] for s in students]
        placeholders = ",".join("?" for _ in roll_numbers)
        cur = await db.execute(
            f"""
            SELECT m.*, s.subject_name
            FROM marks m
            JOIN subjects s ON s.subject_code = m.subject_code
            WHERE m.roll_number IN ({placeholders})
            ORDER BY m.roll_number ASC, m.semester_code ASC, m.exam_code ASC, m.rcrv ASC, m.grace_marks ASC
            """,
            roll_numbers,
        )
        marks_by_roll: dict[str, list[dict[str, Any]]] = {r: [] for r in roll_numbers}
        for row in await cur.fetchall():
            d = dict(row)
            marks_by_roll[d["roll_number"]].append(d)

        return [(s, marks_by_roll.get(s["roll_number"], [])) for s in students]


async def get_saved_exam_codes_for_student(roll_number: str, rcrv: bool = False) -> set[str]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT DISTINCT exam_code FROM marks WHERE roll_number = ? AND rcrv = ?",
            (roll_number.strip().upper(), 1 if rcrv else 0),
        )
        rows = await cur.fetchall()
        return {str(r[0]) for r in rows}


async def get_skippable_exam_keys(
    roll_number: str,
    empty_ttl_seconds: int,
    now_epoch: float,
) -> set[tuple[str, int]]:
    """Return (exam_code, rcrv) pairs already fetched — either with marks or known-empty."""
    roll = roll_number.strip().upper()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT DISTINCT exam_code, rcrv FROM marks WHERE roll_number = ?",
            (roll,),
        )
        keys = {(str(ec), int(rc)) for ec, rc in await cur.fetchall()}

        # Known-empty exams older than 45 days are effectively permanent (student didn't sit);
        # newer ones expire after empty_ttl_seconds in case late updates publish.
        cur = await db.execute(
            """
            SELECT exam_code, rcrv, checked_at_epoch, release_date
            FROM empty_exam_checks
            WHERE roll_number = ?
            """,
            (roll,),
        )
        for ec, rc, checked_at, release_date in await cur.fetchall():
            age = now_epoch - float(checked_at or 0)
            is_old_exam = bool(release_date and str(release_date) < _cutoff_iso_days_ago(45))
            if is_old_exam or age < empty_ttl_seconds:
                keys.add((str(ec), int(rc)))
        return keys


def _cutoff_iso_days_ago(days: int) -> str:
    from datetime import timedelta
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")


async def save_empty_exam_checks(
    roll_number: str,
    items: list[tuple[str, int, str]],
    now_epoch: float,
) -> None:
    if not items:
        return
    roll = roll_number.strip().upper()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executemany(
            """
            INSERT INTO empty_exam_checks (roll_number, exam_code, rcrv, checked_at_epoch, release_date)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(roll_number, exam_code, rcrv) DO UPDATE SET
                checked_at_epoch = excluded.checked_at_epoch,
                release_date = excluded.release_date
            """,
            [(roll, str(ec), int(rc), now_epoch, str(rel)) for ec, rc, rel in items],
        )
        await db.commit()


async def get_exam_targets(
    degree: str,
    regulation: str,
    admission_year: int | None = None,
    is_lateral: bool = False,
) -> list[tuple[str, str, int, str]]:
    """Return deduplicated (exam_code, semester_code, rcrv, release_date) targets filtered by year."""
    min_date = f"{admission_year}-01-01" if admission_year else ""

    async with aiosqlite.connect(DB_PATH) as db:
        if min_date:
            cur = await db.execute(
                """
                SELECT exam_code, semester_code, rcrv, MAX(release_date) AS rel
                FROM exam_codes
                WHERE degree = ? AND regulation = ? AND semester_code IS NOT NULL AND release_date >= ?
                GROUP BY exam_code, semester_code, rcrv
                ORDER BY semester_code ASC, exam_code ASC, rcrv ASC
                """,
                (degree, regulation, min_date),
            )
        else:
            cur = await db.execute(
                """
                SELECT exam_code, semester_code, rcrv, MAX(release_date) AS rel
                FROM exam_codes
                WHERE degree = ? AND regulation = ? AND semester_code IS NOT NULL
                GROUP BY exam_code, semester_code, rcrv
                ORDER BY semester_code ASC, exam_code ASC, rcrv ASC
                """,
                (degree, regulation),
            )
        rows = await cur.fetchall()

        if not rows:
            cur = await db.execute(
                """
                SELECT exam_code, semester_code, rcrv, MAX(release_date) AS rel
                FROM exam_codes
                WHERE degree = ? AND semester_code IS NOT NULL
                GROUP BY exam_code, semester_code, rcrv
                ORDER BY semester_code ASC, exam_code ASC, rcrv ASC
                """,
                (degree,),
            )
            rows = await cur.fetchall()

    targets: list[tuple[str, str, int, str]] = []
    for exam_code, sem_code, rcrv, rel in rows:
        sem = str(sem_code)
        if is_lateral and sem in ("1-1", "1-2"):
            continue
        # Skip exams released before that semester could physically occur.
        if admission_year and rel:
            sem_year_offset = _semester_min_year_offset(sem, is_lateral)
            if str(rel) < f"{admission_year + sem_year_offset}-01-01":
                continue
        targets.append((str(exam_code), sem, int(rcrv), str(rel or "")))
    return targets


def _semester_min_year_offset(sem_code: str, is_lateral: bool) -> int:
    """Earliest calendar year offset after admission when a semester exam result can publish."""
    try:
        year_num, sem_num = (int(p) for p in sem_code.split("-"))
    except Exception:
        return 0
    if is_lateral:
        # Lateral entry joins year 2 directly.
        year_num = max(year_num - 1, 1)
    # 1-1 publishes early in admission_year + 1 (sometimes late Dec of year 0 -> use offset 0 for 1-1).
    if year_num == 1:
        return 0
    return year_num - 1


async def save_exam_codes(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Insert newly discovered exam codes and return the list of newly added items."""
    inserted: list[dict[str, Any]] = []
    async with aiosqlite.connect(DB_PATH) as db:
        for e in entries:
            if not e.get("examCode"):
                continue
            cur = await db.execute(
                """
                INSERT OR IGNORE INTO exam_codes (
                    title, link, degree, regulation, semester_code,
                    exam_code, rcrv, release_date, date_text, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    e["title"],
                    e["link"],
                    e["degree"],
                    e.get("regulation"),
                    e.get("semesterCode"),
                    str(e["examCode"]),
                    1 if e.get("rcrv") else 0,
                    e.get("releaseDate", ""),
                    e.get("date", ""),
                    e.get("source", "scraper"),
                ),
            )
            if cur.rowcount and cur.rowcount > 0:
                inserted.append(e)
        await db.commit()
    return inserted


async def get_exam_codes_map(degree: str, regulation: str) -> dict[str, list[str]]:
    """Return semester -> [exam_codes] for (degree, regulation); fall back to all degree codes if none match."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT semester_code, exam_code
            FROM exam_codes
            WHERE degree = ? AND regulation = ? AND semester_code IS NOT NULL
            ORDER BY semester_code ASC, exam_code ASC
            """,
            (degree, regulation),
        )
        rows = await cur.fetchall()
        if not rows:
            cur = await db.execute(
                """
                SELECT semester_code, exam_code
                FROM exam_codes
                WHERE degree = ? AND semester_code IS NOT NULL
                ORDER BY semester_code ASC, exam_code ASC
                """,
                (degree,),
            )
            rows = await cur.fetchall()
        result: dict[str, set[str]] = {}
        for sem_code, exam_code in rows:
            result.setdefault(str(sem_code), set()).add(str(exam_code))
        return {sem: sorted(codes) for sem, codes in result.items()}


async def list_notifications(
    page: int = 1,
    page_size: int = 20,
    degree: str = "",
    regulation: str = "",
    search: str = "",
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if degree:
        clauses.append("degree = ?")
        params.append(degree.lower())
    if regulation:
        clauses.append("regulation = ?")
        params.append(regulation.upper())
    if search:
        clauses.append("title LIKE ?")
        params.append(f"%{search}%")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    offset = max(page - 1, 0) * page_size

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"""
            SELECT title, link, degree, regulation, semester_code AS semesterCode,
                   exam_code AS examCode, rcrv, release_date AS releaseDate,
                   date_text AS date, source
            FROM exam_codes
            {where_sql}
            ORDER BY release_date DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, page_size, offset),
        )
        rows = [dict(r) for r in await cur.fetchall()]
        for row in rows:
            row["rcrv"] = bool(row["rcrv"])
        return rows


async def get_class_last_swept(prefix: str) -> float | None:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT last_swept_epoch FROM class_sweeps WHERE class_prefix = ?",
            (prefix,),
        )
        row = await cur.fetchone()
        return float(row[0]) if row else None


async def mark_class_swept(prefixes: tuple[str, str], epoch: float) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        for p in prefixes:
            await db.execute(
                """
                INSERT INTO class_sweeps (class_prefix, last_swept_epoch)
                VALUES (?, ?)
                ON CONFLICT(class_prefix) DO UPDATE SET last_swept_epoch = excluded.last_swept_epoch
                """,
                (p, epoch),
            )
        await db.commit()
