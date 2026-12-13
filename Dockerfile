FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# CCRM_DEBUG=0 matters: without it manage.py assumes a laptop and skips the hashed file names production needs.
RUN CCRM_DEBUG=0 CCRM_SECRET_KEY=build-only python manage.py collectstatic --noinput && useradd --system ccrm && mkdir media && chown ccrm media
VOLUME /app/media
USER ccrm
EXPOSE 8000
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "3", "--threads", "4", "--no-control-socket", "--access-logfile", "-"]
