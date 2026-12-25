import { useEffect, useRef } from "react";

let adsenseLoader = null;

function loadAdsense(client) {
  if (typeof document === "undefined" || !client) return Promise.resolve();
  if (adsenseLoader) return adsenseLoader;
  adsenseLoader = new Promise((resolve) => {
    const existing = document.querySelector("script[data-wingsaga-adsense]");
    if (existing) {
      resolve();
      return;
    }
    const script = document.createElement("script");
    script.async = true;
    script.crossOrigin = "anonymous";
    script.dataset.wingsagaAdsense = "true";
    script.src = `https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=${encodeURIComponent(client)}`;
    script.onload = () => resolve();
    script.onerror = () => resolve();
    document.head.appendChild(script);
  });
  return adsenseLoader;
}

/**
 * Google AdSense placement. Renders nothing until a publisher client and unit
 * slot are configured through VITE_ADSENSE_CLIENT / VITE_ADSENSE_SLOT_*.
 * Ads never cover content, never appear on legal/about/contact pages, and are
 * clearly labelled.
 */
export default function AdSlot({ slot, format = "auto", layoutKey = "", className = "" }) {
  const client = String(import.meta.env.VITE_ADSENSE_CLIENT || "").trim();
  const unit = String(slot || import.meta.env.VITE_ADSENSE_SLOT_DEFAULT || "").trim();
  const insRef = useRef(null);
  const pushedRef = useRef(false);

  useEffect(() => {
    if (!client || !unit) return undefined;
    let active = true;
    loadAdsense(client).then(() => {
      if (!active || pushedRef.current || !insRef.current) return;
      try {
        (window.adsbygoogle = window.adsbygoogle || []).push({});
        pushedRef.current = true;
      } catch {
        // The slot stays empty so it cannot break the reading layout.
      }
    });
    return () => { active = false; };
  }, [client, unit]);

  if (!client || !unit) return null;

  return (
    <aside
      className={`ad-slot ad-slot--responsive${className ? ` ${className}` : ""}`}
      aria-label="Advertisement"
      data-ad-layout={layoutKey || undefined}
    >
      <span className="ad-slot-label">Advertisement</span>
      <ins
        ref={insRef}
        className="adsbygoogle"
        style={{ display: "block" }}
        data-ad-client={client}
        data-ad-slot={unit}
        data-ad-format={format}
        data-full-width-responsive="true"
      />
    </aside>
  );
}
