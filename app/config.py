"""Settings. Nothing secret is required in the environment: app keys and tokens entered in the UI
are saved in DATA_DIR (git-ignored). An environment variable, if set, wins over the saved value."""
import os
import secrets
from pathlib import Path

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "300")) * 1024 * 1024
DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))
IG_API_VERSION = os.environ.get("IG_API_VERSION", "v27.0")

# App keys a person can paste on the Connections page (or set in the environment).
APP_KEYS = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "META_APP_ID", "META_APP_SECRET", "META_CONFIG_ID")


def get(name):
    from . import db
    return os.environ.get(name) or db.kv_get(name) or ""


def secret_key():
    """Session signing key: SECRET_KEY from the environment, else generated once and saved."""
    from . import db
    key = os.environ.get("SECRET_KEY") or db.kv_get("SECRET_KEY")
    if not key:
        key = secrets.token_urlsafe(48)
        db.kv_set("SECRET_KEY", key)
    return key
