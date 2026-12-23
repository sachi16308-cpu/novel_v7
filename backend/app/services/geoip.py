"""Approximate country detection for cold-start recommendations.

Country detection is only used as a *soft* ranking signal, so failures are
always safe: callers get empty strings and fall back to global trending.

Order of resolution:
1. Explicit user setting (profile region or preference override).
2. Country headers set by a trusted CDN/reverse proxy (Cloudflare, Vercel...).
3. Geo lookup of the client IP (ipinfo when a token is configured, otherwise
   the keyless ipapi.co endpoint), with an in-process TTL cache and negative
   caching so a slow provider cannot slow every request.
"""
from __future__ import annotations

import ipaddress
import json
import time
from urllib.error import URLError
from urllib.request import Request as URLRequest, urlopen

from fastapi import Request

from app.core.config import get_settings

# Common ISO-3166 alpha-2 codes -> display names. Unknown codes fall back to
# the code itself, which still gives the UI a useful "Trending near you" label.
_COUNTRY_NAMES: dict[str, str] = {
    "AE": "United Arab Emirates", "AR": "Argentina", "AT": "Austria",
    "AU": "Australia", "BD": "Bangladesh", "BE": "Belgium", "BG": "Bulgaria",
    "BH": "Bahrain", "BR": "Brazil", "CA": "Canada", "CH": "Switzerland",
    "CL": "Chile", "CN": "China", "CO": "Colombia", "CZ": "Czechia",
    "DE": "Germany", "DK": "Denmark", "DZ": "Algeria", "EG": "Egypt",
    "ES": "Spain", "ET": "Ethiopia", "FI": "Finland", "FR": "France",
    "GB": "United Kingdom", "GH": "Ghana", "GR": "Greece", "HK": "Hong Kong",
    "HU": "Hungary", "ID": "Indonesia", "IE": "Ireland", "IL": "Israel",
    "IN": "India", "IQ": "Iraq", "IR": "Iran", "IT": "Italy",
    "JO": "Jordan", "JP": "Japan", "KE": "Kenya", "KR": "South Korea",
    "KW": "Kuwait", "KZ": "Kazakhstan", "LB": "Lebanon", "LK": "Sri Lanka",
    "MA": "Morocco", "MX": "Mexico", "MY": "Malaysia", "NG": "Nigeria",
    "NL": "Netherlands", "NO": "Norway", "NP": "Nepal", "NZ": "New Zealand",
    "OM": "Oman", "PH": "Philippines", "PK": "Pakistan", "PL": "Poland",
    "PT": "Portugal", "QA": "Qatar", "RO": "Romania", "RS": "Serbia",
    "RU": "Russia", "SA": "Saudi Arabia", "SE": "Sweden", "SG": "Singapore",
    "TH": "Thailand", "TN": "Tunisia", "TR": "Turkey", "TW": "Taiwan",
    "TZ": "Tanzania", "UA": "Ukraine", "UG": "Uganda", "US": "United States",
    "VN": "Vietnam", "ZA": "South Africa", "ZM": "Zambia", "ZW": "Zimbabwe",
}
_NAMES_TO_CODES = {name.casefold(): code for code, name in _COUNTRY_NAMES.items()}

# Non-routable / anonymising header values that must not reach the UI.
_INVALID_CODES = {"", "XX", "T1", "A1", "A2", "O1", "UNKNOWN", "N/A"}

_CACHE: dict[str, tuple[float, str]] = {}
_CACHE_TTL_SECONDS = 6 * 60 * 60
_NEGATIVE_TTL_SECONDS = 10 * 60


def _cache_get(ip: str) -> str | None:
    entry = _CACHE.get(ip)
    if not entry:
        return None
    expires_at, value = entry
    if expires_at <= time.time():
        _CACHE.pop(ip, None)
        return None
    return value


def _cache_set(ip: str, code: str) -> None:
    ttl = _CACHE_TTL_SECONDS if code else _NEGATIVE_TTL_SECONDS
    # Keep the cache bounded; country lookups are low cardinality per process.
    if len(_CACHE) > 5000:
        now = time.time()
        for key in [key for key, (expires, _) in _CACHE.items() if expires <= now]:
            _CACHE.pop(key, None)
        if len(_CACHE) > 5000:
            _CACHE.clear()
    _CACHE[ip] = (time.time() + ttl, code)


def clean_ip(raw: str) -> str:
    """Return a bare, valid public IP address or an empty string."""
    value = str(raw or "").strip()
    if not value:
        return ""
    # X-Real-IP may include a port; IPv6 may be bracketed.
    if value.startswith("["):
        value = value[1:].split("]", 1)[0]
    elif value.count(":") == 1 and "." in value:
        value = value.split(":", 1)[0]
    try:
        parsed = ipaddress.ip_address(value)
    except ValueError:
        return ""
    if parsed.is_private or parsed.is_loopback or parsed.is_reserved or parsed.is_link_local:
        return ""
    return str(parsed)


def client_ip(request: Request) -> str:
    """Best-effort client IP behind a reverse proxy.

    ``CF-Connecting-IP`` and ``X-Real-IP`` are set by the proxy and cannot be
    spoofed by the browser when the proxy is trusted. ``X-Forwarded-For`` is
    only a last resort and its left-most entry is used. Private values (for
    example a LAN address when running locally) are ignored.
    """
    for header in ("cf-connecting-ip", "x-real-ip", "true-client-ip"):
        ip = clean_ip(request.headers.get(header, ""))
        if ip:
            return ip
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        for part in forwarded.split(","):
            ip = clean_ip(part)
            if ip:
                return ip
    if request.client:
        return clean_ip(request.client.host)
    return ""


def normalize_country(value: str) -> tuple[str, str]:
    """Normalize a country code or name to ``(name, code)``."""
    raw = str(value or "").strip()
    if not raw:
        return "", ""
    upper = raw.upper()
    if len(upper) == 2 and upper.isalpha():
        return _COUNTRY_NAMES.get(upper, upper), upper
    code = _NAMES_TO_CODES.get(raw.casefold(), "")
    if code:
        return _COUNTRY_NAMES.get(code, raw), code
    return raw, ""


def country_from_headers(request: Request) -> tuple[str, str]:
    """Read CDN-provided country codes (no network call)."""
    for header in (
        "cf-ipcountry",
        "x-vercel-ip-country",
        "x-country-code",
        "x-geo-country",
        "x-appengine-country",
    ):
        code = str(request.headers.get(header, "")).strip().upper()
        if code and code not in _INVALID_CODES:
            return normalize_country(code)
    return "", ""


def _parse_payload(provider: str, payload: str) -> str:
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        return ""
    if not isinstance(data, dict):
        return ""
    if provider == "ipinfo":
        code = str(data.get("country") or "").strip().upper()
    else:
        code = str(data.get("country_code") or data.get("country") or "").strip().upper()
    return code if code and code not in _INVALID_CODES else ""


def _network_cache_key(ip: str) -> str:
    """Cache one lookup per /24 (IPv4) or /56 (IPv6) instead of per address."""
    try:
        parsed = ipaddress.ip_address(ip)
        prefix = 24 if parsed.version == 4 else 56
        return str(ipaddress.ip_network(f"{ip}/{prefix}", strict=False))
    except ValueError:
        return ip


def _lookup_ip(ip: str) -> str:
    """Resolve a public IP to a country code using the configured provider."""
    if not ip:
        return ""
    cache_key = _network_cache_key(ip)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    settings = get_settings()
    provider = str(getattr(settings, "geolocation_provider", "auto") or "auto").strip().lower()
    if provider in ("none", "off", "disabled", "false"):
        return ""

    timeout = max(0.5, min(3.0, float(getattr(settings, "geolocation_timeout_seconds", 2.0) or 2.0)))
    retries = max(1, min(2, int(getattr(settings, "geolocation_retries", 1) or 1)))
    token = str(getattr(settings, "ipinfo_token", "") or "").strip()

    targets: list[tuple[str, str]] = []
    if token and provider in ("auto", "ipinfo"):
        targets.append(("ipinfo", f"https://ipinfo.io/{ip}/json?token={token}"))
    if provider in ("auto", "ipapi", "ipapi.co"):
        targets.append(("ipapi", f"https://ipapi.co/{ip}/json/"))

    for name, url in targets:
        for _ in range(retries):
            try:
                req = URLRequest(url, headers={"User-Agent": "Wingsaga/1.0", "Accept": "application/json"})
                with urlopen(req, timeout=timeout) as response:
                    body = response.read(4096).decode("utf-8", errors="ignore")
                code = _parse_payload(name, body)
                if code:
                    _cache_set(cache_key, code)
                    return code
            except (URLError, OSError, ValueError, TimeoutError):
                continue

    _cache_set(cache_key, "")
    return ""


def resolve_country(
    request: Request,
    preferred: str = "",
) -> tuple[str, str, str]:
    """Resolve the country for this request.

    Returns ``(name, code, source)`` where source is one of ``preference``,
    ``header``, ``ip`` or ``unknown``.
    """
    name, code = normalize_country(preferred)
    if name or code:
        return name, code, "preference"

    name, code = country_from_headers(request)
    if name or code:
        return name, code, "header"

    code = _lookup_ip(client_ip(request))
    if code:
        name, code = normalize_country(code)
        return name, code, "ip"

    return "", "", "unknown"
