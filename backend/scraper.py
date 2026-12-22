import asyncio
from datetime import datetime, timezone
import logging
import re
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp
from bs4 import BeautifulSoup, Tag
import requests

from aggregator import determine_degree
from config import (
    HEALTH_PROBE_QUERY,
    MAX_SCRAPE_RETRIES,
    MIRROR_URLS,
    NOTIFICATION_INDEX_PATH,
    REQUEST_TIMEOUT_SECONDS,
    RESULT_ACTION_PATH,
    SCRAPE_CONCURRENCY,
)

logger = logging.getLogger("jntuh_portal.scraper")

MONTH_MAP = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}

DEGREE_BY_TABLE_INDEX = {
    0: "btech",
    1: "bpharmacy",
    2: "mtech",
    3: "mpharmacy",
    4: "mba",
    5: "mca",
}

PAYLOADS = {
    "btech": [
        "&degree=btech&etype=r17&result=null&grad=null&type=intgrade&htno=",
        "&degree=btech&etype=r17&result=gradercrv&grad=null&type=rcrvintgrade&htno=",
    ],
    "bpharmacy": [
        "&degree=bpharmacy&etype=r17&grad=null&result=null&type=intgrade&htno=",
        "&degree=bpharmacy&etype=r17&grad=null&result=gradercrv&type=rcrvintgrade&htno=",
    ],
    "mba": [
        "&degree=mba&grad=pg&etype=null&result=grade17&type=intgrade&htno=",
        "&degree=mba&grad=pg&etype=r16&result=gradercrv&type=rcrvintgrade&htno=",
    ],
    "mpharmacy": [
        "&degree=mpharmacy&etype=r17&grad=pg&result=null&type=intgrade&htno=",
        "&degree=mpharmacy&etype=r17&grad=pg&result=gradercrv&type=rcrvintgrade&htno=",
    ],
    "mtech": [
        "&degree=mtech&grad=pg&etype=null&result=grade17&type=intgrade&htno=",
        "&degree=mtech&grad=pg&etype=r16&result=gradercrv&type=rcrvintgrade&htno=",
    ],
    "mca": [
        "&degree=mca&grad=pg&etype=null&result=grade17&type=intgrade&htno=",
        "&degree=mca&grad=pg&etype=r16&result=gradercrv&type=rcrvintgrade&htno=",
    ],
}

# Simple in-process mirror health cache + shared keep-alive aiohttp session.
_mirror_cache: dict[str, Any] = {"url": MIRROR_URLS[0] if MIRROR_URLS else None, "expires_at": 0.0}
_shared_session: aiohttp.ClientSession | None = None


async def init_http_session() -> aiohttp.ClientSession:
    """Create a persistent keep-alive aiohttp session with DNS caching & pooling."""
    global _shared_session
    if _shared_session is None or _shared_session.closed:
        connector = aiohttp.TCPConnector(
            limit=35,
            limit_per_host=SCRAPE_CONCURRENCY,
            ttl_dns_cache=300,
            keepalive_timeout=30,
            ssl=False,
        )
        timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS, connect=3)
        headers = {
            "Upgrade-Insecure-Requests": "1",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        _shared_session = aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            headers=headers,
        )
    return _shared_session


async def close_http_session() -> None:
    global _shared_session
    if _shared_session and not _shared_session.closed:
        await _shared_session.close()
    _shared_session = None


def get_preferred_mirror_urls() -> list[str]:
    """Order mirror URLs with the last-known healthy mirror first (no blocking probe!)."""
    cached = _mirror_cache.get("url")
    if cached and cached in MIRROR_URLS:
        return [cached, *[m for m in MIRROR_URLS if m != cached]]
    return list(MIRROR_URLS)


def mark_mirror_healthy(base_url: str) -> None:
    _mirror_cache["url"] = base_url
    _mirror_cache["expires_at"] = time.monotonic() + 1200


def get_working_mirror_url() -> str | None:
    """Return the first healthy JNTUH mirror URL (cached for 20 min; misses for 5 min)."""
    now = time.monotonic()
    if _mirror_cache["expires_at"] > now:
        return _mirror_cache["url"]

    for base in MIRROR_URLS:
        probe = f"{base}{RESULT_ACTION_PATH}{HEALTH_PROBE_QUERY}"
        try:
            resp = requests.get(probe, timeout=REQUEST_TIMEOUT_SECONDS)
            if resp.status_code in (200, 201):
                _mirror_cache["url"] = base
                _mirror_cache["expires_at"] = now + 1200
                return base
        except requests.RequestException as exc:
            logger.warning("Mirror probe failed for %s: %s", base, exc)

    _mirror_cache["url"] = None
    _mirror_cache["expires_at"] = now + 300
    return None


def parse_semester_code(title: str) -> str | None:
    padded = f" {title.strip()} "
    mapping = [
        ((" I Year I ", " I B.Tech Year I Semester", " 1-1 "), "1-1"),
        ((" I Year II ", " I B.Tech Year II Semester", " 1-2 "), "1-2"),
        ((" II Year I ", " II B.Tech Year I Semester", " 2-1 "), "2-1"),
        ((" II Year II ", " II B.Tech Year II Semester", " 2-2 "), "2-2"),
        ((" III Year I ", " III B.Tech Year I Semester", " 3-1 "), "3-1"),
        ((" III Year II ", " III B.Tech Year II Semester", " 3-2 "), "3-2"),
        ((" IV Year I ", " IV B.Tech Year I Semester", " 4-1 "), "4-1"),
        ((" IV Year II ", " IV B.Tech Year II Semester", " 4-2 "), "4-2"),
        ((" I Semester",), "1-1"),
        ((" II Semester",), "1-2"),
        ((" III Semester",), "2-1"),
        ((" IV Semester",), "2-2"),
    ]
    for patterns, code in mapping:
        if any(p in padded for p in patterns):
            return code
    return None


def detect_degree(title: str, table_index: int) -> str:
    upper = title.upper()
    if "B.PHARM" in upper:
        return "bpharmacy"
    if "M.PHARM" in upper:
        return "mpharmacy"
    if "B.TECH" in upper:
        return "btech"
    if "M.TECH" in upper:
        return "mtech"
    if "MBA" in upper:
        return "mba"
    if "MCA" in upper:
        return "mca"
    return DEGREE_BY_TABLE_INDEX.get(table_index, "btech")


def parse_release_date(raw_date: str) -> str:
    """Robustly pull a DD-MON-YYYY date even when JNTUH appends extra text."""
    match = re.search(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{4})", raw_date)
    if not match:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")
    day, month_str, year = match.groups()
    month = MONTH_MAP.get(month_str[:3].upper())
    if not month:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return datetime(int(year), month, int(day)).strftime("%Y-%m-%d")


def parse_notifications_html(html: str, base_url: str = "http://results.jntuh.ac.in") -> list[dict[str, Any]]:
    """Parse all degree tables on JNTUH /jsp/home.jsp (B.Tech, B.Pharm, M.Tech, M.Pharm, MBA, MCA)."""
    soup = BeautifulSoup(html, "html.parser")
    tables = soup.find_all("table")[:8]
    entries: list[dict[str, Any]] = []

    for idx, table in enumerate(tables[:6]):
        for row in table.find_all("tr"):
            anchor = row.find("a")
            if not anchor or not anchor.get("href"):
                continue
            href = anchor["href"].strip()
            text = row.get_text().strip().replace(">", "")
            pos = text.find("Results")
            if pos == -1:
                continue
            title = text[: pos + 7].strip()
            raw_date = text[pos + 7 :].replace("Results", "").split(")")[-1].strip()
            full_link = href if href.startswith("http") else f"{base_url}{href}"
            qs = parse_qs(urlparse(full_link).query)
            exam_code = (qs.get("examCode") or [""])[0]
            if not exam_code:
                continue

            # Extract regulation across all years (e.g., R09, R13, R15, R16, R17, R18, R19, R22, R25...)
            reg_match = re.search(r"\((R\d{2})\)", title.upper())
            if not reg_match:
                reg_match = re.search(r"\b(R\d{2})\b", title.upper())
            regulation = reg_match.group(1) if reg_match else None
            rcrv = ("RCRV" in title.upper()) or ("RC/RV" in title.upper())

            entries.append(
                {
                    "title": title,
                    "link": full_link,
                    "date": raw_date,
                    "releaseDate": parse_release_date(raw_date),
                    "degree": detect_degree(title, idx),
                    "regulation": regulation,
                    "semesterCode": parse_semester_code(title),
                    "examCode": exam_code,
                    "rcrv": rcrv,
                    "source": "scraper",
                }
            )
    return entries


def parse_result_html(html: str, exam_code: str, semester_code: str) -> dict[str, Any] | None:
    """Pure HTML parser for a single JNTUH /resultAction response."""
    if "Enter HallTicket Number" in html or "SUBJECT CODE" not in html:
        return None

    soup = BeautifulSoup(html, "lxml")
    tables = soup.find_all("table")
    if len(tables) < 2:
        return None

    details_table, results_table = tables[0], tables[1]
    if not isinstance(details_table, Tag) or not isinstance(results_table, Tag):
        return None

    detail_rows = details_table.find_all("tr")
    if len(detail_rows) < 2:
        return None

    r0 = detail_rows[0].find_all("td")
    r1 = detail_rows[1].find_all("td")
    if len(r0) < 4 or len(r1) < 4:
        return None

    details = {
        "rollNo": r0[1].get_text(strip=True).upper(),
        "name": r0[3].get_text(strip=True),
        "fatherName": r1[1].get_text(strip=True),
        "collegeCode": r1[3].get_text(strip=True),
    }

    rows = results_table.find_all("tr")
    if not rows:
        return None

    headers = [b.get_text(strip=True) for b in rows[0].find_all("b")]
    code_idx = headers.index("SUBJECT CODE")
    name_idx = headers.index("SUBJECT NAME")
    grade_idx = headers.index("GRADE")
    credits_idx = headers.index("CREDITS(C)")
    internal_idx = headers.index("INTERNAL") if "INTERNAL" in headers else -1
    external_idx = headers.index("EXTERNAL") if "EXTERNAL" in headers else -1
    total_idx = headers.index("TOTAL") if "TOTAL" in headers else -1

    subjects = []
    rcrv = False
    for row in rows[1:]:
        cells = row.find_all("td")
        if not cells:
            continue
        if "Change in Grade" in cells[-1].get_text():
            rcrv = True
        subjects.append(
            {
                "subjectCode": cells[code_idx].get_text(strip=True),
                "subjectName": cells[name_idx].get_text(strip=True),
                "subjectGrade": cells[grade_idx].get_text(strip=True),
                "subjectCredits": cells[credits_idx].get_text(strip=True),
                "subjectInternal": cells[internal_idx].get_text(strip=True) if internal_idx >= 0 else "0",
                "subjectExternal": cells[external_idx].get_text(strip=True) if external_idx >= 0 else "0",
                "subjectTotal": cells[total_idx].get_text(strip=True) if total_idx >= 0 else "0",
            }
        )

    return {
        "details": details,
        "exam": {
            "examCode": exam_code,
            "semesterCode": semester_code,
            "rcrv": rcrv,
            "subjects": subjects,
        },
    }


def fetch_notifications_from_mirrors() -> list[dict[str, Any]]:
    for base in MIRROR_URLS:
        url = f"{base}{NOTIFICATION_INDEX_PATH}"
        try:
            resp = requests.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
            if resp.status_code == 200:
                entries = parse_notifications_html(resp.text, base_url=base)
                if entries:
                    return entries
        except requests.RequestException as exc:
            logger.warning("Notification fetch failed for %s: %s", url, exc)
    return []


async def scrape_student_targets(
    roll_number: str,
    targets: list[tuple[str, str, int, str]],
) -> tuple[dict[str, Any] | None, list[tuple[str, int, str]]]:
    """Concurrently fetch ONLY exact (exam_code, rcrv) targets using pooled keep-alive HTTP.

    Returns (scraped_payload_or_none, known_empty_checks).
    """
    roll = roll_number.strip().upper()
    degree = determine_degree(roll)
    if not degree or degree not in PAYLOADS or not targets:
        return None, []

    session = await init_http_session()
    payload_pair = PAYLOADS[degree]
    sem = asyncio.Semaphore(SCRAPE_CONCURRENCY)

    details: dict[str, Any] = {}
    exams_out: list[dict[str, Any]] = []
    empty_checks: list[tuple[str, int, str]] = []

    mirrors = get_preferred_mirror_urls()
    if not mirrors:
        return None, []

    active_mirror = mirrors[0]
    pending = list(targets)

    for attempt in range(MAX_SCRAPE_RETRIES):
        if not pending:
            break
        endpoint = f"{active_mirror}{RESULT_ACTION_PATH}"
        next_failed: list[tuple[str, str, int, str]] = []

        async def _fetch(target: tuple[str, str, int, str]):
            exam_code, semester_code, is_rcrv, rel_date = target
            payload = payload_pair[1] if is_rcrv else payload_pair[0]
            url = f"{endpoint}?&examCode={exam_code}{payload}{roll}"
            async with sem:
                try:
                    async with session.get(url) as resp:
                        if resp.status != 200:
                            return target, "error", None
                        return target, "ok", await resp.text()
                except Exception as exc:
                    logger.debug("Fetch error %s (%s rcrv=%s): %s", roll, exam_code, is_rcrv, exc)
                    return target, "error", None

        results = await asyncio.gather(*(_fetch(t) for t in pending))
        any_ok = False
        for target, state, html in results:
            exam_code, semester_code, is_rcrv, rel_date = target
            if state != "ok" or html is None:
                next_failed.append(target)
                continue
            any_ok = True
            parsed = parse_result_html(html, exam_code, semester_code)
            if parsed:
                details = parsed["details"]
                # Honor the known RCRV flag from exam_codes as well as HTML text detection.
                parsed["exam"]["rcrv"] = bool(parsed["exam"]["rcrv"] or is_rcrv)
                exams_out.append(parsed["exam"])
            elif "Enter HallTicket Number" in html or "SUBJECT CODE" not in html:
                empty_checks.append((exam_code, is_rcrv, rel_date))

        if any_ok:
            mark_mirror_healthy(active_mirror)
        elif len(mirrors) > 1 and attempt == 0:
            # Fast failover to secondary mirror on total failure.
            active_mirror = mirrors[1]

        pending = next_failed
        if pending and attempt + 1 < MAX_SCRAPE_RETRIES:
            await asyncio.sleep(0.25 * (attempt + 1))

    if not details:
        return None, empty_checks
    return {"details": details, "results": exams_out}, empty_checks


async def scrape_student_results(
    roll_number: str,
    exam_codes_map: dict[str, list[str]],
    omit_regular_codes: set[str],
    omit_rcrv_codes: set[str],
    base_url: str,
) -> dict[str, Any] | None:
    """Backward-compatible wrapper around scrape_student_targets."""
    roll = roll_number.strip().upper()
    targets: list[tuple[str, str, int, str]] = []
    for sem_code, codes in exam_codes_map.items():
        if roll[4] == "5" and sem_code in ("1-1", "1-2"):
            continue
        for code in codes:
            c = str(code)
            if c not in omit_regular_codes:
                targets.append((c, sem_code, 0, ""))
            if c not in omit_rcrv_codes:
                targets.append((c, sem_code, 1, ""))
    if base_url:
        mark_mirror_healthy(base_url)
    payload, _ = await scrape_student_targets(roll, targets)
    return payload
