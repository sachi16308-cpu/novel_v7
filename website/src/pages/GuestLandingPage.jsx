import { useEffect, useRef } from "react";
import "./GuestLandingPage.css";

/**
 * Guest homepage: renders the standalone landing document in a full-viewport
 * iframe. The iframe scrolls itself so sticky nav / scroll animations behave
 * exactly like the design file.
 */
export default function GuestLandingPage() {
  const iframeRef = useRef(null);

  useEffect(() => {
    const iframe = iframeRef.current;
    if (!iframe) return undefined;

    function applyThemeToDoc(doc) {
      if (!doc?.documentElement) return;
      const theme = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
      doc.documentElement.dataset.theme = theme;
      const meta = doc.querySelector('meta[name="theme-color"]');
      if (meta) meta.content = theme === "dark" ? "#192A23" : "#FFFFFF";
    }

    function onLoad() {
      try {
        const doc = iframe.contentDocument || iframe.contentWindow?.document;
        applyThemeToDoc(doc);
        // The app shell supplies the shared navbar above this document.
        doc?.querySelector("nav")?.style.setProperty("display", "none", "important");
        iframe.contentWindow?.scrollTo?.(0, 0);
      } catch {
        /* ignore */
      }
    }

    // The landing page has its own theme toggle; keep the app shell in sync.
    function onThemeMessage(e) {
      if (e?.origin !== window.location.origin || e.data?.type !== "novelhub:theme") return;
      const theme = e.data.theme === "dark" ? "dark" : "light";
      document.documentElement.dataset.theme = theme;
      document.documentElement.style.colorScheme = theme;
      try {
        localStorage.setItem("nh-theme", theme);
      } catch {
        /* storage unavailable */
      }
    }

    iframe.addEventListener("load", onLoad);
    window.addEventListener("message", onThemeMessage);
    const themeObserver = new MutationObserver(() => {
      try {
        applyThemeToDoc(iframe.contentDocument || iframe.contentWindow?.document);
      } catch {
        /* ignore */
      }
    });
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

    return () => {
      iframe.removeEventListener("load", onLoad);
      window.removeEventListener("message", onThemeMessage);
      themeObserver.disconnect();
    };
  }, []);

  return (
    <iframe
      ref={iframeRef}
      className="guest-landing-frame guest-landing-reference"
      title="Wingsaga — Stories worth staying up for"
      src="/guest-landing.html?v=20261219-spaced"
      scrolling="yes"
    />
  );
}
