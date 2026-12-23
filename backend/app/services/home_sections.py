"""Home-page shelf definitions shared by the API and the seeder.

The order matches the Flutter app home screen; the website keeps its extra genre
rails after "Action & Adventure". Every shelf is now filled by the recommendation
engine (``reco_engine.build_home_feed``) using a shelf *intent* instead of a
pre-seeded bucket:

``mode``
    ``personalized``  the reader's own ranking (LightFM + behaviour)
    ``fresh``         freshness-weighted ranking (new releases / updated)
    ``completed``     finished stories, engagement-weighted
    ``engagement``    trending / hot: engagement + regional mix
    ``genre``         stories matching ``genres``, genre-affinity weighted
    ``editorial``     the editorial pool first, then the ranking order

``genres`` is only used by ``genre`` shelves. ``limit`` is the row size; rows
flagged ``four_pack`` use the four-cards-per-row layout. The layout, titles and
order of the existing home page are unchanged.
"""
from __future__ import annotations

HOME_SECTIONS: list[dict] = [
    {"key": "recommended_for_you", "title": "Recommended For You", "subtitle": "Picked for your taste", "mode": "personalized", "limit": 30, "four_pack": True},
    {"key": "trending_now", "title": "Trending Now", "subtitle": "What readers can't put down", "mode": "engagement", "limit": 15, "four_pack": False},
    {"key": "featured", "title": "Featured", "subtitle": "Editor spotlight", "mode": "editorial", "limit": 15, "four_pack": False},
    {"key": "hot_right_now", "title": "Hot Right Now", "subtitle": "Rising fast", "mode": "engagement", "limit": 15, "four_pack": False},
    {"key": "new_releases", "title": "New Releases", "subtitle": "Fresh chapters this week", "mode": "fresh", "limit": 30, "four_pack": True},
    {"key": "recently_updated", "title": "Recently Updated", "subtitle": "New chapters just landed", "mode": "fresh", "limit": 15, "four_pack": False},
    {"key": "recently_completed", "title": "Recently Completed", "subtitle": "Binge the whole story", "mode": "completed", "limit": 15, "four_pack": False},
    {"key": "editors_picks", "title": "Editors' Picks", "subtitle": "Hand-picked by our team", "mode": "editorial", "limit": 15, "four_pack": False},
    {"key": "fantasy_magic", "title": "Fantasy & Magic", "subtitle": "Other worlds, old magic", "mode": "genre", "genres": ["fantasy", "magic"], "limit": 15, "four_pack": False},
    {"key": "romance_drama", "title": "Romance & Drama", "subtitle": "Love, loss and everything between", "mode": "genre", "genres": ["romance", "drama"], "limit": 15, "four_pack": False},
    {"key": "scifi_future", "title": "Sci-Fi & Future", "subtitle": "Tomorrow, and beyond", "mode": "genre", "genres": ["sci-fi", "future"], "limit": 15, "four_pack": False},
    {"key": "mystery_thrillers", "title": "Mystery & Thrillers", "subtitle": "Secrets with teeth", "mode": "genre", "genres": ["mystery", "thriller"], "limit": 15, "four_pack": False},
    {"key": "horror_paranormal", "title": "Horror & Paranormal", "subtitle": "Things that don't stay dead", "mode": "genre", "genres": ["horror", "paranormal"], "limit": 15, "four_pack": False},
    {"key": "action_adventure", "title": "Action & Adventure", "subtitle": "Chase, fight, survive", "mode": "genre", "genres": ["action", "adventure"], "limit": 15, "four_pack": False},
    {"key": "contemporary_romance", "title": "Contemporary Romance", "subtitle": "Love in the real world", "mode": "genre", "genres": ["contemporary romance"], "limit": 15, "four_pack": False},
    {"key": "dark_romance", "title": "Dark Romance", "subtitle": "Dangerous, obsessive love", "mode": "genre", "genres": ["dark romance"], "limit": 15, "four_pack": False},
    {"key": "lgbtq", "title": "LGBTQ+", "subtitle": "Every colour of love", "mode": "genre", "genres": ["lgbtq+"], "limit": 15, "four_pack": False},
    {"key": "werewolves_shifters", "title": "Werewolves & Shifters", "subtitle": "Fated mates, feral hearts", "mode": "genre", "genres": ["werewolves & shifters", "alpha"], "limit": 15, "four_pack": False},
    {"key": "top_picks_for_you", "title": "Top Picks For You", "subtitle": "Stories rising to the top of your recommendations", "mode": "personalized", "limit": 15, "four_pack": False},
    {"key": "stories_from_genres_you_like", "title": "Stories from genres you like", "subtitle": "More of the genres your reading points to", "mode": "personalized", "limit": 15, "four_pack": False},
    {"key": "the_results_are_in", "title": "The results are in!", "subtitle": "Popular with readers like you", "mode": "engagement", "limit": 15, "four_pack": False},
    {"key": "arranged_by_force", "title": "Arranged by Force", "subtitle": "Marriage-of-convenience and forced-proximity stories", "mode": "tag", "tags": ["arranged-marriage", "forced-proximity"], "fallback_genres": ["romance", "contemporary romance", "drama"], "limit": 15, "strict": True, "four_pack": False},
    {"key": "twenty_years_of_new_realms", "title": "20 yrs of new realms", "subtitle": "Step into another world", "mode": "tag", "tags": ["new-realms"], "fallback_genres": ["fantasy", "magic", "adventure"], "limit": 15, "strict": True, "four_pack": False},
    {"key": "your_next_read", "title": "Your next read", "subtitle": "A next chapter picked from your recommendation ranking", "mode": "similar", "limit": 15, "four_pack": False},
    {"key": "we_think_youll_enjoy", "title": "We think you'll enjoy", "subtitle": "Matched to your reading taste", "mode": "personalized", "limit": 15, "four_pack": False},
    {"key": "your_instant_escape", "title": "Your instant escape", "subtitle": "Light, completed stories to enjoy now", "mode": "tag", "tags": ["instant-escape"], "completed_only": True, "fallback_any_completed": True, "limit": 15, "strict": True, "four_pack": False},
    {"key": "old_flames_new_beginnings", "title": "Old Flames and New Beginnings", "subtitle": "Second chances and old connections", "mode": "tag", "tags": ["old-flames", "second-chance", "new-beginnings"], "fallback_genres": ["romance", "contemporary romance", "drama"], "limit": 15, "strict": True, "four_pack": False},
]

HERO_LIMIT = 5
