#!/usr/bin/env bash
# Optional smoke test for a disposable Linux environment with the CPU wheel.
set -euo pipefail
umask 077
scratch=$(mktemp -d)
export MOLBRIDGE_AMBER_DIR="$scratch/amber"
mkdir "$MOLBRIDGE_AMBER_DIR"
export MOLBRIDGE_HOST=127.0.0.1 MOLBRIDGE_PORT=18793
export MOLBRIDGE_URL=http://127.0.0.1:18793 MOLBRIDGE_DB="$scratch/jobs.sqlite"
export MOLBRIDGE_MCP=1
uv pip install 'pymol-open-source==3.2.0a0.post5859'
npm install --prefix "$scratch" --ignore-scripts --no-fund --no-audit molstar@5.14.0
src=https://raw.githubusercontent.com/choderalab/openmmtools/main/openmmtools/data/T4-lysozyme-L99A-implicit
digest=b63a05ad70c60fb94895532f28c7fd9579463230a1af3859b0c65e9e8085e758
curl -fsSL --retry 3 "$src/complex.prmtop" -o "$MOLBRIDGE_AMBER_DIR/$digest.prmtop"
curl -fsSL --retry 3 "$src/complex.crd" -o "$MOLBRIDGE_AMBER_DIR/lysozyme.crd"
MOLBRIDGE_TOKEN=$(python -c 'import secrets; print(secrets.token_hex(32))')
export MOLBRIDGE_TOKEN
molbridge > "$scratch/server.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" || true' EXIT
for _ in {1..60}; do
    kill -0 "$pid"
    if curl -fs "$MOLBRIDGE_URL/health" >/dev/null; then break; fi
    sleep 1
done
kill -0 "$pid"
python examples/check_devices.py --benchmark-steps 100
python tests/amber_roundtrip.py "$MOLBRIDGE_AMBER_DIR"
NODE_PATH="$scratch/node_modules" node tests/molstar_roundtrip.mjs
python tests/pymol_roundtrip.py
echo "Test results and logs in $scratch"
