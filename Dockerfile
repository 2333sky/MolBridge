FROM python:3.12-slim AS cpu
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    MOLBRIDGE_HOST=0.0.0.0 MOLBRIDGE_DB=/data/molbridge.sqlite \
    OPENMM_PLATFORM=CPU TMOL_DEVICE=cpu OPENMM_CPU_THREADS=2 OMP_NUM_THREADS=2
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=secret,id=ca,target=/etc/ssl/certs/ca-certificates.crt \
    pip install --no-cache-dir uv==0.13.9
WORKDIR /app
COPY pyproject.toml constraints-cpu.txt README.md LICENSE ./
COPY src ./src
RUN --mount=type=secret,id=ca,target=/etc/ssl/certs/ca-certificates.crt \
    UV_SYSTEM_CERTS=true uv pip install --system --no-cache --torch-backend cpu \
    -c constraints-cpu.txt ".[server,openmm,tmol,mcp]" \
    && uv pip check \
    && useradd -u 10001 -m molbridge && mkdir /data && chown molbridge /data \
    && su -s /bin/sh molbridge -c 'python -c "import tmol, openmm, molbridge.api"'
USER molbridge
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health',timeout=4).close()"]
CMD ["molbridge"]

FROM node:24-bookworm-slim AS web
# Keep dependency installation and bundling in one build layer, even on VFS.
RUN --mount=type=bind,target=/repo \
    --mount=type=secret,id=ca,target=/run/secrets/ca \
    set -eu; \
    if [ -f /run/secrets/ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/ca; fi; \
    mkdir -p /app/tests/data; \
    cp -R /repo/studio /app/studio; \
    cp /repo/tests/data/*.pdb /app/tests/data/; \
    cd /app/studio; \
    npm ci --no-fund --no-audit; \
    npm run build

FROM scratch AS studio-static
COPY --from=web /app/studio/dist /

FROM cpu AS studio
COPY --from=web /app/studio/dist /opt/molbridge-studio
ENV MOLBRIDGE_STUDIO_DIR=/opt/molbridge-studio

# Keep plain docker build and the original Compose service headless.
FROM cpu AS core
