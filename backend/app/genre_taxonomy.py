"""Single source of truth for official genre names.

User-entered genre strings must not be promoted straight into the public
taxonomy. ``canonical_genre`` maps known aliases/tropes to one official label
and rejects junk/test values.
"""
from __future__ import annotations

import re

CANONICAL_GENRES = (
    "Action",
    "Adventure",
    "Billionaire Romance",
    "Coming of Age",
    "Contemporary Fiction",
    "Contemporary Romance",
    "Dark Romance",
    "Detective",
    "Drama",
    "Dystopia",
    "Fanfiction",
    "Fantasy",
    "Forced Proximity",
    "Friendship",
    "Historical Fiction",
    "Horror",
    "Humor",
    "LGBTQ+",
    "Literary Fiction",
    "Mafia Romance",
    "Mystery",
    "Paranormal",
    "Poetry",
    "Romance",
    "Sci-Fi",
    "Short Stories",
    "Suspense",
    "Thriller",
    "Vampire",
    "Werewolves & Shifters",
    "Young Adult",
)

# Canonical display casing for each key.
_CANONICAL_BY_KEY = {name.casefold(): name for name in CANONICAL_GENRES}

_ALIASES = {
    "fantacy": "Fantasy",
    "fantasty": "Fantasy",
    "ceo": "Billionaire Romance",
    "ceos": "Billionaire Romance",
    "sci fi": "Sci-Fi",
    "scifi": "Sci-Fi",
    "sci-fi": "Sci-Fi",
    "science fiction": "Sci-Fi",
    "science-fic": "Sci-Fi",
    "future": "Sci-Fi",
    "time travel": "Sci-Fi",
    "alien": "Sci-Fi",
    "mystery/sci fi": "Mystery",
    "werewolf": "Werewolves & Shifters",
    "werewolves": "Werewolves & Shifters",
    "werewolves & shifters": "Werewolves & Shifters",
    "werewolf romance": "Werewolves & Shifters",
    "wolf": "Werewolves & Shifters",
    "alpha": "Werewolves & Shifters",
    "mate": "Werewolves & Shifters",
    "fated mates": "Werewolves & Shifters",
    "pack": "Werewolves & Shifters",
    "billionaire": "Billionaire Romance",
    "billionaire romance": "Billionaire Romance",
    "mafia": "Mafia Romance",
    "mafia romance": "Mafia Romance",
    "italian mafia": "Mafia Romance",
    "love": "Romance",
    "love story": "Romance",
    "romance": "Romance",
    "contemporary romance": "Contemporary Romance",
    "office romance": "Contemporary Romance",
    "romantic comedy": "Contemporary Romance",
    "dark romance": "Dark Romance",
    "dark": "Dark Romance",
    "tattoo": "Dark Romance",
    "possessive": "Dark Romance",
    "forced proximity": "Forced Proximity",
    "paranormal romance": "Paranormal",
    "vampire": "Paranormal",
    "ya": "Young Adult",
    "young-adult": "Young Adult",
    "young adult": "Young Adult",
    "lgbtq": "LGBTQ+",
    "lgbtq+": "LGBTQ+",
    "lgbt": "LGBTQ+",
    "short story": "Short Stories",
    "short stories": "Short Stories",
    "humour": "Humor",
    "family": "Drama",
    "family drama": "Drama",
    "magic": "Fantasy",
    "magical realism": "Fantasy",
    "urban fantasy": "Fantasy",
    "slice of life": "Contemporary Fiction",
    "suspense": "Suspense",
    "detective": "Detective",
    "coming of age": "Coming of Age",
    "dystopia": "Dystopia",
    "fanfiction": "Fanfiction",
    "friendship": "Friendship",
    "historical fiction": "Historical Fiction",
    "literary fiction": "Literary Fiction",
    "action": "Action",
    "adventure": "Adventure",
    "contemporary fiction": "Contemporary Fiction",
    "drama": "Drama",
    "fantasy": "Fantasy",
    "horror": "Horror",
    "humor": "Humor",
    "mystery": "Mystery",
    "paranormal": "Paranormal",
    "poetry": "Poetry",
    "thriller": "Thriller",
}

_JUNK = {
    "completed", "complete", "contest", "contests", "community", "sex",
    "soft", "stalker", "mc", "test", "testing", "asdf", "asdfasdf",
    "unknown", "other", "none", "n/a", "na", "null", "undefined", "stories",
    "story", "misc", "general", "random", "123", "qwerty", "new", "hot",
}

# Source labels that map to each canonical genre. Used by genre pages to match
# older rows whose stored value still uses an alias.
_VARIANTS: dict[str, list[str]] = {}
for _alias, _target in _ALIASES.items():
    _VARIANTS.setdefault(_target.casefold(), [])
    if _alias not in _VARIANTS[_target.casefold()]:
        _VARIANTS[_target.casefold()].append(_alias)
for _name in CANONICAL_GENRES:
    _VARIANTS.setdefault(_name.casefold(), [])
    if _name.casefold() not in _VARIANTS[_name.casefold()]:
        _VARIANTS[_name.casefold()].append(_name.casefold())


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


def canonical_genre(name: str | None, *, allow_custom: bool = False) -> str:
    """Return the official label, or an empty string for junk/unknown values."""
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
    if not allow_custom:
        return ""
    return raw.title() if raw.islower() else raw


def genre_variants(name: str | None) -> list[str]:
    """All stored labels that belong to one canonical genre."""
    canonical = canonical_genre(name)
    key = (canonical or str(name or "").strip()).casefold()
    variants = list(_VARIANTS.get(key, []))
    if key and key not in variants:
        variants.append(key)
    return variants
