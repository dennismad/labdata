FROM python:3.14-slim@sha256:b877e50bd90de10af8d82c57a022fc2e0dc731c5320d762a27986facfc3355c1 AS builder

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    libhdf5-dev \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md constraints.txt ./
COPY src ./src

RUN pip install --upgrade pip && \
    pip wheel --wheel-dir /wheels --constraint constraints.txt .

FROM python:3.14-slim@sha256:b877e50bd90de10af8d82c57a022fc2e0dc731c5320d762a27986facfc3355c1 AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY --from=builder /wheels /wheels
RUN pip install --no-index --find-links=/wheels labdata==0.6.0 && \
    rm -rf /wheels && \
    groupadd --system labdata && \
    useradd --system --gid labdata --home-dir /var/lib/labdata labdata

COPY configs ./configs
COPY alembic ./alembic
COPY alembic.ini ./

RUN mkdir -p /var/lib/labdata/files && chown -R labdata:labdata /var/lib/labdata

USER labdata

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]

CMD ["uvicorn", "labdata.web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
