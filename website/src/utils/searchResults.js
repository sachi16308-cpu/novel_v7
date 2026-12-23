const TITLE_SEARCH_RESULT_LIMIT = 15;

export function getVisibleTitleSearchResults({
  query,
  scope,
  results,
  resultsQuery,
  loading,
}) {
  if (!query || scope !== "title") return null;
  if (loading || resultsQuery !== query || !Array.isArray(results)) return [];
  return results.slice(0, TITLE_SEARCH_RESULT_LIMIT);
}
