FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8000

# The /data volume is root-owned when Docker creates it. Fix ownership, then
# drop to appuser before Uvicorn binds on all interfaces.
CMD ["sh", "-c", "mkdir -p /data && chown appuser:appuser /data && exec runuser --user appuser -- uvicorn app.main:app --host 0.0.0.0 --port 8000"]
