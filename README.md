<div align="center">

# STOCK RADAR
### A real-time NSE equity market monitor

A focused market dashboard for live price movement, intraday price action, historical sessions and UT Bot trend signals — powered by the Upstox API.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Backend-Flask-222222?style=flat-square&logo=flask)
![Market data](https://img.shields.io/badge/Data-Upstox%20API-111111?style=flat-square)
![Read only](https://img.shields.io/badge/Access-Read--only-white?style=flat-square)

**Live prices · OHLC candles · Technical indicators · Market breadth**

</div>

---

## Overview

**Stock Radar** is a personal-use NSE equity monitoring dashboard. It combines Upstox's market-data REST APIs and V3 WebSocket feed with a Flask backend and a responsive browser interface.

The dashboard is designed to help you observe what the market is doing at a glance: which tracked stocks are advancing or declining, how price is moving within the session, how much volume is trading, and whether the UT Bot indicator currently shows a BUY or SELL trend state.

It is a **read-only market monitor**. It does not place orders, manage positions, or provide investment recommendations.

## What you get

| Area | What it does |
|---|---|
| **Live watchlist** | Streams NSE equity quotes and refreshes the dashboard approximately every two seconds. |
| **Market overview** | Summarizes advancing stocks, average percentage change, top performer, traded volume and UT Bot signal counts. |
| **Price Action** | Draws compact candlestick mini-charts from actual OHLC candles, with volume bars — not a fabricated straight-line sparkline. |
| **OHLC dashboard** | Shows LTP, change, open, high, low, previous close, volume and average traded price. |
| **Gainers and decliners** | Keeps positive and negative movers in the watchlist; untouched symbols without a meaningful move are omitted until quote data arrives. |
| **Search and filters** | Search by symbol/company and filter by price, percentage change, volume and UT Bot signal. |
| **Sortable table** | Sort the watchlist by the available market columns, including symbol, price, change, OHLC, volume and signal. |
| **Interactive charts** | Opens a detailed candlestick chart with recent sessions, zoom/scroll and a latest-bar view. |
| **Technical indicators** | Toggle MA, EMA, Bollinger Bands and SAR overlays; add VOL, MACD, RSI and KDJ indicator panes. |
| **UT Bot signals** | Calculates trend state and BUY/SELL crossovers from completed five-minute candles. |
| **Market history** | Reviews up to the latest five cached sessions, including daily advancer/decliner breadth and each session's top ten gainers. |
| **Persistent settings** | Saves UT Bot key value and ATR period under the configured data directory. |

## Dashboard at a glance

```text
┌──────────────────────────────────────────────────────────────────────┐
│ STOCK RADAR                                      LIVE · 5 MIN         │
├──────────────────────────────────────────────────────────────────────┤
│ ADVANCING       AVG CHANGE      TOP PERFORMER     VOLUME     UT BOT   │
│ stocks          across list     highest gainer    traded     signals │
├──────────────────────────────────────────────────────────────────────┤
│ LIVE WATCHLIST                                                        │
│ Search · Min price · Max price · Min change · Min volume · Signal    │
├───────────┬─────────────┬──────┬────────┬──────┬──────┬───────────────┤
│ STOCK     │ PRICE ACTION│ LTP  │ CHANGE │ OPEN │ HIGH │ LOW · VOLUME │
├───────────┼─────────────┼──────┼────────┼──────┼──────┼───────────────┤
│ NSE EQ    │ real candles│ ...  │   ...  │ ...  │ ...  │ ...           │
└───────────┴─────────────┴──────┴────────┴──────┴──────┴───────────────┘
```

The interface uses a monochrome black-and-white theme. Price direction is communicated in the chart candles and market values, while the surrounding dashboard stays visually restrained.

## How the data flows

```mermaid
flowchart TD
    A[Start Stock Radar] --> B[Read Analytics Token]
    B --> C[Download NSE equity instrument master]
    C --> D[Fetch historical OHLC candles]
    D --> E[Warm up UT Bot state per instrument]
    E --> F[Connect to Upstox V3 WebSocket]
    F --> G[Decode Protobuf market ticks]
    G --> H[Update live quote and five-minute OHLCV bucket]
    H --> I{Has the candle closed?}
    I -- No --> G
    I -- Yes --> J[Update UT Bot trend and crossover state]
    J --> K[Flask API]
    K --> L[Browser dashboard and charts]
    L -->|Polls live data| K
```

### Technical stack

| Layer | Technology | Responsibility |
|---|---|---|
| Frontend | HTML, CSS, vanilla JavaScript | Dashboard, filtering, watchlist and interactions |
| Interactive chart | [KLineChart](https://github.com/liihuu/KLineChart) via jsDelivr CDN | Candlesticks, chart navigation and indicators |
| Backend | Python 3.10+ and Flask | Dashboard routes and JSON API |
| Live transport | Upstox V3 WebSocket + `websockets` | Streaming market updates |
| Feed decoding | Protocol Buffers | Decodes Upstox market-feed messages |
| Historical data | Upstox REST API + `requests` | Instrument master and historical/intraday candles |
| Signal engine | Python implementation of UT Bot logic | ATR trailing stop and completed-candle crossovers |

## Getting started

### 1. Requirements

- Python **3.10 or newer**
- An Upstox account with access to the Developer Apps page
- An Upstox **Analytics Token**
- Internet access for Upstox APIs and the KLineChart CDN

### 2. Get your Upstox Analytics Token

Stock Radar uses the Analytics Token for read-only market data. It is free, valid for one year from generation, and does not require the normal daily OAuth authorization flow. Upstox currently allows one Analytics Token per account.

1. Open the [Upstox Developer Apps page](https://account.upstox.com/developer/apps).
2. Open the **Analytics** tab.
3. Select **Generate Token** and confirm.
4. Copy the full token using the copy control next to the generated token.
5. Keep it private. Do not paste it into source code, screenshots, issues or commits.

Read Upstox's official [Analytics Token guide](https://upstox.com/developer/api-documentation/analytics-token/) for the latest instructions and supported API categories. Market Quote, Historical Data and WebSocket access work without a whitelisted static IP according to the current documentation.

### 3. Clone the repository

```bash
git clone https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
cd YOUR_REPOSITORY
```

Replace the URL with your GitHub repository URL after publishing it.

### 4. Create a virtual environment

**Windows PowerShell**

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 5. Configure your token

Copy `.env.example` to `.env` in the project root and add your token.

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
notepad .env
```

**macOS / Linux**

```bash
cp .env.example .env
nano .env
```

Edit `.env`:

```dotenv
UPSTOX_ANALYTICS_TOKEN=paste_your_token_here
DATA_DIR=./data
```

The application reads this file automatically. The `.env` file is ignored by Git. You can also set `UPSTOX_ANALYTICS_TOKEN` directly in your shell or hosting environment instead of using a local `.env` file.

### 6. Run Stock Radar

```bash
python run.py
```

Open **http://127.0.0.1:5000** in your browser.

The first startup can take a while: the scanner downloads the instrument list, fetches historical candles for its selected NSE equity instruments, initializes the indicator state and then connects to the live feed. The dashboard will populate as the scan progresses and quote data arrives.

## Using the dashboard

### Watchlist

- Click a stock row to open its detailed chart.
- Use the search box to find a symbol or company name.
- Set minimum/maximum price, minimum percentage change, minimum volume or a signal filter.
- Click a sortable column heading to change the sort order.
- Use **Reset filters** to clear the current filters.

### Price charts

The Price Action column uses recent OHLC candle records and their traded volume. The detailed chart loads recent historical/intraday candles and supports chart navigation and indicator controls.

| Chart group | Available controls |
|---|---|
| Price overlays | MA, EMA, BOLL, SAR |
| Lower indicators | VOL, MACD, RSI, KDJ |
| Chart actions | Open from watchlist, return to watchlist, go to latest candle |

### UT Bot settings

Open **Settings** to adjust:

| Setting | Default | Meaning |
|---|---:|---|
| Key value | `2.0` | ATR multiplier; larger values generally make the trailing stop less sensitive. |
| ATR period | `10` | Number of periods used by the Wilder ATR calculation. |

Saving the settings rebuilds the signal engine from the cached historical candles. The engine only processes a live candle after that candle is finalized, so a signal is not intended to flicker on every tick.

### Market history

Open **History** to inspect the latest five available sessions. Each session reports advancers and decliners and shows the top ten positive movers after any selected volume/price thresholds.

## Configuration reference

| Variable | Required | Default | Description |
|---|---:|---|---|
| `UPSTOX_ANALYTICS_TOKEN` | **Yes** | — | Preferred one-year read-only token for Upstox market data. |
| `UPSTOX_ACCESS_TOKEN` | No | — | Backward-compatible fallback if the Analytics Token variable is not set. Prefer `UPSTOX_ANALYTICS_TOKEN`. |
| `DATA_DIR` | No | `./data` (when run from the repository root) | Directory for the instrument master, historical candle cache and saved settings. |
| `PORT` | No | `5000` | HTTP port used by the Flask dashboard process. |

The default scanner timeframe is **five minutes**. The live feed is configured for up to **1,800 NSE equity instruments** per subscription, leaving headroom below the Upstox Full-mode WebSocket key limit documented in the source comments.

## HTTP API

The Flask backend exposes these routes:

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/` | Serves the dashboard. |
| `GET` | `/api/stocks` | Returns current stock rows, scanner status, settings and timeframe. |
| `GET` | `/api/chart?key=<instrument_key>` | Returns recent candles and the UT Bot chart series for an instrument. |
| `GET` | `/api/week` | Returns recent session summaries and top gainers. Optional filters: `min_volume`, `min_price`. |
| `GET` | `/api/settings` | Returns current UT Bot settings. |
| `POST` | `/api/settings` | Validates and saves `key_value` and `atr_period`, then recalculates indicator state. |
| `GET` | `/health` | Returns a basic application/scanner health response. |

## Project structure

```text
stock-radar/
├── app.py                  # Flask pages and JSON API routes
├── run.py                  # Starts the dashboard and scanner loop
├── Main.py                 # Scanner lifecycle, shared state and signal routing
├── Livefeed.py             # Upstox V3 WebSocket connection and Protobuf decoding
├── warmup.py               # Instrument master and historical/intraday REST data
├── history.py              # Recent-session summaries and chart candle assembly
├── signals.py              # UT Bot signal engine and candle-close handling
├── utbot.py                # ATR and UT Bot trailing-stop calculations
├── config.py               # Environment and timeframe configuration
├── marketdatafeed_pb2.py   # Generated Protobuf message classes
├── MarketDataFeed.proto    # Upstox market-feed message schema
├── templates/
│   └── index.html           # Dashboard markup
├── static/
│   ├── app.js               # Dashboard rendering and chart interactions
│   └── style.css            # Responsive monochrome design system
├── data/                    # Created at runtime; excluded from Git
├── .env.example             # Safe environment-variable template
├── .gitignore
├── requirements.txt
└── Procfile
```

## GitHub safety checklist

Before pushing changes, confirm all of the following:

- [ ] `.env` is not staged or committed.
- [ ] No API token, access token, password or private account detail appears in source files or screenshots.
- [ ] Runtime `data/` files and historical market-data caches are not committed.
- [ ] `.env.example` contains placeholders only.
- [ ] The dependency list is current: `pip install -r requirements.txt`.
- [ ] Python syntax check passes: `python -m compileall -q .`.
- [ ] JavaScript syntax check passes: `node --check static/app.js`.

The repository includes a GitHub Actions workflow that runs basic Python and JavaScript checks on pushes and pull requests.

## Important notes and limitations

- **No trading:** The Analytics Token is read-only. Stock Radar does not send, modify or cancel orders.
- **No investment advice:** UT Bot labels and market movement are technical observations, not trade recommendations or guaranteed predictions.
- **Market-data rights:** The app is intended for personal monitoring/development. Check the [Upstox API usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/) before redistributing market data or making a public service from it.
- **No dashboard login:** The web interface does not implement user authentication. Do not expose it directly to the public internet. Use appropriate authentication, HTTPS and a production-grade deployment setup before any remote/public deployment.
- **Availability:** Live data, candle history and rate limits depend on Upstox services, exchange sessions, network connectivity and your token's validity.
- **Startup time:** Historical warm-up requests are made for many instruments. The first run or an empty cache may take several minutes and can be affected by API rate limits.
- **Scope:** The scanner subscribes to a capped NSE equity universe; it does not represent every exchange, segment or tradable instrument.

## License

No license file is included yet. Unless the repository owner adds a license, no permission to reuse, modify or redistribute this project should be assumed.

---

<div align="center">

Built for market observation and technical-analysis experimentation.

**Stock Radar · NSE Equities · Upstox Market Data**

</div>
