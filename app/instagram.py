"""Instagram Graph API (Facebook Login for Business): connect, Reels via resumable upload, insights.

Connect: Facebook login -> long-lived user token (about 60 days) -> the Page's linked Instagram
professional account. Publish: create a REELS container -> upload the bytes to rupload.facebook.com
-> poll status_code until FINISHED -> media_publish. Specs: MP4/MOV, 3 s-15 min, <= 300 MB, 9:16.
"""
import os
import time
from urllib.parse import urlencode

from . import captions, config, db
from .net import check, client as http

POLL_EVERY, POLL_FOR = 20, 15 * 60
SCOPES = ("instagram_basic,instagram_content_publish,instagram_manage_insights,"
          "pages_show_list,pages_read_engagement,business_management")
KEYS = ("IG_ACCESS_TOKEN", "IG_USER_ID", "IG_USERNAME", "IG_TOKEN_EXPIRES")


def graph():
    return f"https://graph.facebook.com/{config.IG_API_VERSION}"


def token():
    return db.kv_get("IG_ACCESS_TOKEN") or ""


def user_id():
    return db.kv_get("IG_USER_ID") or ""


def auth():
    # Header, not ?access_token=, so the token never ends up in a logged URL or an error message.
    return {"Authorization": f"OAuth {token()}"}


def configured():
    return bool(config.get("META_APP_ID") and config.get("META_APP_SECRET"))


def connected():
    return bool(token() and user_id())


def days_left():
    exp = db.kv_get("IG_TOKEN_EXPIRES")
    return None if not exp else int((float(exp) - time.time()) // 86400)


def redirect_uri():
    return f"{config.BASE_URL}/oauth/instagram/callback"


def authorize_url(state):
    # Facebook Login for Business prefers a configuration ID; plain scopes still work without one.
    perms = {"config_id": cfg} if (cfg := config.get("META_CONFIG_ID")) else {"scope": SCOPES}
    return f"https://www.facebook.com/{config.IG_API_VERSION}/dialog/oauth?" + urlencode({
        "client_id": config.get("META_APP_ID"), "redirect_uri": redirect_uri(), "state": state,
        "response_type": "code", **perms})


def exchange_code(code):
    app = {"client_id": config.get("META_APP_ID"), "client_secret": config.get("META_APP_SECRET")}
    with http() as h:
        short = check(h.get(f"{graph()}/oauth/access_token",
                            params={**app, "redirect_uri": redirect_uri(), "code": code})).json()["access_token"]
        long = check(h.get(f"{graph()}/oauth/access_token", params={
            **app, "grant_type": "fb_exchange_token", "fb_exchange_token": short})).json()
        pages = check(h.get(f"{graph()}/me/accounts", headers={"Authorization": f"OAuth {long['access_token']}"},
                            params={"fields": "name,instagram_business_account{id,username}"})).json()
    # shortcut: uses the first Page with a linked Instagram account; add a picker if someone has several.
    ig = next((p["instagram_business_account"] for p in pages.get("data", []) if p.get("instagram_business_account")), None)
    if not ig:
        raise RuntimeError("No Instagram professional account is linked to a Facebook Page you manage.")
    db.kv_set("IG_ACCESS_TOKEN", long["access_token"])
    db.kv_set("IG_USER_ID", ig["id"])
    db.kv_set("IG_USERNAME", ig.get("username", ""))
    db.kv_set("IG_TOKEN_EXPIRES", str(time.time() + long.get("expires_in", 60 * 86400)))


def disconnect():
    for k in KEYS:
        db.kv_delete(k)


def _file_chunks(path, size=8 * 1024 * 1024):
    with open(path, "rb") as f:
        while chunk := f.read(size):
            yield chunk


def publish(post, sleep=time.sleep):
    """Publishes the post's video as a Reel. Returns (media_id, permalink)."""
    if not connected():
        raise RuntimeError("Instagram is not connected. Open Connections and connect the account.")
    caption = captions.instagram_caption(post["caption"], captions.parse_hashtags(post["hashtags"]))
    with http() as h:
        r = check(h.post(f"{graph()}/{user_id()}/media", headers=auth(), data={
            "media_type": "REELS", "upload_type": "resumable", "caption": caption, "share_to_feed": "true"}))
        container, upload_uri = r.json()["id"], r.json()["uri"]

        size = os.path.getsize(post["video_path"])
        check(h.post(upload_uri, content=_file_chunks(post["video_path"]), headers={
            **auth(), "offset": "0", "file_size": str(size), "Content-Length": str(size)}))

        deadline = time.monotonic() + POLL_FOR
        while True:
            s = check(h.get(f"{graph()}/{container}", headers=auth(), params={"fields": "status_code,status"})).json()
            code = s.get("status_code")
            if code == "FINISHED":
                break
            if code in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram could not process the video: {s.get('status') or code}")
            if time.monotonic() > deadline:
                raise RuntimeError("Instagram is still processing after 15 minutes; try again later.")
            sleep(POLL_EVERY)

        media_id = check(h.post(f"{graph()}/{user_id()}/media_publish", headers=auth(),
                                data={"creation_id": container})).json()["id"]
        link = h.get(f"{graph()}/{media_id}", headers=auth(), params={"fields": "permalink"})
    return media_id, (link.json().get("permalink") if link.is_success else None)


def fetch_stats(media_ids):
    """{media_id: (views, likes, comments, shares)} and the account's follower count."""
    out = {}
    with http() as h:
        for mid in media_ids:
            r = h.get(f"{graph()}/{mid}/insights", headers=auth(),
                      params={"metric": "views,likes,comments,shares"})
            if not r.is_success:
                continue  # e.g. a Reel deleted on Instagram; keep the last snapshot
            m = {d["name"]: d["values"][0]["value"] for d in r.json().get("data", []) if d.get("values")}
            out[mid] = (m.get("views"), m.get("likes"), m.get("comments"), m.get("shares"))
        acct = check(h.get(f"{graph()}/{user_id()}", headers=auth(), params={"fields": "followers_count"}))
    return out, acct.json().get("followers_count")
