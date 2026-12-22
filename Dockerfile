# Container image for any host (Render, Railway, Fly.io, Azure/AWS/Oracle UAE regions...).
#   docker build -t hms .
#   docker run -p 8000:8000 -e HMS_DEMO_MODE=1 -e HMS_SECRET_KEY=change-me hms
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --create-home --uid 10001 hms && mkdir -p /app/instance && chown -R hms /app/instance
USER hms

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/api/health')"
# Use more workers only with PostgreSQL (HMS_DATABASE_URL) and HMS_AUTO_MIGRATE=0 + `flask --app run migrate`
CMD ["sh", "-c", "gunicorn --workers ${WEB_CONCURRENCY:-1} --threads 8 --timeout 60 --bind 0.0.0.0:${PORT} run:app"]
