FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/jntuh_portal.db

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r ./backend/requirements.txt

COPY backend/ ./backend/
COPY frontend/ ./frontend/

# Strip any local dev database / virtualenv if accidentally copied.
RUN rm -rf /app/backend/.venv /app/backend/*.db /app/backend/*.db-wal /app/backend/*.db-shm /app/backend/.env
COPY backend/production_seed.db /app/production_seed.db

RUN mkdir -p /data

WORKDIR /app/backend
EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=*"]
