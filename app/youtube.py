"""YouTube Data API v3 over plain HTTPS: OAuth 2.0, resumable upload, statistics.

Quota: an upload costs about 1600 units of the default 10,000/day, so roughly 6 uploads a day.
"""
import os
import time
from urllib.parse import urlencode

from . import captions, config, db
from .net import check, client as http

SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
TOKEN_KEY = "youtube_refresh_token"
CHUNK = 8 * 1024 * 1024

_access = {"token": None, "expires": 0.0}


def redirect_uri():
    return f"{config.BASE_URL}/oauth/youtube/callback"


def configured():
    return bool(config.get("GOOGLE_CLIENT_ID") and config.get("GOOGLE_CLIENT_SECRET"))


def connected():
    return db.kv_get(TOKEN_KEY) is not None


def authorize_url(state):
    return AUTH_URL + "?" + urlencode({
        "client_id": config.get("GOOGLE_CLIENT_ID"), "redirect_uri": redirect_uri(), "response_type": "code",
        "scope": SCOPES, "access_type": "offline", "prompt": "consent", "state": state,
    })


def exchange_code(code):
    with http() as h:
        r = h.post(TOKEN_URL, data={
            "code": code, "client_id": config.get("GOOGLE_CLIENT_ID"), "client_secret": config.get("GOOGLE_CLIENT_SECRET"),
            "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
    check(r)
    body = r.json()
    if "refresh_token" not in body:
        raise RuntimeError("Google returned no refresh token; remove the app's access in your Google account and connect again.")
    db.kv_set(TOKEN_KEY, body["refresh_token"])
    _access.update(token=body["access_token"], expires=time.time() + body.get("expires_in", 3600) - 60)


def disconnect():
    db.kv_delete(TOKEN_KEY)
    _access.update(token=None, expires=0.0)


def access_token(h):
    if _access["token"] and time.time() < _access["expires"]:
        return _access["token"]
    refresh = db.kv_get(TOKEN_KEY)
    if not refresh:
        raise RuntimeError("YouTube is not connected. Open Connections and connect the channel.")
    r = h.post(TOKEN_URL, data={"refresh_token": refresh, "client_id": config.get("GOOGLE_CLIENT_ID"),
                                "client_secret": config.get("GOOGLE_CLIENT_SECRET"), "grant_type": "refresh_token"})
    check(r)
    body = r.json()
    _access.update(token=body["access_token"], expires=time.time() + body.get("expires_in", 3600) - 60)
    return _access["token"]


def _file_chunks(path):
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            yield chunk


def publish(post):
    """Uploads the post's video as a Short. Returns (video_id, url)."""
    tags = captions.parse_hashtags(post["hashtags"])
    meta = {
        "snippet": {"title": captions.youtube_title(post["caption"]),
                    "description": captions.youtube_description(post["caption"], tags),
                    "tags": [t.lstrip("#") for t in tags], "categoryId": "22"},
        "status": {"privacyStatus": post["yt_privacy"], "selfDeclaredMadeForKids": False},
    }
    size = os.path.getsize(post["video_path"])
    with http() as h:
        auth = {"Authorization": f"Bearer {access_token(h)}"}
        start = h.post(UPLOAD, params={"uploadType": "resumable", "part": "snippet,status"}, json=meta,
                       headers={**auth, "X-Upload-Content-Type": "video/*", "X-Upload-Content-Length": str(size)})
        check(start)
        done = h.put(start.headers["Location"], content=_file_chunks(post["video_path"]),
                     headers={**auth, "Content-Type": "video/*", "Content-Length": str(size)})
        check(done)
    video_id = done.json()["id"]
    return video_id, f"https://youtube.com/shorts/{video_id}"


def fetch_stats(video_ids):
    """{video_id: (views, likes, comments, shares)} and the channel's subscriber count."""
    out = {}
    with http() as h:
        auth = {"Authorization": f"Bearer {access_token(h)}"}
        for i in range(0, len(video_ids), 50):
            r = h.get(f"{API}/videos", params={"part": "statistics", "id": ",".join(video_ids[i:i + 50])}, headers=auth)
            check(r)
            for item in r.json().get("items", []):
                s = item["statistics"]
                out[item["id"]] = (int(s.get("viewCount", 0)), int(s.get("likeCount", 0)),
                                   int(s.get("commentCount", 0)), None)  # the Data API has no share count
        r = h.get(f"{API}/channels", params={"part": "statistics", "mine": "true"}, headers=auth)
        check(r)
        items = r.json().get("items", [])
    subs = int(items[0]["statistics"].get("subscriberCount", 0)) if items else None
    return out, subs
