FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8 \
    MG4K_HEADLESS=1 \
    MG4K_RUNTIME_DIR=/runtime/bridge \
    MG4K_JOBS_ROOT=/tmp/mg4k-jobs \
    MG4K_HEALTH_PORT=8080

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libglib2.0-0 libgomp1 tini libgl1 libxcb1 libx11-6 libxext6 libxrender1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt requirements-ocr.txt /app/
RUN python -m pip install --no-cache-dir --upgrade pip \
    && sed '/^opencv-python-headless/d' /app/requirements.txt > /tmp/requirements-container.txt \
    && python -m pip install --no-cache-dir -r /tmp/requirements-container.txt -r /app/requirements-ocr.txt \
    && python -m pip check

COPY . /app

# Verify the packaged OCR weights and real inference before a new image can ship.
RUN python /app/marins_text_vision.py
RUN python /app/tests/editorial-heif-decode.py

RUN python -m py_compile \
      /app/v8_safe_appearance.py \
      /app/cloudflare_bridge.py \
      /app/cloud_processor_service.py \
      /app/editorial_tech_service.py \
      /app/scripts/editorial_raster_technical_master.py \
      /app/scripts/editorial_source_metadata.py \
      /app/scripts/editorial_auto_optics.py \
      /app/scripts/editorial_auto_perspective_analysis.py \
      /app/scripts/editorial_auto_roll_correction.py \
      /app/scripts/editorial_auto_vertical_perspective.py \
      /app/scripts/editorial_auto_photometry.py \
      /app/scripts/editorial_canvas_fill.py \
    && useradd --create-home --uid 10001 mg4k \
    && mkdir -p /runtime/bridge /tmp/mg4k-jobs \
    && chown -R mg4k:mg4k /runtime /tmp/mg4k-jobs /app

USER mg4k

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3).read()" || exit 1

ENTRYPOINT ["/usr/bin/tini", "-g", "--"]
CMD ["python", "cloud_processor_service.py"]
