import time

import pytest

from app import analytics, db, worker


def make_post(when=None, platforms=("youtube", "instagram"), tmp_path=None):
    return db.create_post("a@x.com", when or time.time() - 1, "Cap", "#a", "/nowhere.mp4", platforms, "private")


def test_only_due_scheduled_targets_are_picked():
    now = time.time()
    due = make_post(now - 5)
    make_post(now + 3600)
    assert {(t["post_id"], t["platform"]) for t in db.due_targets(now)} == {(due, "youtube"), (due, "instagram")}


def test_transitions_allow_retry_but_not_skipping():
    pid = make_post(platforms=("youtube",))
    with pytest.raises(ValueError):
        worker.move(pid, "youtube", "published")
    worker.move(pid, "youtube", "uploading")
    worker.move(pid, "youtube", "failed", error="boom")
    worker.move(pid, "youtube", "scheduled")
    with pytest.raises(ValueError):
        worker.move(pid, "youtube", "nonsense")


def test_publish_one_records_success_and_failure(monkeypatch):
    pid = make_post()
    monkeypatch.setattr(worker.youtube, "publish", lambda post: ("vid1", "https://youtube.com/shorts/vid1"))

    def boom(post):
        raise RuntimeError("HTTP 400: bad video")
    monkeypatch.setattr(worker.instagram, "publish", boom)

    worker.publish_one(pid, "youtube")
    worker.publish_one(pid, "instagram")
    yt, ig = db.get_target(pid, "youtube"), db.get_target(pid, "instagram")
    assert (yt["status"], yt["remote_id"]) == ("published", "vid1")
    assert (ig["status"], ig["error"]) == ("failed", "HTTP 400: bad video")
    assert db.due_targets(time.time()) == []


def test_recover_interrupted_marks_failed():
    pid = make_post(platforms=("youtube",))
    worker.move(pid, "youtube", "uploading")
    worker.recover_interrupted()
    assert db.get_target(pid, "youtube")["status"] == "failed"


def test_refresh_stats_and_summary(monkeypatch):
    pid = make_post(platforms=("youtube",))
    worker.move(pid, "youtube", "uploading")
    worker.move(pid, "youtube", "published", remote_id="vid1")
    monkeypatch.setattr(worker.youtube, "connected", lambda: True)
    monkeypatch.setattr(worker.instagram, "connected", lambda: False)
    db.add_account_stats("youtube", 100)
    monkeypatch.setattr(worker.youtube, "fetch_stats", lambda ids: ({"vid1": (200, 15, 5, None)}, 130))
    worker.refresh_stats()
    platforms, posts = analytics.summary()
    yt = platforms["youtube"]
    assert (yt["views"], yt["published"], yt["followers"], yt["followers_change"]) == (200, 1, 130, 30)
    assert yt["engagement"] == pytest.approx(0.1)
    assert posts[0]["stats"]["youtube"]["views"] == 200
