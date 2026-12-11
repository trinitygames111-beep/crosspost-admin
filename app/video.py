"""Checks an uploaded video against the platform limits, using ffprobe when it is installed."""
import json
import shutil
import subprocess

YT_SHORT_MAX_S = 180
IG_MIN_S, IG_MAX_S = 3, 15 * 60
IG_MAX_BYTES = 300 * 1024 * 1024


def probe(path):
    """(width, height, seconds) as displayed (phone rotation applied), or None without ffprobe."""
    if not shutil.which("ffprobe"):
        return None
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "json", "-show_entries",
         "stream=width,height:stream_tags=rotate:stream_side_data=rotation:format=duration", str(path)],
        capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise ValueError("That file is not a readable video.")
    data = json.loads(out.stdout)
    s = data["streams"][0]
    rotation = int(s.get("tags", {}).get("rotate", 0) or 0)
    for sd in s.get("side_data_list", []):
        rotation = int(sd.get("rotation", rotation))
    w, h = s["width"], s["height"]
    if abs(rotation) % 180 == 90:
        w, h = h, w
    return w, h, float(data["format"]["duration"])


def problems(info, size, platforms):
    if info is None:
        return []
    w, h, secs = info
    out = []
    if "youtube" in platforms:
        if w > h:
            out.append("YouTube Shorts must be vertical or square; this video is landscape.")
        if secs > YT_SHORT_MAX_S:
            out.append(f"YouTube Shorts can be at most 3 minutes; this one is {secs:.0f} s.")
    if "instagram" in platforms:
        if not IG_MIN_S <= secs <= IG_MAX_S:
            out.append(f"Instagram Reels must be 3 s to 15 min; this one is {secs:.0f} s.")
        if size > IG_MAX_BYTES:
            out.append("Instagram Reels can be at most 300 MB.")
    return out
