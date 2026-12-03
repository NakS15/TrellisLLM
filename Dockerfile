FROM python:3.12-slim

# asyncpg ignores the system CA store for sslmode=verify-full, so point it at the image's bundle.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FASTEMBED_CACHE_PATH=/models \
    PGSSLROOTCERT=/etc/ssl/certs/ca-certificates.crt

WORKDIR /srv

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY data ./data

RUN useradd --create-home --uid 10001 trellis \
    && mkdir -p /models \
    && chown -R trellis:trellis /models /srv
USER trellis

EXPOSE 8000
# Hosting platforms such as Render provide PORT; local Compose uses the default 8000.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --no-access-log"]
