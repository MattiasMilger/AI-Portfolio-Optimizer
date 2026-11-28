# AI Portfolio Optimizer

A desktop application that walks you through a guided wizard to analyse your stock portfolio and generate personalised AI-powered investment recommendations using Google Gemini.

---

## What is this?

AI Portfolio Optimizer is a streamlined, session-based tool for retail investors who want a second opinion on their portfolio. You feed it your holdings - either by uploading a screenshot or entering them manually - set your preferences, and receive a structured recommendation from a large language model grounded in live market data.

Every session starts from scratch. There is no account, no login, and no cloud sync.

> **Privacy:** what you send to Google is **not anonymised**. To produce a recommendation, the app sends Google's Gemini API your full holdings (tickers, quantities, purchase prices, values) and your preferences. If you use the screenshot scan, the image itself is uploaded too. Ticker lookups go to Yahoo Finance via yfinance. Nothing else leaves your machine. See [Google's Gemini API terms](https://ai.google.dev/gemini-api/terms) for how they handle that data.

> **Disclaimer:** this is not financial advice. AI output can be wrong, so always check tickers, prices and quantities before you trade.

### What it does

- Scans a portfolio screenshot using Gemini's vision capability and automatically extracts your positions, including the correct exchange-suffixed tickers (e.g. `LUG.ST` for Swedish stocks). Values it can't read are highlighted for you to fill in
- Loads and saves position lists as CSV, so you don't have to rescan every session
- Fetches live prices, FX rates and basic fundamentals (sector, country, P/E, dividend yield, 52-week range) via yfinance, in parallel
- Converts each price from the currency the stock is **quoted** in (handling pence, `GBp`, and cents, `ZAc`) and each cost basis from the currency you **paid** in, giving a consolidated P&L view in one base currency
- Shows a portfolio snapshot (holdings plus allocation by sector, country and currency) while the AI is working
- Generates a structured recommendation in the format **SELL → BUY → HOLD**, each with a one-line rationale. The AI decides *what* to do; the app calculates all prices, share limits and the cash-flow summary, so the numbers always add up
- Shows how your sector and country allocation would change after the suggested trades
- Optionally suggests new stocks or ETFs to add, filtered by your target industries and countries, priced live where possible
- Saves the snapshot, recommendation and follow-up chat to a dated text file in `reports/`

---

## Requirements

### System
- **Python 3.11 or later** (3.13 recommended)
- Windows 10/11 (tested), macOS and Linux should work but are untested

### Python packages

```
customtkinter>=5.2.0
google-genai>=1.0.0
yfinance>=0.2.40
python-dotenv>=1.0.0
Pillow>=10.0.0
requests>=2.31.0
pydantic>=2.0
```

### API key
A free **Google Gemini API key** is required. Get one at:
[https://aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey)

---

## Setup

**1. Clone or download the repository**

```bash
git clone https://github.com/MattiasMilger/AI-Portfolio-Optimizer.git
cd "AI Portfolio Optimizer"
```

**2. Install dependencies**

```bash
pip install -r requirements.txt
```

**3. Run the app**

```bash
python main.py
```

---

## How to use it

### API Key Setup (first run only)

The first time you launch the app - or any time no valid key is found - it opens the **API Key Setup** screen before anything else.

**Step 1 - Get your key**

Click **Open Google AI Studio ↗** to open [https://aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) in your browser. Sign in with a Google account, create a new API key, and copy it.

**Step 2 - Paste and save**

Paste the key into the entry field (use the *Show* checkbox to reveal it if needed) and click **Test & Save Key**. The app contacts the Gemini API to confirm the key works, then writes it to a local `.env` file in the project folder.

> **Security notice:** your API key grants access to your Google AI quota and billing account.
> - Never share it publicly, commit it to a repository, or send it in messages.
> - It is stored only in the local `.env` file, which is listed in `.gitignore` and will never be committed to git.
> - Treat it like a password - if it is ever exposed, regenerate it immediately at [https://aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey).

Once saved you will not see this screen again unless you delete the `.env` file. You can also return to it at any time via the **Change API Key** button on the title screen.

If you prefer to set the key manually before launching, copy `.env.example` to `.env` and fill in your key - the wizard will be skipped automatically on startup.

---

### Wizard pages

The app is a linear wizard. Each step has a **← Back** button so you can revisit any earlier step.

| Step | Page | What you do |
|------|------|-------------|
| 0 | **API Key Setup** | First-run only - paste your Gemini key and click *Test & Save Key* |
| 1 | **Title** | Click *Optimize Portfolio* to begin |
| 2 | **Source** | Choose *Upload Image* (screenshot scan), *Load Positions File (CSV)*, or *Start from Scratch* (manual entry) |
| 3 | **Positions** | Review, edit, add, or delete the extracted/entered positions. Yellow fields could not be read and need checking. *Export CSV* saves the list for next time |
| 4 | **Suggest New Assets?** | Tick if you want the AI to recommend new assets (only shown when you have existing positions) |
| 5 | **Investment Preferences** | Enter target industries, target countries, and preferred asset types (all optional, all saveable as defaults) |
| 6 | **Risk Profile** | Choose Conservative, Moderate, or Aggressive |
| 7 | **Budget & Currency** | Set your base currency and any additional cash available for new purchases |
| 8 | **AI Model** | Pick the Gemini model to use |
| 9 | **Results** | The AI recommendation loads automatically. Use *Save*, *Rethink*, or *Restart* |

### Result page actions

| Button | What it does |
|--------|-------------|
| **💾 Save** | Saves the portfolio snapshot, the recommendation and the follow-up chat to `reports/YYYY-MM-DD.txt` in the project folder (auto-increments if the file exists) |
| **🔄 Rethink** | Re-runs the same prompt for a fresh response |
| **↺ Restart** | Clears the session and returns to the title screen |

---

## Positions CSV format

```csv
ticker,quantity,avg_buy_price,original_currency
AAPL,5,150.25,USD
ERIC-B.ST,100,90,SEK
```

Header names are case-insensitive. `currency`, `qty` and `avg_price` also work, and semicolon-separated files with decimal commas (as Excel exports them in many European locales) are read correctly. Use `GBX` as the currency if your purchase price is in pence.

---

## Image scan tips

The scanner works best with clean, high-contrast screenshots from a brokerage app or trading platform. For best results:

- Make sure tickers, quantities, and average buy prices are all visible
- Include the currency or country context (flag, broker name, exchange label) so the AI can assign the correct exchange suffix
- Supported formats: PNG, JPG, JPEG, WEBP, BMP

### Supported exchange suffixes (auto-detected)

| Market | Suffix | Example |
|--------|--------|---------|
| Sweden (SEK, Nasdaq Stockholm) | `.ST` | `ERIC-B.ST` |
| Norway (NOK, Oslo Børs) | `.OL` | `EQNR.OL` |
| Denmark (DKK, Nasdaq CPH) | `.CO` | `NOVO-B.CO` |
| Finland (EUR, Nasdaq Helsinki) | `.HE` | |
| Germany (XETRA) | `.DE` | `SAP.DE` |
| UK (LSE, GBP) | `.L` | `SHEL.L` |
| France (Euronext Paris) | `.PA` | |
| Netherlands (Euronext AMS) | `.AS` | |
| Canada (TSX) | `.TO` | |
| Australia (ASX) | `.AX` | |
| Hong Kong (HKEX) | `.HK` | |
| Japan (TSE) | `.T` | |
| USA (NYSE / Nasdaq) | *(none)* | `AAPL`, `MSFT` |

---

## Technical overview

### Architecture

The app is split into two modules:

- **`main.py`** - all UI logic, the wizard page stack, and session state management
- **`finance_engine.py`** - all external calls (yfinance market data, FX rates, Gemini AI for vision and text) plus the pure calculation functions
- **`portfolio_io.py`** - CSV load/save of position lists

There is no database. Everything is held in a `session` dict on the `App` instance and discarded when the app closes or the user clicks Restart. The only files written during normal use are `data/defaults.json` (saved industries/countries preferences), the optional `reports/` output, and any CSV file you export yourself.

### Navigation model

All wizard pages are instantiated once at startup and stacked in the same grid cell. `tkraise()` brings the active page to the front. A `_current_page` string and `_history` list on the `App` object implement browser-style Back navigation without re-creating widgets.

### AI recommendation pipeline

1. `enrich_portfolio()` fetches live prices, quote currencies, fundamentals and FX rates from yfinance (in parallel) and converts all values to the chosen base currency
2. A structured situation report is assembled (holdings, fundamentals, allocation, P&L, budget, risk profile, preferences)
3. The report is sent to Gemini, which must return **JSON** (a list of SELL/BUY actions with share counts and reasons, plus a rationale)
4. `build_plan()` validates that JSON against real data: SELLs are capped at the shares you hold, a ticker is never sold and bought in the same plan, new tickers are only allowed when requested and are priced live, and BUYs are trimmed if they would overspend. Every change is listed under *Adjustments made by the app*
5. `render_plan()` writes the familiar SELL → BUY → HOLD + CASH FLOW SUMMARY text, followed by a before/after allocation table
6. The model tries `preferred_model` first, then falls back through `MODELS` on rate limits (429), missing models (404), server errors / overload (500/503) or unparseable output

Note: cost basis is converted at **today's** FX rate (historical FX at purchase time isn't available), so P/L excludes past currency moves.

### Persistent state

The only data persisted between sessions is `data/defaults.json`, which stores the user's saved Target Industries, Target Countries, and Asset Types strings. Nothing else is written to disk unless the user explicitly clicks Save on the results page or Export CSV on the positions page.

---

## Project structure

```
AI Portfolio Optimizer/
│
├── main.py                  # GUI - wizard pages and navigation
├── finance_engine.py        # Market data (yfinance), Gemini AI calls, plan validation
├── portfolio_io.py          # CSV load/save of positions
├── requirements.txt         # Python package dependencies
├── tests/                   # Offline unit tests (python -m unittest discover -s tests)
├── .env.example             # Template for the API key
├── .env                     # Your API key (not committed to git)
│
├── data/
│   └── defaults.json        # Saved industry/country/asset-type preferences (auto-created)
│
└── reports/
    └── YYYY-MM-DD.txt       # Saved AI recommendation outputs (auto-created)
```

### Key classes (`main.py`)

| Class | Role |
|-------|------|
| `App` | Root `CTk` window; owns session state and navigation stack |
| `WizardPage` | Base class for all pages; defines `on_show()` and `on_reset()` hooks |
| `ApiKeyPage` | First-run API key setup; validates key against Gemini and writes to `.env` |
| `TitlePage` | Landing screen |
| `SourcePage` | Upload image or start from scratch |
| `PositionsPage` | Editable position list with add/delete rows |
| `RecModePage` | Toggle for recommending new stocks |
| `IndustriesPage` | Target industries, countries, and asset types with persistent defaults |
| `RiskProfilePage` | Conservative / Moderate / Aggressive radio selection |
| `BudgetPage` | Base currency (freeform combobox) + cash budget |
| `ModelPage` | Gemini model picker |
| `ResultPage` | Runs analysis in a background thread; Save / Rethink / Restart |

### Key functions (`finance_engine.py`)

| Function | Role |
|----------|------|
| `set_api_key()` | Updates the in-process API key after the user saves a new one via the wizard |
| `validate_api_key()` | Tests a key against the Gemini API before saving it |
| `enrich_portfolio()` | Adds live prices, FX-converted values, fundamentals and P&L to position dicts |
| `compute_position()` | Pure per-position maths (quote vs. paid currency, minor units, P&L) |
| `normalize_currency()` | Converts minor-unit quotes (`GBp`, `ZAc`, `ILA`) to their major currency |
| `get_fx_rate()` | Fetches FX rate via yfinance with inverse fallback and in-process cache |
| `scan_portfolio_image()` | Sends a PIL image to Gemini vision in JSON mode; returns positions |
| `build_portfolio_snapshot()` | Holdings + allocation summary shown on the result page |
| `get_optimizer_recommendation()` | Builds the situation report, gets structured actions from Gemini, validates and renders them |
| `build_plan()` / `render_plan()` | Validate the AI's actions against real prices and budget; produce the SELL → BUY → HOLD text |
| `list_model_choices()` | Model picker list: the known-good `MODELS` plus any other text models on your key |

---

## Running the tests

The tests cover the number-crunching (currency handling, P&L, plan validation, CSV) and need no network or API key:

```bash
python -m unittest discover -s tests
```

---

## Credits

**Developer**: Mattias Milger  
**Email**: mattias.r.milger@gmail.com  
**GitHub**: [MattiasMilger](https://github.com/MattiasMilger/AI-Portfolio-Optimizer)

## More Projects

Check out more of my work at [mattiasmilger.github.io](https://mattiasmilger.github.io/)