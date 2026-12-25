"""SQLite access."""

import sqlite3
from contextlib import contextmanager

import config


@contextmanager
def connect():
    """Yields a connection, commits if the block succeeds and always closes it."""
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()
