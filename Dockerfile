# Render runs this image as a Web Service (see render.yaml). q.py serves the health check on $PORT.
ARG PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE}

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MALLOC_ARENA_MAX=2 \
    PATH=/opt/venv/bin:$PATH \
    DATA_DIR=/data

# ffmpeg builds animated quote stickers; fonts: DejaVu (main), Noto core and Noto CJK (fallback scripts)
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core fonts-noto-core fonts-noto-cjk fonts-noto-color-emoji ca-certificates \
 && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
WORKDIR /app

# Dependencies first, so code changes do not reinstall packages
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY q.py ./
COPY bot/ ./bot/
COPY assets/ ./assets/
# Compile once at build time. PYTHONDONTWRITEBYTECODE stops it happening at run time, and compiling on every start
# more than doubled startup memory
RUN python -m compileall -qq /opt/venv/lib /app || true
RUN mkdir -p /data

EXPOSE 10000
CMD ["python", "q.py"]
