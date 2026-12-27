"""Idempotent startup seed for home-page English and localized catalogs.

The recommendation shelves target 15 unique stories each. In addition to the
English fallback catalog, the seed adds Sinhala, Tamil and Hindi stories; 200
of the Sinhala stories have complete writer metadata, 4-6 chapters, three tags
and distinct Unsplash covers. Rows are inserted only when the title is missing,
so repeated starts leave existing catalog entries untouched.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from .sinhala_cover_images import UNSPLASH_PHOTO_IDS

LOGGER = logging.getLogger(__name__)

# The seeded rail buckets. ``bucket`` is stored in books.section_name and is the
# only thing the home feed uses to decide which rail a story belongs to.
# (key, story count, primary genre, secondary genre, title, can complete)
HOME_BUCKETS: list[tuple[str, int, str, str, str, bool]] = [
    ("wingsaga_recommended", 40, "", "", "", False),
    ("wingsaga_new_releases", 40, "", "", "", False),
    ("wingsaga_trending", 22, "", "", "", False),
    ("wingsaga_featured", 22, "", "", "", False),
    ("wingsaga_hot", 22, "", "", "", False),
    ("wingsaga_recently_updated", 22, "", "", "", False),
    ("wingsaga_recently_completed", 22, "", "", "", True),
    ("wingsaga_editors_picks", 22, "", "", "", False),
    ("wingsaga_fantasy", 18, "Fantasy", "Magic", "", False),
    ("wingsaga_romance", 18, "Romance", "Drama", "", False),
    ("wingsaga_scifi", 18, "Sci-Fi", "Future", "", False),
    ("wingsaga_mystery", 18, "Mystery", "Thriller", "", False),
    ("wingsaga_horror", 18, "Horror", "Paranormal", "", False),
    ("wingsaga_action", 18, "Action", "Adventure", "", False),
    ("wingsaga_contemporary_romance", 18, "Contemporary Romance", "Drama", "", False),
    ("wingsaga_dark_romance", 18, "Dark Romance", "Suspense", "", False),
    ("wingsaga_lgbtq", 18, "LGBTQ+", "Romance", "", False),
    ("wingsaga_werewolves", 18, "Werewolves & Shifters", "Alpha", "", False),
]

# Authors shown on the seeded stories (profile rows in app_users).
_AUTHORS: list[tuple[str, str, str]] = [
    ("A. J. Marlowe", "US", "Fantasy"),
    ("Nia Calder", "GB", "Romance"),
    ("Dorian Vale", "CA", "Thriller"),
    ("Mila Okafor", "NG", "Contemporary Romance"),
    ("Theo Lindqvist", "SE", "Sci-Fi"),
    ("Ivy Nakamura", "JP", "Romance"),
    ("Rafael Duarte", "BR", "Action"),
    ("Sana Iqbal", "PK", "Drama"),
    ("Juno Park", "KR", "LGBTQ+"),
    ("Ellis Moore", "AU", "Horror"),
    ("Anjali Rao", "IN", "Fantasy"),
    ("Camille Roux", "FR", "Dark Romance"),
    ("Noah Bennett", "US", "Mystery"),
    ("Freya Osei", "GH", "Romance"),
    ("Liora Haddad", "LB", "Werewolves & Shifters"),
    ("Mateo Silva", "MX", "Action"),
    ("Ada Kowalski", "PL", "Sci-Fi"),
    ("Tomás Rivera", "ES", "Thriller"),
    ("Hana Sato", "JP", "Contemporary Romance"),
    ("Zuri Ndlovu", "ZA", "LGBTQ+"),
    ("Elena Petrova", "BG", "Dark Romance"),
    ("Owen Gallagher", "IE", "Horror"),
    ("Asha Menon", "IN", "Fantasy"),
    ("Luca Moretti", "IT", "Romance"),
    ("Priya Sharma", "IN", "Drama"),
    ("Daniel Achebe", "NG", "Mystery"),
    ("Sophie Laurent", "BE", "Werewolves & Shifters"),
    ("Kenji Mori", "JP", "Action"),
]

_ADJECTIVES = [
    "Silent", "Crimson", "Midnight", "Golden", "Broken", "Wild", "Hidden",
    "Savage", "Velvet", "Frozen", "Burning", "Forgotten", "Stolen", "Lunar",
    "Iron", "Silver", "Scarlet", "Obsidian", "Restless", "Wicked", "Gentle",
    "Distant", "Electric", "Mortal", "Endless", "Secret", "Feral", "Paper",
    "Storm", "Glass", "Neon", "Amber", "Fading", "Rebel", "Cursed", "Sacred",
    "Hollow", "Bright", "Rogue", "Tender",
]
_NOUNS = [
    "Crown", "Heart", "Oath", "City", "Moon", "Fire", "Tide", "Garden",
    "Throne", "Storm", "Letter", "Bridge", "Shadow", "Song", "River",
    "Kingdom", "Promise", "Harbour", "Winter", "Flame", "Mirror", "Vow",
    "Horizon", "Cage", "Compass", "Beacon", "Lantern", "Chapter", "Roses",
    "Wilds", "Signal", "Anchor", "Ember", "Frost", "Circuit", "Echo",
    "Garden", "Labyrinth", "Tower", "Skies",
]

_DESCRIPTIONS = {
    "Fantasy": "Magic has a price, and {hero} is about to pay it in full.",
    "Romance": "{hero} never planned to fall, but some hearts refuse to listen.",
    "Sci-Fi": "The stars were supposed to be empty. {hero} found otherwise.",
    "Mystery": "Every answer {hero} uncovers opens a darker question.",
    "Thriller": "Someone is watching {hero}, and the clock is already running.",
    "Horror": "The house remembers {hero}, even after all these years.",
    "Action": "{hero} has one night, one shot and no backup left.",
    "Adventure": "The map ends where {hero}'s real journey begins.",
    "Dark Romance": "He was never safe, and {hero} wanted him anyway.",
    "Contemporary Romance": "Two people, one city, and a second chance at love.",
    "LGBTQ+": "{hero} stopped hiding, and the whole world tilted.",
    "Werewolves & Shifters": "The pack chose {hero}, whether the moon agreed or not.",
    "Drama": "{hero} learned that some truths cost everything.",
    "Magic": "{hero} woke the old magic, and it has not slept since.",
    "Future": "Tomorrow arrived early, and {hero} was not ready.",
    "Paranormal": "The dead have opinions, and they want {hero} to listen.",
}

_ACCENTS = [
    "#c45c6a", "#6b4c7a", "#1a1a2e", "#2c3e50", "#3498db", "#e67e22",
    "#9b59b6", "#16a085", "#8e44ad", "#c0392b", "#7b241c", "#1c2833",
    "#f5b041", "#1abc9c", "#2980b9", "#922b21", "#e91e63", "#4a235a",
    "#6c3483", "#7d3c98", "#1a252f", "#17202a", "#7D6A5A", "#4A4A62",
]


def _cover_meta() -> tuple[Path, Path]:
    """Return (cover source dir, uploads destination)."""
    repo_root = Path(__file__).resolve().parents[2]
    configured_source = os.getenv("STORY_IMAGE_DIR", "").strip()
    candidates = [
        *([Path(configured_source)] if configured_source else []),
        repo_root / "story_card_images",
        Path("/story_card_images"),
    ]
    src = next((p for p in candidates if p and p.is_dir()), Path("story_card_images"))
    dest = Path(os.getenv("UPLOAD_DIR", "./uploads"))
    return src, dest


def _install_covers() -> dict[str, int]:
    """Copy seeded cover images into /uploads so /uploads/<file> resolves."""
    src, dest = _cover_meta()
    copied = 0
    if not src.is_dir():
        return {"copied": 0, "missing_source": 1}
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        LOGGER.warning("home seed uploads dir: %s", exc)
        return {"copied": 0}
    images = list(src.iterdir())
    recommendation_covers = src / "recommendation_seeds"
    if recommendation_covers.is_dir():
        images.extend(recommendation_covers.iterdir())
    for image in images:
        if not image.is_file() or image.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
            continue
        target = dest / image.name
        if target.exists():
            continue
        try:
            target.write_bytes(image.read_bytes())
            copied += 1
        except Exception as exc:
            LOGGER.warning("home seed cover copy %s: %s", image.name, exc)
    return {"copied": copied}


def _seed_authors(execute_write, fetch_all) -> list[dict[str, Any]]:
    """Create/return author profiles for the seeded catalog."""
    authors: list[dict[str, Any]] = []
    for index, (name, country, genre) in enumerate(_AUTHORS):
        email = f"seed_author_{index + 1}@wingsaga.local"
        try:
            rows = fetch_all(
                "SELECT id FROM app_users WHERE email=%s LIMIT 1", (email,)
            )
            if rows:
                row = rows[0]
                uid = int(row.get("id") if isinstance(row, dict) else row[0])
            else:
                photo = f"/uploads/seed_home_{(index % 120) + 1:03d}.jpg"
                uid, _ = execute_write(
                    """
                    INSERT INTO app_users
                      (email, display_name, provider, photo_url, bio, country,
                       is_author, profile_complete)
                    VALUES (%s, %s, 'seed', %s, %s, %s, 1, 1)
                    """,
                    (
                        email,
                        name,
                        photo,
                        f"{genre} storyteller. Serial fiction, one chapter at a time.",
                        country,
                    ),
                )
                if not uid:
                    rows = fetch_all(
                        "SELECT id FROM app_users WHERE email=%s LIMIT 1", (email,)
                    )
                    uid = int(rows[0]["id"]) if rows and isinstance(rows[0], dict) else 0
        except Exception as exc:
            LOGGER.warning("home seed author %s: %s", name, exc)
            uid = 0
        authors.append({"id": int(uid or 0), "name": name, "country": country, "genre": genre})
    return authors


def _title_for(index: int) -> str:
    adjective = _ADJECTIVES[index % len(_ADJECTIVES)]
    noun_index = (index // len(_ADJECTIVES)) % len(_NOUNS)
    if _NOUNS[noun_index] == adjective:
        noun_index = (noun_index + 1) % len(_NOUNS)
    noun = _NOUNS[noun_index]
    return f"{adjective} {noun}"


def _description_for(genre: str, hero: str) -> str:
    template = _DESCRIPTIONS.get(genre) or _DESCRIPTIONS["Drama"]
    return template.format(hero=hero)


# ---------------------------------------------------------------------------
# Localised catalogue: Sinhala, Tamil and Hindi serials written by authors from
# different countries. They give the language-aware shelves and language filters
# real inventory next to the English catalogue. Half are ongoing, half completed.
# (display name, country, language, genre)
_LOCALIZED_AUTHORS: list[tuple[str, str, str, str]] = [
    ("Nuwan Perera", "LK", "sinhala", "Romance"),
    ("Sanduni Fernando", "LK", "sinhala", "Fantasy"),
    ("Tharindu Silva", "AE", "sinhala", "Mystery"),
    ("Kasun Jayasinghe", "AU", "sinhala", "Drama"),
    ("Lakshmi Iyer", "IN", "tamil", "Romance"),
    ("Ashwin Raj", "MY", "tamil", "Thriller"),
    ("Divya Menon", "IN", "tamil", "Fantasy"),
    ("Kavya Reddy", "US", "tamil", "Sci-Fi"),
    ("Rahul Verma", "IN", "hindi", "Romance"),
    ("Priya Nair", "IN", "hindi", "Mystery"),
    ("Arjun Mehta", "GB", "hindi", "Action"),
    ("Neha Kapoor", "CA", "hindi", "Drama"),
]

# (language, title, genre, secondary genre, completed)
LOCALIZED_BOOKS: list[tuple[str, str, str, str, bool]] = [
    ("sinhala", "\u0dc4\u0daf\u0dc0\u0dad\u0dda \u0dbb\u0dc4\u0dc3", "Romance", "Drama", False),
    ("sinhala", "\u0dc3\u0db3 \u0d91\u0dc5\u0dd2\u0dba\u0dda \u0db4\u0dd9\u0db8", "Romance", "Fantasy", True),
    ("sinhala", "\u0d9a\u0dc5\u0dd4 \u0d85\u0dc4\u0dc3", "Mystery", "Thriller", False),
    ("sinhala", "\u0db8\u0dcf\u0dba\u0dcf \u0dc0\u0db1\u0dba", "Fantasy", "Magic", True),
    ("sinhala", "\u0d85\u0dc0\u0dc3\u0db1\u0dca \u0daf\u0dd4\u0db8\u0dca\u0dbb\u0dd2\u0dba", "Thriller", "Drama", False),
    ("sinhala", "\u0dbb\u0dd2\u0daf\u0dd3 \u0dad\u0dcf\u0dbb\u0d9a\u0dcf", "Sci-Fi", "Future", True),
    ("sinhala", "\u0db1\u0dd2\u0dc4\u0da9 \u0d9c\u0d9f", "Drama", "Romance", False),
    ("sinhala", "\u0dc0\u0dd8\u0d9a \u0db4\u0dd9\u0db8", "Werewolves & Shifters", "Romance", True),
    ("tamil", "\u0ba8\u0bbf\u0bb2\u0bb5\u0bbf\u0ba9\u0bcd \u0b95\u0bbe\u0ba4\u0bb2\u0bcd", "Romance", "Drama", False),
    ("tamil", "\u0b87\u0bb0\u0bb5\u0bbf\u0ba9\u0bcd \u0bb0\u0b95\u0b9a\u0bbf\u0baf\u0bae\u0bcd", "Mystery", "Thriller", True),
    ("tamil", "\u0bb5\u0bbe\u0ba9\u0bae\u0bcd \u0ba4\u0bca\u0b9f\u0bcd\u0b9f \u0b95\u0ba9\u0bb5\u0bc1", "Contemporary Romance", "Drama", False),
    ("tamil", "\u0bae\u0ba8\u0bcd\u0ba4\u0bbf\u0bb0\u0b95\u0bcd \u0b95\u0bbe\u0b9f\u0bc1", "Fantasy", "Magic", True),
    ("tamil", "\u0b87\u0bb0\u0bc1\u0bae\u0bcd\u0baa\u0bc1 \u0b87\u0ba4\u0baf\u0bae\u0bcd", "Action", "Adventure", False),
    ("tamil", "\u0b92\u0bb3\u0bbf\u0baf\u0bbf\u0ba9\u0bcd \u0bae\u0bb1\u0bc1\u0baa\u0b95\u0bcd\u0b95\u0bae\u0bcd", "Sci-Fi", "Future", True),
    ("tamil", "\u0b85\u0bae\u0bc8\u0ba4\u0bbf\u0baf\u0bbf\u0ba9\u0bcd \u0b95\u0bc1\u0bb0\u0bb2\u0bcd", "Drama", "Romance", False),
    ("tamil", "\u0b87\u0bb0\u0ba3\u0bcd\u0b9f\u0bbe\u0bae\u0bcd \u0baa\u0bbf\u0bb1\u0bb5\u0bbf", "Horror", "Paranormal", True),
    ("hindi", "\u091a\u093e\u0901\u0926 \u0915\u0940 \u091a\u093e\u0939\u0924", "Romance", "Drama", False),
    ("hindi", "\u0905\u0927\u0942\u0930\u0940 \u0915\u0939\u093e\u0928\u0940", "Contemporary Romance", "Drama", True),
    ("hindi", "\u0930\u093e\u0924 \u0915\u093e \u0930\u093e\u091c\u093c", "Mystery", "Thriller", False),
    ("hindi", "\u091c\u093e\u0926\u0941\u0908 \u091c\u0902\u0917\u0932", "Fantasy", "Magic", True),
    ("hindi", "\u0906\u0916\u093c\u093f\u0930\u0940 \u0930\u093e\u0924", "Thriller", "Drama", False),
    ("hindi", "\u0938\u093f\u0924\u093e\u0930\u094b\u0902 \u0915\u0947 \u092a\u093e\u0930", "Sci-Fi", "Future", True),
    ("hindi", "\u0916\u093e\u092e\u094b\u0936 \u0928\u0926\u0940", "Drama", "Romance", False),
    ("hindi", "\u092d\u0947\u0921\u093c\u093f\u092f\u093e \u092a\u094d\u0930\u0947\u092e", "Werewolves & Shifters", "Romance", True),
]

_BUCKET_BY_GENRE = {
    "romance": "wingsaga_romance",
    "drama": "wingsaga_romance",
    "fantasy": "wingsaga_fantasy",
    "magic": "wingsaga_fantasy",
    "sci-fi": "wingsaga_scifi",
    "future": "wingsaga_scifi",
    "mystery": "wingsaga_mystery",
    "thriller": "wingsaga_mystery",
    "horror": "wingsaga_horror",
    "paranormal": "wingsaga_horror",
    "action": "wingsaga_action",
    "adventure": "wingsaga_action",
    "contemporary romance": "wingsaga_contemporary_romance",
    "dark romance": "wingsaga_dark_romance",
    "lgbtq+": "wingsaga_lgbtq",
    "werewolves & shifters": "wingsaga_werewolves",
}

_LOCALIZED_BIOS = {
    "sinhala": "සිංහල භාෂාවෙන් ලියන කතුවරයා. එක් පරිච්ඡේදයක් වරින් වර.",
    "tamil": "தமிழில் எழுதும் எழுத்தாளர். அத்தியாயம் அத்தியாயமாக.",
    "hindi": "हिंदी में लिखने वाला लेखक। एक-एक अध्याय करके।",
}

_LOCALIZED_DESCRIPTIONS = {
    "sinhala": "{hero}ගේ ජීවිතය එක් රාත්‍රියකින් සදහටම වෙනස් වේ.",
    "tamil": "{hero} வாழ்க்கை ஒரே இரவில் மாறிவிடுகிறது.",
    "hindi": "एक ही रात में {hero} की ज़िंदगी बदल जाती है।",
}

_LOCALIZED_CHAPTER_TITLES = {
    "sinhala": [
        "පළමු පියවර", "සෙවණැල්ල", "හමුවීම", "වෙන්වීම", "අලුත් උදාව", "අවසන් හුස්ම",
    ],
    "tamil": [
        "முதல் அடி", "நிழல்", "சந்திப்பு", "பிரிவு", "புதிய விடியல்", "கடைசி மூச்சு",
    ],
    "hindi": [
        "पहला क़दम", "परछाई", "मुलाक़ात", "जुदाई", "नई सुबह", "आख़िरी साँस",
    ],
}

_LOCALIZED_PROSE = {
    "sinhala": [
        "{hero} රාත්‍රියේ අහස දෙස නිහඬව බලා සිටියේය.",
        "සුළං හෙමින් හමා එන විට පැරණි මතක සියල්ල ආපසු පැමිණියේය.",
        "ඔහුගේ හදවත තුළ තවමත් නොකියූ වචන කිහිපයක් ඉතිරිව තිබුණි.",
        "මෙම පරිච්ඡේදයේ අවසානයේදී {hero} තම ජීවිතය වෙනස් කරන තීරණයක් ගත්තේය.",
        "ඊළඟ පරිච්ඡේදයේදී ඒ තීරණයේ ප්‍රතිඵල අපට දකින්නට ලැබේ.",
    ],
    "tamil": [
        "{hero} இரவு வானத்தைப் பார்த்தபடி அமைதியாக நின்றிருந்தாள்.",
        "காற்று மெதுவாக வீசியபோது பழைய நினைவுகள் ஒவ்வொன்றாகத் திரும்பி வந்தன.",
        "அவளின் இதயத்தில் இன்னும் சொல்லப்படாத வார்த்தைகள் சில மீதமிருந்தன.",
        "இந்த அத்தியாயத்தின் முடிவில் {hero} தன் வாழ்க்கையை மாற்றும் ஒரு முடிவை எடுத்தாள்.",
        "அடுத்த அத்தியாயத்தில் அந்த முடிவின் விளைவுகளை நாம் பார்க்கப் போகிறோம்.",
    ],
    "hindi": [
        "{hero} आज रात आसमान को देखती हुई चुपचाप खड़ी थी।",
        "जब हवा धीरे से बही, तो पुरानी यादें एक-एक करके लौट आईं।",
        "उसके दिल में अभी भी कुछ अनकहे शब्द बाकी थे।",
        "इस अध्याय के अंत में {hero} ने अपनी ज़िंदगी बदल देने वाला एक फ़ैसला लिया।",
        "अगले अध्याय में हम उस फ़ैसले का असर देखेंगे।",
    ],
}

SINHALA_BOOK_COUNT = 200
# Unsplash photo IDs that stopped resolving (HTTP 404). Existing Sinhala seed
# rows are repaired in place so covers show on the home feed without touching
# the recommendation system or replacing user-picked covers.
_BROKEN_SINHALA_PHOTO_REPLACEMENTS: dict[str, str] = {
    "photo-1436871906060-d7bbce0bb4e9": "photo-1544005313-94ddf0286df2",
    "photo-1453873623425-02b132c5f5ee": "photo-1545239351-1141bd82e8a6",
    "photo-1508921234172-b68ed235c072": "photo-1550751827-4bd374c3f58b",
    "photo-1515378791036-0648a814c963": "photo-1551288049-bebda4e38f71",
    "photo-1516339901600-2e3a8ad0f1d5": "photo-1553729459-efe14ef6055d",
    "photo-1531321926452-1a6f67bd112c": "photo-1557804506-669a67965ba0",
    "photo-1535083783855-aaaa1731e93d": "photo-1558618666-fcd25c85cd64",
    "photo-1535440565096-29b7e83dccd8": "photo-1559827260-dc66d52bef19",
    "photo-1536355477186-8fe3bdce83b3": "photo-1578662996442-48f60103fc96",
}


def _repair_broken_sinhala_covers(execute_write) -> int:
    """Replace dead Unsplash cover URLs on existing Sinhala seed rows."""
    repaired = 0
    for old_id, new_id in _BROKEN_SINHALA_PHOTO_REPLACEMENTS.items():
        try:
            _, affected = execute_write(
                "UPDATE books SET cover_path = REPLACE(cover_path, %s, %s) "
                "WHERE cover_path LIKE %s",
                (old_id, new_id, f"%{old_id}%"),
            )
            repaired += max(0, int(affected or 0))
        except Exception as exc:
            LOGGER.warning("Sinhala cover repair %s: %s", old_id, exc)
    return repaired

_SINHALA_TITLE_OPENERS = (
    "සඳ යට", "මීදුමෙන් එහා", "ගඟ අසබඩ", "කඳුකරයේ", "කොළඹ වැසි මැද",
    "මුහුදු හඬ අතර", "පැරණි ගෙදර", "තරු පිරුණු රැයේ", "නිල් අහස යට",
    "අතුරුදන් ගම්මානයේ", "රන් පාලම අසල", "සෙවණැලි මාවතේ",
    "අලුත් නගරයේ", "මල් වැස්ස මැද", "නිහඬ දූපතේ", "රතු දොර පිටුපස",
    "වන මැද", "අවසන් දුම්රියේ", "සිහින උයනේ", "හිරු බැස යන විට",
)
_SINHALA_TITLE_ENDINGS = (
    "අවසන් පණිවිඩය", "නිහඬ ගඟ", "රන් මාවත", "කළු සඳ", "අතුරුදන් සිහිනය",
    "හදවතේ ලියුම", "රහස් දූපත", "පැරණි ඔරලෝසුව", "තරු වැස්ස", "නව උදාව",
)
_SINHALA_GENRE_PAIRS = (
    ("Romance", "Drama"),
    ("Fantasy", "Adventure"),
    ("Mystery", "Thriller"),
    ("Drama", "Romance"),
    ("Sci-Fi", "Future"),
    ("Horror", "Paranormal"),
    ("Action", "Adventure"),
    ("Contemporary Romance", "Drama"),
    ("Dark Romance", "Mystery"),
    ("LGBTQ+", "Romance"),
)
_SINHALA_TOPIC_TAGS = (
    ("arranged-marriage", "forced-proximity", "slow-burn"),
    ("new-realms", "world-building", "adventure"),
    ("instant-escape", "completed-story", "feel-good"),
    ("old-flames", "second-chance", "new-beginnings"),
)
_SINHALA_SUMMARIES = (
    "{title} හිදී {hero}ට හමුවන අභිරහස ඔහුගේ හෝ ඇයගේ ජීවිතය අලුත් මඟකට යොමු කරයි.",
    "{title} කතාවේදී අහිමි වූ මතකයක් සොයා යන {hero}ට තමන් ගැන නොදත් සත්‍යයක් හමුවේ.",
    "{title} තුළ {hero} සහ මිතුරන් කාලය ඉක්ම යාමට පෙර අභියෝගයකට මුහුණ දෙති.",
    "{title} කතාවෙන් {hero}ට පවුල, විශ්වාසය සහ දෙවැනි අවස්ථාවක වටිනාකම සොයාගැනීමට සිදුවේ.",
    "{title} හි රහස විවෘත වන විට {hero} තම අනාගතය තෝරාගත යුතුය.",
)
_SINHALA_CHAPTER_PROSE = (
    "{hero}ගේ දවස වෙනස් කළ සිදුවීම {title} කතාවේ පළමු රහස විය.",
    "පැරණි සටහනක් හමුවීමත් සමඟ {hero}ට අමතක වූ මතකයක් නැවත මතු විය.",
    "අලුත් මිතුරන්ගේ සහාය ඇතිව {hero} සැඟවුණු මාවත දිගේ ඉදිරියට ගියේය.",
    "පිළිතුරු සොයන අතරතුර {hero}ට තමන්ගේ තීරණවල වටිනාකම වැටහුණි.",
    "අභියෝගය වැඩි වූවත් {hero} බලාපොරොත්තුව අත්හැරියේ නැත.",
    "අවසන් පිටුවට ළඟා වන විට {hero}ට වෙනස් අනාගතයක් තෝරාගත හැකි විය.",
    "සත්‍යය හෙළි වූ පසු මිතුරන් එක්ව අලුත් ආරම්භයක් ගොඩනැගූහ.",
    "එදින රාත්‍රියේ {hero} දැනගත්තේ සෑම අවසානයකම නව ආරම්භයක් ඇති බවය.",
)
_SINHALA_WARNING_OPTIONS = ("", "Violence", "Strong Language", "Death", "Other")


def build_sinhala_seed_specs() -> tuple[dict[str, Any], ...]:
    """Build 200 complete, uniquely titled Sinhala stories with distinct covers."""
    if len(UNSPLASH_PHOTO_IDS) < SINHALA_BOOK_COUNT:
        raise ValueError("The Sinhala seed needs 200 distinct Unsplash photos.")
    if len(set(UNSPLASH_PHOTO_IDS[:SINHALA_BOOK_COUNT])) < SINHALA_BOOK_COUNT:
        raise ValueError("Sinhala seed Unsplash photo IDs must be unique.")

    specs = []
    for index in range(SINHALA_BOOK_COUNT):
        title = (
            f"{_SINHALA_TITLE_OPENERS[index // len(_SINHALA_TITLE_ENDINGS)]} "
            f"{_SINHALA_TITLE_ENDINGS[index % len(_SINHALA_TITLE_ENDINGS)]}"
        )
        genre, secondary = _SINHALA_GENRE_PAIRS[index % len(_SINHALA_GENRE_PAIRS)]
        author = _LOCALIZED_AUTHORS[index % 4][0]
        hero = author.split()[0]
        specs.append({
            "title": title,
            "description": _SINHALA_SUMMARIES[index % len(_SINHALA_SUMMARIES)].format(
                title=title, hero=hero
            ),
            "genre": genre,
            "secondary_genre": secondary,
            "tags": _SINHALA_TOPIC_TAGS[index % len(_SINHALA_TOPIC_TAGS)],
            "content_warnings": _SINHALA_WARNING_OPTIONS[
                index % len(_SINHALA_WARNING_OPTIONS)
            ],
            "audience": "All Ages",
            "completed": index % 2 == 0,
            "cover_path": (
                f"https://images.unsplash.com/{UNSPLASH_PHOTO_IDS[index]}"
                "?auto=format&fit=crop&w=600&q=80"
            ),
        })
    return tuple(specs)


def _localized_chapter_body(language: str, hero: str, number: int) -> str:
    prose = _LOCALIZED_PROSE.get(language) or _LOCALIZED_PROSE["english"]
    paragraphs: list[str] = []
    for offset in range(4):
        first = prose[(number + offset) % len(prose)]
        second = prose[(number + offset + 2) % len(prose)]
        paragraphs.append(f"{first} {second}".format(hero=hero))
    return "\n\n".join(paragraphs)


def _sinhala_chapter_body(title: str, hero: str, number: int, serial: int) -> str:
    paragraphs = []
    for offset in range(8):
        first = _SINHALA_CHAPTER_PROSE[(serial + number + offset) % len(_SINHALA_CHAPTER_PROSE)]
        second = _SINHALA_CHAPTER_PROSE[
            (serial + number + offset + 3) % len(_SINHALA_CHAPTER_PROSE)
        ]
        paragraphs.append(
            f"{first} {second}".format(title=title, hero=hero)
        )
    return "\n\n".join(paragraphs)


def _seed_localized_authors(execute_write, fetch_all) -> list[dict[str, Any]]:
    """Create/return the Sinhala, Tamil and Hindi author profiles."""
    authors: list[dict[str, Any]] = []
    for index, (name, country, language, genre) in enumerate(_LOCALIZED_AUTHORS):
        email = f"seed_local_author_{index + 1}@wingsaga.local"
        uid = 0
        try:
            rows = fetch_all("SELECT id FROM app_users WHERE email=%s LIMIT 1", (email,))
            if rows:
                row = rows[0]
                uid = int(row.get("id") if isinstance(row, dict) else row[0])
            else:
                photo = f"/uploads/seed_local_{(index % 24) + 1:03d}.jpg"
                bio = _LOCALIZED_BIOS.get(language) or f"{genre} storyteller."
                uid, _ = execute_write(
                    """
                    INSERT INTO app_users
                      (email, display_name, provider, photo_url, bio, country,
                       is_author, profile_complete)
                    VALUES (%s, %s, 'seed', %s, %s, %s, 1, 1)
                    """,
                    (email, name, photo, bio, country),
                )
                if not uid:
                    rows = fetch_all(
                        "SELECT id FROM app_users WHERE email=%s LIMIT 1", (email,)
                    )
                    row = rows[0] if rows else None
                    uid = int(row.get("id") if isinstance(row, dict) else row[0]) if row else 0
        except Exception as exc:
            LOGGER.warning("localized seed author %s: %s", name, exc)
        authors.append({
            "id": int(uid or 0),
            "name": name,
            "country": country,
            "language": language,
            "genre": genre,
        })
    return authors


def _link_seed_story_tags(
    book_id: int,
    tag_names: tuple[str, ...],
    execute_write,
    fetch_all,
    USE_SQLITE: bool,
) -> int:
    insert_ignore = "INSERT OR IGNORE" if USE_SQLITE else "INSERT IGNORE"
    linked = 0
    for tag_name in dict.fromkeys(
        str(value).strip().lstrip("#") for value in tag_names if str(value).strip()
    ):
        rows = fetch_all("SELECT id FROM tags WHERE LOWER(name)=LOWER(%s) LIMIT 1", (tag_name,))
        if not rows:
            execute_write(
                f"{insert_ignore} INTO tags (name, description) VALUES (%s, %s)",
                (tag_name, f"Story topic: {tag_name}"),
            )
            rows = fetch_all(
                "SELECT id FROM tags WHERE LOWER(name)=LOWER(%s) LIMIT 1",
                (tag_name,),
            )
        tag_id = int(_row_value(rows[0], "id") or 0) if rows else 0
        if tag_id:
            execute_write(
                f"{insert_ignore} INTO book_tags (book_id, tag_id) VALUES (%s, %s)",
                (book_id, tag_id),
            )
            linked += 1
    return linked


def _seed_localized_books(
    execute_write,
    fetch_all,
    existing_titles: set[str],
    authors: list[dict[str, Any]],
    start_index: int,
    USE_SQLITE: bool,
) -> dict[str, int]:
    """Seed the localised serials: >= 4 chapters each, ongoing and completed."""
    added = {"books": 0, "chapters": 0}
    authors_by_language: dict[str, list[dict[str, Any]]] = {}
    for author in authors:
        authors_by_language.setdefault(author["language"], []).append(author)
    positions = {"sinhala": 0, "tamil": 0, "hindi": 0}

    for serial, (language, title, genre, secondary, completed) in enumerate(
        LOCALIZED_BOOKS
    ):
        book_title = title
        # Same idempotency rule as the English catalogue: never insert a
        # renamed duplicate when the story is already present.
        if book_title.strip().lower() in existing_titles:
            continue

        pool = authors_by_language.get(language) or authors
        if not pool:
            continue
        position = positions.get(language, 0)
        positions[language] = position + 1
        author = pool[position % len(pool)]

        hero_name = author["name"].split(" ")[0]
        accent = _ACCENTS[serial % len(_ACCENTS)]
        rating = round(4.0 + ((serial * 7) % 11) / 10.0, 1)
        views = 120 + ((serial * 137) % 4200)
        cover = f"/uploads/seed_local_{serial + 1:03d}.jpg"
        status = "Completed" if completed else "Published"
        bucket = _BUCKET_BY_GENRE.get(genre.strip().casefold(), "wingsaga_romance")
        description = (_LOCALIZED_DESCRIPTIONS.get(language) or "{hero}").format(
            hero=hero_name
        )

        try:
            book_id, _ = execute_write(
                """
                INSERT INTO books
                  (user_id, title, author, description, cover_path,
                   accent_hex, section_name, status_text, rating, genre,
                   primary_genre, secondary_genre, is_completed,
                   cta_label, sort_order, audience, language, view_count,
                   content_warnings)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, 'Read Now', %s, 'All Ages', %s, %s, %s)
                """,
                (
                    author["id"],
                    book_title,
                    author["name"],
                    description,
                    cover,
                    accent,
                    bucket,
                    status,
                    rating,
                    genre,
                    genre,
                    secondary,
                    int(completed),
                    start_index + serial,
                    language,
                    views,
                    "",
                ),
            )
        except Exception as exc:
            LOGGER.warning("localized seed book %s: %s", book_title, exc)
            book_id = 0

        if not book_id:
            try:
                rows = fetch_all(
                    "SELECT id FROM books WHERE title=%s LIMIT 1", (book_title,)
                )
                if rows:
                    row = rows[0]
                    book_id = int(row.get("id") if isinstance(row, dict) else row[0])
            except Exception:
                book_id = 0
        if not book_id:
            continue

        existing_titles.add(book_title.strip().lower())
        added["books"] += 1
        try:
            added["tags"] = added.get("tags", 0) + _link_seed_story_tags(
                int(book_id),
                (genre, secondary, "localized-fiction"),
                execute_write,
                fetch_all,
                USE_SQLITE=USE_SQLITE,
            )
        except Exception as exc:
            LOGGER.warning("localized seed tags %s: %s", book_title, exc)

        # Every story gets at least four chapters; a few run longer.
        chapter_count = 4 + (serial % 3)
        titles = _LOCALIZED_CHAPTER_TITLES.get(language) or []
        for number in range(1, chapter_count + 1):
            chapter_title = (
                f"{number}. {titles[(number - 1) % len(titles)]}"
                if titles else f"Chapter {number}"
            )
            body = _localized_chapter_body(language, hero_name, number)
            try:
                execute_write(
                    """
                    INSERT INTO chapters
                      (story_id, chapter_number, title, content,
                       sort_order, submission_status)
                    VALUES (%s, %s, %s, %s, %s, 'published')
                    """,
                    (int(book_id), number, chapter_title, body, number),
                )
                added["chapters"] += 1
            except Exception as exc:
                LOGGER.warning(
                    "localized seed chapter %s/%s: %s", book_id, number, exc
                )
    return added


def _seed_sinhala_books(
    execute_write,
    fetch_all,
    existing_titles: set[str],
    authors: list[dict[str, Any]],
    start_index: int,
    USE_SQLITE: bool,
) -> dict[str, int]:
    """Insert the 200 complete Sinhala stories with unique Unsplash covers."""
    added = {"books": 0, "chapters": 0, "tags": 0}
    sinhala_authors = [
        author for author in authors if author.get("language") == "sinhala"
    ]
    if not sinhala_authors:
        raise RuntimeError("Sinhala seed authors are unavailable.")

    for serial, spec in enumerate(build_sinhala_seed_specs()):
        title = str(spec["title"])
        if title.strip().casefold() in existing_titles:
            continue
        author = sinhala_authors[serial % len(sinhala_authors)]
        completed = bool(spec["completed"])
        status = "Completed" if completed else "Published"
        genre = str(spec["genre"])
        secondary = str(spec["secondary_genre"])
        hero_name = str(author["name"]).split()[0]
        rating = round(4.0 + ((serial * 7) % 11) / 10.0, 1)
        views = 120 + ((serial * 137) % 4200)
        accent = _ACCENTS[serial % len(_ACCENTS)]
        bucket = _BUCKET_BY_GENRE.get(genre.casefold(), "wingsaga_romance")
        try:
            book_id, _ = execute_write(
                """
                INSERT INTO books
                  (user_id, title, author, description, cover_path, accent_hex,
                   section_name, status_text, rating, genre, primary_genre,
                   secondary_genre, is_completed, cta_label, sort_order,
                   audience, language, view_count, content_warnings)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, 'Read Now', %s, %s, 'sinhala', %s, %s)
                """,
                (
                    author["id"],
                    title,
                    author["name"],
                    spec["description"],
                    spec["cover_path"],
                    accent,
                    bucket,
                    status,
                    rating,
                    genre,
                    genre,
                    secondary,
                    int(completed),
                    start_index + serial,
                    spec["audience"],
                    views,
                    spec["content_warnings"],
                ),
            )
        except Exception as exc:
            LOGGER.warning("Sinhala seed book %s: %s", title, exc)
            continue

        if not book_id:
            rows = fetch_all("SELECT id FROM books WHERE title=%s LIMIT 1", (title,))
            book_id = int(_row_value(rows[0], "id") or 0) if rows else 0
        if not book_id:
            LOGGER.warning("Sinhala seed book %s inserted without a readable id", title)
            continue

        existing_titles.add(title.strip().casefold())
        added["books"] += 1
        try:
            added["tags"] += _link_seed_story_tags(
                int(book_id),
                (str(spec["tags"][0]), genre, secondary),
                execute_write,
                fetch_all,
                USE_SQLITE,
            )
        except Exception as exc:
            LOGGER.warning("Sinhala seed tags %s: %s", title, exc)

        chapter_count = 4 + (serial % 3)
        chapter_titles = _LOCALIZED_CHAPTER_TITLES["sinhala"]
        for number in range(1, chapter_count + 1):
            try:
                execute_write(
                    """
                    INSERT INTO chapters
                      (story_id, chapter_number, title, content,
                       sort_order, submission_status)
                    VALUES (%s, %s, %s, %s, %s, 'published')
                    """,
                    (
                        int(book_id),
                        number,
                        f"{number}. {chapter_titles[(number - 1) % len(chapter_titles)]}",
                        _sinhala_chapter_body(title, hero_name, number, serial),
                        number,
                    ),
                )
                added["chapters"] += 1
            except Exception as exc:
                LOGGER.warning("Sinhala seed chapter %s/%s: %s", book_id, number, exc)
    return added


def _top_up_chapters(execute_write, fetch_all) -> dict[str, int]:
    """Bring demo stories up to at least four chapters.

    Only seeded authors and the authorless demo catalogue are topped up; stories
    owned by real accounts are left exactly as their writers published them.
    """
    added = 0
    books = 0
    try:
        rows = fetch_all(
            """
            SELECT b.id, b.title, b.author, COALESCE(b.language, '') AS language,
                   COUNT(c.id) AS chapters,
                   COALESCE(MAX(c.chapter_number), 0) AS last_number
            FROM books b
            LEFT JOIN chapters c ON c.story_id=b.id
            LEFT JOIN app_users u ON u.id=b.user_id
            WHERE (u.email LIKE 'seed_%@wingsaga.local'
                   OR b.user_id IS NULL OR b.user_id=0 OR u.id IS NULL)
            GROUP BY b.id, b.title, b.author, b.language
            HAVING COUNT(c.id) < 4
            """,
        ) or []
    except Exception as exc:
        LOGGER.warning("chapter top-up query: %s", exc)
        return {"books": 0, "chapters": 0}

    from .content_enrichment_seed import _chapter_body

    for row in rows:
        book_id = int(_row_value(row, "id") or 0)
        if book_id <= 0:
            continue
        title = str(_row_value(row, "title") or "")
        author = str(_row_value(row, "author") or "")
        language = str(_row_value(row, "language") or "").strip().casefold()
        last_number = int(_row_value(row, "last_number") or 0)
        hero = (author.split(" ") or ["Reader"])[0] or "Reader"
        for number in range(1, 5):
            if number <= last_number:
                continue
            if language in _LOCALIZED_PROSE:
                body = _localized_chapter_body(language, hero, number)
            else:
                body = _chapter_body(hero, number, paragraphs=6)
            try:
                execute_write(
                    """
                    INSERT INTO chapters
                      (story_id, chapter_number, title, content,
                       sort_order, submission_status)
                    VALUES (%s, %s, %s, %s, %s, 'published')
                    """,
                    (book_id, number, f"Chapter {number}", body, number),
                )
                added += 1
            except Exception as exc:
                LOGGER.debug(
                    "chapter top-up %s/%s: %s", book_id, number, exc
                )
        books += 1
    return {"books": books, "chapters": added}


def _row_value(row: Any, key: str) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def ensure_home_catalog(execute_write, fetch_all, USE_SQLITE: bool) -> dict[str, Any]:
    """Seed the home-page rails (idempotent; safe on every backend start)."""
    result: dict[str, Any] = {
        "books_added": 0,
        "chapters_added": 0,
        "covers_copied": 0,
        "sinhala_books_added": 0,
        "skipped": False,
    }
    try:
        from .main import _ensure_book_meta_columns, _ensure_tags_schema

        _ensure_book_meta_columns()
        _ensure_tags_schema()
        result["covers"] = _install_covers()
        result["covers_copied"] = int(result["covers"].get("copied") or 0)
        result["sinhala_covers_repaired"] = _repair_broken_sinhala_covers(execute_write)

        authors = _seed_authors(execute_write, fetch_all)
        if not authors:
            result["skipped"] = True
            result["reason"] = "no_authors"
            return result

        existing_titles: set[str] = set()
        try:
            for row in fetch_all("SELECT title FROM books") or []:
                value = row.get("title") if isinstance(row, dict) else row[0]
                value = str(value or "").strip().lower()
                if value:
                    existing_titles.add(value)
        except Exception as exc:
            LOGGER.warning("home seed existing titles: %s", exc)

        from .content_enrichment_seed import _chapter_body

        book_serial = 0
        for bucket, count, genre, secondary, _title_prefix, can_complete in HOME_BUCKETS:
            for position in range(count):
                index = book_serial
                book_serial += 1
                title = _title_for(index)
                # Idempotent seeding: if this story already exists, skip the
                # slot instead of inserting a renamed duplicate on every start.
                if title.strip().lower() in existing_titles:
                    continue
                author = authors[index % len(authors)]
                display_genre = genre or author["genre"]
                secondary_genre = secondary or "Drama"
                completed = can_complete or index % 8 == 0
                rating = round(4.0 + ((index * 7) % 11) / 10.0, 1)
                views = 120 + ((index * 137) % 4200)
                cover = f"/uploads/seed_home_{(index % 392) + 1:03d}.jpg"
                accent = _ACCENTS[index % len(_ACCENTS)]
                status = "Completed" if completed else "Published"
                hero_name = author["name"].split(" ")[0]

                try:
                    book_id, _ = execute_write(
                        """
                        INSERT INTO books
                          (user_id, title, author, description, cover_path,
                           accent_hex, section_name, status_text, rating, genre,
                           primary_genre, secondary_genre, is_completed,
                           cta_label, sort_order, audience, language, view_count,
                           content_warnings)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                                %s, %s, 'Read Now', %s, 'All Ages', 'english', %s, '')
                        """,
                        (
                            author["id"],
                            title,
                            author["name"],
                            _description_for(display_genre, hero_name),
                            cover,
                            accent,
                            bucket,
                            status,
                            rating,
                            display_genre,
                            display_genre,
                            secondary_genre,
                            int(completed),
                            book_serial,
                            views,
                        ),
                    )
                except Exception as exc:
                    LOGGER.warning("home seed book %s: %s", title, exc)
                    continue

                if not book_id:
                    try:
                        rows = fetch_all(
                            "SELECT id FROM books WHERE title=%s LIMIT 1", (title,)
                        )
                        book_id = int(rows[0]["id"]) if rows and isinstance(rows[0], dict) else 0
                    except Exception:
                        book_id = 0
                if not book_id:
                    continue

                existing_titles.add(title.strip().lower())
                result["books_added"] += 1

                # Four chapters per seeded story (required by the request).
                for number in range(1, 5):
                    chapter_title = (
                        "Chapter 1 — Beginning"
                        if number == 1
                        else f"Chapter {number}"
                    )
                    body = _chapter_body(hero_name, number, paragraphs=8)
                    try:
                        execute_write(
                            """
                            INSERT INTO chapters
                              (story_id, chapter_number, title, content,
                               sort_order, submission_status)
                            VALUES (%s, %s, %s, %s, %s, 'published')
                            """,
                            (int(book_id), number, chapter_title, body, number),
                        )
                        result["chapters_added"] += 1
                    except Exception as exc:
                        LOGGER.warning(
                            "home seed chapter %s/%s: %s", book_id, number, exc
                        )

        # Sinhala / Tamil / Hindi serials by authors from different countries.
        # Seeded after the English catalogue so tag links cover them too.
        try:
            localized_authors = _seed_localized_authors(execute_write, fetch_all)
            localized = _seed_localized_books(
                execute_write,
                fetch_all,
                existing_titles,
                localized_authors,
                start_index=book_serial,
                USE_SQLITE=USE_SQLITE,
            )
            result["localized"] = localized
            result["books_added"] += int(localized.get("books") or 0)
            result["chapters_added"] += int(localized.get("chapters") or 0)
            sinhala = _seed_sinhala_books(
                execute_write,
                fetch_all,
                existing_titles,
                localized_authors,
                start_index=book_serial + len(LOCALIZED_BOOKS),
                USE_SQLITE=USE_SQLITE,
            )
            result["sinhala"] = sinhala
            result["sinhala_books_added"] = int(sinhala.get("books") or 0)
            result["books_added"] += result["sinhala_books_added"]
            result["chapters_added"] += int(sinhala.get("chapters") or 0)
        except Exception as exc:
            LOGGER.warning("localized seed: %s", exc)

        # Every demo story keeps at least four chapters.
        try:
            result["chapter_topup"] = _top_up_chapters(execute_write, fetch_all)
        except Exception as exc:
            LOGGER.warning("chapter top-up: %s", exc)

        # Link genre tags so genre/hashtag pages and tag affinity work.
        try:
            from .main import _seed_book_tag_links

            result["book_tag_links"] = _seed_book_tag_links(limit=1500)
        except Exception as exc:
            LOGGER.warning("home seed tag links: %s", exc)

        LOGGER.info("home_catalog_seed complete: %s", result)
    except Exception as exc:
        LOGGER.exception("home_catalog_seed failed: %s", exc)
        result["error"] = str(exc)
    return result
