import { useEffect, useRef, useState } from "react";
import { getLoginCaptchaConfig } from "../api";
import "./LoginHumanCheck.css";

let turnstileScriptPromise;

function loadTurnstile() {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  if (turnstileScriptPromise) return turnstileScriptPromise;
  turnstileScriptPromise = new Promise((resolve, reject) => {
    const existing = document.querySelector('script[src^="https://challenges.cloudflare.com/turnstile/"]');
    if (existing) {
      existing.addEventListener("load", () => resolve(window.turnstile), { once: true });
      existing.addEventListener("error", reject, { once: true });
      return;
    }
    const script = document.createElement("script");
    script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
    script.async = true;
    script.defer = true;
    script.onload = () => resolve(window.turnstile);
    script.onerror = reject;
    document.head.appendChild(script);
  }).catch((error) => {
    turnstileScriptPromise = null;
    throw error;
  });
  return turnstileScriptPromise;
}

export default function LoginHumanCheck({ visible, onToken, resetSignal = 0 }) {
  const hostRef = useRef(null);
  const widgetIdRef = useRef(null);
  const onTokenRef = useRef(onToken);
  const [siteKey, setSiteKey] = useState("");
  const [message, setMessage] = useState("");
  onTokenRef.current = onToken;

  useEffect(() => {
    if (!visible) return undefined;
    let active = true;
    setMessage("Loading human verification…");
    getLoginCaptchaConfig()
      .then((config) => {
        if (!active) return;
        if (!config?.enabled || !config?.site_key) {
          setMessage("Human verification is not configured yet. Please try again later.");
          return;
        }
        setMessage("");
        setSiteKey(config.site_key);
      })
      .catch(() => {
        if (active) setMessage("Could not load human verification. Please try again shortly.");
      });
    return () => {
      active = false;
    };
  }, [visible]);

  useEffect(() => {
    if (!visible || !siteKey || !hostRef.current) return undefined;
    let active = true;
    let widgetId = null;
    setMessage("Loading human verification…");
    loadTurnstile()
      .then((turnstile) => {
        if (!active || !turnstile || !hostRef.current) return;
        widgetId = turnstile.render(hostRef.current, {
          sitekey: siteKey,
          theme: document.documentElement.dataset.theme === "dark" ? "dark" : "light",
          callback: (token) => {
            onTokenRef.current?.(token || "");
            setMessage("");
          },
          "expired-callback": () => onTokenRef.current?.(""),
          "error-callback": () => {
            onTokenRef.current?.("");
            setMessage("Verification could not load. Check your connection and try again.");
          },
        });
        widgetIdRef.current = widgetId;
        setMessage("");
      })
      .catch(() => {
        if (active) setMessage("Could not load human verification. Check your connection and try again.");
      });
    return () => {
      active = false;
      if (widgetId !== null && window.turnstile) {
        window.turnstile.remove(widgetId);
      }
      if (widgetIdRef.current === widgetId) widgetIdRef.current = null;
      if (hostRef.current) hostRef.current.replaceChildren();
    };
  }, [visible, siteKey, resetSignal]);

  if (!visible) return null;
  return (
    <div className="login-human-check" aria-live="polite">
      <div ref={hostRef} className="login-human-check__widget" />
      {message ? <p className="login-human-check__message">{message}</p> : null}
    </div>
  );
}
