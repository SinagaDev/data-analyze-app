#!/usr/bin/env bash
set -euo pipefail

target="${1:?Usage: scripts/package-sidecar.sh <rust-target-triple>}"
root="$(cd "$(dirname "$0")/.." && pwd)"
target_dir="$root/src-tauri/binaries"
mkdir -p "$target_dir"
mkdir -p "$root/backend/build"
host="$(rustc -vV | sed -n 's/^host: //p')"
if [[ "$target" != "$host" ]]; then
  printf 'Sidecar harus dibangun pada host target yang sama (host: %s, diminta: %s).\n' "$host" "$target" >&2
  exit 2
fi

cd "$root/backend"
uv sync --locked
uv run pyinstaller --clean --noconfirm --onefile \
  --specpath "$root/backend/build" \
  --name nominatif-desktop-service \
  --collect-all duckdb \
  --collect-all openpyxl \
  --collect-all uvicorn \
  --collect-all fastapi \
  src/nominatif_desktop/main.py

suffix=""
case "$target" in
  *windows*) suffix=".exe" ;;
esac
cp "dist/nominatif-desktop-service$suffix" "$target_dir/nominatif-desktop-service-$target$suffix"
chmod 755 "$target_dir/nominatif-desktop-service-$target$suffix"
