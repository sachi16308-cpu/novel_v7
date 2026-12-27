"""Shared checks for test/junk stories that must never reach public surfaces."""
from __future__ import annotations

import re

_EXACT_JUNK_TITLES = {
    "asdf", "asdfasdf", "asdfasdfasdf", "sadasd", "sdadasd", "sxcfxzc",
    "hggg", "hgg", "hdndbnd", "vghjbh", "xxxxxx", "xxxx", "xxx", "xx",
    "vikika", "billa", "billa2", "test", "testing", "demo", "sample",
    "untitled", "untitled story", "new story", "my story", "story",
    "pramod", "pramod ii", "pramod iii", "pramod 2", "pramod 3",
    "lakmal", "black white", "crow", "love is never end",
    "ceo what the water", "what", "none", "null", "undefined",
    "dsgfsdgsdgfds", "sfasf", "zcxvzxcv", "zcxvxzcv", "cxvbvcxb",
    "anna", "wherwolf", "mikka", "hi wingsaga", "terrorist", "mmmmm",
    "dota 123", "hello", "hellow world", "dgefgfeg", "ddddddd",
    "hjgjgjgj", "keep it", "what the water", "hshdddh", "the kabir",
    "the kabir ii", "the kabir iii", "father",
}

_VOWEL_LESS_RE = re.compile(r"^[bcdfghjklmnpqrstvwxyz]{4,}$", re.IGNORECASE)

_GARBAGE_RE = re.compile(
    r"^(?:"
    r"(?:asdf|sad|das|qwe|zxc|hgg|vgh|hdn|bnd|xcf|test|demo|sample|tmp|temp)+[a-z0-9]*"
    r"|[a-z]{1,3}"
    r"|(.{1,3})\1{2,}"
    r")$",
    re.IGNORECASE,
)

_JUNK_GENRES = {
    "future", "love", "dark", "ceo", "alien", "mate", "pack", "tattoo",
    "possessive", "family", "family drama", "forced proximity", "magic",
    "magical realism", "office romance", "romantic comedy", "slice of life",
    "suspense", "time travel", "urban fantasy", "italian mafia",
}


def normalize_title(value: object) -> str:
    return " ".join(str(value or "").strip().casefold().split())


_REPEATED_WORD_RE = re.compile(r"(?<!\w)(\w+)\s+\1(?!\w)", re.IGNORECASE)


def is_seed_junk_title(title: object) -> bool:
    """True for generated seed titles that look numbered or repeated."""
    clean = normalize_title(title)
    if not clean:
        return True
    if _REPEATED_WORD_RE.search(clean):
        return True
    if re.search(r"\s+\d{1,2}$", clean):
        return True
    return False


def is_junk_story_title(title: object, author: object = "") -> bool:
    clean = normalize_title(title)
    if not clean:
        return True
    if clean in _EXACT_JUNK_TITLES:
        return True
    if _GARBAGE_RE.fullmatch(clean):
        return True
    if _VOWEL_LESS_RE.fullmatch(clean):
        return True
    if re.search(r"(.)\1{3,}", clean):
        return True
    if _REPEATED_WORD_RE.search(clean):
        return True
    # Titles made only of repeated keyboard characters or digits.
    compact = re.sub(r"[^a-z0-9]", "", clean)
    if compact and len(set(compact)) <= 2 and len(compact) >= 4:
        return True
    if re.fullmatch(r"\d+", clean):
        return True
    author_clean = normalize_title(author)
    if author_clean in {"test", "testing", "asdf", "demo", "sample", "unknown"}:
        return True
    return False


def is_junk_story(book: object) -> bool:
    """Accept a dict or row mapping with title/author fields."""
    def _get(key: str) -> object:
        if isinstance(book, dict):
            return book.get(key)
        try:
            return book[key]
        except Exception:
            return ""

    title = str(_get("title") or "").strip()
    if not title:
        # Partial DB rows (for example id-only test mocks) are not judged here.
        return False
    return is_junk_story_title(title, _get("author"))


def is_junk_genre_name(name: object) -> bool:
    return normalize_title(name) in _JUNK_GENRES
