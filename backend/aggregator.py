from typing import Any
from config import (
    CREDIT_REGULATIONS,
    GRADES_TO_GPA,
    GRADES_TO_GPA_BPHARM_R22,
    SEMESTERS,
)

DEGREE_MAP = {
    "A": "btech",
    "R": "bpharmacy",
    "E": "mba",
    "D": "mtech",
    "S": "mpharmacy",
    "F": "mca",
}

BRANCH_MAP = {
    "01": "Civil Engineering",
    "02": "Electrical & Electronics Engineering",
    "03": "Mechanical Engineering",
    "04": "Electronics & Communication Engineering",
    "05": "Computer Science & Engineering",
    "08": "Chemical Engineering",
    "12": "Information Technology",
    "62": "CSE (Cyber Security)",
    "66": "CSE (AI & ML)",
    "67": "CSE (Data Science)",
    "72": "AI & Data Science",
    "73": "AI & Machine Learning",
}


def determine_degree(roll_number: str) -> str | None:
    if len(roll_number) < 6:
        return None
    return DEGREE_MAP.get(roll_number[5].upper())


def is_bpharmacy_r22(roll_number: str) -> bool:
    if len(roll_number) < 6:
        return False
    grad_year = int(roll_number[:2])
    return roll_number[5].upper() == "R" and (
        grad_year >= 23 or (grad_year == 22 and roll_number[4] != "5")
    )


def determine_regulation(roll_number: str) -> str:
    """Resolve regulation across historical and current JNTUH admission batches."""
    roll = roll_number.strip().upper()
    if len(roll) < 6 or not roll[:2].isdigit():
        return "R22"

    grad_year = int(roll[:2])
    is_non_lateral = roll[4] != "5"
    reg_code = roll[5]

    # B.Tech (A)
    if reg_code == "A":
        if grad_year >= 26 or (grad_year == 25 and is_non_lateral):
            return "R25"
        if grad_year >= 23 or (grad_year == 22 and is_non_lateral):
            return "R22"
        if grad_year >= 19 or (grad_year == 18 and is_non_lateral):
            return "R18"
        if grad_year >= 17 or (grad_year == 16 and is_non_lateral):
            return "R16"
        if grad_year >= 14 or (grad_year == 13 and is_non_lateral):
            return "R13"
        return "R09"

    # B.Pharmacy (R)
    if reg_code == "R":
        if grad_year >= 26 or (grad_year == 25 and is_non_lateral):
            return "R25"
        if grad_year >= 23 or (grad_year == 22 and is_non_lateral):
            return "R22"
        if grad_year >= 18 or (grad_year == 17 and is_non_lateral):
            return "R17"
        if grad_year >= 17 or (grad_year == 16 and is_non_lateral):
            return "R16"
        if grad_year >= 14 or (grad_year == 13 and is_non_lateral):
            return "R13"
        return "R09"

    # PG courses: M.Tech (D), M.Pharm (S), MBA (E), MCA (F)
    if grad_year >= 25:
        return "R25"
    if grad_year >= 22:
        return "R22"
    if grad_year >= 19:
        return "R19"
    if grad_year >= 17:
        return "R17"
    if grad_year >= 15:
        return "R15"
    return "R13"


def get_branch_name(roll_number: str) -> str:
    if len(roll_number) < 8:
        return "Unknown"
    return BRANCH_MAP.get(roll_number[6:8], f"Branch {roll_number[6:8]}")


def get_class_prefixes(roll_number: str) -> tuple[str, str]:
    """Pair regular ('1') and lateral-entry ('5') cohorts for a section."""
    roll = roll_number.strip().upper()
    prefix = roll[:8]
    entry = prefix[4]
    if entry == "1":
        paired_year = str(int(prefix[:2]) + 1).zfill(2)
        paired_entry = "5"
    elif entry == "5":
        paired_year = str(int(prefix[:2]) - 1).zfill(2)
        paired_entry = "1"
    else:
        return prefix, prefix

    paired = paired_year + prefix[2:4] + paired_entry + prefix[5:8]
    return prefix, paired


def iter_class_roll_numbers(roll_number: str):
    """Yield 01..99 and A0..Z9 for both paired cohorts."""
    for prefix in dict.fromkeys(get_class_prefixes(roll_number)):
        for n in range(1, 100):
            yield f"{prefix}{n:02d}"
        for code in range(ord("A"), ord("Z") + 1):
            ch = chr(code)
            for n in range(10):
                yield f"{prefix}{ch}{n}"


def get_grade_value(grade: str, bpharmacy_r22: bool = False) -> int:
    table = GRADES_TO_GPA_BPHARM_R22 if bpharmacy_r22 else GRADES_TO_GPA
    return table.get(str(grade or "").strip(), 0)


def is_better_or_equal_grade(prev_grade: str, new_grade: str, bpharmacy_r22: bool = False) -> bool:
    """Honors B.Pharm R22 scale during comparison as well as SGPA calculation."""
    return get_grade_value(prev_grade, bpharmacy_r22) <= get_grade_value(new_grade, bpharmacy_r22)


def calculate_gpa(weighted_sum: float, credits: float) -> str:
    return f"{round(weighted_sum / credits, 2):.2f}" if credits > 0 else "0.00"


def _to_int(val: Any) -> int:
    s = str(val or "").strip()
    return int(s) if s.isdigit() else 0


def format_student_details(student: dict[str, Any], include_father_name: bool = False) -> dict[str, Any]:
    roll = student["roll_number"]
    data = {
        "name": student["name"],
        "rollNumber": roll,
        "collegeCode": student["college_code"],
        "branch": get_branch_name(roll),
        "regulation": determine_regulation(roll),
    }
    if include_father_name:
        data["fatherName"] = student.get("father_name", "")
    return data


def format_mark_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "subjectCode": str(row.get("subject_code", "")),
        "subjectName": str(row.get("subject_name", "")),
        "internalMarks": _to_int(row.get("internal_marks")),
        "externalMarks": _to_int(row.get("external_marks")),
        "totalMarks": _to_int(row.get("total_marks")),
        "grades": str(row.get("grades", "")),
        "credits": float(row.get("credits", 0) or 0),
    }


def process_results(mark_rows: list[dict[str, Any]], bpharmacy_r22: bool = False) -> dict[str, Any]:
    """Consolidate best grade per (semester, subject) across regular, supply, RCRV, and grace."""
    by_semester: dict[str, dict[str, dict[str, Any]]] = {}

    for row in mark_rows:
        sem = row["semester_code"]
        subj_code = row["subject_code"]
        sem_map = by_semester.setdefault(sem, {})
        if subj_code not in sem_map or is_better_or_equal_grade(
            sem_map[subj_code]["grades"], row.get("grades", ""), bpharmacy_r22
        ):
            sem_map[subj_code] = format_mark_row(row)

    total_grades = 0.0
    total_credits = 0.0
    total_backlogs = 0
    semesters_out: dict[str, dict[str, Any]] = {}

    for sem, subjects_map in by_semester.items():
        sem_grades = 0.0
        sem_credits = 0.0
        backlogs = 0
        subjects_list = list(subjects_map.values())

        for subj in subjects_list:
            gp = get_grade_value(subj["grades"], bpharmacy_r22)
            cr = subj["credits"]
            sem_grades += gp * cr
            sem_credits += cr
            if gp == 0:
                backlogs += 1

        semesters_out[sem] = {
            "semester": sem,
            "subjects": subjects_list,
            "semesterSGPA": calculate_gpa(sem_grades, sem_credits),
            "semesterCredits": sem_credits,
            "semesterGrades": sem_grades,
            "backlogs": backlogs,
            "failed": backlogs > 0,
        }
        total_grades += sem_grades
        total_credits += sem_credits
        total_backlogs += backlogs

    ordered = [semesters_out[s] for s in SEMESTERS if s in semesters_out]
    for s in semesters_out:
        if s not in SEMESTERS:
            ordered.append(semesters_out[s])

    return {
        "semesters": ordered,
        "CGPA": calculate_gpa(total_grades, total_credits) if total_backlogs == 0 else "0.00",
        "backlogs": total_backlogs,
        "credits": total_credits,
        "grades": total_grades,
    }


def build_all_results(mark_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Full un-collapsed attempt history grouped by semester and exam attempt."""
    grouped: dict[str, dict[str, dict[str, Any]]] = {}

    for row in mark_rows:
        sem = row["semester_code"]
        exam_code = str(row["exam_code"])
        rcrv = bool(row.get("rcrv"))
        grace = bool(row.get("grace_marks"))

        display_code = exam_code
        if rcrv:
            display_code = f"{exam_code}[RCRV]"
        elif grace:
            display_code = f"{exam_code}[Grace]"

        sem_exams = grouped.setdefault(sem, {})
        exam_obj = sem_exams.setdefault(
            display_code,
            {
                "examCode": display_code,
                "rcrv": rcrv,
                "graceMarks": grace,
                "subjects": [],
            },
        )
        exam_obj["subjects"].append(format_mark_row(row))

    ordered_sems = [s for s in SEMESTERS if s in grouped] + [
        s for s in grouped if s not in SEMESTERS
    ]
    return [
        {"semester": sem, "exams": list(grouped[sem].values())}
        for sem in ordered_sems
    ]


def build_backlogs(mark_rows: list[dict[str, Any]], bpharmacy_r22: bool = False) -> dict[str, Any]:
    consolidated = process_results(mark_rows, bpharmacy_r22)
    backlog_sems = []
    for sem in consolidated["semesters"]:
        if sem["backlogs"] > 0:
            failing = [
                subj
                for subj in sem["subjects"]
                if get_grade_value(subj["grades"], bpharmacy_r22) == 0
            ]
            backlog_sems.append({**sem, "subjects": failing})
    total = sum(s["backlogs"] for s in backlog_sems)
    return {"semesters": backlog_sems, "totalBacklogs": total}


def build_credits_report(roll_number: str, mark_rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if determine_degree(roll_number) != "btech":
        return None
    reg = determine_regulation(roll_number)
    if reg not in CREDIT_REGULATIONS["btech"]:
        return None
    entry = "Lateral" if roll_number[4] == "5" else "Regular"
    table = CREDIT_REGULATIONS["btech"][reg][entry]

    consolidated = process_results(mark_rows, bpharmacy_r22=False)
    sem_credits = {s["semester"]: s["semesterCredits"] for s in consolidated["semesters"]}
    items = list(sem_credits.items())
    chunks = [dict(items[i : i + 2]) for i in range(0, len(items), 2)]

    academic_years = []
    prev_total = 0.0
    last_req = 0.0
    for idx, (year, spec) in enumerate(table.items()):
        if idx >= len(chunks):
            break
        chunk = chunks[idx]
        obtained = sum(chunk.values())
        year_target = float(spec["total"]) - prev_total
        academic_years.append(
            {
                "year": year,
                "semesterWiseCredits": chunk,
                "creditsObtained": obtained,
                "totalCredits": year_target,
            }
        )
        prev_total = float(spec["total"])
        last_req = float(spec["required"])

    return {
        "regulation": reg,
        "entryType": entry,
        "academicYears": academic_years,
        "totalObtainedCredits": sum(sem_credits.values()),
        "totalCredits": prev_total,
        "totalRequiredCredits": last_req,
    }


def build_result_contrast(res1: dict[str, Any], res2: dict[str, Any]) -> dict[str, Any]:
    def profile(r: dict[str, Any]) -> dict[str, Any]:
        return {
            **r["details"],
            "CGPA": r["results"]["CGPA"],
            "backlogs": r["results"]["backlogs"],
            "credits": r["results"]["credits"],
        }

    def empty_sem(sem_key: str) -> dict[str, Any]:
        return {
            "semester": sem_key,
            "semesterSGPA": "-",
            "semesterCredits": "-",
            "semesterGrades": "-",
            "backlogs": "-",
            "failed": False,
        }

    sem_map: dict[str, list[dict[str, Any]]] = {}
    for s in res1["results"]["semesters"]:
        k = s["semester"]
        sem_map[k] = [
            {
                "semester": k,
                "semesterSGPA": s["semesterSGPA"],
                "semesterCredits": s["semesterCredits"],
                "semesterGrades": s["semesterGrades"],
                "backlogs": s["backlogs"],
                "failed": s["failed"],
            },
            empty_sem(k),
        ]
    for s in res2["results"]["semesters"]:
        k = s["semester"]
        entry = {
            "semester": k,
            "semesterSGPA": s["semesterSGPA"],
            "semesterCredits": s["semesterCredits"],
            "semesterGrades": s["semesterGrades"],
            "backlogs": s["backlogs"],
            "failed": s["failed"],
        }
        if k in sem_map:
            sem_map[k][1] = entry
        else:
            sem_map[k] = [empty_sem(k), entry]

    return {
        "studentProfiles": [profile(res1), profile(res2)],
        "semesters": list(sem_map.values()),
    }
