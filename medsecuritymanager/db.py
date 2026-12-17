# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""DB接続。標準は SQLite。DATABASE_URL で PostgreSQL 等にも切り替え可能（playhouse.db_url）。"""
import os

from peewee import DatabaseProxy
from playhouse.db_url import connect

from . import config

db = DatabaseProxy()
_initialized = False


def init_db(url=None):
    global _initialized
    url = url or config.settings.database_url
    if url.startswith("sqlite:///"):
        path = url[len("sqlite:///"):]
        if path and path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        database = connect(url, pragmas={"foreign_keys": 1, "busy_timeout": 5000})
    else:
        database = connect(url)
    db.initialize(database)
    _initialized = True
    return database


def is_sqlite():
    from peewee import SqliteDatabase
    return isinstance(db.obj, SqliteDatabase)
