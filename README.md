# Crosspost Admin

Upload a vertical video once and publish it to a **YouTube Short** and an **Instagram Reel**, now or at
a scheduled time, then follow views, engagement, follower growth and publishing status in one place.
A small self-hosted tool for a team: FastAPI, SQLite, server-rendered pages, no build step.

```
Upload once (video, caption, hashtags, schedule)
        │
  Python backend: checks the video, builds per-platform captions, schedules
        ├──────────────► YouTube Data API v3   → Short
        └──────────────► Instagram Graph API   → Reel
        │
  Analytics: views · engagement · subscribers/followers growth · status per post
```

## Credentials stay on your machine

This repository is public, so it holds **no credentials at all**. You set everything up in the app's
own screens, once:

- **First run** asks you for an admin email and password (stored as a scrypt hash).
- **Connections** asks for the app keys (Google OAuth client, Meta app) and then sends you to
  Google's and Facebook's own login pages. The tokens they return are saved, so nobody is asked again.
- Everything is saved in `data/` on the machine running the app (`data/app.db`, owner-only file
  permissions). `data/` and `.env` are git-ignored, and a pre-commit hook refuses to commit them.
  Tokens never reach the browser.

Teammates only need a login, which you add on the **Team** page.

> Type keys into the app (or your own `.env`) yourself. Don't paste them into chats, issues or commits.
> If a key ever leaks, revoke it in Google Cloud or Meta and paste the new one on Connections.

## Run it locally

Needs Python 3.11+. Installing `ffmpeg` is optional, but with it the app checks orientation and length before posting.

```bash
git clone https://github.com/<owner>/crosspost-admin && cd crosspost-admin
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

Open http://localhost:8000, create the admin login, then open **Connections**.

Optional settings go in `.env` (see `.env.example`); run with `uvicorn app.main:app --env-file .env`.
If you open the app at an address other than `http://localhost:8000`, set `BASE_URL` to that address:
the OAuth redirect URIs are built from it and must match exactly.

## One-time setup: YouTube (Google Cloud)

1. Go to https://console.cloud.google.com and create a project.
2. **APIs & Services → Library**: enable **YouTube Data API v3**.
3. **OAuth consent screen**: choose External and fill in the app name and your email. Add the Google
   account that owns the channel as a **test user**.
4. **Credentials → Create credentials → OAuth client ID**, type **Web application**. Authorised redirect URI:
   `http://localhost:8000/oauth/youtube/callback` (or `<BASE_URL>/oauth/youtube/callback`).
5. Paste the client ID and secret on **Connections**, then click **Connect YouTube**.

Know these limits:
- **Quota:** each upload costs about 1,600 of the default 10,000 units a day, so about **6 uploads a day**.
  You can ask Google for more quota.
- **Private until audited:** Google keeps videos uploaded by an unverified API project
  **private**, whatever visibility you pick, until the project passes the
  [YouTube API audit](https://support.google.com/youtube/contact/yt_api_form). Apply once you're happy with the tool.
- **Testing mode:** while the consent screen is in *Testing*, Google expires the login after 7 days.
  Set the consent screen to *In production* (unverified is fine for your own channel; you'll see a
  warning screen once) so the login lasts.
- Shorts must be vertical or square and at most 3 minutes long. The app adds `#Shorts`.

## One-time setup: Instagram (Meta)

1. The Instagram account must be **Business or Creator** and **linked to a Facebook Page** that you manage.
2. Go to https://developers.facebook.com/apps, create an app (type *Business*), and add the
   **Instagram** product (API setup with Facebook login) plus **Facebook Login for Business**.
3. Facebook Login settings: add the valid OAuth redirect URI
   `http://localhost:8000/oauth/instagram/callback` (or `<BASE_URL>/oauth/instagram/callback`; for anything other than localhost it must be HTTPS).
4. Paste the app ID and secret (App settings → Basic) on **Connections**, then click **Connect Instagram**
   and grant the Page and Instagram permissions.

Notes:
- Leaving the app in *Development* mode works for your own accounts, because you have a role on the app.
- The Facebook login lasts about 60 days. Connections warns you 10 days before it expires; one click on Reconnect renews it.
- Reels: MP4/MOV, 3 seconds to 15 minutes, at most 300 MB, 9:16 recommended. Publishing goes container → upload → processing → publish,
  so a Reel shows as *uploading* for a minute or two.
- If you manage several Pages, the app uses the first one that has a linked Instagram account.

## Using it

- **New post**: pick the video, write a caption (its first line becomes the YouTube title), add hashtags, tick
  the platforms and optionally set a time. Each platform's status (scheduled → uploading → published / failed)
  appears on **Posts**. A failed post shows the API's error and a **Retry** button; a scheduled one can be cancelled.
- **Analytics**: stats refresh every hour (or click Refresh now). YouTube shows views, likes, comments and subscribers;
  Instagram shows views, likes, comments, shares and followers. Growth is measured across the last 30 days of snapshots.

Uploaded videos stay in `data/uploads/` so a failed post can be retried. Delete old ones when you need the space.

## Hosting so teammates can reach it

The app is one process with one data folder, so any always-on machine works. Pick one of:

1. **A computer that stays on, plus a private tunnel**: [Tailscale](https://tailscale.com) (only your
   team's devices can reach it) or Cloudflare Tunnel (gives an HTTPS URL). The cheapest and simplest option.
2. **A small VPS** (any provider) running `uvicorn` behind Caddy for automatic HTTPS.
3. **A platform with a persistent disk** (Render, Fly.io, Railway). Mount a volume at `data/`
   (or set `DATA_DIR`); without one, every deploy wipes the logins and tokens.

Wherever it runs: set `BASE_URL` to the public HTTPS address, add the two redirect URIs for that address
in Google Cloud and Meta, and keep it to a single process (the scheduler runs inside it).

### Recipe: an always-on Mac with Tailscale Funnel

1. **Run the app as a background service.** It starts at login, restarts if it stops, and keeps the Mac
   from idle-sleeping while it runs:
   ```bash
   scripts/mac-service.sh install      # also: status | restart | uninstall
   ```
   It listens on `127.0.0.1:8000` only and logs to `data/server.log`. A laptop with its lid closed still
   sleeps unless it is plugged in with an external display, so keep the lid open or use a desktop Mac.
2. **Install Tailscale** (Mac App Store or tailscale.com/download) and sign in.
3. **Publish the app over HTTPS:**
   ```bash
   tailscale funnel --bg 8000
   ```
   The first time, the command prints a link where you allow HTTPS and Funnel for your tailnet. When it's done it
   shows the fixed address, for example `https://mymac.tail1234.ts.net`. Teammates need nothing but that link and their login.
4. Put the address in `.env` as `BASE_URL=https://mymac.tail1234.ts.net`, run `scripts/mac-service.sh restart`, and add
   `<BASE_URL>/oauth/youtube/callback` in Google Cloud and `<BASE_URL>/oauth/instagram/callback` in Meta.
   From then on, open the app through that address on this Mac too: with an HTTPS `BASE_URL`, logins only stick over HTTPS.

To make it private instead (only devices on your tailnet), use `tailscale serve --bg 8000` and invite teammates to the tailnet.

## Development

```bash
pip install -r requirements-dev.txt
pre-commit install        # secret scan + refuses .env / data files on every commit
pytest -q
```

Layout: `app/main.py` (routes, login, CSRF), `app/youtube.py`, `app/instagram.py` (platform clients),
`app/worker.py` (scheduler and status changes), `app/captions.py`, `app/video.py`, `app/analytics.py`, `app/db.py`.
CI runs the tests and a gitleaks scan of the full history on every push.
