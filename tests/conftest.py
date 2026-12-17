# SPDX-License-Identifier: AGPL-3.0-or-later
import shutil
import sys


def pytest_sessionfinish(session, exitstatus):
    mod = sys.modules.get("test_app")
    if mod is not None:
        shutil.rmtree(mod.TMP, ignore_errors=True)
