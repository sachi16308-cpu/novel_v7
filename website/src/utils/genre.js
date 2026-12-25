// Shared genre display canonicalization so user-typed values do not leak into
// the official taxonomy or top-genre counters.
const ALIASES = {
  fantacy: "Fantasy",
  fantasty: "Fantasy",
  ceo: "Billionaire Romance",
  ceos: "Billionaire Romance",
  scifi: "Sci-Fi",
  "sci fi": "Sci-Fi",
  "science fiction": "Sci-Fi",
  future: "Sci-Fi",
  "time travel": "Sci-Fi",
  alien: "Sci-Fi",
  "mystery/sci fi": "Mystery",
  werewolf: "Werewolves & Shifters",
  werewolves: "Werewolves & Shifters",
  "werewolves & shifters": "Werewolves & Shifters",
  wolf: "Werewolves & Shifters",
  alpha: "Werewolves & Shifters",
  mate: "Werewolves & Shifters",
  "fated mates": "Werewolves & Shifters",
  pack: "Werewolves & Shifters",
  billionaire: "Billionaire Romance",
  mafia: "Mafia Romance",
  "italian mafia": "Mafia Romance",
  love: "Romance",
  "love story": "Romance",
  dark: "Dark Romance",
  tattoo: "Dark Romance",
  possessive: "Dark Romance",
  "office romance": "Contemporary Romance",
  "romantic comedy": "Contemporary Romance",
  "forced proximity": "Forced Proximity",
  vampire: "Paranormal",
  "paranormal romance": "Paranormal",
  lgbtq: "LGBTQ+",
  ya: "Young Adult",
  "young-adult": "Young Adult",
  "short story": "Short Stories",
  humour: "Humor",
  family: "Drama",
  "family drama": "Drama",
  magic: "Fantasy",
  "magical realism": "Fantasy",
  "urban fantasy": "Fantasy",
  "slice of life": "Contemporary Fiction",
  detective: "Detective",
};

const JUNK = new Set([
  "completed", "complete", "contest", "contests", "community", "sex", "soft",
  "stalker", "mc", "test", "testing", "asdf", "asdfasdf", "unknown", "other",
  "none", "n/a", "na", "null", "undefined", "stories", "story", "misc",
  "general", "random", "123", "qwerty", "sadasd",
]);

export function canonicalGenre(name) {
  const raw = String(name || "").trim().replace(/\s+/g, " ");
  if (!raw) return "";
  const key = raw.toLowerCase();
  if (JUNK.has(key)) return "";
  if (/^(asdf|sad|das|qwe|zxc|test)+[a-z]*$/.test(key)) return "";
  if (ALIASES[key]) return ALIASES[key];
  return raw;
}
