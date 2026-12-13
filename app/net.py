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
        if isinstance(err, dict) and err.get("code"):
            # Meta support asks for these ids; none of them are secret.
            sub = f"/{err['error_subcode']}" if err.get("error_subcode") else ""
            trace = f", trace {err['fbtrace_id']}" if err.get("fbtrace_id") else ""
            msg = f"{msg} (code {err['code']}{sub}{trace})"
            if err["code"] == 200 and str(err.get("error_subcode", "")).startswith("5258"):
                msg += " Meta has blocked this app's API access: check Alerts and Required actions in the Meta App Dashboard."
    except ValueError:
        msg = None
    raise RuntimeError(f"HTTP {r.status_code}: {msg or r.text[:300]}")
