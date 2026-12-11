import httpx


def client():
    return httpx.Client(timeout=httpx.Timeout(60, read=600, write=600))


def check(r):
    """Raises with the API's own error message; never includes the request URL or headers (tokens)."""
    if r.is_success:
        return r
    try:
        err = r.json().get("error", {})
        msg = err.get("message") if isinstance(err, dict) else str(err)
        msg = msg or r.json().get("error_description")
    except ValueError:
        msg = None
    raise RuntimeError(f"HTTP {r.status_code}: {msg or r.text[:300]}")
