#!/bin/bash
set -eu
cd "$(dirname "$0")"
: "${DATABASE_URL:?PostgreSQL connection is required}"
root=/mounts/dsa
mountpoint -q "$root" || { echo 'Azure Files is not mounted' >&2; exit 1; }
for part in data logs reports; do
    mkdir -p "$root/$part"
    probe=$(mktemp "$root/$part/.dsa-probe.XXXXXX")
    rm -- "$probe"
    if [ ! -e "$part" ] && [ ! -L "$part" ]; then ln -s "$root/$part" "$part"; fi
    [ "$part" -ef "$root/$part" ] || { echo "Unexpected non-mounted path: $part" >&2; exit 1; }
done
touch "$ENV_FILE"
python -c 'from src.storage import get_db; from sqlalchemy import text; db=get_db(); assert db.is_postgresql; s=db.get_session(); print("PostgreSQL ready:",s.execute(text("select current_database()")).scalar_one()); s.close()'
exec python -m uvicorn server:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1
