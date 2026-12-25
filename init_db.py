#!/usr/bin/env python3
"""Create the database tables. Safe to run again: existing data is kept."""

import os

import config
import db


def init_database():
    with open(os.path.join(config.BASE_DIR, "schema.sql")) as schema, db.connect() as conn:
        conn.executescript(schema.read())
    print(f"Database initialized at {config.DB_PATH}")


if __name__ == "__main__":
    init_database()
