"""Team logins (scrypt hashes in the users table) plus a small brute-force lock."""
import base64
import hashlib
import hmac
import secrets
import time

from . import db

N, R, P = 2**14, 8, 1
MAX_FAILS, LOCK_SECONDS = 5, 15 * 60
_fails = {}  # email -> [timestamps]; shortcut: in-memory, resets on restart, fine for one process


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"scrypt${N}${R}${P}${b64(salt)}${b64(digest)}"


def check_password(password, stored):
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p))
        return hmac.compare_digest(got, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


def locked(email, now=None):
    now = now or time.time()
    recent = [t for t in _fails.get(email, []) if now - t < LOCK_SECONDS]
    _fails[email] = recent
    return len(recent) >= MAX_FAILS


def authenticate(email, password):
    """Returns the normalised email on success, else None."""
    email = (email or "").strip().lower()
    if locked(email):
        return None
    stored = db.user_hash(email)
    # Run scrypt even for unknown emails so timing does not reveal who has an account.
    ok = check_password(password or "", stored or hash_password("x")) and stored is not None
    if ok:
        _fails.pop(email, None)
        return email
    _fails.setdefault(email, []).append(time.time())
    return None
