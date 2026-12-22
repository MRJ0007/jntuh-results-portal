# JNTUH Results Portal MVP

A clean, lightweight replica inspired by the open-source `jntuh-backend` and `JNTUHRESULTS-WEB` architecture (both GPL-3.0). Runs locally with **zero Docker / Postgres / Redis / RabbitMQ setup** using FastAPI + SQLite + an in-process async queue, plus a static ad-ready frontend you can deploy for free on Cloudflare Pages or Vercel.

## Project Structure
```text
jntuh-portal-mvp/
├── backend/
│   ├── config.py          # Env-driven mirror URLs, timeouts, grade tables, credit rules
│   ├── db.py              # Async SQLite schema (students, subjects, marks, exam_codes, class_sweeps)
│   ├── aggregator.py      # Best-grade merge, SGPA/CGPA, backlogs, credits, contrast, cohort pairing
│   ├── scraper.py         # /jsp/home.jsp exam-code discovery + mirror checker + aiohttp/BS4 scraper
│   ├── queue_worker.py    # In-memory TTL cache + async student & class-sweep worker (24h cooldown)
│   ├── main.py            # FastAPI REST API + manual admin routes + demo seed + static hosting
│   ├── requirements.txt
│   ├── .env.example
│   └── tests/test_core.py # Unit & API integration tests using mocked HTML fixtures
└── frontend/
    ├── index.html         # Mobile-first portal with ad placeholders & unofficial disclaimer
    ├── styles.css
    ├── app.js             # Tabs for Consolidated, All Attempts, Backlogs, Credits, Compare, Class, Links
    └── ads.txt            # Placeholder for your AdSense publisher ID
```

## Tools Required (for IntelliJ IDEA)
- **IntelliJ IDEA** (Community or Ultimate) + **Python** plugin (JetBrains Marketplace)
- **Python 3.12+** (already installed on this machine)
- **Optional (for deploying / scaling later):** Git, Docker Desktop (only when switching SQLite → PostgreSQL + Redis + RabbitMQ), Node.js (only if you migrate the static frontend to Next.js; note PowerShell blocks `npm.ps1` unless you run `npm.cmd`)

## Opening & Running in IntelliJ IDEA
1. Open `C:\Users\amuly\.gemini\antigravity\scratch\jntuh-portal-mvp` in IntelliJ IDEA.
2. Go to **File → Project Structure → Project SDK → Add SDK → Python SDK → Existing environment** and pick:
   `backend\.venv\Scripts\python.exe`
3. Copy `backend\.env.example` to `backend\.env` and set a strong `ADMIN_KEY`.
   - Leave `ENABLE_BACKGROUND_POLLING=false` during offline testing.
   - Set `ENABLE_BACKGROUND_POLLING=true` only when you're ready to poll JNTUH's live `/jsp/home.jsp`.
4. Run the server from IntelliJ's Terminal (or a Python Run Configuration):
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
   ```
5. Open **http://localhost:8000** in your browser.
   - Interactive API docs: **http://localhost:8000/docs**
   - Click **Load Demo Data** in the top bar and search `22XX1A0501` or `22XX1A0502` to test every tab offline.

## Running Tests
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

## Adding a New Semester Link Manually (Admin Fallback)
If JNTUH changes the HTML layout on `/jsp/home.jsp`, add an exam code without editing code:
```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/admin/exam-codes" `
  -Headers @{ "X-Admin-Key" = "your-admin-key" } `
  -ContentType "application/json" `
  -Body '{"title":"II B.Tech I Sem (R22) Results","link":"http://results.jntuh.ac.in/resultAction?examCode=2020","degree":"btech","regulation":"R22","semesterCode":"2-1","examCode":"2020","rcrv":false,"releaseDate":"2026-12-20"}'
```

## Key Differences / Improvements Over Original
- **Zero-infra MVP:** SQLite + in-process TTL cache + `asyncio.Queue` instead of PostgreSQL + Redis + RabbitMQ.
- **B.Pharm R22 grade-comparison fix:** `is_better_or_equal_grade()` honors the B.Pharm R22 grade scale during best-attempt merging (not just during SGPA calculation).
- **Privacy by default:** Father's name is omitted from public/class API responses.
- **Configurable mirror list:** Swap domains via `JNTUH_MIRROR_URLS` in `.env`.
- **Polite scraping defaults:** Class sweeps respect a 24-hour cooldown, per-request delay (`0.5s`), and stop after 20 consecutive misses.



## Original Project Acknowledgements

This project was developed with assistance from Google Antigravity.
The following open-source projects were used as references during
development:

- JNTUHRESULTS-WEB:
  https://github.com/ThilakReddyy/JNTUHRESULTS-WEB

- jntuh-backend:
  https://github.com/ThilakReddyy/jntuh-backend

Both reference repositories identify GNU GPL v3.0 as their licence.
This project includes modifications and a different application
architecture. The precise licensing obligations and code
provenance are still being reviewed.

## Disclaimer

This is an independent third-party project. It is not affiliated
with, endorsed by, or officially operated by Jawaharlal Nehru
Technological University Hyderabad (JNTUH).

Results should always be verified through the official university
website.
