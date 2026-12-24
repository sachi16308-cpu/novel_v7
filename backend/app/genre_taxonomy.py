"""Single source of truth for official genre names.

User-entered genre strings must not be promoted straight into the public
taxonomy. ``canonical_genre`` maps known typos and duplicates to one official
label and ``is_junk_genre`` rejects test/placeholder values.
"""
from __future__ import annotations

import re

CANONICAL_GENRES = (
    "Romance",
    "Fantasy",
    "Thriller",
    "Mystery",
    "Sci-Fi",
    "Young Adult",
    "Horror",
    "LGBTQ+",
    "Werewolves & Shifters",
    "Adventure",
    "Drama",
    "Humor",
    "Poetry",
    "Short Stories",
    "Contemporary Romance",
    "Dark Romance",
    "Billionaire Romance",
    "Mafia Romance",
    "Paranormal",
    "Action",
)

# Canonical display casing for each key.
_CANONICAL_BY_KEY = {name.casefold(): name for name in CANONICAL_GENRES}

_ALIASES = {
    "fantacy": "Fantasy",
    "fantasty": "Fantasy",
    "ceo": "CEO",
    "ceos": "CEO",
    "sci fi": "Sci-Fi",
    "scifi": "Sci-Fi",
    "sci-fi": "Sci-Fi",
    "science fiction": "Sci-Fi",
    "science-fic": "Sci-Fi",
    "werewolf": "Werewolves & Shifters",
    "werewolves": "Werewolves & Shifters",
    "werewolves & shifters": "Werewolves & Shifters",
    "werewolf romance": "Werewolves & Shifters",
    "wolf": "Werewolves & Shifters",
    "alpha": "Werewolves & Shifters",
    "billionaire": "Billionaire Romance",
    "billionaire romance": "Billionaire Romance",
    "mafia": "Mafia Romance",
    "mafia romance": "Mafia Romance",
    "love story": "Romance",
    "romance": "Romance",
    "contemporary romance": "Contemporary Romance",
    "dark romance": "Dark Romance",
    "paranormal romance": "Paranormal",
    "ya": "Young Adult",
    "young-adult": "Young Adult",
    "young adult": "Young Adult",
    "lgbtq": "LGBTQ+",
    "lgbtq+": "LGBTQ+",
    "lgbt": "LGBTQ+",
    "short story": "Short Stories",
    "short stories": "Short Stories",
    "humour": "Humor",
}

_JUNK = {
    "completed", "complete", "contest", "contests", "community", "sex",
    "soft", "stalker", "mc", "test", "testing", "asdf", "asdfasdf",
    "unknown", "other", "none", "n/a", "na", "null", "undefined", "stories",
    "story", "misc", "general", "random", "123", "qwerty",
}


def is_junk_genre(name: str | None) -> bool:
    clean = str(name or "").strip().casefold()
    if not clean:
        return True
    if clean in _JUNK:
        return True
    if len(clean) < 2:
        return True
    # Keyboard-mash values such as "asdfasdf" or "sadasd".
    if re.fullmatch(r"(asdf|sad|das|qwe|zxc|test)+[a-z]*", clean):
        return True
    return False


def canonical_genre(name: str | None) -> str:
    """Return the official label, or an empty string for junk/empty values."""
    raw = " ".join(str(name or "").strip().split())
    if not raw:
        return ""
    key = raw.casefold()
    if is_junk_genre(key):
        return ""
    if key in _ALIASES:
        return _ALIASES[key]
    if key in _CANONICAL_BY_KEY:
        return _CANONICAL_BY_KEY[key]
    # Title-case unknown but plausible single-word genres so casing is stable.
    return raw.title() if raw.islower() else raw
