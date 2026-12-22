# ── GPU-capable backend image ──────────────────────────────────────────────
# Works on CPU too — just larger than a plain Python image.
# For CPU-only deployments you can swap the base to python:3.11-slim and
# remove the CUDA-specific layer, then set WHISPER_DEVICE=cpu in your .env.
FROM nvidia/cuda:12.3.2-cudnn9-runtime-ubuntu22.04

# System dependencies — single RUN to minimise layers
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-pip python3-dev \
    ffmpeg libmagic1 gcc pkg-config \
    libavformat-dev libavcodec-dev libavdevice-dev \
    libavutil-dev libswscale-dev libswresample-dev libavfilter-dev \
    && ln -sf /usr/bin/python3 /usr/bin/python \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps before copying source so this layer is cached
COPY requirements.txt .
# torch/torchaudio resolve from the PyTorch cu126 index, whose builds still
# include Pascal (sm_61) kernels for the P40; PyPI's torch 2.8 wheels do not.
RUN pip3 install --upgrade pip && pip3 install --no-cache-dir \
    --extra-index-url https://download.pytorch.org/whl/cu126 \
    -r requirements.txt

# Pre-download the Whisper model at build time so the first transcription
# starts immediately. Override via: docker build --build-arg WHISPER_MODEL=small
ARG WHISPER_MODEL=base
RUN python3 -c "from faster_whisper import WhisperModel; WhisperModel('${WHISPER_MODEL}', device='cpu', compute_type='int8')"

COPY . .

# pyannote.audio 4 sends usage metrics to otel.pyannote.ai unless this is off.
ENV PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYANNOTE_METRICS_ENABLED=false
