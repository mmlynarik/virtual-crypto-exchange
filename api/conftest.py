"""Test environment that must be in place before any vce module is imported.

pytest loads conftest.py files from the rootdir down, so this one runs before tests/conftest.py and the test
modules import vce. vce.settings reads JWT_SECRET_KEY when it's imported, and vce.auth.security refuses an
empty one.
"""

import os

os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-test-secret-key-0123456789")
