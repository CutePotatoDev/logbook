"""Database backups: consistent copies via SQLite's online backup API.

Files: data/backups/logbook-YYYYMMDD-HHMMSS-<reason>.db
Kept: the newest 30 daily backups and the newest 30 of all other reasons.
"""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import db

KEEP = {"daily": 30, "other": 30}


def backup_dir() -> Path:
    d = db.db_path().parent / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def create(reason: str = "manual") -> dict:
    reason = "".join(c for c in reason if c.isalnum() or c == "-")[:30] or "manual"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = backup_dir() / f"logbook-{stamp}-{reason}.db"
    src = db.connect()
    try:
        dst = sqlite3.connect(path)
        with dst:
            src.backup(dst)
        dst.close()
    finally:
        src.close()
    prune()
    return info(path)


def info(p: Path) -> dict:
    parts = p.stem.split("-", 3)  # logbook, date, time, reason
    return {"file": p.name, "size": p.stat().st_size,
            "created": datetime.strptime(f"{parts[1]}{parts[2]}", "%Y%m%d%H%M%S").strftime("%Y-%m-%d %H:%M:%S UTC"),
            "reason": parts[3] if len(parts) > 3 else ""}


def listing() -> list[dict]:
    return [info(p) for p in sorted(backup_dir().glob("logbook-*.db"), reverse=True)]


def prune() -> None:
    files = sorted(backup_dir().glob("logbook-*.db"), reverse=True)
    daily = [f for f in files if f.stem.endswith("-daily")]
    other = [f for f in files if not f.stem.endswith("-daily")]
    for f in daily[KEEP["daily"]:] + other[KEEP["other"]:]:
        f.unlink(missing_ok=True)


def daily_if_due() -> dict | None:
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    if any(backup_dir().glob(f"logbook-{today}-*-daily.db")):
        return None
    return create("daily")
