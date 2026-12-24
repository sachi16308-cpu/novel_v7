// Shared genre display canonicalization so user-typed values do not leak into
// the official taxonomy or top-genre counters.
const ALIASES = {
  fantacy: "Fantasy",
  fantasty: "Fantasy",
  ceo: "CEO",
  scifi: "Sci-Fi",
  "sci fi": "Sci-Fi",
  "science fiction": "Sci-Fi",
  werewolf: "Werewolves & Shifters",
  werewolves: "Werewolves & Shifters",
  "werewolves & shifters": "Werewolves & Shifters",
  wolf: "Werewolves & Shifters",
  alpha: "Werewolves & Shifters",
  billionaire: "Billionaire Romance",
  mafia: "Mafia Romance",
  "love story": "Romance",
  lgbtq: "LGBTQ+",
  ya: "Young Adult",
  "short story": "Short Stories",
  humour: "Humor",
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
