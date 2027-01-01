"""Shared SQLite page cache budget, in KiB per open connection."""
from core.config import config


def configure_cache(connection, kib=None):
    if kib is None:
        kib = max(1024, min(262144, int(config.get("database.cache_kib", 16384))))
    connection.execute(f"PRAGMA cache_size=-{int(kib)}")
