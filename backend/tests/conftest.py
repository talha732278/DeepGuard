"""
Pytest bootstrap: redirect the app to an isolated, throwaway SQLite database
and upload directory BEFORE `main` (and therefore `database`) is imported by
any test module, so the real app.db / backend/uploads used by actual users
are never touched by the test suite.
"""
import os
import shutil
import sys
import tempfile

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BACKEND_DIR)

# Give the backend a stable JWT secret for the test run so auth.py doesn't
# print its "no secret configured" warning during tests.
os.environ.setdefault("JWT_SECRET_KEY", "pytest-fixed-secret-key-not-for-production")

import database  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

_TEST_DB_DIR = tempfile.mkdtemp(prefix="authentiscan_test_db_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test_app.db")

_test_engine = create_engine(f"sqlite:///{_TEST_DB_PATH}", connect_args={"check_same_thread": False})
database.engine = _test_engine
database.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_test_engine)

# Now safe to import main — it will bind to the patched engine/SessionLocal above.
import main  # noqa: E402

_TEST_UPLOAD_DIR = tempfile.mkdtemp(prefix="authentiscan_test_uploads_")
main.UPLOAD_DIR = _TEST_UPLOAD_DIR


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TEST_DB_DIR, ignore_errors=True)
    shutil.rmtree(_TEST_UPLOAD_DIR, ignore_errors=True)
