import os
import tempfile

# Must happen before app modules are imported: config reads the environment at import time.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="crosspost-test-")
for k in ("SECRET_KEY", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "META_APP_ID", "META_APP_SECRET"):
    os.environ.pop(k, None)

import pytest  # noqa: E402

from app import auth, db  # noqa: E402


@pytest.fixture(autouse=True)
def clean_db():
    db.init()
    with db.connect() as c:
        for t in ("posts", "targets", "post_stats", "account_stats", "users"):
            c.execute(f"DELETE FROM {t}")
        c.execute("DELETE FROM kv WHERE key != 'SECRET_KEY'")
    auth._fails.clear()
    yield
