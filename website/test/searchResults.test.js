import assert from "node:assert/strict";
import test from "node:test";

import { getVisibleTitleSearchResults } from "../src/utils/searchResults.js";

test("title search shows only current search results in relevance order", () => {
  const exactMatch = { id: 1, title: "Rebel Moon" };
  const otherMatch = { id: 2, title: "Moonlight" };

  assert.deepEqual(
    getVisibleTitleSearchResults({
      query: "Rebel Moon",
      scope: "title",
      results: [exactMatch, otherMatch],
      resultsQuery: "Rebel Moon",
      loading: false,
    }),
    [exactMatch, otherMatch],
  );
});

test("title search hides stale results while the current query is loading", () => {
  assert.deepEqual(
    getVisibleTitleSearchResults({
      query: "New query",
      scope: "title",
      results: [{ id: 1, title: "Old query result" }],
      resultsQuery: "Old query",
      loading: true,
    }),
    [],
  );
});

test("non-title pages keep their existing recommendation feed", () => {
  assert.equal(
    getVisibleTitleSearchResults({
      query: "fantasy",
      scope: "tag",
      results: [{ id: 1, title: "A fantasy story" }],
      resultsQuery: "fantasy",
      loading: false,
    }),
    null,
  );
});
