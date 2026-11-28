ARG PYTHON_BASE=python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

FROM ${PYTHON_BASE} AS sqlite-build

# The Debian base still uses SQLite 3.46.1. Build the verified WAL-reset fix.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /sqlite-build
RUN <<'PY'
#!/usr/local/bin/python
from hashlib import sha3_256
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

with urlopen("https://sqlite.org/2026/sqlite-amalgamation-3540100.zip", timeout=60) as response:
    archive = response.read()
assert sha3_256(archive).hexdigest() == "92281c86e2957f9b9305890f9ac04204caa7b677cc868dc326d942689df28e30"
with ZipFile(BytesIO(archive)) as bundle:
    source = bundle.read("sqlite-amalgamation-3540100/sqlite3.c")
assert sha3_256(source).hexdigest() == "e2b869d3003b33c942b7dd7063604fbc53553e1b66609570df39b9b7b558ee81"
Path("sqlite3.c").write_bytes(source)
PY
RUN gcc -fPIC -shared -O2 -Wl,-soname,libsqlite3.so.0 \
    -DSQLITE_ENABLE_COLUMN_METADATA -DSQLITE_ENABLE_DBPAGE_VTAB -DSQLITE_ENABLE_DBSTAT_VTAB \
    -DSQLITE_ENABLE_FTS3 -DSQLITE_ENABLE_FTS3_PARENTHESIS -DSQLITE_ENABLE_FTS3_TOKENIZER \
    -DSQLITE_ENABLE_FTS4 -DSQLITE_ENABLE_FTS5 -DSQLITE_ENABLE_MATH_FUNCTIONS \
    -DSQLITE_ENABLE_PREUPDATE_HOOK -DSQLITE_ENABLE_RTREE -DSQLITE_ENABLE_SESSION \
    -DSQLITE_ENABLE_STMTVTAB -DSQLITE_ENABLE_UNLOCK_NOTIFY -DSQLITE_MAX_VARIABLE_NUMBER=250000 \
    -DSQLITE_DEFAULT_AUTOVACUUM=1 -DSQLITE_DEFAULT_RECURSIVE_TRIGGERS=1 \
    -DSQLITE_SECURE_DELETE -DSQLITE_LIKE_DOESNT_MATCH_BLOBS -DSQLITE_SOUNDEX -DSQLITE_USE_URI \
    sqlite3.c -o libsqlite3.so.0 -ldl -lpthread -lm

FROM ${PYTHON_BASE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ONAIR_DB_PATH=/data/onair.sqlite3 \
    LD_LIBRARY_PATH=/opt/onair-sqlite

COPY --from=sqlite-build /sqlite-build/libsqlite3.so.0 /opt/onair-sqlite/libsqlite3.so.0

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 onair \
    && useradd --uid 10001 --gid onair --no-create-home onair \
    && mkdir /data \
    && chown onair:onair /data

COPY onair_*.py ./
COPY static/ ./static/
COPY admin/ ./admin/
RUN chmod -R a+rX /app

USER onair:onair
RUN python - <<'PY'
from pathlib import Path
import sqlite3

from onair_web import app

assert app.title
assert Path("admin/login.html").read_bytes()
assert Path("static/admin/app.js").read_bytes()
assert sqlite3.sqlite_version == "3.54.1"
with sqlite3.connect(":memory:") as db:
    source_id = "2026-10-16 14:45:20 555e07ef33f69a0957d24d8e555b702464a131d6f1607f4c3c1e4551e8e6ca76"
    assert db.execute("SELECT sqlite_source_id()").fetchone()[0] == source_id
    db.execute("SELECT count(*) FROM dbstat").fetchone()
PY
EXPOSE 8083
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8083/', timeout=3).close()"

CMD ["python", "-m", "uvicorn", "onair_web:app", "--host", "0.0.0.0", "--port", "8083", "--workers", "1", "--no-proxy-headers"]
