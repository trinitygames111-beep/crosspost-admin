"""Turns one caption + hashtags into what each platform accepts."""
import re

YT_TITLE_MAX = 100
YT_DESC_MAX = 5000
IG_CAPTION_MAX = 2200
IG_HASHTAG_MAX = 30


def parse_hashtags(raw):
    """'#a, b #c a' -> ['#a', '#b', '#c'] (deduped case-insensitively, order kept)."""
    seen, tags = set(), []
    for word in re.split(r"[\s,]+", raw or ""):
        word = re.sub(r"[^\w]", "", word.lstrip("#"))
        if word and word.lower() not in seen:
            seen.add(word.lower())
            tags.append("#" + word)
    return tags


def youtube_title(caption):
    line = next((l.strip() for l in caption.splitlines() if l.strip()), "New Short")
    line = line.replace("<", "").replace(">", "")  # YouTube rejects angle brackets in titles
    suffix = " #Shorts"
    if len(line) + len(suffix) > YT_TITLE_MAX:
        line = line[: YT_TITLE_MAX - len(suffix) - 1].rstrip() + "…"
    return line + suffix


def youtube_description(caption, tags):
    if "#shorts" not in {t.lower() for t in tags}:
        tags = tags + ["#Shorts"]
    text = f"{caption.strip()}\n\n{' '.join(tags)}".strip()
    return text.replace("<", "").replace(">", "")[:YT_DESC_MAX]


def instagram_caption(caption, tags):
    tags = [t for t in tags if t.lower() != "#shorts"][:IG_HASHTAG_MAX]
    text = f"{caption.strip()}\n\n{' '.join(tags)}".strip()
    return text[:IG_CAPTION_MAX]


def validate(caption, tags):
    """Returns a list of problems a person should fix before posting."""
    problems = []
    if not caption.strip():
        problems.append("Caption is empty.")
    if len(tags) > IG_HASHTAG_MAX:
        problems.append(f"Instagram allows at most {IG_HASHTAG_MAX} hashtags (you have {len(tags)}).")
    if len(f"{caption.strip()}\n\n{' '.join(tags)}".strip()) > IG_CAPTION_MAX:
        problems.append(f"Caption + hashtags are over Instagram's {IG_CAPTION_MAX} characters.")
    return problems
