import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

# Use isolated temp SQLite database for tests.
os.environ["DB_PATH"] = str(BACKEND_DIR / "test_jntuh_portal.db")
os.environ["ADMIN_KEY"] = "test-admin-secret"
os.environ["ENABLE_BACKGROUND_POLLING"] = "false"

import aggregator  # noqa: E402
import main as api_main  # noqa: E402
import scraper  # noqa: E402


def test_roll_number_decoding_and_cohorts():
    assert aggregator.determine_degree("22XX1A0501") == "btech"
    assert aggregator.determine_degree("22XX1F0001") == "mca"
    assert aggregator.determine_regulation("10XX1A0501") == "R09"
    assert aggregator.determine_regulation("13XX1A0501") == "R13"
    assert aggregator.determine_regulation("16XX1A0501") == "R16"
    assert aggregator.determine_regulation("18XX1A0501") == "R18"
    assert aggregator.determine_regulation("21XX1A0501") == "R18"
    assert aggregator.determine_regulation("22XX1A0501") == "R22"
    assert aggregator.determine_regulation("23XX5A0501") == "R22"
    assert aggregator.determine_regulation("25XX1A0501") == "R25"
    assert aggregator.determine_regulation("22XX1F0001") == "R22"
    assert aggregator.is_bpharmacy_r22("22XX1R0001") is True
    assert aggregator.get_class_prefixes("22XX1A0501") == ("22XX1A05", "23XX5A05")
    assert aggregator.get_class_prefixes("23XX5A0501") == ("23XX5A05", "22XX1A05")

    rolls = list(aggregator.iter_class_roll_numbers("22XX1A0501"))
    assert rolls[0] == "22XX1A0501"
    assert "22XX1A0599" in rolls
    assert "22XX1A05A0" in rolls
    assert "23XX5A0501" in rolls
    assert len(rolls) == 718


def test_parse_notifications_html_handles_messy_dates():
    sample_html = """
    <html><body>
      <table>
        <tr><td><a href="/resultAction?degree=btech&examCode=1901">B.Tech I Year I Semester (R22) Regular Results June-202518-JULY-2025</a></td></tr>
        <tr><td><a href="/resultAction?degree=btech&examCode=1902">B.Tech II Year I Semester (R22) RCRV Results 07-AUG-2025</a></td></tr>
      </table>
      <table></table>
      <table></table>
      <table></table>
      <table></table>
      <table>
        <tr><td><a href="/resultAction?degree=mca&examCode=2105">MCA I Semester (R22) Regular Results 12-SEP-2025</a></td></tr>
      </table>
    </body></html>
    """
    entries = scraper.parse_notifications_html(sample_html)
    assert len(entries) == 3
    assert entries[0]["examCode"] == "1901"
    assert entries[0]["regulation"] == "R22"
    assert entries[0]["semesterCode"] == "1-1"
    assert entries[0]["releaseDate"] == "2025-07-18"
    assert entries[0]["rcrv"] is False
    assert entries[1]["examCode"] == "1902"
    assert entries[1]["semesterCode"] == "2-1"
    assert entries[1]["rcrv"] is True
    assert entries[1]["releaseDate"] == "2025-08-07"
    assert entries[2]["degree"] == "mca"
    assert entries[2]["examCode"] == "2105"
    assert entries[2]["semesterCode"] == "1-1"


def test_parse_result_html_and_rcrv_flag():
    sample_html = """
    <html><body>
      <table>
        <tr><td>HTNO</td><td>22XX1A0501</td><td>NAME</td><td>AARAV RAO</td></tr>
        <tr><td>FATHER</td><td>TEST</td><td>COLLEGE</td><td>XX</td></tr>
      </table>
      <table>
        <tr>
          <td><b>SUBJECT CODE</b></td><td><b>SUBJECT NAME</b></td>
          <td><b>INTERNAL</b></td><td><b>EXTERNAL</b></td>
          <td><b>TOTAL</b></td><td><b>GRADE</b></td>
          <td><b>CREDITS(C)</b></td><td><b>REMARKS</b></td>
        </tr>
        <tr>
          <td>CS101</td><td>Data Structures</td><td>30</td><td>52</td>
          <td>82</td><td>A+</td><td>4</td><td>Change in Grade</td>
        </tr>
      </table>
    </body></html>
    """
    parsed = scraper.parse_result_html(sample_html, "1901", "1-1")
    assert parsed is not None
    assert parsed["details"]["rollNo"] == "22XX1A0501"
    assert parsed["exam"]["rcrv"] is True
    assert parsed["exam"]["subjects"][0]["subjectGrade"] == "A+"

    assert scraper.parse_result_html("<html>Enter HallTicket Number</html>", "1901", "1-1") is None


def test_process_results_merges_best_grade_and_bpharm_r22():
    marks = [
        {"semester_code": "1-1", "exam_code": "1901", "subject_code": "S1", "subject_name": "Math", "internal_marks": "10", "external_marks": "12", "total_marks": "22", "grades": "F", "credits": 4.0, "rcrv": 0, "grace_marks": 0},
        {"semester_code": "1-1", "exam_code": "1951", "subject_code": "S1", "subject_name": "Math", "internal_marks": "20", "external_marks": "45", "total_marks": "65", "grades": "A", "credits": 4.0, "rcrv": 0, "grace_marks": 0},
        {"semester_code": "1-1", "exam_code": "1901", "subject_code": "S2", "subject_name": "Chem", "internal_marks": "30", "external_marks": "50", "total_marks": "80", "grades": "A", "credits": 3.0, "rcrv": 0, "grace_marks": 0},
    ]
    btech = aggregator.process_results(marks, bpharmacy_r22=False)
    assert btech["backlogs"] == 0
    assert btech["CGPA"] == "8.00"

    bpharm = aggregator.process_results(marks, bpharmacy_r22=True)
    assert bpharm["CGPA"] == "9.00"  # 'A' is 9 GP in B.Pharm R22


def test_api_end_to_end_demo_flow():
    test_db = Path(os.environ["DB_PATH"])
    if test_db.exists():
        test_db.unlink()

    with TestClient(api_main.app) as client:
        assert client.get("/api/health").status_code == 200

        # Seed synthetic demo data
        r_seed = client.post("/api/demo/seed")
        assert r_seed.status_code == 200

        # Consolidated sheet (supply clears regular F in CS102ES!)
        r_acad = client.get("/api/getAcademicResult?rollNumber=22XX1A0501")
        assert r_acad.status_code == 200
        data = r_acad.json()
        assert data["details"]["rollNumber"] == "22XX1A0501"
        assert "fatherName" not in data["details"]
        assert data["results"]["backlogs"] == 0
        assert float(data["results"]["CGPA"]) > 0

        # Full history preserves both F and A attempts
        r_all = client.get("/api/getAllResult?rollNumber=22XX1A0501")
        assert r_all.status_code == 200
        assert len(r_all.json()["results"][0]["exams"]) == 2

        # Second student has 1 backlog
        r_bk = client.get("/api/getBacklogs?rollNumber=22XX1A0502")
        assert r_bk.status_code == 200
        assert r_bk.json()["results"]["totalBacklogs"] == 1

        # Credits checker
        r_cr = client.get("/api/getCreditsChecker?rollNumber=22XX1A0501")
        assert r_cr.status_code == 200
        assert r_cr.json()["results"]["regulation"] == "R22"

        # Compare 2 students
        r_cmp = client.get("/api/getResultContrast?rollNumber1=22XX1A0501&rollNumber2=22XX1A0502")
        assert r_cmp.status_code == 200
        assert len(r_cmp.json()["studentProfiles"]) == 2

        # Class view
        r_cls = client.get("/api/getClassResults?rollNumber=22XX1A0501&type=academicresult")
        assert r_cls.status_code == 200
        assert len(r_cls.json()) == 2

        # Notifications
        r_notif = client.get("/api/notifications")
        assert r_notif.status_code == 200
        assert len(r_notif.json()) == 2

        # Admin manual exam-code guard + insert
        bad = client.post("/api/admin/exam-codes", json={"title": "Test", "link": "http://x", "degree": "btech", "regulation": "R22", "semesterCode": "2-1", "examCode": "2020", "releaseDate": "2026-12-01"})
        assert bad.status_code == 401
        ok = client.post(
            "/api/admin/exam-codes",
            headers={"X-Admin-Key": "test-admin-secret"},
            json={"title": "II B.Tech I Sem (R22) Results", "link": "http://results.jntuh.ac.in/resultAction?examCode=2020", "degree": "btech", "regulation": "R22", "semesterCode": "2-1", "examCode": "2020", "releaseDate": "2026-12-01"},
        )
        assert ok.status_code == 200
        assert ok.json()["inserted"] == 1

    if test_db.exists():
        test_db.unlink()
