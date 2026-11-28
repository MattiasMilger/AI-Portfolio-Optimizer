"""
finance_engine.py - Market data (yfinance) and Gemini AI integration
for AI Portfolio Optimizer (wizard-based, session-only, no persistence).

Division of labour:
  * yfinance supplies prices, currencies, FX rates and basic fundamentals.
  * Gemini decides WHAT to sell / buy / hold and WHY (structured JSON).
  * Python does all the arithmetic: currency conversion, share-count limits,
    cash-flow balancing and the final SELL -> BUY -> HOLD text.
"""

import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

import yfinance as yf
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel

# Only read the .env in THIS project folder. (A bare load_dotenv() also
# searches parent folders and could silently pick up some other project's key.)
_ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
load_dotenv(dotenv_path=_ENV_PATH)
_GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")

# ---------------------------------------------------------------------------
# Models - the single source of truth for model names
# ---------------------------------------------------------------------------

DEFAULT_MODEL = "gemini-2.5-flash"

# Fallback order used when the preferred model is rate-limited or unavailable.
MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-flash-latest",
]

# Backwards-compatible aliases
AVAILABLE_MODELS = MODELS
_ALL_MODELS = MODELS

# Errors worth retrying on the next model (rate limits, missing model,
# server-side overload / transient failures).
_RETRYABLE_MARKERS = (
    "429", "404", "500", "502", "503", "504",
    "RESOURCE_EXHAUSTED", "UNAVAILABLE", "NOT_FOUND", "INTERNAL",
    "DEADLINE_EXCEEDED", "overloaded",
)

# Simple in-process caches to avoid redundant network calls in a single session
_fx_cache: dict[str, float] = {}
_info_cache: dict[str, dict] = {}
_holdings_cache: dict[str, list[dict]] = {}
_model_choices_cache: list[str] = []

_MAX_WORKERS = 8


def set_api_key(key: str) -> None:
    """Update the in-process API key (call after saving a new key to .env)."""
    global _GEMINI_API_KEY
    _GEMINI_API_KEY = key.strip()


def validate_api_key(key: str) -> tuple[bool, str]:
    """
    Test whether `key` is a working Gemini API key.
    Returns (True, "") on success or (False, error_message) on failure.
    """
    key = key.strip()
    if not key:
        return False, "API key is empty."
    try:
        client = genai.Client(api_key=key)
        # A lightweight call - just list models to confirm auth works.
        models = list(client.models.list())
        if not models:
            return False, "Key accepted but no models were returned - check your project settings."
        return True, ""
    except Exception as exc:
        return False, str(exc)


def _client() -> genai.Client:
    """Return a configured Gemini client.
    v1beta is required for JSON mode (response_schema); newer google-genai
    versions default to v1, which rejects it."""
    return genai.Client(
        api_key=_GEMINI_API_KEY,
        http_options=types.HttpOptions(api_version="v1beta"),
    )


_STRUCTURED_UNSUPPORTED_MARKERS = (
    "JSON mode", "response_schema", "responseSchema",
    "response_mime_type", "responseMimeType",
)


def _generate(client, model: str, contents, structured: dict, **config_kwargs):
    """
    Call generate_content with JSON-mode settings (`structured`). If the API
    rejects JSON mode itself, retry the same model once without it - the
    prompts also describe the JSON shape in plain text, so parsing still works.
    """
    try:
        return client.models.generate_content(
            model=model, contents=contents,
            config=types.GenerateContentConfig(**config_kwargs, **structured),
        )
    except Exception as exc:
        if "400" in str(exc) and any(m in str(exc) for m in _STRUCTURED_UNSUPPORTED_MARKERS):
            return client.models.generate_content(
                model=model, contents=contents,
                config=types.GenerateContentConfig(**config_kwargs) if config_kwargs else None,
            )
        raise


def _is_retryable(err: str) -> bool:
    return any(marker in err for marker in _RETRYABLE_MARKERS)


def _models_to_try(preferred: str) -> list[str]:
    preferred = preferred or DEFAULT_MODEL
    return [preferred] + [m for m in MODELS if m != preferred]


def _fmt_num(value: float) -> str:
    """Format a number cleanly: integer if whole, otherwise strip trailing zeros."""
    if value == int(value):
        return str(int(value))
    return f"{value:.4f}".rstrip("0")


def _money(value: float) -> str:
    return f"{value:,.2f}"


# ---------------------------------------------------------------------------
# Currency helpers
# ---------------------------------------------------------------------------

# Some exchanges quote prices in a minor unit (pence, cents, agorot).
# Keys are matched case-sensitively first ("GBp" is pence, "GBP" is pounds).
_MINOR_UNITS_EXACT = {
    "GBp": "GBP", "GBX": "GBP", "GBx": "GBP",
    "ZAc": "ZAR", "ZAC": "ZAR",
    "ILA": "ILS", "ILa": "ILS",
}


def normalize_currency(code: Optional[str], amount: float) -> tuple[str, float]:
    """
    Convert a (currency, amount) pair quoted in a minor unit into its major
    ISO currency, e.g. ("GBp", 3643) -> ("GBP", 36.43).
    Ordinary ISO codes are upper-cased and returned unchanged.
    """
    code = (code or "").strip()
    if code in _MINOR_UNITS_EXACT:
        return _MINOR_UNITS_EXACT[code], amount / 100.0
    return code.upper(), amount


# ---------------------------------------------------------------------------
# Market data helpers
# ---------------------------------------------------------------------------

def get_fx_rate(from_currency: str, to_currency: str) -> float:
    """
    Return how many `to_currency` units equal one `from_currency` unit.
    Uses yfinance FX tickers (e.g. 'USDSEK=X').
    Falls back to a cached value, then 1.0 if completely unavailable.
    """
    from_currency = from_currency.upper()
    to_currency = to_currency.upper()
    if from_currency == to_currency:
        return 1.0

    key = f"{from_currency}{to_currency}"
    symbol = f"{key}=X"

    try:
        hist = yf.Ticker(symbol).history(period="5d")
        if not hist.empty:
            rate = float(hist["Close"].iloc[-1])
            _fx_cache[key] = rate
            return rate
    except Exception:
        pass

    # Fallback: try inverse and invert
    inv_key = f"{to_currency}{from_currency}"
    inv_symbol = f"{inv_key}=X"
    try:
        hist = yf.Ticker(inv_symbol).history(period="5d")
        if not hist.empty:
            inv_rate = float(hist["Close"].iloc[-1])
            if inv_rate != 0:
                rate = 1.0 / inv_rate
                _fx_cache[key] = rate
                return rate
    except Exception:
        pass

    return _fx_cache.get(key, 1.0)


def _fetch_fx_rates(pairs: set[tuple[str, str]]) -> dict[tuple[str, str], float]:
    """Fetch several FX rates in parallel."""
    pairs = {(a, b) for a, b in pairs if a and b and a != b}
    if not pairs:
        return {}
    ordered = sorted(pairs)
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as ex:
        rates = list(ex.map(lambda p: get_fx_rate(*p), ordered))
    return dict(zip(ordered, rates))


def _get_info(ticker: str, t_obj: Optional[yf.Ticker] = None) -> dict:
    """Return a cached subset of yfinance's .info for `ticker` ({} on failure)."""
    if ticker in _info_cache:
        return _info_cache[ticker]
    subset: dict = {}
    try:
        info = (t_obj or yf.Ticker(ticker)).info or {}
        subset = {
            "name": info.get("shortName") or info.get("longName") or ticker,
            "currency": info.get("currency") or "",
            "quote_type": (info.get("quoteType") or "").upper(),
            "sector": info.get("sector") or "",
            "industry": info.get("industry") or "",
            "country": info.get("country") or "",
            "trailing_pe": info.get("trailingPE"),
            "dividend_yield": info.get("dividendYield"),
            "week52_low": info.get("fiftyTwoWeekLow"),
            "week52_high": info.get("fiftyTwoWeekHigh"),
            "fallback_price": next(
                (info[f] for f in ("currentPrice", "regularMarketPrice", "navPrice", "previousClose")
                 if info.get(f)),
                None,
            ),
        }
    except Exception:
        subset = {}
    _info_cache[ticker] = subset
    return subset


def _fetch_ticker_data(ticker: str) -> dict:
    """
    Fetch everything needed for one ticker: latest price (in the currency the
    ticker is QUOTED in, which may differ from the currency the investor paid
    in), plus name, type and fundamentals.
    """
    t_obj = yf.Ticker(ticker)
    price: Optional[float] = None
    try:
        hist = t_obj.history(period="5d")
        if not hist.empty:
            price = float(hist["Close"].iloc[-1])
    except Exception:
        price = None

    info = _get_info(ticker, t_obj)
    if price is None and info.get("fallback_price"):
        try:
            price = float(info["fallback_price"])
        except (TypeError, ValueError):
            price = None

    top_holdings: list[dict] = []
    if info.get("quote_type") in ("ETF", "MUTUALFUND"):
        top_holdings = get_fund_top_holdings(ticker, t_obj=t_obj)

    return {"price": price, "info": info, "top_holdings": top_holdings}


def get_current_price(ticker: str) -> Optional[float]:
    """
    Fetch the latest closing price for a ticker via yfinance (in the ticker's
    quote currency, as reported by yfinance). Returns None when unavailable.
    """
    return _fetch_ticker_data(ticker)["price"]


def get_fund_top_holdings(ticker: str, t_obj: Optional[yf.Ticker] = None, limit: int = 10) -> list[dict]:
    """
    Return the top underlying holdings for an ETF or mutual fund ticker via yfinance.
    Each item is {"symbol": str, "name": str, "weight_pct": float}.
    Returns [] for ordinary equities or when the data isn't available -
    yfinance only exposes this for fund-type instruments (ETFs / mutual funds).
    Plain equity "holding companies" (e.g. Investor AB, Berkshire Hathaway) are
    NOT covered here; those are handled via the AI's own knowledge in the prompt.
    """
    if ticker in _holdings_cache:
        return _holdings_cache[ticker]

    result: list[dict] = []
    try:
        t = t_obj or yf.Ticker(ticker)
        funds_data = getattr(t, "funds_data", None)
        if funds_data is not None:
            df = getattr(funds_data, "top_holdings", None)
            if df is not None and not df.empty:
                for symbol, row in df.head(limit).iterrows():
                    name = row.get("Name", symbol) if hasattr(row, "get") else symbol
                    weight = row.get("Holding Percent", None) if hasattr(row, "get") else None
                    result.append(
                        {
                            "symbol": str(symbol),
                            "name": str(name),
                            "weight_pct": round(float(weight) * 100, 2) if weight is not None else None,
                        }
                    )
    except Exception:
        result = []

    _holdings_cache[ticker] = result
    return result


# ---------------------------------------------------------------------------
# Portfolio enrichment
# ---------------------------------------------------------------------------

def compute_position(
    pos: dict, ticker_data: dict, base_currency: str,
    fx_rates: dict[tuple[str, str], float],
) -> dict:
    """
    Pure calculation for one position (no network).
    - Cost basis is converted from the currency the investor paid in.
    - The live price is converted from the currency the ticker is quoted in.
    Both use today's FX rate (historical FX at purchase time is not available).
    """
    base = base_currency.upper()
    info = ticker_data.get("info") or {}
    quantity = pos["quantity"]

    orig_iso, avg_major = normalize_currency(pos["original_currency"], pos["avg_buy_price"])
    fx_orig = 1.0 if orig_iso == base else fx_rates.get((orig_iso, base), 1.0)

    raw_price = ticker_data.get("price")
    fetch_ok = raw_price is not None
    if fetch_ok:
        # If yfinance didn't report a quote currency, assume the paid currency.
        price_iso, price_major = normalize_currency(
            info.get("currency") or pos["original_currency"], raw_price
        )
        fx_price = 1.0 if price_iso == base else fx_rates.get((price_iso, base), 1.0)
    else:
        # No live price: fall back to the purchase price (P/L shows as 0).
        price_iso, price_major, fx_price = orig_iso, avg_major, fx_orig

    current_price_base = price_major * fx_price
    avg_buy_price_base = avg_major * fx_orig
    current_value_base = current_price_base * quantity
    cost_basis_base = avg_buy_price_base * quantity
    pl_abs = current_value_base - cost_basis_base
    pl_pct = (pl_abs / cost_basis_base) * 100.0 if cost_basis_base > 0 else 0.0

    def _major(v):
        if v is None:
            return None
        try:
            return normalize_currency(info.get("currency") or price_iso, float(v))[1]
        except (TypeError, ValueError):
            return None

    return {
        **pos,
        "company_name": info.get("name") or pos["ticker"],
        "current_price": price_major,          # in price_currency
        "price_currency": price_iso,
        "current_price_base": current_price_base,
        "avg_buy_price_base": avg_buy_price_base,
        "current_value_base": current_value_base,
        "cost_basis_base": cost_basis_base,
        "pl_abs": pl_abs,
        "pl_pct": pl_pct,
        "fx_rate": fx_price,
        "fetch_ok": fetch_ok,
        "quote_type": info.get("quote_type", ""),
        "sector": info.get("sector", ""),
        "industry": info.get("industry", ""),
        "country": info.get("country", ""),
        "trailing_pe": info.get("trailing_pe"),
        "dividend_yield": info.get("dividend_yield"),
        "week52_low": _major(info.get("week52_low")),
        "week52_high": _major(info.get("week52_high")),
        "top_holdings": ticker_data.get("top_holdings") or [],
    }


def _fetch_many(tickers: list[str]) -> dict[str, dict]:
    unique = list(dict.fromkeys(tickers))
    if not unique:
        return {}
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as ex:
        results = list(ex.map(_fetch_ticker_data, unique))
    return dict(zip(unique, results))


def enrich_portfolio(portfolio: list[dict], base_currency: str) -> list[dict]:
    """
    Add live price data and P/L calculations (all amounts in base_currency)
    to each position dict.
    Each position dict should have: ticker, quantity, avg_buy_price, original_currency.
    Network calls run in parallel.
    """
    base = base_currency.upper()
    data = _fetch_many([p["ticker"] for p in portfolio])

    pairs: set[tuple[str, str]] = set()
    for pos in portfolio:
        td = data[pos["ticker"]]
        pairs.add((normalize_currency(pos["original_currency"], 0)[0], base))
        quote = (td.get("info") or {}).get("currency") or pos["original_currency"]
        pairs.add((normalize_currency(quote, 0)[0], base))
    fx_rates = _fetch_fx_rates(pairs)

    return [compute_position(pos, data[pos["ticker"]], base, fx_rates) for pos in portfolio]


def quote_new_tickers(tickers: list[str], base_currency: str) -> dict[str, Optional[dict]]:
    """
    Look up tickers that are not currently held (AI suggestions).
    Returns {ticker: {"price_base", "company_name", "sector", "country"} or None}.
    """
    base = base_currency.upper()
    data = _fetch_many(tickers)
    pairs = set()
    for td in data.values():
        if td["price"] is not None and td["info"].get("currency"):
            pairs.add((normalize_currency(td["info"]["currency"], 0)[0], base))
    fx_rates = _fetch_fx_rates(pairs)

    out: dict[str, Optional[dict]] = {}
    for t, td in data.items():
        info = td["info"]
        if td["price"] is None or not info.get("currency"):
            out[t] = None
            continue
        iso, major = normalize_currency(info["currency"], td["price"])
        fx = 1.0 if iso == base else fx_rates.get((iso, base), 1.0)
        out[t] = {
            "price_base": major * fx,
            "company_name": info.get("name") or t,
            "sector": info.get("sector", ""),
            "country": info.get("country", ""),
            "quote_type": info.get("quote_type", ""),
        }
    return out


# ---------------------------------------------------------------------------
# Allocation helpers (sector / country / currency breakdowns)
# ---------------------------------------------------------------------------

def _is_fund(quote_type: str) -> bool:
    return (quote_type or "").upper() in ("ETF", "MUTUALFUND")


def _sector_label(p: dict) -> str:
    return p.get("sector") or ("Fund / ETF" if _is_fund(p.get("quote_type", "")) else "Unknown")


def _country_label(p: dict) -> str:
    return p.get("country") or ("Diversified (fund)" if _is_fund(p.get("quote_type", "")) else "Unknown")


def _currency_label(p: dict) -> str:
    return p.get("price_currency") or "Unknown"


ALLOCATION_DIMENSIONS: list[tuple[str, Callable[[dict], str]]] = [
    ("SECTOR", _sector_label),
    ("COUNTRY", _country_label),
    ("CURRENCY", _currency_label),
]


def allocation_breakdown(items: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """[(label, value), ...] -> [(label, pct), ...] sorted by pct descending."""
    totals: dict[str, float] = {}
    for label, value in items:
        totals[label] = totals.get(label, 0.0) + max(value, 0.0)
    grand = sum(totals.values())
    if grand <= 0:
        return []
    return sorted(((k, v / grand * 100.0) for k, v in totals.items()),
                  key=lambda kv: (-kv[1], kv[0]))


def _bar(pct: float, width: int = 20) -> str:
    return "█" * max(0, round(pct / 100.0 * width))


def build_portfolio_snapshot(enriched_portfolio: list[dict], base_currency: str) -> str:
    """Human-readable holdings + allocation summary (shown before the AI answers)."""
    if not enriched_portfolio:
        return "PORTFOLIO SNAPSHOT\n------------------\n(No current holdings - fresh start)"

    total = sum(p["current_value_base"] for p in enriched_portfolio)
    total_pl = sum(p["pl_abs"] for p in enriched_portfolio)
    tw = max(14, max(len(p["ticker"]) for p in enriched_portfolio) + 2)
    lines = [
        "PORTFOLIO SNAPSHOT",
        "------------------",
        f"{'Ticker':<{tw}}{'Value (' + base_currency + ')':>18}{'Weight':>9}{'P/L':>10}",
    ]
    for p in sorted(enriched_portfolio, key=lambda x: -x["current_value_base"]):
        weight = p["current_value_base"] / total * 100 if total > 0 else 0
        stale = "  [no live price]" if not p.get("fetch_ok") else ""
        lines.append(
            f"{p['ticker']:<{tw}}{_money(p['current_value_base']):>18}"
            f"{weight:>8.1f}%{p['pl_pct']:>+9.1f}%{stale}"
        )
    lines.append(f"{'TOTAL':<{tw}}{_money(total):>18}{'':>9}{total_pl:>+10,.0f}")

    for title, fn in ALLOCATION_DIMENSIONS:
        rows = allocation_breakdown([(fn(p), p["current_value_base"]) for p in enriched_portfolio])
        lines.append("")
        lines.append(f"BY {title}")
        for label, pct in rows:
            lines.append(f"  {label[:24]:<24}{pct:>6.1f}%  {_bar(pct)}")

    lines.append("")
    lines.append(
        "Note: cost basis is converted at today's FX rate, so P/L excludes past currency moves."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Gemini model discovery
# ---------------------------------------------------------------------------

def list_available_models() -> str:
    """Return a human-readable list of Gemini models available for this API key."""
    if not _GEMINI_API_KEY:
        return "  GEMINI_API_KEY not set."
    try:
        client = _client()
        models = [
            m for m in client.models.list()
            if m.supported_actions and "generateContent" in m.supported_actions
        ]
        if not models:
            return "No models supporting generateContent found for this API key."
        lines = ["Models available on your API key:\n"]
        for m in sorted(models, key=lambda x: x.name):
            lines.append(f"  • {m.name.replace('models/', '')}")
        return "\n".join(lines)
    except Exception as exc:
        return f"  Could not list models: {exc}"


_NON_TEXT_MODEL_MARKERS = ("embedding", "tts", "image", "audio", "live", "native", "vision", "aqa")


def list_model_choices() -> list[str]:
    """
    Return model names for the model picker: the known-good MODELS first,
    followed by any other text-capable Gemini models on this API key.
    Falls back to MODELS when the API can't be reached.
    """
    global _model_choices_cache
    if _model_choices_cache:
        return _model_choices_cache
    if not _GEMINI_API_KEY:
        return list(MODELS)
    try:
        extra = []
        for m in _client().models.list():
            name = (m.name or "").replace("models/", "")
            if not name.startswith("gemini"):
                continue
            if not (m.supported_actions and "generateContent" in m.supported_actions):
                continue
            if any(marker in name for marker in _NON_TEXT_MODEL_MARKERS):
                continue
            if name not in MODELS:
                extra.append(name)
        _model_choices_cache = list(MODELS) + sorted(set(extra))
        return _model_choices_cache
    except Exception:
        return list(MODELS)


# ---------------------------------------------------------------------------
# Portfolio image scanner
# ---------------------------------------------------------------------------

class _ScannedPosition(BaseModel):
    ticker: Optional[str] = None
    quantity: Optional[float] = None
    avg_buy_price: Optional[float] = None
    original_currency: Optional[str] = None


def scan_portfolio_image(
    image_path: str, model_name: str = DEFAULT_MODEL
) -> tuple[list[dict], str]:
    """
    Send a portfolio screenshot to Gemini and extract positions as structured data.
    Returns (positions, raw_text). positions is a list of dicts with keys:
      ticker, quantity, avg_buy_price, original_currency
    Fields the model could not read are None (the UI flags them for review).
    On failure positions is [] and raw_text contains the error/explanation.
    """
    if not _GEMINI_API_KEY:
        return [], "  GEMINI_API_KEY not set."

    try:
        import PIL.Image
        img = PIL.Image.open(image_path)
    except Exception as exc:
        return [], f"  Could not open image: {exc}"

    prompt = (
        "Extract every stock / ETF / fund position visible in this portfolio screenshot. "
        "Return ONLY a valid JSON array - no markdown, no explanation. "
        "Each element must have exactly these keys:\n"
        '  "ticker"        : string  - the full yfinance ticker including exchange suffix (see rules below)\n'
        '  "quantity"      : number  - shares / units held\n'
        '  "avg_buy_price" : number  - average purchase price\n'
        '  "original_currency" : string  - 3-letter currency code (e.g. "USD", "SEK")\n'
        "Use null for any field you cannot determine with confidence.\n\n"
        "CRITICAL - ticker exchange suffix rules (yfinance format):\n"
        "First, identify the market/exchange from the screenshot context (currency, broker name, flag, country label).\n"
        "Then append the correct suffix:\n"
        "  Sweden (SEK, Nasdaq Stockholm) → .ST   e.g. LUG → LUG.ST, ERIC-B → ERIC-B.ST\n"
        "  Norway (NOK, Oslo Børs)        → .OL   e.g. EQNR → EQNR.OL\n"
        "  Denmark (DKK, Nasdaq CPH)      → .CO   e.g. NOVO-B → NOVO-B.CO\n"
        "  Finland (EUR, Nasdaq Helsinki) → .HE\n"
        "  Germany (XETRA)                → .DE   e.g. SAP → SAP.DE\n"
        "  UK (LSE, GBP)                  → .L    e.g. SHEL → SHEL.L\n"
        "  France (Euronext Paris)        → .PA\n"
        "  Netherlands (Euronext AMS)     → .AS\n"
        "  Canada (TSX)                   → .TO\n"
        "  Australia (ASX)                → .AX\n"
        "  Hong Kong (HKEX)               → .HK\n"
        "  Japan (TSE)                    → .T\n"
        "  USA (NYSE / Nasdaq)            → no suffix  e.g. AAPL, MSFT, TSLA\n"
        "If the screenshot mixes markets, infer per-position from its currency or any visible exchange label.\n"
        "If truly uncertain, use no suffix but prefer making an educated guess over returning a bare symbol.\n"
        "If a price is shown in pence (GBX / GBp), report original_currency as \"GBX\"."
    )

    client = _client()
    errors: list[str] = []
    for m in _models_to_try(model_name):
        text = ""
        try:
            response = _generate(
                client, m, [prompt, img],
                structured={"response_mime_type": "application/json",
                            "response_schema": list[_ScannedPosition]},
            )
            text = (response.text or "").strip()

            fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
            if fence:
                text = fence.group(1).strip()

            positions = json.loads(text)
            if not isinstance(positions, list):
                errors.append(f"{m}: response was not a JSON array")
                continue

            # Normalise: rename "currency" key → "original_currency" if needed
            valid = []
            for p in positions:
                if not isinstance(p, dict) or not p.get("ticker"):
                    continue
                if "currency" in p and "original_currency" not in p:
                    p["original_currency"] = p.pop("currency")
                valid.append(p)
            return valid, response.text

        except json.JSONDecodeError as exc:
            # Malformed output from this model - try the next one.
            errors.append(f"{m}: could not parse JSON ({exc}). Raw: {text[:200]}")
            continue
        except Exception as exc:
            err = str(exc)
            if _is_retryable(err):
                errors.append(f"{m}: {err}")
                continue
            return [], f"  Scan error: {exc}"

    last = errors[-1] if errors else "unknown error"
    return [], f"  Scan failed on all models. Last error: {last}"


# ---------------------------------------------------------------------------
# Situation report (the data the AI reasons over)
# ---------------------------------------------------------------------------

def _fundamentals_text(p: dict) -> str:
    parts = []
    if p.get("sector"):
        parts.append(f"sector={p['sector']}")
    if p.get("country"):
        parts.append(f"country={p['country']}")
    if p.get("trailing_pe"):
        try:
            parts.append(f"P/E={float(p['trailing_pe']):.1f}")
        except (TypeError, ValueError):
            pass
    if p.get("dividend_yield"):
        try:
            parts.append(f"div_yield={float(p['dividend_yield']):.2f}%")
        except (TypeError, ValueError):
            pass
    if p.get("week52_low") is not None and p.get("week52_high") is not None:
        parts.append(
            f"52w_range={_fmt_num(round(p['week52_low'], 4))}-"
            f"{_fmt_num(round(p['week52_high'], 4))} {p.get('price_currency', '')}"
        )
    return "  ".join(parts)


def build_situation_report(
    enriched_portfolio: list[dict],
    industries: str,
    budget: float,
    base_currency: str,
    countries: str = "",
    asset_types: str = "",
    risk_profile: str = "Moderate",
    extra_instructions: str = "",
) -> str:
    """Build the text situation report from enriched portfolio data."""
    allocation_text = ""
    if enriched_portfolio:
        holdings_lines = []
        for p in enriched_portfolio:
            stale = " [STALE - no live price]" if not p.get("fetch_ok") else ""
            company = p.get("company_name") or p["ticker"]
            quote_type = p.get("quote_type") or ""
            type_tag = f" [{quote_type}]" if quote_type in ("ETF", "MUTUALFUND") else ""
            holdings_lines.append(
                f"  • {company} ({p['ticker']}){type_tag}  "
                f"qty={_fmt_num(p['quantity'])}  "
                f"avg_cost={_fmt_num(p['avg_buy_price'])} {p['original_currency']}  "
                f"price={_fmt_num(round(p['current_price_base'], 4))} {base_currency}  "
                f"value={p['current_value_base']:.2f} {base_currency}  "
                f"P/L={p['pl_pct']:+.2f}% ({p['pl_abs']:+.2f} {base_currency})"
                f"{stale}"
            )
            fundamentals = _fundamentals_text(p)
            if fundamentals:
                holdings_lines.append(f"      ↳ {fundamentals}")
            top_holdings = p.get("top_holdings") or []
            if top_holdings:
                parts = []
                for h in top_holdings:
                    pct = f" {h['weight_pct']:.1f}%" if h.get("weight_pct") is not None else ""
                    parts.append(f"{h['name']} ({h['symbol']}){pct}")
                holdings_lines.append(
                    "      ↳ Top underlying holdings: " + ", ".join(parts)
                )
        holdings_text = "\n".join(holdings_lines)
        total_value = sum(p["current_value_base"] for p in enriched_portfolio)
        total_pl = sum(p["pl_abs"] for p in enriched_portfolio)
        num_positions = len(enriched_portfolio)

        alloc_lines = []
        for title, fn in ALLOCATION_DIMENSIONS:
            rows = allocation_breakdown([(fn(p), p["current_value_base"]) for p in enriched_portfolio])
            alloc_lines.append(
                f"  By {title.lower():<9}: " + ", ".join(f"{k} {v:.1f}%" for k, v in rows)
            )
        allocation_text = "\nCURRENT ALLOCATION:\n" + "\n".join(alloc_lines) + "\n"
    else:
        holdings_text = "  (No current holdings - fresh start)"
        total_value = 0.0
        total_pl = 0.0
        num_positions = 0

    budget_text = (
        f"  Additional cash budget: {budget:,.2f} {base_currency} (available for new purchases)"
        if budget > 0
        else "  Additional cash budget: none (rebalance within existing holdings only)"
    )

    extra_text = (
        f"\nINVESTOR'S ADDITIONAL INSTRUCTIONS:\n  {extra_instructions.strip()}\n"
        if extra_instructions and extra_instructions.strip()
        else ""
    )

    return f"""
PORTFOLIO SNAPSHOT
==================
Risk Profile      : {risk_profile}
Target Industries : {industries or 'No preference'}
Target Countries  : {countries or 'No preference'}
Asset Types       : {asset_types or 'No preference'}
Base Currency     : {base_currency}

CURRENT HOLDINGS ({num_positions} position(s)):
{holdings_text}
{allocation_text}
SUMMARY:
  Total Portfolio Value : {total_value:,.2f} {base_currency}
  Total Unrealised P/L  : {total_pl:+,.2f} {base_currency}

BUDGET:
{budget_text}
{extra_text}""".strip()


# ---------------------------------------------------------------------------
# Structured recommendation: the AI decides, Python calculates
# ---------------------------------------------------------------------------

class _AIAction(BaseModel):
    action: str                         # "SELL" or "BUY"
    ticker: str
    company_name: str
    shares: float
    reason: str
    est_price: Optional[float] = None   # per share in base currency (new tickers only)


class _AIPlan(BaseModel):
    actions: list[_AIAction]
    rationale: str


def build_plan(
    raw_actions: list[dict],
    enriched_portfolio: list[dict],
    budget: float,
    allow_new: bool,
    new_quotes: dict[str, Optional[dict]],
) -> dict:
    """
    Turn the AI's proposed actions into a validated, internally consistent plan.
    Pure function (no network) - all prices come from enriched_portfolio / new_quotes.

    Enforces:
      * only SELL / BUY, whole share counts > 0
      * SELL only held tickers, never more than held
      * no BUY of a ticker that is also being SOLD
      * BUY of non-held tickers only when allow_new is True
      * total BUY cost <= SELL proceeds + budget (BUYs are trimmed if needed)
    Returns {"sells", "buys", "holds", "proceeds", "budget", "available",
             "buy_cost", "net", "notes"}.
    """
    held = {p["ticker"].upper(): p for p in enriched_portfolio}
    notes: list[str] = []

    merged: dict[tuple[str, str], dict] = {}
    for a in raw_actions:
        action = str(a.get("action", "")).strip().upper()
        ticker = str(a.get("ticker", "")).strip().upper()
        if action not in ("SELL", "BUY") or not ticker:
            continue
        try:
            shares = int(round(float(a.get("shares") or 0)))
        except (TypeError, ValueError):
            shares = 0
        if shares <= 0:
            continue
        key = (action, ticker)
        if key in merged:
            merged[key]["shares"] += shares
        else:
            merged[key] = {**a, "action": action, "ticker": ticker, "shares": shares}

    sells, buys = [], []
    sold_tickers = {t for (act, t) in merged if act == "SELL"}

    for (action, ticker), a in merged.items():
        reason = str(a.get("reason", "")).strip()
        if action == "SELL":
            pos = held.get(ticker)
            if not pos:
                notes.append(f"Ignored SELL of {ticker}: not in your holdings.")
                continue
            shares = a["shares"]
            if shares > pos["quantity"]:
                capped = pos["quantity"]
                notes.append(
                    f"SELL of {ticker} capped at your {_fmt_num(capped)} held share(s) "
                    f"(AI suggested {shares})."
                )
                shares = capped
            price = pos["current_price_base"]
            sells.append({
                "ticker": ticker, "name": pos.get("company_name") or ticker,
                "shares": shares, "price": price, "total": shares * price,
                "reason": reason, "estimate": False,
            })
        else:
            if ticker in sold_tickers:
                notes.append(f"Ignored BUY of {ticker}: it is also being sold.")
                continue
            pos = held.get(ticker)
            if pos:
                price, name, estimate = pos["current_price_base"], pos.get("company_name") or ticker, False
            else:
                if not allow_new:
                    notes.append(f"Ignored BUY of {ticker}: new assets were not requested.")
                    continue
                q = new_quotes.get(ticker)
                if q:
                    price, name, estimate = q["price_base"], q.get("company_name") or ticker, False
                elif a.get("est_price"):
                    price = float(a["est_price"])
                    name = str(a.get("company_name") or ticker)
                    estimate = True
                    notes.append(
                        f"No live price found for {ticker}; using the AI's estimate. "
                        "Check the ticker and price before buying."
                    )
                else:
                    notes.append(f"Ignored BUY of {ticker}: no price could be found.")
                    continue
            if price <= 0:
                notes.append(f"Ignored BUY of {ticker}: invalid price.")
                continue
            buys.append({
                "ticker": ticker, "name": name, "shares": a["shares"], "price": price,
                "total": a["shares"] * price, "reason": reason, "estimate": estimate,
            })

    proceeds = sum(s["total"] for s in sells)
    available = proceeds + max(budget, 0.0)
    buy_cost = sum(b["total"] for b in buys)

    # Trim BUYs (last first) if the AI overspent.
    if buy_cost > available + 1e-9:
        excess = buy_cost - available
        for b in reversed(buys):
            if excess <= 1e-9:
                break
            cut = min(b["shares"], math.ceil(excess / b["price"] - 1e-9))
            if cut > 0:
                old = b["shares"]
                b["shares"] -= cut
                b["total"] = b["shares"] * b["price"]
                excess -= cut * b["price"]
                notes.append(
                    f"BUY of {b['ticker']} reduced from {old} to {b['shares']} share(s) "
                    "so total cost stays within available cash."
                )
        buys = [b for b in buys if b["shares"] > 0]
        buy_cost = sum(b["total"] for b in buys)

    holds = [
        {"ticker": p["ticker"].upper(), "name": p.get("company_name") or p["ticker"]}
        for p in enriched_portfolio if p["ticker"].upper() not in sold_tickers
    ]

    return {
        "sells": sells, "buys": buys, "holds": holds,
        "proceeds": proceeds, "budget": max(budget, 0.0), "available": available,
        "buy_cost": buy_cost, "net": available - buy_cost, "notes": notes,
    }


def render_plan(plan: dict, rationale: str, base_currency: str) -> str:
    """Render a validated plan in the app's SELL -> BUY -> HOLD text format."""
    c = base_currency
    lines = ["MY RECOMMENDATION", "-----------------"]
    for s in plan["sells"]:
        lines.append(
            f"Sell {_fmt_num(s['shares'])} share(s) of {s['name']} ({s['ticker']}) "
            f"@ {_money(s['price'])} {c}/share = {_money(s['total'])} {c} proceeds - {s['reason']}"
        )
    for b in plan["buys"]:
        approx = "~" if b["estimate"] else ""
        est_tag = " (AI price estimate)" if b["estimate"] else ""
        lines.append(
            f"Buy {_fmt_num(b['shares'])} share(s) of {b['name']} ({b['ticker']}) "
            f"@ {approx}{_money(b['price'])} {c}/share = {approx}{_money(b['total'])} {c} cost"
            f"{est_tag} - {b['reason']}"
        )
    for h in plan["holds"]:
        lines.append(f"Hold {h['name']} ({h['ticker']})")
    if not (plan["sells"] or plan["buys"] or plan["holds"]):
        lines.append("(No actions)")

    lines += [
        "",
        "CASH FLOW SUMMARY",
        "-----------------",
        f"Sell proceeds    : +{_money(plan['proceeds'])} {c}",
        f"Additional budget: +{_money(plan['budget'])} {c}",
        f"Total available  : +{_money(plan['available'])} {c}",
        f"Total buy cost   : -{_money(plan['buy_cost'])} {c}",
        f"Net remaining    :  {_money(plan['net'])} {c}",
        "",
        rationale.strip(),
    ]
    if plan["notes"]:
        lines += ["", "ADJUSTMENTS MADE BY THE APP"]
        lines += [f"  • {n}" for n in plan["notes"]]
    return "\n".join(lines)


_TRADE_RE = re.compile(
    r"^(Sell|Buy) (.+? (?:proceeds|cost(?: \(AI price estimate\))?))(?: - (.*))?$"
)


def extract_trades(text: str) -> Optional[dict]:
    """
    Pull the actionable lines out of a rendered recommendation (render_plan format):
    {"sells": [str], "buys": [str], "holds": [str], "net": str}.
    Reasons are left out (they stay in the full text). Returns None if the
    text isn't a recommendation (e.g. an error message).
    """
    sells, buys, holds, net = [], [], [], ""
    in_rec = False
    for line in text.splitlines():
        line = line.strip()
        if line == "MY RECOMMENDATION":
            in_rec = True
            continue
        if line.startswith("Net remaining"):
            net = line.split(":", 1)[1].strip()
            continue
        if not in_rec:
            continue
        if line == "CASH FLOW SUMMARY":
            in_rec = False
            continue
        m = _TRADE_RE.match(line)
        if m:
            (sells if m.group(1) == "Sell" else buys).append(m.group(2))
        elif line.startswith("Hold "):
            holds.append(line[5:])
    if not (sells or buys or holds or net):
        return None
    return {"sells": sells, "buys": buys, "holds": holds, "net": net}


def render_allocation_change(
    enriched_portfolio: list[dict], plan: dict, new_quotes: dict[str, Optional[dict]],
) -> str:
    """Before/after allocation table by sector and country."""
    # Build "after" positions as (ticker -> value, meta)
    after: dict[str, dict] = {
        p["ticker"].upper(): {"value": p["current_value_base"], "meta": p}
        for p in enriched_portfolio
    }
    for s in plan["sells"]:
        after[s["ticker"]]["value"] -= s["total"]
    for b in plan["buys"]:
        if b["ticker"] in after:
            after[b["ticker"]]["value"] += b["total"]
        else:
            q = new_quotes.get(b["ticker"]) or {}
            after[b["ticker"]] = {
                "value": b["total"],
                "meta": {"sector": q.get("sector", ""), "country": q.get("country", ""),
                         "quote_type": q.get("quote_type", "")},
            }

    if not plan["sells"] and not plan["buys"]:
        return ""

    lines = ["ALLOCATION BEFORE → AFTER TRADES"]
    for title, fn in ALLOCATION_DIMENSIONS[:2]:  # sector, country
        before = dict(allocation_breakdown(
            [(fn(p), p["current_value_base"]) for p in enriched_portfolio]))
        aft = dict(allocation_breakdown([(fn(v["meta"]), v["value"]) for v in after.values()]))
        labels = sorted(set(before) | set(aft), key=lambda k: -max(before.get(k, 0), aft.get(k, 0)))
        lines.append(f"  {'By ' + title.lower():<26}{'Now':>8}{'After':>9}")
        for k in labels:
            lines.append(f"  {k[:24]:<26}{before.get(k, 0):>7.1f}%{aft.get(k, 0):>8.1f}%")
    return "\n".join(lines)


def _parse_plan(response) -> _AIPlan:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, _AIPlan):
        return parsed
    text = (response.text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    return _AIPlan.model_validate_json(text)


def get_optimizer_recommendation(
    enriched_portfolio: list[dict],
    industries: str,
    budget: float,
    base_currency: str,
    countries: str = "",
    asset_types: str = "",
    risk_profile: str = "Moderate",
    rec_new_stocks: bool = False,
    preferred_model: str = DEFAULT_MODEL,
    extra_instructions: str = "",
) -> str:
    """
    Build a portfolio situation report and send it to Gemini for analysis.
    Gemini returns structured actions; Python prices, validates and renders them.
    Returns the final recommendation text (or an error string).

    Parameters
    ----------
    enriched_portfolio : output of enrich_portfolio()
    industries         : user-supplied target industries string
    budget             : additional cash budget available for new positions
    base_currency      : 3-letter code, e.g. "SEK"
    risk_profile       : "Conservative", "Moderate", or "Aggressive"
    rec_new_stocks     : if True, ask the model to suggest new tickers too
    preferred_model    : Gemini model name to try first
    extra_instructions : optional free-text instructions from the investor
    """
    if not _GEMINI_API_KEY:
        return (
            "  GEMINI_API_KEY not found.\n\n"
            "Create a .env file in the project folder with:\n"
            "    GEMINI_API_KEY=your_key_here\n\n"
            "Get a free key at https://aistudio.google.com/app/apikey"
        )

    # --- Build situation report -------------------------------------------
    num_positions = len(enriched_portfolio)
    allow_new = rec_new_stocks or num_positions == 0
    situation_report = build_situation_report(
        enriched_portfolio=enriched_portfolio,
        industries=industries,
        budget=budget,
        base_currency=base_currency,
        countries=countries,
        asset_types=asset_types,
        risk_profile=risk_profile,
        extra_instructions=extra_instructions,
    )

    asset_types_clause = (
        f"Preferred asset types are: {asset_types}. Respect this when choosing what to buy or suggest - "
        "only recommend other asset types if no suitable match exists. "
        if asset_types else ""
    )
    new_stocks_section = (
        f"Also suggest 2-3 NEW assets not currently held that fit the target industries{' and preferred asset types' if asset_types else ''}. "
        "Each suggestion is a BUY action with a specific whole number of shares that can be purchased within the stated budget, "
        "plus a yfinance ticker (with exchange suffix) and one-line rationale. "
        if rec_new_stocks and num_positions > 0
        else (
            f"The portfolio is empty - suggest 3-5 starter assets that fit the target industries{' and preferred asset types' if asset_types else ''}. "
            "Each suggestion is a BUY action with a specific whole number of shares that can be purchased within the stated budget, "
            "plus a yfinance ticker (with exchange suffix) and one-line rationale. "
            if num_positions == 0
            else ""
        )
    )

    countries_clause = (
        f"Prefer assets listed or headquartered in: {countries}. "
        if countries else ""
    )
    diversification_clause = (
        "DIVERSIFICATION LOOK-THROUGH: Some holdings are themselves diversified vehicles rather than "
        "single-company bets - investment/holding companies (e.g. Investor AB, Industrivarden, Kinnevik, "
        "Berkshire Hathaway) and funds/ETFs. For positions tagged [ETF] or [MUTUALFUND] in the report, "
        "their top underlying holdings are listed - cross-reference these against the investor's other "
        "individual stock positions. For plain-equity holding/investment companies (no tag, but you "
        "recognise them as such from your own knowledge), use what you know of their major underlying "
        "stakes for the same purpose. Explicitly call out any meaningful redundancy you find (e.g. "
        "directly owning a stock that a held investment company or fund is already heavily exposed to) "
        "in your reasons, and let it inform your SELL/BUY choices in favour of genuine diversification - "
        "but only surface real, material overlaps, not speculative ones. "
        "Use the CURRENT ALLOCATION section to spot concentration in a sector, country or currency. "
    )
    extra_clause = (
        "The report ends with the investor's ADDITIONAL INSTRUCTIONS. Follow them closely - they "
        "take priority over the soft preferences (industries, countries, asset types) - but they "
        "never override the hard rules below on budget, share counts, allowed tickers or output format. "
        if extra_instructions and extra_instructions.strip() else ""
    )
    system_instruction = (
        "You are a financial analyst. "
        f"The investor's risk profile is {risk_profile}. "
        f"{extra_clause}"
        f"{countries_clause}"
        f"{asset_types_clause}"
        f"{diversification_clause}"
        "Use ONLY the actions SELL and BUY - never 'add', 'reduce', or any other word. "
        "Every held position you do not SELL is automatically treated as HOLD, so do not list HOLDs. "
        "Be balanced: default to HOLD unless there is a concrete, specific reason to act. "
        "If you recommend a SELL, use the proceeds for a BUY of a DIFFERENT security - "
        "never sell a position only to rebuy the same ticker. "
        + (
            "Every BUY must be a security already present in the current holdings listed above - "
            "you are NOT authorised to introduce any ticker that is not already held. "
            if not allow_new
            else ""
        ) +
        "For every SELL and BUY state a specific whole number of shares, calculated from the "
        "prices and budget in the report. Never sell more shares than are held. "
        "The total cost of all BUYs must not exceed the sum of all SELL proceeds plus the additional cash budget. "
        "Choose quantities so that cash in (sells + budget) equals cash out (buys) as closely as possible. "
        f"{new_stocks_section}"
        "\n\nOUTPUT: return ONLY a JSON object (no markdown) of the form "
        '{"actions": [{"action": "SELL", "ticker": "...", "company_name": "...", '
        '"shares": 3, "reason": "...", "est_price": null}], "rationale": "..."}. '
        "actions: one entry per SELL or BUY (empty list if everything should be held). "
        "  action: \"SELL\" or \"BUY\". "
        "  ticker: exactly as in the holdings data (or a valid yfinance ticker for new assets). "
        "  company_name: the full company name exactly as in the holdings data. "
        "  shares: whole number. "
        "  reason: one concise line. "
        f"  est_price: for NEW tickers only, your best estimate of the current price per share in {base_currency}; otherwise null. "
        "rationale: one concise paragraph with the overall strategic rationale and the key risk. "
        "No introductions, no disclaimers, no fluff. "
        "Target industries are a soft preference. "
        f"All prices in {base_currency}."
    )

    models_to_try = _models_to_try(preferred_model)
    errors: list[str] = []

    client = _client()
    for model_name in models_to_try:
        try:
            response = _generate(
                client, model_name, situation_report,
                structured={"response_mime_type": "application/json",
                            "response_schema": _AIPlan},
                system_instruction=system_instruction,
            )
            ai_plan = _parse_plan(response)
        except Exception as exc:
            err = str(exc)
            errors.append(f"{model_name}: {err}")
            if _is_retryable(err) or "validation error" in err.lower() or "json" in err.lower():
                continue
            return f"  Gemini API error: {exc}"

        raw_actions = [a.model_dump() for a in ai_plan.actions]
        held = {p["ticker"].upper() for p in enriched_portfolio}
        new_tickers = sorted({
            str(a["ticker"]).strip().upper() for a in raw_actions
            if str(a.get("action", "")).upper() == "BUY"
            and str(a["ticker"]).strip().upper() not in held
        })
        new_quotes = quote_new_tickers(new_tickers, base_currency) if (new_tickers and allow_new) else {}

        plan = build_plan(raw_actions, enriched_portfolio, budget, allow_new, new_quotes)
        text = render_plan(plan, ai_plan.rationale, base_currency)
        alloc = render_allocation_change(enriched_portfolio, plan, new_quotes)
        if alloc:
            text += "\n\n" + alloc
        if model_name != models_to_try[0]:
            text += f"\n\n---\n_Fallback model used: {model_name}_"
        return text

    lines = ["  All models failed. Per-model errors:\n"]
    for entry in errors:
        model_part, _, err_part = entry.partition(": ")
        code = next((c for c in ("429", "404", "503", "500") if c in err_part), "ERR")
        lines.append(f"  [{code}]  {model_part}")

    all_errors_text = " ".join(errors)
    delay_match = re.search(r"retry.*?(\d+)\s*s", all_errors_text, re.IGNORECASE)
    if delay_match:
        lines.append(f"\nRetry in ~{delay_match.group(1)} seconds.")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Follow-up chat about a recommendation
# ---------------------------------------------------------------------------

def chat_about_recommendation(
    situation_report: str,
    initial_recommendation: str,
    chat_history: list[dict],
    user_message: str,
    preferred_model: str = DEFAULT_MODEL,
) -> str:
    """
    Continue a conversation about the portfolio recommendation.

    chat_history: list of {"role": "user"|"model", "text": "..."} (past exchanges)
    Returns the model's reply text (or an error string).
    """
    if not _GEMINI_API_KEY:
        return "GEMINI_API_KEY not set."

    system_instruction = (
        "You are a financial analyst who just provided a portfolio recommendation. "
        "The investor may disagree with specific parts or want targeted adjustments. "
        "Be concise and specific - give exact share quantities and prices when suggesting changes. "
        "Use the prices from the portfolio snapshot and double-check that any cash flow you "
        "propose does not overspend the available cash. "
        "Do not restart the full analysis. Focus only on what is being asked. "
        "You have access to the original portfolio snapshot and your previous recommendation."
    )

    # Build the multi-turn conversation as a list of Content objects.
    # Seed with the original analysis exchange so the model has full context.
    contents: list = [
        types.Content(role="user",  parts=[types.Part(text=situation_report)]),
        types.Content(role="model", parts=[types.Part(text=initial_recommendation)]),
    ]
    for msg in chat_history:
        contents.append(
            types.Content(role=msg["role"], parts=[types.Part(text=msg["text"])])
        )
    contents.append(types.Content(role="user", parts=[types.Part(text=user_message)]))

    client = _client()
    for model_name in _models_to_try(preferred_model):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                ),
            )
            return response.text
        except Exception as exc:
            err = str(exc)
            if _is_retryable(err):
                continue
            return f"Error: {exc}"

    return "All models failed. Please try again later."
