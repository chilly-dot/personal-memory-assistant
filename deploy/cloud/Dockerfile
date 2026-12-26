FROM node:24-bookworm-slim AS web

FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PM_SERVER_MODE=1 \
    PM_DATA_DIR=/state/data PM_SKILLS_DIR=/state/skills HOME=/state/home \
    PM_TEAM_PREWARM=off PM_ALLOW_REGISTRATION=0 PM_CLOUD_SCHEDULER=1 PM_ENCRYPTED_STATE=1 \
    PM_SECRET_KEY_FILE=/run/secrets/master_key
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice-impress libreoffice-writer poppler-utils fonts-noto-cjk fontconfig tini ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/* && useradd --uid 10001 --create-home pm
WORKDIR /app
COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --index-url https://mirrors.cloud.tencent.com/pypi/simple --timeout 60 --retries 3 -r /app/requirements.txt
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY backend/ /app/backend/
COPY frontend/ /app/frontend/
RUN chmod -R a+rX /app
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/usr/bin/tini","--"]
CMD ["uvicorn","backend.main:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log","--proxy-headers","--forwarded-allow-ips=172.29.17.2,127.0.0.1"]
