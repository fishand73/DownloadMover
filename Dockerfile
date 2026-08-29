FROM python:3.12-alpine

WORKDIR /opt/thunder-mover

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_DATA_DIR=/data \
    MONITOR_DIR=/downloads \
    DESTINATION_DIR=/completed \
    PORT=8080

COPY app ./app

RUN mkdir -p /data /downloads /completed

EXPOSE 8080
VOLUME ["/data", "/downloads", "/completed"]

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)" || exit 1

CMD ["python", "-m", "app.main"]
