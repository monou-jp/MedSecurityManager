# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""WSGI エントリポイント（waitress / gunicorn / mod_wsgi 等から読み込む）。

  waitress-serve --listen=0.0.0.0:8080 wsgi:application
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from medsecuritymanager.web import create_app  # noqa: E402

application = create_app()
