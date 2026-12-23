import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getVisitorPreferences, updateVisitorPreferences } from "../api";

const CHOICE_KEY = "wingsaga_privacy_choice_v1";
export const PRIVACY_CONSENT_KEY = "wingsaga_privacy_consent_v1";

/**
 * Visitor-facing consent and regional preference control.
 *
 * The anonymous visitor cookie is set server-side before this renders. Choices
 * are stored on the visitor profile (never in the cookie) and are honoured by
 * every recommendation/tracking endpoint.
 */
export default function PrivacySettings() {
  const [prefs, setPrefs] = useState(null);
  const [open, setOpen] = useState(false);
  const [showBanner, setShowBanner] = useState(false);
  const [country, setCountry] = useState("");
  const [language, setLanguage] = useState("");
  const [personalization, setPersonalization] = useState(false);
  const [analytics, setAnalytics] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const readPrefs = () => getVisitorPreferences().then((data) => {
      // App also calls /visitor/init on mount; retry once if this GET arrived first.
      if (data?.initialized || cancelled) return data;
      return new Promise((resolve) => setTimeout(resolve, 700)).then(() => getVisitorPreferences());
    });
    readPrefs()
      .then((data) => {
        if (cancelled || !data?.initialized) return;
        setPrefs(data);
        setCountry(data.country_code || "");
        setLanguage(data.language || "");
        setPersonalization(data.consent?.personalization === true);
        setAnalytics(data.consent?.analytics === true);
        localStorage.setItem(PRIVACY_CONSENT_KEY, JSON.stringify({
          personalization: data.consent?.personalization === true,
          analytics: data.consent?.analytics === true,
        }));
        if (!localStorage.getItem(CHOICE_KEY)) setShowBanner(true);
      })
      .catch(() => {});
    const openHandler = () => setOpen(true);
    window.addEventListener("wingsaga:open-privacy", openHandler);
    return () => {
      cancelled = true;
      window.removeEventListener("wingsaga:open-privacy", openHandler);
    };
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const save = useCallback(async (next) => {
    setSaving(true);
    setError("");
    try {
      await updateVisitorPreferences({
        country: next?.country ?? country,
        language: next?.language ?? language,
        consent_personalization: next?.personalization ?? personalization,
        consent_analytics: next?.analytics ?? analytics,
      });
      localStorage.setItem(PRIVACY_CONSENT_KEY, JSON.stringify({
        personalization: next?.personalization ?? personalization,
        analytics: next?.analytics ?? analytics,
      }));
      localStorage.setItem(CHOICE_KEY, "saved");
      setShowBanner(false);
      setOpen(false);
      setSaving(false);
      // Shelves are cached server-side; reload so the new choice is visible.
      window.location.reload();
      return true;
    } catch (saveError) {
      setError(saveError?.message || "Could not save your choice. Please try again.");
      setSaving(false);
      return false;
    }
  }, [analytics, country, language, personalization]);

  function chooseAll() {
    setPersonalization(true);
    setAnalytics(true);
    save({ personalization: true, analytics: true, country, language });
  }

  function chooseEssential() {
    setPersonalization(false);
    setAnalytics(false);
    save({ personalization: false, analytics: false, country, language });
  }

  const countryOptions = prefs?.country_options || [];
  const languageOptions = prefs?.language_options || [];

  return (
    <>
      {showBanner ? (
        <section className="ws-privacy-banner" aria-label="Privacy choices" role="dialog">
          <div className="ws-privacy-copy">
            <strong>Your privacy choices</strong>
            <p>
              Wingsaga uses first-party cookies to keep you signed in. With your consent we
              store your approximate country and reading interests to personalise story
              recommendations. We never store your full IP address.{" "}
              <Link to="/account/cookies">Cookie policy</Link>
            </p>
          </div>
          <div className="ws-privacy-actions">
            <button type="button" className="ws-privacy-btn" onClick={() => { setShowBanner(false); setOpen(true); }}>
              Manage
            </button>
            <button type="button" className="ws-privacy-btn" onClick={chooseEssential} disabled={saving}>
              Essential only
            </button>
            <button type="button" className="ws-privacy-btn ws-privacy-btn--primary" onClick={chooseAll} disabled={saving}>
              {saving ? "Saving…" : "Accept all"}
            </button>
          </div>
        </section>
      ) : null}

      {open ? (
        <div className="ws-privacy-backdrop" onClick={() => setOpen(false)}>
          <div
            className="ws-privacy-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="ws-privacy-title"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="ws-privacy-dialog-heading">
              <h2 id="ws-privacy-title">Personalisation &amp; privacy</h2>
              <button type="button" className="ws-privacy-close" onClick={() => setOpen(false)} aria-label="Close">
                ×
              </button>
            </div>
            <p className="ws-privacy-note">
              These settings apply to this browser. Signed-in account preferences can also
              be changed under <Link to="/account/language">Language &amp; region</Link>.
            </p>

            <label className="ws-privacy-field">
              <span>Recommendation region</span>
              <select value={country} onChange={(event) => setCountry(event.target.value)}>
                <option value="">Auto-detect</option>
                {countryOptions.map((option) => (
                  <option key={option.code} value={option.code}>{option.name}</option>
                ))}
              </select>
            </label>

            <label className="ws-privacy-field">
              <span>Preferred story language</span>
              <select value={language} onChange={(event) => setLanguage(event.target.value)}>
                <option value="">Any language</option>
                {languageOptions.map((option) => (
                  <option key={option} value={option}>{option.charAt(0).toUpperCase() + option.slice(1)}</option>
                ))}
              </select>
            </label>

            <label className="ws-privacy-toggle">
              <input
                type="checkbox"
                checked={personalization}
                onChange={(event) => setPersonalization(event.target.checked)}
              />
              <span>
                <strong>Personalised recommendations</strong>
                <small>Use my reading activity and searches to rank stories for me.</small>
              </span>
            </label>

            <label className="ws-privacy-toggle">
              <input
                type="checkbox"
                checked={analytics}
                onChange={(event) => setAnalytics(event.target.checked)}
              />
              <span>
                <strong>Anonymous analytics</strong>
                <small>Count visits and recommendation clicks to improve the service.</small>
              </span>
            </label>

            {error ? <p className="ws-privacy-error" role="alert">{error}</p> : null}

            <div className="ws-privacy-dialog-actions">
              <button type="button" className="ws-privacy-btn" onClick={() => setOpen(false)} disabled={saving}>
                Cancel
              </button>
              <button type="button" className="ws-privacy-btn ws-privacy-btn--primary" onClick={() => save()} disabled={saving}>
                {saving ? "Saving…" : "Save choices"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
