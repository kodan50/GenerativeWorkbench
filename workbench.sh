#!/usr/bin/env bash
# Runs the workbench. The first run downloads uv, which gets Python; both stay in cache/.
#   ./workbench.sh            open the menu
#   ./workbench.sh status     any workbench command
set -euo pipefail
ROOT=$(dirname "$(readlink -f "$0")")
UV="$ROOT/cache/uv/uv"

if [ ! -x "$UV" ]; then
    version=0.13.15
    sha256=0bfe1e1319fcf977189b2cae1e39de6525f9412714a580b5c6d209d03e7dceab
    archive="$ROOT/cache/uv/uv.tar.gz"
    mkdir -p "$ROOT/cache/uv"
    echo "Downloading uv $version..." >&2
    curl -fL --retry 3 -o "$archive" \
        "https://github.com/astral-sh/uv/releases/download/$version/uv-x86_64-unknown-linux-gnu.tar.gz"
    echo "$sha256  $archive" | sha256sum -c --status - || { rm -f "$archive"; echo "uv download is corrupt. Run again." >&2; exit 1; }
    tar -xzf "$archive" -C "$ROOT/cache/uv" --strip-components=1
    rm -f "$archive"
    first_run=1
fi

export UV_PYTHON_INSTALL_DIR="$ROOT/cache/uv/python" UV_CACHE_DIR="$ROOT/cache/uv/uv-cache"
# Install only when Python is missing: "python install" can rewrite the link to Python while another command starts it.
if ! PY=$("$UV" python find 3.12 --no-config --managed-python 2>/dev/null); then
    "$UV" python install 3.12 --no-config --quiet --no-bin
    PY=$("$UV" python find 3.12 --no-config --managed-python)
fi
# first run: what the model library needs to compress (it is tried again when first used)
[ -z "${first_run:-}" ] || PYTHONPATH="$ROOT" "$PY" -B -P -m workbench compress --setup >/dev/null || true
PYTHONPATH="$ROOT" exec "$PY" -B -P -m workbench "$@"
