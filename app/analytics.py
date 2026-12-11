"""Turns stored snapshots into the numbers the analytics page shows."""
import time

from . import db


def engagement(likes, comments, shares, views):
    if not views:
        return None
    return ((likes or 0) + (comments or 0) + (shares or 0)) / views


def growth(history):
    """(latest followers, change since the oldest snapshot in the window) or (None, None)."""
    if not history:
        return None, None
    return history[-1]["followers"], history[-1]["followers"] - history[0]["followers"]


def summary(days=30):
    posts = db.list_posts(limit=500)
    latest = db.latest_post_stats()
    since = time.time() - days * 86400
    platforms = {}
    for platform in db.PLATFORMS:
        rows = [latest[(p["id"], platform)] for p in posts if (p["id"], platform) in latest]
        views = sum(r["views"] or 0 for r in rows)
        likes = sum(r["likes"] or 0 for r in rows)
        comments = sum(r["comments"] or 0 for r in rows)
        shares = sum(r["shares"] or 0 for r in rows)
        followers, change = growth(db.follower_history(platform, since))
        platforms[platform] = {
            "published": sum(1 for p in posts if p["targets"].get(platform, {}).get("status") == "published"),
            "failed": sum(1 for p in posts if p["targets"].get(platform, {}).get("status") == "failed"),
            "views": views, "likes": likes, "comments": comments, "shares": shares,
            "engagement": engagement(likes, comments, shares, views),
            "followers": followers, "followers_change": change,
        }
    for p in posts:
        p["stats"] = {pl: latest.get((p["id"], pl)) for pl in db.PLATFORMS}
        for s in p["stats"].values():
            if s:
                s["engagement"] = engagement(s["likes"], s["comments"], s["shares"], s["views"])
    return platforms, posts
