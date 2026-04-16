# News Impact Engine

> Economic Calendar · Historical Impact Analysis · Risk Score · Python · Dash · Plotly

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat&logo=python&logoColor=white)
![Dash](https://img.shields.io/badge/Dash-Plotly-008DE4?style=flat&logo=plotly&logoColor=white)
![Model](https://img.shields.io/badge/Analysis-17%20Events%20%7C%204%20Years-F97316?style=flat)
![Status](https://img.shields.io/badge/Status-Production--ready-brightgreen?style=flat)

---

## What it does

Instead of manually checking ForexFactory every morning, this engine automatically tells you:

- **What news is coming** this week and how many pips it historically moves EUR/USD and GBP/USD
- **Whether you should trade right now** — based on a 0-10 risk score for the next 4 hours
- **Which events hit hardest** — FOMC moves 55 pips on average, NFP 42, CPI UK 38
- **When surprises cause the biggest moves** — the surprise vs amplitude correlation
- **Which days and months are most volatile** — month × weekday heatmap over 4 years

Open the dashboard 30 minutes before the London session and know instantly whether to trade or wait.

---

## Architecture

```
yfinance (4 years daily OHLCV)
        │
        ▼
┌──────────────────────────────────┐
│   Impact Database                │
│   17 event types × 2 pairs       │
│   Avg range, max range, %bull     │
│   Surprise correlation stats     │
│   CSV cache — no pyarrow         │
└──────────────────┬───────────────┘
                   │
                   ▼
┌──────────────────────────────────┐
│   Weekly Calendar Builder        │
│   Scheduled events this week     │
│   Consensus / Actual / Surprise  │
│   Silence window per event       │
└──────────────────┬───────────────┘
                   │
                   ▼
┌──────────────────────────────────┐
│   News Risk Score (0–10)         │
│   4h horizon · silence detection │
│   clear / caution / danger       │
└──────────────────┬───────────────┘
                   │
                   ▼
┌──────────────────────────────────┐
│   Dash / Plotly Dashboard        │
│       localhost:8056             │
└──────────────────────────────────┘
```

---

## Dashboard — 8 interactive charts

| # | Chart | Description |
|---|-------|-------------|
| 1 | **Timeline Semaine** | Tous les events de la semaine sur l'axe du temps avec zones de silence |
| 2 | **Calendrier HTML** | Tableau structuré : heure UTC, consensus, actuel, surprise, avg pips |
| 3 | **Jauge Risque 0-10** | Score en temps réel pour les 4 prochaines heures |
| 4 | **Impact par Event** | Bar chart trié par range moyenne — rouge/amber/vert par seuil |
| 5 | **Heatmap Mois × Jour** | Volatilité moyenne par combinaison mois/weekday sur 4 ans |
| 6 | **Comparaison EUR/USD vs GBP/USD** | Quel event impacte plus quelle paire |
| 7 | **Surprise → Amplitude** | Corrélation déviation économique → mouvement de prix |
| 8 | **Distribution Range** | Histogramme des moves historiques pour l'event sélectionné |

---

## 17 events catalogued

### High Impact (★)
| Event | Currency | Avg EUR/USD | Avg GBP/USD | Silence |
|-------|----------|------------|------------|---------|
| FOMC Rate Decision | USD | ~55 pips | ~48 pips | 45 min |
| BoE Rate Decision | GBP | — | ~52 pips | 45 min |
| ECB Rate Decision | EUR | ~48 pips | — | 45 min |
| NFP (Non-Farm Payrolls) | USD | ~42 pips | ~38 pips | 30 min |
| UK CPI | GBP | — | ~38 pips | 20 min |
| US CPI | USD | ~35 pips | ~30 pips | 20 min |

### Medium Impact
| Event | Currency | Avg EUR/USD | Avg GBP/USD |
|-------|----------|------------|------------|
| US GDP | USD | ~22 pips | ~20 pips |
| UK GDP | GBP | — | ~24 pips |
| UK Retail Sales | GBP | — | ~22 pips |
| US Retail Sales | USD | ~20 pips | ~18 pips |
| ISM PMI | USD | ~18 pips | ~16 pips |
| Eurozone CPI | EUR | ~25 pips | — |
| Initial Jobless Claims | USD | ~12 pips | ~10 pips |

---

## News Risk Score — How it works

```python
score = 0

for each upcoming event (next 4 hours):
    base_score = impact_weight[event.impact]   # high=4, medium=2, low=1

    if mins_until < 15:
        base_score × 2.5     # imminent — danger zone
        in_silence = True
    elif mins_until < 30:
        base_score × 1.8
    elif mins_until < 60:
        base_score × 1.2

    score += base_score

# Also check: event published in last 30 min → silence = True

if score >= 7 or in_silence:  → "DANGER — Ne pas trader"
if score >= 4:                 → "CAUTION — Réduire taille"
if score >= 2:                 → "WARNING — Surveiller"
else:                          → "CLEAR — Entrée possible"
```

---

## Silence windows

Each event has a defined silence window based on historical volatility:

| Impact | Before entry | After entry |
|--------|-------------|-------------|
| FOMC / ECB / BoE | 5 min | 45 min |
| NFP / CPI UK / US | 5 min | 20-30 min |
| GDP / PMI / Retail | 5 min | 10-15 min |
| Jobless Claims | 5 min | 10 min |

The timeline chart shows these windows as colored bands on the price axis.

---

## Quick start

### 1. Clone and install

```bash
git clone https://github.com/YOUR_USERNAME/news-impact-engine.git
cd news-impact-engine

python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

pip install -r requirements.txt
```

### 2. Run

```bash
python news_impact_engine.py
```

Open **http://127.0.0.1:8056** in your browser.

> **No API keys required.** Uses yfinance for historical price data. All impact statistics are computed from 4 years of historical data (2020–2024). A synthetic calendar is generated for demo mode if live scraping is unavailable.

---

## requirements.txt

```
yfinance>=0.2
dash>=2.14
plotly>=5.17
pandas>=2.0
numpy>=1.24
requests>=2.31
dash-bootstrap-components>=1.5
```

---

## Configuration

```python
CFG = {
    # Pairs to analyze
    "pairs": ["EURUSD=X", "GBPUSD=X"],

    # Analysis windows after news publication
    "windows_min": [5, 15, 30, 60],

    # Silence recommendation
    "silence_before": 5,    # min before event
    "silence_after":  15,   # min after event (overridden per event)

    # Impact classification thresholds
    "high_impact_pips":   15,
    "medium_impact_pips":  7,

    # Historical data
    "history_years": 4,
}
```

---

## Project structure

```
news-impact-engine/
│
├── news_impact_engine.py   # Main application — all-in-one
├── requirements.txt
├── .gitignore              # Excludes .cache_news/
└── README.md

.cache_news/                # Auto-created — CSV + JSON cache (gitignored)
  ├── hist_EURUSD_1d.csv
  ├── hist_GBPUSD_1d.csv
  ├── impact_db.json
  └── weekly_calendar.csv
```

---

## Integration with the quant stack

```
Market Regime Detection   →  WHEN to trade (avoid crisis regimes)
    github.com/kadjimiguel8-jpg/market-regime-detection

FX Sentiment Engine       →  WHICH direction (bullish / bearish bias)
    github.com/kadjimiguel8-jpg/fx-sentiment-engine

Portfolio Optimizer       →  HOW MUCH to allocate per asset
    github.com/kadjimiguel8-jpg/portfolio-optimizer

Pairs Trading Engine      →  MARKET-NEUTRAL alpha
    github.com/kadjimiguel8-jpg/pairs-trading-engine

News Impact Engine        →  WHEN NOT to trade (news filter)
    github.com/kadjimiguel8-jpg/news-impact-engine
```

The News Impact Engine is the **risk filter** of the system — it tells the other four modules when to pause.

---

## Screenshots

> Industrial neon-on-concrete dashboard with real-time risk score.

*(Add your screenshots here)*

---

## Author

**Miguel** — Python Developer · Quantitative Finance · AI Systems
Frankfurt, Germany · Available for freelance projects

[GitHub](https://github.com/kadjimiguel8-jpg) · [Upwork](https://www.upwork.com)

---

## License

MIT — free to use, modify, and distribute.
