# syntax=docker/dockerfile:1@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# Pequeverso assistant API. One process, one uvicorn worker (in-process run registry and a single
# private-runtime ownership lease; see docs/reference/deployment-contract.md). PostgreSQL holds production
# state; /data is only the explicitly mounted SQLite fixture/import path.
FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv

FROM python:3.14.10-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=0 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0 UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
ARG SOURCE_DATE_EPOCH
RUN --mount=type=cache,id=pva-uv-py314,target=/root/.cache/uv,sharing=locked \
    uv sync --locked --no-editable --no-build --no-dev --no-install-project
# Reproducible bytecode: one process in sorted order (parallel workers make marshal output vary)
# and hash-checked .pyc files without embedded source mtimes.
RUN python -m compileall -q -j 1 --invalidation-mode checked-hash /opt/venv/lib

FROM python:3.14.10-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f AS runtime
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_PATH=/data/assistant.sqlite3
# Signed Debian security patches not yet present in the pinned official base (zlib1g
# CVE-2026-76844, CVE-2026-85091; glibc CVE-2026-19499, CVE-2026-5435; OpenSSL CVE-2026-124709,
# CVE-2026-107494, CVE-2026-95692 and others). Drop this layer once the base digest ships zlib1g
# deb13u1, glibc 2.41-12+deb13u5 and OpenSSL 3.5.10-1~deb13u1.
RUN apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=30 update \
    && apt-get install -y --no-install-recommends zlib1g=1:1.3.dfsg+really1.3.1-1+deb13u1 \
        libc6=2.41-12+deb13u5 libc-bin=2.41-12+deb13u5 \
        libssl3t64=3.5.10-1~deb13u1 openssl=3.5.10-1~deb13u1 \
        openssl-provider-legacy=3.5.10-1~deb13u1 \
    && rm -rf /var/lib/apt/lists/* /var/log/apt /var/log/dpkg.log /var/log/alternatives.log \
        /var/cache/ldconfig/aux-cache
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY app ./app
COPY migrations ./migrations
COPY catalog ./catalog
COPY LICENSE NOTICE.md ./
# Runtime installs nothing; remove the global installer and its unused vendored dependencies.
RUN rm -rf /usr/local/lib/python3.14/ensurepip/_bundled \
        /usr/local/lib/python3.14/site-packages/pip \
        /usr/local/lib/python3.14/site-packages/pip-*.dist-info \
        /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.14 \
    && mkdir -p /data && chown 65532:65532 /data
# Keep revision metadata after filesystem layers so a new revision reuses dependencies.
ARG SERVICE_REVISION=
ENV SERVICE_REVISION=${SERVICE_REVISION}
LABEL org.opencontainers.image.title="pequeverso-assistant-api" \
      org.opencontainers.image.description="Advisory, read-only shopping assistant backend for Pequeverso" \
      org.opencontainers.image.source="https://github.com/gonzalomartinperez/pequeverso-assistant-api" \
      org.opencontainers.image.documentation="https://github.com/gonzalomartinperez/pequeverso-assistant-api/tree/main/docs" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.revision="${SERVICE_REVISION}"
USER 65532:65532
# No anonymous volume: fixture/import operators mount /data explicitly.
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
     "--no-proxy-headers", "--no-access-log", "--no-server-header", \
     "--timeout-graceful-shutdown", "15", "--timeout-keep-alive", "5", "--limit-concurrency", "200"]
