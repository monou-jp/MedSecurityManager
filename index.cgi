#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""CGI エントリポイント（Xserver・ロリポップ等のレンタルサーバ／既存 Apache 用）。

1行目の python3 のパスはサーバに合わせて変更してください（例: #!/usr/bin/python3.11）。
パーミッションは 705 または 755。lib/ に依存ライブラリを pip install -t lib で入れておく。
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE, "lib"))
sys.path.insert(0, BASE)

import wsgiref.handlers  # noqa: E402

from medsecuritymanager.web import create_app  # noqa: E402

wsgiref.handlers.CGIHandler().run(create_app())
