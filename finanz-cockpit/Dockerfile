# --- web interface ---------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- application -----------------------------------------------------------
FROM ubuntu:24.04
# TORCH=cuda adds PyTorch with NVIDIA support (several GB); "none" uses NumPy.
ARG TORCH=none
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv ca-certificates \
      tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng tesseract-ocr-fra tesseract-ocr-ita \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /venv
COPY backend/requirements.txt /tmp/requirements.txt
RUN /venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
    && if [ "$TORCH" = "cuda" ]; then /venv/bin/pip install --no-cache-dir "torch>=2.6"; fi

WORKDIR /srv
COPY backend/app ./app
COPY --from=web /web/dist ./static
RUN useradd --system --uid 10001 cockpit && mkdir /data && chown cockpit /data
USER cockpit
ENV DATA_DIR=/data STATIC_DIR=/srv/static PYTHONUNBUFFERED=1
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/status', timeout=4)"
CMD ["/venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
