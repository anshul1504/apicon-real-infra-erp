FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libpq-dev gcc tesseract-ocr tesseract-ocr-hin poppler-utils && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Static assets for Django admin / API docs (served by the web proxy in production). Dev compose mounts the source over /app.
RUN DJANGO_DEBUG=1 python manage.py collectstatic --noinput >/dev/null \
    && useradd --system --uid 10001 --home /app bridgelink && mkdir -p /app/media && chown -R bridgelink /app/media /app/staticfiles
USER bridgelink
EXPOSE 8000
# Production default; dev compose overrides with runserver.
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "4", "--timeout", "120", "--access-logfile", "-"]
