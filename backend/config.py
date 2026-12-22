import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

_raw_db_path = Path(os.getenv("DB_PATH", "jntuh_portal.db"))
DB_PATH = str(_raw_db_path if _raw_db_path.is_absolute() else (BASE_DIR / _raw_db_path))
ADMIN_KEY = os.getenv("ADMIN_KEY", "change-me-local-admin-key")
API_ACCESS_KEY = os.getenv("API_ACCESS_KEY", "")  # Leave empty in dev to skip header check

# Comma-separated list of JNTUH result mirrors so you can swap URLs without editing code.
MIRROR_URLS = [
    u.strip().rstrip("/")
    for u in os.getenv(
        "JNTUH_MIRROR_URLS",
        "http://results.jntuh.ac.in,http://202.63.105.184/results",
    ).split(",")
    if u.strip()
]

NOTIFICATION_INDEX_PATH = os.getenv("NOTIFICATION_INDEX_PATH", "/jsp/home.jsp")
RESULT_ACTION_PATH = os.getenv("RESULT_ACTION_PATH", "/resultAction")

# Automatically watch for new semester/supply/RCRV links every 60 seconds by default.
NOTIFICATION_POLL_INTERVAL_SECONDS = int(os.getenv("NOTIFICATION_POLL_INTERVAL_SECONDS", "60"))
RESULT_CACHE_TTL_SECONDS = int(os.getenv("RESULT_CACHE_TTL_SECONDS", "1200"))  # 20 min
CLASS_SWEEP_COOLDOWN_SECONDS = int(os.getenv("CLASS_SWEEP_COOLDOWN_SECONDS", "86400"))  # 24 hrs
CLASS_SWEEP_MAX_CONSECUTIVE_MISSES = int(os.getenv("CLASS_SWEEP_MAX_CONSECUTIVE_MISSES", "20"))
CLASS_SWEEP_DELAY_SECONDS = float(os.getenv("CLASS_SWEEP_DELAY_SECONDS", "0.5"))
MAX_SCRAPE_RETRIES = int(os.getenv("MAX_SCRAPE_RETRIES", "2"))
REQUEST_TIMEOUT_SECONDS = int(os.getenv("REQUEST_TIMEOUT_SECONDS", "5"))
SCRAPE_CONCURRENCY = int(os.getenv("SCRAPE_CONCURRENCY", "25"))
INLINE_FETCH_TIMEOUT_SECONDS = float(os.getenv("INLINE_FETCH_TIMEOUT_SECONDS", "12.0"))
EMPTY_EXAM_TTL_SECONDS = int(os.getenv("EMPTY_EXAM_TTL_SECONDS", str(7 * 86400)))  # 7 days
ENABLE_BACKGROUND_POLLING = os.getenv("ENABLE_BACKGROUND_POLLING", "true").lower() == "true"

# Test probe roll number used by the mirror health checker.
HEALTH_PROBE_QUERY = (
    "?degree=btech&examCode=1323&etype=r16&result=null&grad=null&type=intgrade&htno=18E51A0479"
)

SEMESTERS = ["1-1", "1-2", "2-1", "2-2", "3-1", "3-2", "4-1", "4-2"]

GRADES_TO_GPA = {
    "O": 10,
    "A+": 9,
    "A": 8,
    "B+": 7,
    "B": 6,
    "C": 5,
    "D": 5,
    "F": 0,
    "Ab": 0,
    "-": 0,
    "P": 0,
}

GRADES_TO_GPA_BPHARM_R22 = {
    "O": 10,
    "A": 9,
    "B": 8,
    "C": 7,
    "D": 6,
    "F": 0,
    "Ab": 0,
    "-": 0,
    "P": 0,
}

CREDIT_REGULATIONS = {
    "btech": {
        "R16": {
            "Regular": {
                "1": {"required": 24, "total": 48},
                "2": {"required": 58, "total": 96},
                "3": {"required": 87, "total": 144},
                "4": {"required": 184, "total": 192},
            },
            "Lateral": {
                "2": {"required": 29, "total": 48},
                "3": {"required": 58, "total": 96},
                "4": {"required": 136, "total": 144},
            },
        },
        "R18": {
            "Regular": {
                "1": {"required": 18, "total": 37},
                "2": {"required": 47, "total": 79},
                "3": {"required": 73, "total": 123},
                "4": {"required": 160, "total": 160},
            },
            "Lateral": {
                "2": {"required": 25, "total": 42},
                "3": {"required": 51, "total": 86},
                "4": {"required": 123, "total": 123},
            },
        },
        "R22": {
            "Regular": {
                "1": {"required": 20, "total": 40},
                "2": {"required": 48, "total": 80},
                "3": {"required": 72, "total": 120},
                "4": {"required": 160, "total": 160},
            },
            "Lateral": {
                "2": {"required": 24, "total": 40},
                "3": {"required": 48, "total": 80},
                "4": {"required": 120, "total": 120},
            },
        },
        "R25": {
            "Regular": {
                "1": {"required": 20, "total": 40},
                "2": {"required": 48, "total": 80},
                "3": {"required": 72, "total": 120},
                "4": {"required": 160, "total": 160},
            },
            "Lateral": {
                "2": {"required": 24, "total": 40},
                "3": {"required": 48, "total": 80},
                "4": {"required": 120, "total": 120},
            },
        },
    }
}
