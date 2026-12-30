"""Idempotent CLI bootstrap from LOCAL_RESEARCH PostgreSQL into an isolated CLOUD_OPERATIONAL PostgreSQL."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.services.cloud_db import bootstrap_cloud_operational_db


def main() -> int:
    src_url = os.environ.get("SOURCE_DATABASE_URL")
    tgt_url = os.environ.get("TARGET_DATABASE_URL")
    if not src_url or not tgt_url:
        print("ERROR: Set SOURCE_DATABASE_URL and TARGET_DATABASE_URL environment variables.", file=sys.stderr)
        return 1
    if src_url == tgt_url:
        print("ERROR: SOURCE_DATABASE_URL and TARGET_DATABASE_URL must be distinct databases.", file=sys.stderr)
        return 1

    src_engine = create_engine(src_url, pool_pre_ping=True, future=True)
    tgt_engine = create_engine(
        tgt_url,
        pool_pre_ping=True,
        connect_args={"sslmode": "require", "connect_timeout": 10},
        future=True,
    )
    SrcSession = sessionmaker(bind=src_engine, autocommit=False, autoflush=False)
    TgtSession = sessionmaker(bind=tgt_engine, autocommit=False, autoflush=False)
    with SrcSession() as src_db, TgtSession() as tgt_db:
        res = bootstrap_cloud_operational_db(src_db, tgt_db)
        print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
