"""DB-polled scheduler: publishes due targets and refreshes stats. Runs inside the web process."""
import asyncio
import logging
import time

from . import db, instagram, youtube

log = logging.getLogger("worker")
PUBLISHERS = {"youtube": youtube, "instagram": instagram}
TICK_SECONDS = 20
STATS_EVERY = 60 * 60

# Allowed status changes for one platform target of a post.
TRANSITIONS = {
    "scheduled": {"uploading", "cancelled"},
    "uploading": {"published", "failed"},
    "failed": {"scheduled"},     # Retry
    "cancelled": {"scheduled"},  # Re-queue
    "published": set(),
}


def move(post_id, platform, new, **fields):
    cur = db.get_target(post_id, platform)
    if cur is None or new not in TRANSITIONS[cur["status"]]:
        raise ValueError(f"{platform} cannot go from {cur and cur['status']} to {new}")
    db.update_target(post_id, platform, status=new, **fields)


def publish_one(post_id, platform):
    move(post_id, platform, "uploading", error=None)
    try:
        remote_id, url = PUBLISHERS[platform].publish(dict(db.get_post(post_id)))
    except Exception as e:  # any failure is shown on the post so a person can retry
        log.exception("publish %s %s failed", post_id, platform)
        move(post_id, platform, "failed", error=str(e)[:500])
        return
    move(post_id, platform, "published", remote_id=remote_id, url=url)


def recover_interrupted():
    """A restart mid-upload leaves 'uploading' rows; mark them failed so they can be retried."""
    for p in db.list_posts(limit=1000):
        for t in p["targets"].values():
            if t["status"] == "uploading":
                move(p["id"], t["platform"], "failed", error="Interrupted by a restart; press Retry.")


def refresh_stats():
    by_platform = {}
    for t in db.published_targets():
        by_platform.setdefault(t["platform"], {})[t["remote_id"]] = t["post_id"]
    for platform, mod in PUBLISHERS.items():
        if not mod.connected():
            continue
        try:
            stats, followers = mod.fetch_stats(list(by_platform.get(platform, {})))
        except Exception as e:
            log.warning("stats %s failed: %s", platform, e)
            continue
        for remote_id, (views, likes, comments, shares) in stats.items():
            db.add_post_stats(by_platform[platform][remote_id], platform, views, likes, comments, shares)
        if followers is not None:
            db.add_account_stats(platform, followers)


async def run():
    recover_interrupted()
    last_stats = 0.0
    while True:
        try:
            due = db.due_targets(time.time())
            # Both platforms of a post (and different posts) upload in parallel threads.
            await asyncio.gather(*(asyncio.to_thread(publish_one, t["post_id"], t["platform"]) for t in due))
            if time.time() - last_stats > STATS_EVERY:
                last_stats = time.time()
                await asyncio.to_thread(refresh_stats)
        except Exception:
            log.exception("worker tick failed")
        await asyncio.sleep(TICK_SECONDS)
