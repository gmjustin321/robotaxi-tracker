# camprobe: the collector, the map and the labeling scripts, in one image.
# Builds on x86 (your PC) and on ARM (Oracle's free Ampere server) from the same file.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CAMPROBE_DATA=/data CAMPROBE_DB=postgres PGHOST=db PGUSER=postgres PGDATABASE=camprobe \
    YOLO_CONFIG_DIR=/tmp/ultralytics

# OpenCV (used by the YOLO detector) needs these system libraries even without a screen
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-docker.txt .
# CPU-only PyTorch: much smaller than the GPU build, and neither machine has a GPU
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-docker.txt

# Models and trained scorers (about 600 MB), then the code
COPY yolo11s.pt probe.npz cybercab_probe.npz brand_probe.npz av_probe.npz ./
COPY weights/ weights/
COPY collector.py llm_label.py accuracy_test.py retrain.py load_census.py load_nhtsa.py ./
COPY app/ app/
COPY docker/collector-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/collector-entrypoint.sh && useradd -m -u 1000 camprobe && mkdir -p /data \
    && chown camprobe /data
USER camprobe
CMD ["collector-entrypoint.sh"]
