import httpx

from app import db, instagram


def test_publish_flow_creates_uploads_polls_and_publishes(monkeypatch, tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"\0" * 1000)
    db.kv_set("IG_ACCESS_TOKEN", "tok")
    db.kv_set("IG_USER_ID", "17841")
    calls, statuses = [], iter(["IN_PROGRESS", "FINISHED"])

    def handler(req):
        calls.append((req.method, req.url.host, req.url.path))
        assert req.headers["Authorization"] == "OAuth tok" and "access_token" not in str(req.url)
        if req.url.path.endswith("/17841/media"):
            assert b"media_type=REELS" in req.content and b"upload_type=resumable" in req.content
            return httpx.Response(200, json={"id": "c1", "uri": "https://rupload.facebook.com/ig-api-upload/v27.0/c1"})
        if req.url.host == "rupload.facebook.com":
            assert req.headers["file_size"] == "1000" and req.headers["offset"] == "0"
            return httpx.Response(200, json={"success": True})
        if req.url.path.endswith("/c1"):
            return httpx.Response(200, json={"status_code": next(statuses)})
        if req.url.path.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "m1"})
        if req.url.path.endswith("/m1"):
            return httpx.Response(200, json={"permalink": "https://instagram.com/reel/abc"})
        return httpx.Response(404)

    monkeypatch.setattr(instagram, "http", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    post = {"caption": "Hi", "hashtags": "#a #Shorts", "video_path": str(video)}
    assert instagram.publish(post, sleep=lambda s: None) == ("m1", "https://instagram.com/reel/abc")
    assert [c[2].rsplit("/", 1)[-1] for c in calls] == ["media", "c1", "c1", "c1", "media_publish", "m1"]


def test_publish_error_status_raises(monkeypatch, tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    db.kv_set("IG_ACCESS_TOKEN", "tok")
    db.kv_set("IG_USER_ID", "1")

    def handler(req):
        if req.url.path.endswith("/1/media"):
            return httpx.Response(200, json={"id": "c1", "uri": "https://rupload.facebook.com/x/c1"})
        if req.url.host == "rupload.facebook.com":
            return httpx.Response(200, json={"success": True})
        return httpx.Response(200, json={"status_code": "ERROR", "status": "Unsupported codec"})

    monkeypatch.setattr(instagram, "http", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    try:
        instagram.publish({"caption": "c", "hashtags": "", "video_path": str(video)}, sleep=lambda s: None)
    except RuntimeError as e:
        assert "Unsupported codec" in str(e)
    else:
        raise AssertionError("expected failure")


def test_api_errors_never_leak_the_token(monkeypatch):
    db.kv_set("IG_ACCESS_TOKEN", "SECRET-TOKEN")
    db.kv_set("IG_USER_ID", "1")
    handler = lambda req: httpx.Response(400, json={"error": {
        "message": "API access blocked.", "code": 200, "error_subcode": 5258005, "fbtrace_id": "Tr4ce"}})
    monkeypatch.setattr(instagram, "http", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    try:
        instagram.fetch_stats([])
    except RuntimeError as e:
        assert "API access blocked. (code 200/5258005, trace Tr4ce)" in str(e) and "App Dashboard" in str(e)
        assert "SECRET-TOKEN" not in str(e)
    else:
        raise AssertionError("expected failure")


def test_login_uses_config_id_when_saved():
    db.kv_set("META_APP_ID", "app")
    assert "scope=" in instagram.authorize_url("s") and "config_id" not in instagram.authorize_url("s")
    db.kv_set("META_CONFIG_ID", "cfg1")
    url = instagram.authorize_url("s")
    assert "config_id=cfg1" in url and "scope=" not in url
