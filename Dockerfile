FROM python:3.11-slim as builder

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    POETRY_VIRTUALENVS_CREATE=false \
    POETRY_NO_INTERACTION=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

RUN pip install poetry poetry-plugin-export

WORKDIR /app

COPY pyproject.toml poetry.lock ./

RUN poetry export -f requirements.txt --without-hashes -o /tmp/requirements.txt

FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app \
    PORT=8000

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    build-essential \
    && pip install --no-cache-dir --upgrade pip

WORKDIR /app

# Install locked deps with plain pip. Poetry is kept out of the runtime image:
# installing it here pulls in its own (newer) deps, and the in-place downgrade
# to locked versions leaves stale compiled files behind (e.g. charset_normalizer).
COPY --from=builder /tmp/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

# Whisper model, pinned and baked in so that the first voice note after a cold start
# does not have to download it.
ENV WHISPER_MODEL=/opt/whisper-small
RUN python -c "from faster_whisper import download_model; \
    download_model('Systran/faster-whisper-small', output_dir='$WHISPER_MODEL', \
    revision='536b0662742c02347bc0e980a01041f333bce120')"

# Create non-root user for security
RUN useradd --create-home --shell /bin/bash app

COPY backend_py/ ./

RUN apt-get purge -y build-essential && \
    apt-get autoremove -y && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/* && \
    chown -R app:app /app

# Switch to non-root user
USER app

EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:${PORT:-8000}/health')" || exit 1

CMD python -m uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}
