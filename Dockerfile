# MedSecurityManager コンテナイメージ
#   docker build -t medsecuritymanager .
#   docker run -d -p 8080:8080 -v msm-data:/data medsecuritymanager
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MSM_CONFIG=/data/config.ini \
    MSM_PATHS_DATA_DIR=/data \
    MSM_PATHS_CUSTOM_DIR=/app/custom

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --system --uid 10001 --home-dir /app msm \
    && mkdir -p /data \
    && chown -R msm:msm /data /app/custom

USER msm
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8080/login', timeout=4)" || exit 1

CMD ["waitress-serve", "--listen=0.0.0.0:8080", "--threads=8", "wsgi:application"]
