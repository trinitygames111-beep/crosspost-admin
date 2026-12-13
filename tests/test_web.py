import re

from fastapi.testclient import TestClient

from app import auth, db
from app.main import app, parse_schedule


def client():
    return TestClient(app, follow_redirects=False)


def csrf(c, path):
    return re.search(r'name="csrf" value="([^"]+)"', c.get(path).text).group(1)


def login(c, email="a@x.com", pw="correct horse battery"):
    db.add_user(email, auth.hash_password(pw))
    return c.post("/login", data={"email": email, "password": pw, "csrf": csrf(c, "/login")})


def test_first_run_goes_to_setup_and_creates_admin():
    c = client()
    assert c.get("/").headers["location"] == "/setup"
    r = c.post("/setup", data={"email": "Boss@X.com", "password": "long enough pass", "csrf": csrf(c, "/setup")})
    assert r.headers["location"] == "/connections"
    assert db.list_users() == ["boss@x.com"]
    assert c.get("/connections").status_code == 200
    # setup cannot be repeated once a user exists
    assert c.post("/setup", data={"email": "e@x.com", "password": "another long one", "csrf": csrf(c, "/login")}).status_code == 403


def test_pages_need_login():
    db.add_user("a@x.com", auth.hash_password("correct horse battery"))
    c = client()
    for path in ("/", "/new", "/analytics", "/connections", "/team", "/oauth/youtube/start"):
        r = c.get(path)
        assert r.status_code == 303 and r.headers["location"] == "/login", path
    assert c.post("/posts").status_code in (303, 422)


def test_login_then_access_and_csrf_required():
    c = client()
    assert login(c).headers["location"] == "/"
    assert c.get("/").status_code == 200
    assert c.post("/analytics/refresh", data={"csrf": "wrong"}).status_code == 403


def test_wrong_password_locks_after_five_tries():
    c = client()
    login(c)
    c = client()
    for _ in range(5):
        c.post("/login", data={"email": "a@x.com", "password": "nope", "csrf": csrf(c, "/login")})
    r = c.post("/login", data={"email": "a@x.com", "password": "correct horse battery", "csrf": csrf(c, "/login")})
    assert r.headers["location"] == "/login"


def test_removed_teammate_loses_access():
    c = client()
    login(c)
    db.delete_user("a@x.com")
    db.add_user("other@x.com", auth.hash_password("whatever long pw"))
    assert c.get("/").headers["location"] == "/login"


def test_saved_keys_are_not_shown_back():
    c = client()
    login(c)
    c.post("/connections/keys", data={"csrf": csrf(c, "/connections"), "GOOGLE_CLIENT_SECRET": "s3cr3t-value"})
    assert db.kv_get("GOOGLE_CLIENT_SECRET") == "s3cr3t-value"
    assert "s3cr3t-value" not in c.get("/connections").text


def test_oauth_callback_rejects_bad_state():
    c = client()
    login(c)
    r = c.get("/oauth/youtube/callback", params={"state": "forged", "code": "x"})
    assert r.headers["location"] == "/connections" and db.kv_get("youtube_refresh_token") is None


def test_upload_rejects_bad_input_and_saves_good(monkeypatch):
    c = client()
    login(c)
    token = csrf(c, "/new")
    r = c.post("/posts", data={"csrf": token, "caption": "Hi", "platforms": "youtube"},
               files={"video_file": ("v.txt", b"x", "text/plain")})
    assert r.headers["location"] == "/new" and db.list_posts() == []
    monkeypatch.setattr("app.video.probe", lambda p: (1080, 1920, 30.0))
    r = c.post("/posts", data={"csrf": token, "caption": "Hi", "hashtags": "#a", "platforms": ["youtube", "instagram"]},
               files={"video_file": ("v.mp4", b"\0" * 10, "video/mp4")})
    assert r.headers["location"] == "/"
    [post] = db.list_posts()
    assert set(post["targets"]) == {"youtube", "instagram"}


def test_parse_schedule_uses_browser_offset():
    # 09:00 typed in UTC+5:30 (getTimezoneOffset = -330) is 03:30 UTC.
    assert parse_schedule("2026-12-12T09:00", "-330") == 1797046200.0


def test_connections_page_asks_for_keys_until_saved():
    c = client()
    login(c)
    page = c.get("/connections").text
    assert "Connect YouTube" not in page and "paste the Google OAuth client" in page
    c.post("/connections/keys", data={"csrf": csrf(c, "/connections"), "GOOGLE_CLIENT_ID": "id", "GOOGLE_CLIENT_SECRET": "s"})
    assert "Connect YouTube" in c.get("/connections").text


def test_privacy_page_is_public():
    assert client().get("/privacy").status_code == 200  # even before first-run setup
    db.add_user("a@x.com", auth.hash_password("correct horse battery"))
    r = client().get("/privacy")
    assert r.status_code == 200 and "Privacy policy" in r.text


def test_retry_clears_the_old_error():
    c = client()
    login(c)
    pid = db.create_post("a@x.com", 0, "Cap", "", "/x.mp4", ["instagram"], "public")
    db.update_target(pid, "instagram", status="failed", error="HTTP 400: boom")
    c.post(f"/posts/{pid}/instagram/retry", data={"csrf": csrf(c, "/")})
    t = db.get_target(pid, "instagram")
    assert (t["status"], t["error"]) == ("scheduled", None)
