import asyncio
import contextlib
import datetime as dt
import secrets
import shutil
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import analytics, auth, captions, config, db, instagram, video, worker, youtube

HERE = Path(__file__).parent
CONNECTORS = {"youtube": youtube, "instagram": instagram}
db.init()


@contextlib.asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(worker.run())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["pct"] = lambda v: "–" if v is None else f"{v * 100:.1f}%"
templates.env.filters["num"] = lambda v: "–" if v is None else f"{v:,}"


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if int(request.headers.get("content-length") or 0) > config.MAX_UPLOAD_BYTES + 2**20:
        return PlainTextResponse("File too large.", 413)
    if not path.startswith("/static") and path not in ("/setup", "/privacy") and not db.list_users():
        return RedirectResponse("/setup", 303)  # first run: create the admin login
    resp = await call_next(request)
    resp.headers.update({"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
                         "Referrer-Policy": "same-origin"})
    return resp


# Added after guard so it runs first and request.session is ready inside guard's handlers.
app.add_middleware(SessionMiddleware, secret_key=config.secret_key(), same_site="lax",
                   https_only=config.BASE_URL.startswith("https"), max_age=7 * 86400)


# ---------- helpers ----------

def current_user(request):
    email = request.session.get("user")
    if not email or db.user_hash(email) is None:  # removed teammates lose access at once
        raise HTTPException(303, headers={"Location": "/login"})
    return email


def csrf_token(request):
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(32)
    return request.session["csrf"]


def check_csrf(request, token):
    if not token or not secrets.compare_digest(token, request.session.get("csrf", "")):
        raise HTTPException(403, "Form expired. Go back, reload the page and try again.")


def render(request, name, **ctx):
    ctx.update(request=request, csrf=csrf_token(request), user=request.session.get("user"),
               flash=request.session.pop("flash", None))
    return templates.TemplateResponse(request, name, ctx)


def back(url, request=None, flash=None):
    if flash and request is not None:
        request.session["flash"] = flash
    return RedirectResponse(url, 303)


# ---------- first run, login, team ----------

@app.get("/privacy")
def privacy(request: Request):
    return render(request, "privacy.html")  # public: Google and Meta link to it


@app.get("/setup")
def setup_page(request: Request):
    if db.list_users():
        return back("/login")
    return render(request, "setup.html")


@app.post("/setup")
def setup(request: Request, email: str = Form(...), password: str = Form(...), csrf: str = Form("")):
    check_csrf(request, csrf)
    if db.list_users():
        raise HTTPException(403)
    email = email.strip().lower()
    if "@" not in email or len(password) < 12:
        return back("/setup", request, "Use a real email and a password of at least 12 characters.")
    db.add_user(email, auth.hash_password(password))
    request.session.clear()
    request.session["user"] = email
    return back("/connections", request, "Admin login created. Now connect YouTube and Instagram.")


@app.get("/login")
def login_page(request: Request):
    return render(request, "login.html")


@app.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form(""), csrf: str = Form("")):
    check_csrf(request, csrf)
    user = auth.authenticate(email, password)
    if not user:
        return back("/login", request, "Wrong email or password (5 misses lock the login for 15 minutes).")
    request.session.clear()  # new session id contents after login
    request.session["user"] = user
    return back("/")


@app.post("/logout")
def logout(request: Request, csrf: str = Form("")):
    check_csrf(request, csrf)
    request.session.clear()
    return back("/login")


@app.get("/team")
def team_page(request: Request):
    current_user(request)
    return render(request, "team.html", users=db.list_users())


@app.post("/team")
def team_add(request: Request, email: str = Form(...), password: str = Form(...), csrf: str = Form("")):
    current_user(request)
    check_csrf(request, csrf)
    email = email.strip().lower()
    if "@" not in email or len(password) < 12:
        return back("/team", request, "Use a real email and a password of at least 12 characters.")
    db.add_user(email, auth.hash_password(password))
    return back("/team", request, f"Saved login for {email}. Send them the password privately.")


@app.post("/team/delete")
def team_delete(request: Request, email: str = Form(...), csrf: str = Form("")):
    me = current_user(request)
    check_csrf(request, csrf)
    if email == me:
        return back("/team", request, "You cannot remove yourself.")
    db.delete_user(email)
    return back("/team", request, f"Removed {email}.")


# ---------- connections (app keys + OAuth) ----------

def connection_status():
    return {
        "youtube": {"has_keys": youtube.configured(), "connected": youtube.connected()},
        "instagram": {"has_keys": instagram.configured(), "connected": instagram.connected(),
                      "username": db.kv_get("IG_USERNAME"), "days_left": instagram.days_left()},
    }


@app.get("/connections")
def connections_page(request: Request):
    current_user(request)
    return render(request, "connections.html", status=connection_status(), base_url=config.BASE_URL,
                  saved={k: bool(config.get(k)) for k in config.APP_KEYS})


@app.post("/connections/keys")
async def save_keys(request: Request):
    current_user(request)
    form = await request.form()
    check_csrf(request, form.get("csrf"))
    for k in config.APP_KEYS:
        value = (form.get(k) or "").strip()
        if value:  # blank keeps what is saved
            db.kv_set(k, value)
    return back("/connections", request, "App keys saved on this machine.")


@app.get("/oauth/{platform}/start")
def oauth_start(request: Request, platform: str):
    current_user(request)
    mod = CONNECTORS.get(platform) or _404()
    if not mod.configured():
        return back("/connections", request, "Save the app keys first.")
    request.session["oauth_state"] = state = secrets.token_urlsafe(24)
    return RedirectResponse(mod.authorize_url(state), 303)


@app.get("/oauth/{platform}/callback")
def oauth_callback(request: Request, platform: str, state: str = "", code: str = "", error: str = ""):
    current_user(request)
    mod = CONNECTORS.get(platform) or _404()
    expected = request.session.pop("oauth_state", "")
    if not expected or not secrets.compare_digest(state, expected):
        return back("/connections", request, "Login expired; try Connect again.")
    if error or not code:
        return back("/connections", request, f"{platform.title()} login was cancelled.")
    try:
        mod.exchange_code(code)
    except Exception as e:
        return back("/connections", request, f"Could not connect {platform.title()}: {e}")
    return back("/connections", request, f"{platform.title()} connected. You will not be asked again.")


@app.post("/oauth/{platform}/disconnect")
def oauth_disconnect(request: Request, platform: str, csrf: str = Form("")):
    current_user(request)
    check_csrf(request, csrf)
    (CONNECTORS.get(platform) or _404()).disconnect()
    return back("/connections", request, f"{platform.title()} disconnected.")


def _404():
    raise HTTPException(404)


# ---------- posts ----------

@app.get("/")
def posts_page(request: Request):
    current_user(request)
    return render(request, "posts.html", posts=db.list_posts(), status=connection_status())


@app.get("/new")
def new_page(request: Request):
    current_user(request)
    return render(request, "new.html", status=connection_status())


def parse_schedule(local_value, tz_offset_min):
    """'2026-12-12T09:30' typed in the browser + its getTimezoneOffset() -> UTC epoch. Blank = now."""
    if not local_value:
        return time.time()
    naive = dt.datetime.fromisoformat(local_value)
    return naive.replace(tzinfo=dt.timezone.utc).timestamp() + int(tz_offset_min) * 60


@app.post("/posts")
def create_post(request: Request, video_file: UploadFile = File(...), caption: str = Form(""),
                hashtags: str = Form(""), schedule: str = Form(""), tz_offset: str = Form("0"),
                platforms: list[str] = Form([]), yt_privacy: str = Form("public"), csrf: str = Form("")):
    user = current_user(request)
    check_csrf(request, csrf)
    platforms = [p for p in platforms if p in db.PLATFORMS]
    errors = captions.validate(caption, captions.parse_hashtags(hashtags))
    if not platforms:
        errors.append("Pick at least one platform.")
    if yt_privacy not in ("public", "unlisted", "private"):
        errors.append("Unknown YouTube visibility.")
    ext = Path(video_file.filename or "").suffix.lower()
    if ext not in (".mp4", ".mov"):
        errors.append("Upload an .mp4 or .mov file.")
    try:
        when = parse_schedule(schedule, tz_offset)
    except ValueError:
        errors.append("The schedule time is not valid.")
    if errors:
        return back("/new", request, " ".join(errors))

    uploads = config.DATA_DIR / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    dest = uploads / f"{uuid.uuid4().hex}{ext}"
    with dest.open("wb") as out:
        shutil.copyfileobj(video_file.file, out, 1024 * 1024)
    size = dest.stat().st_size
    try:
        problems = video.problems(video.probe(dest), size, platforms)
    except ValueError as e:
        problems = [str(e)]
    if size > config.MAX_UPLOAD_BYTES:
        problems.append(f"The file is over {config.MAX_UPLOAD_BYTES // 2**20} MB.")
    if problems:
        dest.unlink()
        return back("/new", request, " ".join(problems))

    post_id = db.create_post(user, when, caption.strip(), hashtags.strip(), dest, platforms, yt_privacy)
    msg = "Publishing now." if when <= time.time() + 30 else "Scheduled."
    return back("/", request, f"Post #{post_id} saved. {msg}")


@app.post("/posts/{post_id}/{platform}/{action}")
def post_action(request: Request, post_id: int, platform: str, action: str, csrf: str = Form("")):
    current_user(request)
    check_csrf(request, csrf)
    new = {"retry": "scheduled", "cancel": "cancelled"}.get(action) or _404()
    try:
        worker.move(post_id, platform, new, **({"error": None} if action == "retry" else {}))
    except (ValueError, KeyError):
        return back("/", request, "That post has already moved on; refresh to see its state.")
    return back("/", request, f"Post #{post_id} {platform}: {action} done.")


# ---------- analytics ----------

@app.get("/analytics")
def analytics_page(request: Request):
    current_user(request)
    platforms, posts = analytics.summary()
    return render(request, "analytics.html", platforms=platforms, posts=posts)


@app.post("/analytics/refresh")
async def analytics_refresh(request: Request, csrf: str = Form("")):
    current_user(request)
    check_csrf(request, csrf)
    await asyncio.to_thread(worker.refresh_stats)
    return back("/analytics", request, "Stats refreshed.")
