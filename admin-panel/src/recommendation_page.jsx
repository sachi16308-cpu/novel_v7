import { useCallback, useEffect, useMemo, useState } from "react";
import {
  getRecommendationAnalytics,
  getRecommendationConfig,
  getRecommendationModel,
  triggerRecommendationTraining,
  updateRecommendationConfig,
} from "./api";

const SECTION_LABELS = {
  trending_country: "Trending in country",
  for_you: "Recommended for you",
  because_you_read: "Because you read",
  readers_like_you: "Popular among readers like you",
  popular_language: "Popular in language",
  similar: "Similar stories",
  recently_published: "Recently published",
  discover: "Discover more",
};

function languagesToText(languages) {
  if (!languages || typeof languages !== "object") return "";
  return Object.entries(languages)
    .map(([name, weight]) => `${name}:${weight}`)
    .join(", ");
}

function textToLanguages(text) {
  const out = {};
  String(text || "")
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean)
    .forEach((part) => {
      const [name, rawWeight] = part.split(":");
      const language = String(name || "").trim().toLowerCase();
      const weight = Number(rawWeight);
      if (language && Number.isFinite(weight) && weight > 0) out[language] = weight;
    });
  return out;
}

function toRows(countries) {
  return Object.entries(countries || {})
    .map(([code, value]) => ({
      code,
      name: value?.name || code,
      enabled: value?.enabled !== false,
      languagesText: languagesToText(value?.languages),
    }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

function StatCard({ label, value, hint }) {
  return (
    <div className="reco-stat">
      <span>{label}</span>
      <strong>{value}</strong>
      {hint ? <small>{hint}</small> : null}
    </div>
  );
}

export default function RecommendationPage() {
  const [config, setConfig] = useState(null);
  const [rows, setRows] = useState([]);
  const [analytics, setAnalytics] = useState(null);
  const [model, setModel] = useState(null);
  const [days, setDays] = useState(30);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [training, setTraining] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [configRes, analyticsRes, modelRes] = await Promise.all([
        getRecommendationConfig(),
        getRecommendationAnalytics(days).catch(() => null),
        getRecommendationModel().catch(() => null),
      ]);
      setConfig(configRes?.config || null);
      setRows(toRows(configRes?.config?.countries));
      setAnalytics(analyticsRes);
      setModel(modelRes);
    } catch (e) {
      setError(e?.message || String(e));
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    load();
  }, [load]);

  const weights = config?.ranking_weights || {};
  const sections = config?.sections || {};

  const enabledCount = useMemo(() => rows.filter((row) => row.enabled).length, [rows]);

  function updateRow(code, patch) {
    setRows((current) => current.map((row) => (row.code === code ? { ...row, ...patch } : row)));
  }

  function updateWeight(name, value) {
    setConfig((current) => ({
      ...current,
      ranking_weights: { ...(current?.ranking_weights || {}), [name]: Number(value) || 0 },
    }));
  }

  function toggleSection(name, checked) {
    setConfig((current) => ({
      ...current,
      sections: { ...(current?.sections || {}), [name]: checked },
    }));
  }

  async function save(event) {
    event.preventDefault();
    if (!config) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const payload = {
        ...config,
        countries: Object.fromEntries(
          rows.map((row) => [
            row.code,
            {
              name: row.name,
              enabled: row.enabled,
              languages: textToLanguages(row.languagesText),
            },
          ]),
        ),
      };
      const result = await updateRecommendationConfig(payload);
      setConfig(result?.config || payload);
      setRows(toRows(result?.config?.countries || payload.countries));
      setNotice("Recommendation settings saved. Cached shelves were cleared.");
    } catch (e) {
      setError(e?.message || String(e));
    } finally {
      setSaving(false);
    }
  }

  async function train() {
    setTraining(true);
    setError("");
    setNotice("");
    try {
      const result = await triggerRecommendationTraining();
      if (!result?.ok) {
        setError(result?.detail || "Training could not start. Check the recommendation service.");
      } else {
        setNotice("Training started. The model version and counts refresh after it finishes.");
      }
      const modelRes = await getRecommendationModel().catch(() => null);
      setModel(modelRes);
    } catch (e) {
      setError(e?.message || String(e));
    } finally {
      setTraining(false);
    }
  }

  return (
    <div className="page-section reco-page">
      <header className="home-sliders-heading">
        <div>
          <span className="home-sliders-eyebrow">RECOMMENDATION SYSTEM</span>
          <h2>Country mixes, ranking and model health</h2>
          <p>
            These settings drive the country-aware homepage shelves. Language weights are
            relative and are only used when matching stories exist.
          </p>
        </div>
        <button type="button" className="btn" onClick={load} disabled={loading || saving}>
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      </header>

      {error ? <div className="home-sliders-error" role="alert">{error}</div> : null}
      {notice ? <div className="reco-notice" role="status">{notice}</div> : null}
      {loading ? <p className="home-sliders-empty">Loading recommendation settings…</p> : null}

      {!loading && config ? (
        <>
          <section className="reco-card" aria-labelledby="reco-model-title">
            <div className="reco-card-heading">
              <div>
                <h3 id="reco-model-title">Machine learning model</h3>
                <p>LightFM hybrid model, retrained daily by the internal service.</p>
              </div>
              <button type="button" className="btn btn-primary" onClick={train} disabled={training}>
                {training ? "Starting…" : "Train now"}
              </button>
            </div>
            <div className="reco-stats">
              <StatCard
                label="Service"
                value={model?.service?.available ? "Online" : "Offline"}
                hint={model?.service?.detail || "Heuristic fallback is active when offline"}
              />
              <StatCard
                label="Model status"
                value={model?.service?.status || "unknown"}
                hint={model?.service?.model_version ? `v${model.service.model_version}` : "No model version"}
              />
              <StatCard
                label="Users / stories"
                value={`${Number(model?.service?.users_count || 0).toLocaleString()} / ${Number(model?.service?.stories_count || 0).toLocaleString()}`}
                hint="Included in the last training run"
              />
              <StatCard
                label="Impressions / clicks"
                value={`${Number(analytics?.conversion?.impressions || 0).toLocaleString()} / ${Number(analytics?.conversion?.clicks || 0).toLocaleString()}`}
                hint={`${Math.round(Number(analytics?.conversion?.rate || 0) * 100)}% click-through`}
              />
            </div>
            {Array.isArray(model?.runs) && model.runs.length ? (
              <div className="reco-table-wrap">
                <table className="reco-table">
                  <thead>
                    <tr><th>Run</th><th>Status</th><th>Users</th><th>Stories</th><th>Started</th></tr>
                  </thead>
                  <tbody>
                    {model.runs.map((run) => (
                      <tr key={run.id}>
                        <td>{run.model_version || `#${run.id}`}</td>
                        <td>{run.status || "—"}</td>
                        <td>{Number(run.users_count || 0).toLocaleString()}</td>
                        <td>{Number(run.stories_count || 0).toLocaleString()}</td>
                        <td>{run.started_at || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </section>

          <form className="reco-grid" onSubmit={save}>
            <section className="reco-card" aria-labelledby="reco-countries-title">
              <div className="reco-card-heading">
                <div>
                  <h3 id="reco-countries-title">Country language mix</h3>
                  <p>{enabledCount} countries enabled. Format: <code>language:weight</code>, comma separated.</p>
                </div>
              </div>
              <div className="reco-table-wrap">
                <table className="reco-table">
                  <thead>
                    <tr><th>Country</th><th>Enabled</th><th>Language distribution</th></tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <tr key={row.code}>
                        <td>
                          <strong>{row.name}</strong>
                          <small className="reco-code">{row.code}</small>
                        </td>
                        <td>
                          <input
                            type="checkbox"
                            checked={row.enabled}
                            onChange={(event) => updateRow(row.code, { enabled: event.target.checked })}
                            aria-label={`Enable ${row.name}`}
                          />
                        </td>
                        <td>
                          <input
                            className="reco-input"
                            value={row.languagesText}
                            onChange={(event) => updateRow(row.code, { languagesText: event.target.value })}
                            placeholder="sinhala:60, english:30, tamil:10"
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <aside className="reco-side">
              <section className="reco-card" aria-labelledby="reco-weights-title">
                <div className="reco-card-heading">
                  <div>
                    <h3 id="reco-weights-title">Ranking weights</h3>
                    <p>Applied to normalised 0–1 component scores.</p>
                  </div>
                </div>
                {Object.keys(weights).length ? (
                  <div className="reco-weights">
                    {Object.entries(weights).map(([name, value]) => (
                      <label key={name}>
                        <span>{name.replace(/_/g, " ")}</span>
                        <input
                          type="number"
                          min="0"
                          max="1"
                          step="0.01"
                          value={value}
                          onChange={(event) => updateWeight(name, event.target.value)}
                        />
                      </label>
                    ))}
                  </div>
                ) : <p className="home-sliders-empty">No weights configured.</p>}
              </section>

              <section className="reco-card" aria-labelledby="reco-sections-title">
                <div className="reco-card-heading">
                  <div>
                    <h3 id="reco-sections-title">Homepage sections</h3>
                    <p>Turn shelves off without changing the homepage design.</p>
                  </div>
                </div>
                <div className="reco-toggles">
                  {Object.keys(sections).length ? Object.entries(sections).map(([name, value]) => (
                    <label key={name}>
                      <input
                        type="checkbox"
                        checked={Boolean(value)}
                        onChange={(event) => toggleSection(name, event.target.checked)}
                      />
                      <span>{SECTION_LABELS[name] || name.replace(/_/g, " ")}</span>
                    </label>
                  )) : <span className="home-sliders-empty">No sections configured.</span>}
                </div>
                <label className="reco-inline-field">
                  New story boost window (days)
                  <input
                    type="number"
                    min="0"
                    max="365"
                    value={config.new_story_boost_days ?? 30}
                    onChange={(event) => setConfig({ ...config, new_story_boost_days: Number(event.target.value) || 0 })}
                  />
                </label>
                <label className="reco-inline-field">
                  Author diversity limit per shelf
                  <input
                    type="number"
                    min="1"
                    max="10"
                    value={config.diversity_author_limit ?? 3}
                    onChange={(event) => setConfig({ ...config, diversity_author_limit: Number(event.target.value) || 1 })}
                  />
                </label>
              </section>
            </aside>

            <div className="reco-save">
              <button type="submit" className="btn btn-primary" disabled={saving}>
                {saving ? "Saving…" : "Save recommendation settings"}
              </button>
            </div>
          </form>

          <section className="reco-card" aria-labelledby="reco-analytics-title">
            <div className="reco-card-heading">
              <div>
                <h3 id="reco-analytics-title">Recommendation analytics</h3>
                <p>Most recommended, most clicked and regional reading signals.</p>
              </div>
              <label className="reco-window">
                Window
                <select value={days} onChange={(event) => setDays(Number(event.target.value))}>
                  <option value={7}>7 days</option>
                  <option value={30}>30 days</option>
                  <option value={90}>90 days</option>
                </select>
              </label>
            </div>
            <div className="reco-analytics-grid">
              <div>
                <h4>Most recommended</h4>
                {analytics?.most_recommended?.length ? (
                  <ol className="reco-list">
                    {analytics.most_recommended.map((item) => (
                      <li key={`imp-${item.book_id}`}><span>{item.title || `#${item.book_id}`}</span><strong>{item.count}</strong></li>
                    ))}
                  </ol>
                ) : <p className="home-sliders-empty">No impressions recorded yet.</p>}
              </div>
              <div>
                <h4>Most clicked</h4>
                {analytics?.most_clicked?.length ? (
                  <ol className="reco-list">
                    {analytics.most_clicked.map((item) => (
                      <li key={`click-${item.book_id}`}><span>{item.title || `#${item.book_id}`}</span><strong>{item.count}</strong></li>
                    ))}
                  </ol>
                ) : <p className="home-sliders-empty">No recommendation clicks yet.</p>}
              </div>
              <div>
                <h4>Popular genres by country</h4>
                {analytics?.popular_genres_by_country && Object.keys(analytics.popular_genres_by_country).length ? (
                  <div className="reco-country-list">
                    {Object.entries(analytics.popular_genres_by_country).slice(0, 10).map(([country, items]) => (
                      <div key={country}>
                        <strong>{country}</strong>
                        <span>{items.map((item) => item.genre).join(", ")}</span>
                      </div>
                    ))}
                  </div>
                ) : <p className="home-sliders-empty">No reading events yet.</p>}
              </div>
              <div>
                <h4>Popular languages by country</h4>
                {analytics?.popular_languages_by_country && Object.keys(analytics.popular_languages_by_country).length ? (
                  <div className="reco-country-list">
                    {Object.entries(analytics.popular_languages_by_country).slice(0, 10).map(([country, items]) => (
                      <div key={country}>
                        <strong>{country}</strong>
                        <span>{items.map((item) => item.language).join(", ")}</span>
                      </div>
                    ))}
                  </div>
                ) : <p className="home-sliders-empty">No language signals yet.</p>}
              </div>
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
