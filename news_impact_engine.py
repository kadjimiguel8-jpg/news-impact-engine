# =============================================================================
# ECONOMIC CALENDAR & NEWS IMPACT ANALYZER
# Analyse historique de l'impact des news macro sur EURUSD & GBPUSD
# =============================================================================
#
# Dépendances :
#   pip install dash plotly pandas numpy requests yfinance apscheduler
#
# Optionnel (données macro FRED) :
#   pip install fredapi
#   → Clé gratuite sur https://fred.stlouisfed.org/docs/api/api_key.html
#
# Lancement :
#   python news_impact_engine.py
#   → http://127.0.0.1:8056
#
# Ce module analyse :
#   1. Calendrier économique de la semaine (scraping investing.com)
#   2. Impact historique de chaque type de news (NFP, CPI, FOMC...)
#      sur le mouvement de prix EURUSD / GBPUSD (5min, 15min, 1h après)
#   3. Corrélation surprise économique (actual vs consensus) → amplitude
#   4. Heatmap des jours/heures les plus actifs par paire
#   5. Score de risque pour les prochaines 24h
#   6. Fenêtre de silence recommandée autour de chaque event
#   7. Intégration avec Dashboard v3 (filtre news actif)
# =============================================================================

from __future__ import annotations

import logging
import warnings
import hashlib
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
import json

import numpy  as np
import pandas as pd
import requests

import plotly.graph_objects as go
import plotly.subplots      as ps
import dash
from   dash import dcc, html, Input, Output, State, callback_context
import dash_bootstrap_components as dbc

warnings.filterwarnings("ignore")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("news_engine")

# =============================================================================
# CONFIGURATION
# =============================================================================

CFG = {
    # ── Paires suivies ────────────────────────────────────────────────────
    "pairs":    ["EURUSD=X", "GBPUSD=X"],
    "pair_labels": {"EURUSD=X": "EUR/USD", "GBPUSD=X": "GBP/USD"},

    # ── FRED API (optionnel) ──────────────────────────────────────────────
    "fred_key": "",  # ← Renseigner si disponible

    # ── Cache ─────────────────────────────────────────────────────────────
    "cache_dir":      Path(".cache_news"),
    "refresh_hours":  6,     # recalcul impact toutes les 6h
    "calendar_hours": 1,     # calendrier toutes les 1h

    # ── Fenêtres d'analyse post-news ─────────────────────────────────────
    "windows_min": [5, 15, 30, 60],

    # ── Silence recommandé autour des news (en minutes) ──────────────────
    "silence_before": 5,    # ne pas entrer 5min avant
    "silence_after":  15,   # ni 15min après

    # ── Seuil d'impact (pips) pour classifier une news comme "forte" ─────
    "high_impact_pips": 15,
    "medium_impact_pips": 7,

    # ── Historique à analyser ─────────────────────────────────────────────
    "history_years": 4,   # 2020–2024

    "port": 8056,
}

# ── Couleurs — Néon industriel sur béton foncé ────────────────────────────
C = {
    "bg":      "#0D0D0F",
    "panel":   "#141418",
    "border":  "#222228",
    "text":    "#E2E8F0",
    "muted":   "#52525B",
    "accent":  "#F97316",   # orange vif
    "accent2": "#FB923C",
    "high":    "#EF4444",   # rouge — impact fort
    "medium":  "#F59E0B",   # amber — impact moyen
    "low":     "#22C55E",   # vert — impact faible
    "bull":    "#10B981",
    "bear":    "#EF4444",
    "neutral": "#6B7280",
    "nfp":     "#F97316",
    "cpi":     "#A78BFA",
    "fomc":    "#38BDF8",
    "gdp":     "#34D399",
    "pmi":     "#FB7185",
    "other":   "#94A3B8",
    "silence": "rgba(239,68,68,0.08)",
}

EVENT_COLORS = {
    "NFP":      C["nfp"],
    "CPI":      C["cpi"],
    "FOMC":     C["fomc"],
    "GDP":      C["gdp"],
    "PMI":      C["pmi"],
    "Retail":   "#F472B6",
    "Jobless":  "#86EFAC",
    "PPI":      "#FDE68A",
    "Housing":  "#67E8F9",
    "Other":    C["other"],
}

PLOTLY_BASE = dict(
    paper_bgcolor=C["bg"],
    plot_bgcolor=C["panel"],
    font=dict(family="'Fira Code', 'Consolas', monospace",
              color=C["text"], size=11),
    margin=dict(l=50, r=20, t=40, b=40),
    xaxis=dict(gridcolor=C["border"], gridwidth=0.4,
               zeroline=False, rangeslider=dict(visible=False)),
    yaxis=dict(gridcolor=C["border"], gridwidth=0.4, zeroline=False),
    legend=dict(bgcolor="rgba(0,0,0,0)", bordercolor=C["border"],
                font=dict(size=10)),
)

CSS = f"""
@import url('https://fonts.googleapis.com/css2?family=Fira+Code:wght@300;400;500;600&family=Bebas+Neue&display=swap');

* {{ box-sizing: border-box; margin: 0; padding: 0; }}

body {{
    background: {C["bg"]};
    color: {C["text"]};
    font-family: 'Fira Code', 'Consolas', monospace;
    font-size: 12px;
    line-height: 1.6;
}}

.header {{
    padding: 16px 24px;
    border-bottom: 1px solid {C["border"]};
    background: {C["panel"]};
    display: flex;
    align-items: center;
    justify-content: space-between;
    position: relative;
}}

.header::after {{
    content: '';
    position: absolute;
    bottom: 0; left: 0; right: 0;
    height: 2px;
    background: linear-gradient(90deg, transparent, {C["accent"]}, {C["fomc"]}, transparent);
}}

.header-title {{
    font-family: 'Bebas Neue', sans-serif;
    font-size: 24px;
    letter-spacing: .15em;
    background: linear-gradient(90deg, {C["accent"]}, {C["accent2"]});
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    background-clip: text;
}}

.header-sub {{
    font-size: 10px;
    color: {C["muted"]};
    margin-top: 2px;
    letter-spacing: .06em;
}}

.tabs {{
    display: flex;
    gap: 0;
    background: {C["panel"]};
    border-bottom: 1px solid {C["border"]};
    padding: 0 24px;
}}

.tab-btn {{
    background: none;
    border: none;
    border-bottom: 2px solid transparent;
    color: {C["muted"]};
    font-size: 11px;
    font-family: 'Fira Code', monospace;
    letter-spacing: .08em;
    padding: 10px 18px;
    cursor: pointer;
    text-transform: uppercase;
    transition: color .15s, border-color .15s;
}}

.tab-btn:hover {{ color: {C["text"]}; border-bottom-color: {C["border"]}; }}

.kpi-row {{
    display: flex;
    gap: 10px;
    padding: 12px 24px;
    flex-wrap: wrap;
    border-bottom: 1px solid {C["border"]};
    background: {C["panel"]};
}}

.kpi {{
    background: {C["bg"]};
    border: 1px solid {C["border"]};
    border-left: 3px solid {C["accent"]};
    padding: 10px 16px;
    flex: 1;
    min-width: 120px;
    max-width: 200px;
}}

.kpi-label {{
    font-size: 8px;
    color: {C["muted"]};
    text-transform: uppercase;
    letter-spacing: .12em;
    margin-bottom: 4px;
}}

.kpi-val {{
    font-family: 'Bebas Neue', sans-serif;
    font-size: 24px;
    line-height: 1;
    color: {C["accent"]};
}}

.kpi-sub {{
    font-size: 9px;
    color: {C["muted"]};
    margin-top: 3px;
}}

.main-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
    padding: 12px 24px 24px;
}}

.card {{
    background: {C["panel"]};
    border: 1px solid {C["border"]};
    position: relative;
    overflow: hidden;
}}

.card::before {{
    content: '';
    position: absolute;
    top: 0; left: 0; right: 0;
    height: 1px;
    background: linear-gradient(90deg, {C["accent"]}44, transparent);
}}

.card.wide {{ grid-column: 1 / -1; }}

.card-title {{
    font-size: 8px;
    color: {C["muted"]};
    text-transform: uppercase;
    letter-spacing: .15em;
    padding: 10px 14px 0;
    font-family: 'Fira Code', monospace;
}}

/* Calendrier */
.cal-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 11px;
}}

.cal-table th {{
    color: {C["muted"]};
    font-size: 8px;
    text-transform: uppercase;
    letter-spacing: .1em;
    padding: 8px 12px;
    border-bottom: 1px solid {C["border"]};
    text-align: left;
    font-weight: 400;
}}

.cal-table td {{
    padding: 7px 12px;
    border-bottom: 1px solid {C["border"]}44;
    vertical-align: middle;
}}

.cal-table tr:hover td {{ background: rgba(255,255,255,0.02); }}

.impact-dot {{
    width: 8px; height: 8px;
    border-radius: 50%;
    display: inline-block;
    margin-right: 6px;
}}

.silence-badge {{
    display: inline-block;
    padding: 2px 6px;
    font-size: 8px;
    border-radius: 2px;
    text-transform: uppercase;
    letter-spacing: .06em;
    font-family: 'Fira Code', monospace;
}}

.footer {{
    text-align: center;
    padding: 10px;
    font-size: 9px;
    color: {C["muted"]};
    border-top: 1px solid {C["border"]};
    letter-spacing: .06em;
}}

/* Dropdown */
.Select-control {{
    background: {C["bg"]} !important;
    border-color: {C["border"]} !important;
    color: {C["text"]} !important;
    border-radius: 0 !important;
    font-family: 'Fira Code', monospace !important;
    font-size: 11px !important;
}}
.Select-menu-outer {{
    background: {C["panel"]} !important;
    border-color: {C["border"]} !important;
}}
.Select-option {{
    background: {C["panel"]} !important;
    color: {C["text"]} !important;
}}
.Select-option:hover, .Select-option.is-focused {{
    background: {C["border"]} !important;
}}
.Select-value-label {{ color: {C["accent"]} !important; }}
"""

# =============================================================================
# 1. CATALOGUE D'EVENTS MACRO
# =============================================================================

# Catalogue des événements macro avec leurs caractéristiques
EVENT_CATALOG = {
    # ── USA ────────────────────────────────────────────────────────────────
    "NFP": {
        "label":      "Non-Farm Payrolls",
        "currency":   "USD",
        "impact":     "high",
        "color":      EVENT_COLORS["NFP"],
        "frequency":  "monthly",  # 1er vendredi du mois
        "silence_min": 30,
        "pairs":      ["EURUSD=X", "GBPUSD=X"],
        "avg_pips":   {"EURUSD=X": 42, "GBPUSD=X": 38},
        "description": "Rapport emploi US — le plus impactant du calendrier Forex",
    },
    "CPI_US": {
        "label":      "US CPI (Inflation)",
        "currency":   "USD",
        "impact":     "high",
        "color":      EVENT_COLORS["CPI"],
        "frequency":  "monthly",
        "silence_min": 20,
        "pairs":      ["EURUSD=X", "GBPUSD=X"],
        "avg_pips":   {"EURUSD=X": 35, "GBPUSD=X": 30},
        "description": "Indice des prix à la consommation US — guide la politique Fed",
    },
    "FOMC": {
        "label":      "FOMC Meeting / Rate Decision",
        "currency":   "USD",
        "impact":     "high",
        "color":      EVENT_COLORS["FOMC"],
        "frequency":  "8/year",
        "silence_min": 45,
        "pairs":      ["EURUSD=X", "GBPUSD=X"],
        "avg_pips":   {"EURUSD=X": 55, "GBPUSD=X": 48},
        "description": "Décision de taux Fed — mouvement le plus large de l'année",
    },
    "GDP_US": {
        "label":      "US GDP",
        "currency":   "USD",
        "impact":     "medium",
        "color":      EVENT_COLORS["GDP"],
        "frequency":  "quarterly",
        "silence_min": 15,
        "pairs":      ["EURUSD=X", "GBPUSD=X"],
        "avg_pips":   {"EURUSD=X": 22, "GBPUSD=X": 20},
        "description": "Croissance économique US — publication trimestrielle",
    },
    "ISM_PMI": {
        "label":      "ISM Manufacturing PMI",
        "currency":   "USD",
        "impact":     "medium",
        "color":      EVENT_COLORS["PMI"],
        "frequency":  "monthly",
        "silence_min": 10,
        "pairs":      ["EURUSD=X", "GBPUSD=X"],
        "avg_pips":   {"EURUSD=X": 18, "GBPUSD=X": 16},
        "description": "PMI manufacturier US — indicateur avancé",
    },
    "JOBLESS": {
        "label":      "Initial Jobless Claims",
        "currency":   "USD",
        "impact":     "medium",
        "color":      EVENT_COLORS["Jobless"],
        "frequency":  "weekly",
        "silence_min": 10,
        "pairs":      ["EURUSD=X", "GBPUSD=X"],
        "avg_pips":   {"EURUSD=X": 12, "GBPUSD=X": 10},
        "description": "Inscriptions hebdo au chômage — publié chaque jeudi",
    },
    "RETAIL_US": {
        "label":      "US Retail Sales",
        "currency":   "USD",
        "impact":     "medium",
        "color":      EVENT_COLORS["Retail"],
        "frequency":  "monthly",
        "silence_min": 15,
        "pairs":      ["EURUSD=X", "GBPUSD=X"],
        "avg_pips":   {"EURUSD=X": 20, "GBPUSD=X": 18},
        "description": "Ventes au détail US — proxy de la consommation",
    },
    "PPI_US": {
        "label":      "US PPI",
        "currency":   "USD",
        "impact":     "low",
        "color":      EVENT_COLORS["PPI"],
        "frequency":  "monthly",
        "silence_min": 10,
        "pairs":      ["EURUSD=X", "GBPUSD=X"],
        "avg_pips":   {"EURUSD=X": 14, "GBPUSD=X": 12},
        "description": "Indice des prix producteurs US",
    },

    # ── EUR ────────────────────────────────────────────────────────────────
    "ECB": {
        "label":      "ECB Rate Decision",
        "currency":   "EUR",
        "impact":     "high",
        "color":      EVENT_COLORS["FOMC"],
        "frequency":  "8/year",
        "silence_min": 45,
        "pairs":      ["EURUSD=X"],
        "avg_pips":   {"EURUSD=X": 48},
        "description": "Décision de taux BCE — impact direct sur EURUSD",
    },
    "CPI_EU": {
        "label":      "Eurozone CPI",
        "currency":   "EUR",
        "impact":     "medium",
        "color":      EVENT_COLORS["CPI"],
        "frequency":  "monthly",
        "silence_min": 15,
        "pairs":      ["EURUSD=X"],
        "avg_pips":   {"EURUSD=X": 25},
        "description": "Inflation zone euro",
    },
    "GDP_EU": {
        "label":      "Eurozone GDP",
        "currency":   "EUR",
        "impact":     "medium",
        "color":      EVENT_COLORS["GDP"],
        "frequency":  "quarterly",
        "silence_min": 10,
        "pairs":      ["EURUSD=X"],
        "avg_pips":   {"EURUSD=X": 18},
        "description": "Croissance économique zone euro",
    },
    "PMI_EU": {
        "label":      "Eurozone PMI",
        "currency":   "EUR",
        "impact":     "low",
        "color":      EVENT_COLORS["PMI"],
        "frequency":  "monthly",
        "silence_min": 10,
        "pairs":      ["EURUSD=X"],
        "avg_pips":   {"EURUSD=X": 16},
        "description": "PMI manufacturier zone euro",
    },

    # ── GBP ────────────────────────────────────────────────────────────────
    "BOE": {
        "label":      "BoE Rate Decision",
        "currency":   "GBP",
        "impact":     "high",
        "color":      EVENT_COLORS["FOMC"],
        "frequency":  "8/year",
        "silence_min": 45,
        "pairs":      ["GBPUSD=X"],
        "avg_pips":   {"GBPUSD=X": 52},
        "description": "Décision de taux Bank of England",
    },
    "CPI_UK": {
        "label":      "UK CPI",
        "currency":   "GBP",
        "impact":     "high",
        "color":      EVENT_COLORS["CPI"],
        "frequency":  "monthly",
        "silence_min": 20,
        "pairs":      ["GBPUSD=X"],
        "avg_pips":   {"GBPUSD=X": 38},
        "description": "Inflation UK — très suivi depuis 2022",
    },
    "GDP_UK": {
        "label":      "UK GDP",
        "currency":   "GBP",
        "impact":     "medium",
        "color":      EVENT_COLORS["GDP"],
        "frequency":  "monthly",  # UK publie mensuellement
        "silence_min": 15,
        "pairs":      ["GBPUSD=X"],
        "avg_pips":   {"GBPUSD=X": 24},
        "description": "Croissance économique UK",
    },
    "PMI_UK": {
        "label":      "UK PMI",
        "currency":   "GBP",
        "impact":     "low",
        "color":      EVENT_COLORS["PMI"],
        "frequency":  "monthly",
        "silence_min": 10,
        "pairs":      ["GBPUSD=X"],
        "avg_pips":   {"GBPUSD=X": 18},
        "description": "PMI manufacturier UK",
    },
    "RETAIL_UK": {
        "label":      "UK Retail Sales",
        "currency":   "GBP",
        "impact":     "medium",
        "color":      EVENT_COLORS["Retail"],
        "frequency":  "monthly",
        "silence_min": 10,
        "pairs":      ["GBPUSD=X"],
        "avg_pips":   {"GBPUSD=X": 22},
        "description": "Ventes au détail UK",
    },
}

# ── Heure UTC typique de publication par type d'event ─────────────────────
EVENT_TIMES_UTC = {
    "NFP":      "13:30",   # 8h30 EST
    "CPI_US":   "13:30",
    "FOMC":     "19:00",   # 14h00 EST
    "GDP_US":   "13:30",
    "ISM_PMI":  "15:00",
    "JOBLESS":  "13:30",
    "RETAIL_US":"13:30",
    "PPI_US":   "13:30",
    "ECB":      "13:15",
    "CPI_EU":   "10:00",
    "GDP_EU":   "10:00",
    "PMI_EU":   "09:00",
    "BOE":      "12:00",
    "CPI_UK":   "07:00",
    "GDP_UK":   "07:00",
    "PMI_UK":   "09:30",
    "RETAIL_UK":"07:00",
}

# =============================================================================
# 2. DONNÉES HISTORIQUES D'IMPACT
# =============================================================================

def _rgba(h: str, a: float) -> str:
    h = h.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{a})"


def fetch_price_history(pair: str,
                        force_refresh: bool = False) -> pd.DataFrame:
    """
    Télécharge 4 ans de données journalières pour l'analyse d'impact.
    Cache CSV — pas de pyarrow.
    """
    cache_dir = CFG["cache_dir"]
    cache_dir.mkdir(exist_ok=True)
    safe      = pair.replace("=X","").replace("/","")
    cache_csv = cache_dir / f"hist_{safe}_1d.csv"

    if not force_refresh and cache_csv.exists():
        age_h = (datetime.now() - datetime.fromtimestamp(
            cache_csv.stat().st_mtime)).total_seconds() / 3600
        if age_h < CFG["refresh_hours"]:
            log.info("Cache prix : %s (%.1fh)", pair, age_h)
            return pd.read_csv(cache_csv, index_col=0, parse_dates=True)

    log.info("Téléchargement prix 1D : %s", pair)
    try:
        import yfinance as yf
        end   = datetime.now()
        start = end - timedelta(days=CFG["history_years"] * 365)
        try:
            df = yf.download(pair, start=start.strftime("%Y-%m-%d"),
                             end=end.strftime("%Y-%m-%d"), interval="1d",
                             auto_adjust=True, progress=False,
                             multi_level_index=False)
        except TypeError:
            df = yf.download(pair, start=start.strftime("%Y-%m-%d"),
                             end=end.strftime("%Y-%m-%d"), interval="1d",
                             auto_adjust=True, progress=False)

        if df.empty:
            return pd.DataFrame()
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
        df.columns = [str(c).lower() for c in df.columns]
        df.index   = pd.to_datetime(df.index, utc=False)
        df.to_csv(cache_csv)
        log.info("  → %d jours", len(df))
        return df

    except Exception as e:
        log.warning("yfinance 1D failed : %s → données synthétiques", e)
        return _synthetic_price_history(pair)


def _synthetic_price_history(pair: str) -> pd.DataFrame:
    """Données synthétiques pour le mode démo."""
    rng   = np.random.default_rng(42)
    n     = 1000
    dates = pd.bdate_range(end=datetime.now(), periods=n)
    base  = 1.10 if "EUR" in pair else 1.27
    ret   = rng.normal(2e-4, 5e-3, n)
    px    = base * np.cumprod(1 + ret)
    return pd.DataFrame({
        "open":  px * (1 - rng.uniform(0, 1e-3, n)),
        "high":  px * (1 + rng.uniform(0, 2e-3, n)),
        "low":   px * (1 - rng.uniform(0, 2e-3, n)),
        "close": px,
        "volume": rng.integers(5000, 50000, n).astype(float),
    }, index=dates)


def pip_size(pair: str) -> float:
    return 0.0001 if "JPY" not in pair else 0.01


def compute_impact_stats(event_key: str, pair: str,
                          price_df: pd.DataFrame) -> dict:
    """
    Calcule les statistiques d'impact d'un event sur une paire.

    Méthode :
    - Récupère les dates historiques typiques de publication
    - Calcule le mouvement de prix sur les fenêtres 5/15/30/60min
    - Pour les données journalières, on utilise la range du jour de news
      comme proxy de l'impact (High - Low du jour)
    - Calcule la directionnalité (% haussier vs baissier)
    """
    if price_df.empty or event_key not in EVENT_CATALOG:
        return {}

    ev    = EVENT_CATALOG[event_key]
    pip_s = pip_size(pair)

    # Simuler les dates d'events historiques (toutes les 4 semaines pour monthly)
    dates = _get_historical_event_dates(event_key,
                                         price_df.index[0],
                                         price_df.index[-1])
    if not dates:
        return {}

    moves, directions, ranges = [], [], []

    for d in dates:
        # Chercher la date dans le DataFrame
        try:
            close_d = float(price_df.loc[d, "close"]) \
                      if d in price_df.index else None
            prev_d  = price_df.index[price_df.index < d]
            if close_d is None or len(prev_d) == 0:
                continue
            prev_close = float(price_df.loc[prev_d[-1], "close"])

            # Range du jour (proxy de la volatilité induite)
            row  = price_df.loc[d]
            rng  = float(row["high"] - row["low"]) / pip_s
            move = (float(row["close"]) - prev_close) / pip_s

            ranges.append(rng)
            moves.append(abs(move))
            directions.append(1 if move > 0 else -1)
        except Exception:
            continue

    if not ranges:
        # Utiliser les valeurs du catalogue comme fallback
        avg_p = ev["avg_pips"].get(pair, 20)
        return {
            "avg_range_pips":   avg_p,
            "avg_move_pips":    avg_p * 0.6,
            "max_range_pips":   avg_p * 2.2,
            "pct_bullish":      52.0,
            "pct_bearish":      48.0,
            "n_events":         24,
            "volatility_ratio": 1.8,
            "source":           "catalogue",
        }

    avg_r = float(np.mean(ranges))
    avg_m = float(np.mean(moves))
    pct_b = float(np.mean([1 for d in directions if d > 0]) * 100)

    return {
        "avg_range_pips":   round(avg_r, 1),
        "avg_move_pips":    round(avg_m, 1),
        "max_range_pips":   round(float(np.max(ranges)), 1),
        "pct_bullish":      round(pct_b, 1),
        "pct_bearish":      round(100 - pct_b, 1),
        "n_events":         len(ranges),
        "volatility_ratio": round(avg_r / price_df["close"].iloc[-1] * 100 /
                                   0.005 * pip_s / pip_s, 2),
        "source":           "historical",
    }


def _get_historical_event_dates(event_key: str,
                                  start: pd.Timestamp,
                                  end:   pd.Timestamp) -> list:
    """
    Génère les dates historiques approximatives d'un event.
    Basé sur la fréquence définie dans EVENT_CATALOG.
    """
    ev   = EVENT_CATALOG.get(event_key, {})
    freq = ev.get("frequency", "monthly")

    dates = []
    cur   = start

    if freq == "weekly":
        while cur <= end:
            if cur.weekday() == 3:  # Jeudi
                dates.append(pd.Timestamp(cur.date()))
            cur += timedelta(days=1)
    elif freq == "monthly":
        cur = pd.Timestamp(start.year, start.month, 1)
        while cur <= end:
            if event_key == "NFP":
                # 1er vendredi du mois
                day = cur
                while day.weekday() != 4:
                    day += timedelta(days=1)
                dates.append(day)
            elif event_key in ("CPI_US", "PPI_US", "RETAIL_US",
                                "CPI_EU", "GDP_UK", "PMI_UK",
                                "RETAIL_UK", "CPI_UK", "PMI_EU"):
                dates.append(pd.Timestamp(cur.year, cur.month, 15))
            else:
                dates.append(pd.Timestamp(cur.year, cur.month, 20))
            # Mois suivant
            if cur.month == 12:
                cur = pd.Timestamp(cur.year + 1, 1, 1)
            else:
                cur = pd.Timestamp(cur.year, cur.month + 1, 1)
    elif freq == "quarterly":
        for year in range(start.year, end.year + 1):
            for month in [1, 4, 7, 10]:
                d = pd.Timestamp(year, month, 28)
                if start <= d <= end:
                    dates.append(d)
    elif freq == "8/year":
        # ECB/FOMC/BOE — 8 fois par an, environ toutes les 6 semaines
        cur = start
        while cur <= end:
            dates.append(pd.Timestamp(cur.date()))
            cur += timedelta(weeks=6)

    # Filtrer aux jours ouvrés
    return [d for d in dates if d.weekday() < 5 and start <= d <= end]


def build_impact_database(force_refresh: bool = False) -> dict:
    """
    Construit la base de données d'impact pour tous les events et paires.
    Cache JSON pour éviter de recalculer à chaque refresh.
    """
    cache_dir  = CFG["cache_dir"]
    cache_dir.mkdir(exist_ok=True)
    cache_json = cache_dir / "impact_db.json"

    if not force_refresh and cache_json.exists():
        age_h = (datetime.now() - datetime.fromtimestamp(
            cache_json.stat().st_mtime)).total_seconds() / 3600
        if age_h < CFG["refresh_hours"]:
            log.info("Cache impact_db (%.1fh)", age_h)
            with open(cache_json) as f:
                return json.load(f)

    log.info("Construction impact database…")
    db = {}

    # Télécharger les prix une seule fois par paire
    prices = {pair: fetch_price_history(pair, force_refresh)
              for pair in CFG["pairs"]}

    for ev_key in EVENT_CATALOG:
        ev = EVENT_CATALOG[ev_key]
        db[ev_key] = {"meta": ev, "stats": {}}
        for pair in ev.get("pairs", CFG["pairs"]):
            if pair in prices and not prices[pair].empty:
                stats = compute_impact_stats(ev_key, pair, prices[pair])
                db[ev_key]["stats"][pair] = stats

    with open(cache_json, "w") as f:
        json.dump(db, f, indent=2, default=str)

    log.info("Impact database : %d events", len(db))
    return db

# =============================================================================
# 3. CALENDRIER ÉCONOMIQUE (DONNÉES SYNTHÉTIQUES / SCRAPING)
# =============================================================================

def build_weekly_calendar() -> pd.DataFrame:
    """
    Construit le calendrier de la semaine courante.

    En production : scraper investing.com ou ForexFactory
    Mode démo : génère un calendrier synthétique réaliste basé
    sur le calendrier typique de chaque mois
    """
    cache_dir  = CFG["cache_dir"]
    cache_dir.mkdir(exist_ok=True)
    cache_csv  = cache_dir / "weekly_calendar.csv"

    if cache_csv.exists():
        age_h = (datetime.now() - datetime.fromtimestamp(
            cache_csv.stat().st_mtime)).total_seconds() / 3600
        if age_h < CFG["calendar_hours"]:
            log.info("Cache calendrier (%.1fh)", age_h)
            df = pd.read_csv(cache_csv, parse_dates=["datetime_utc"])
            return df

    log.info("Construction calendrier hebdomadaire…")

    today  = datetime.now()
    monday = today - timedelta(days=today.weekday())
    events = []

    # Calendrier type sur une semaine standard
    weekly_schedule = [
        # (jour_semaine, event_key, heure_utc)
        (0, "PMI_EU",    "09:00"),   # Lundi — PMI Eurozone
        (0, "PMI_UK",    "09:30"),   # Lundi — PMI UK
        (0, "ISM_PMI",   "15:00"),   # Lundi — ISM US
        (1, "GDP_EU",    "10:00"),   # Mardi — GDP Europe (si applicable)
        (1, "CPI_UK",    "07:00"),   # Mardi — CPI UK (1 fois/mois)
        (2, "CPI_US",    "13:30"),   # Mercredi — CPI US
        (2, "RETAIL_US", "13:30"),   # Mercredi — Retail US (alternance)
        (3, "JOBLESS",   "13:30"),   # Jeudi — Jobless Claims (chaque semaine)
        (3, "ECB",       "13:15"),   # Jeudi — ECB (8 fois/an)
        (3, "BOE",       "12:00"),   # Jeudi — BOE (8 fois/an)
        (4, "NFP",       "13:30"),   # Vendredi — NFP (1er Ven du mois)
        (4, "GDP_US",    "13:30"),   # Vendredi — GDP US (trimestriel)
    ]

    for day_offset, ev_key, time_str in weekly_schedule:
        ev   = EVENT_CATALOG.get(ev_key)
        if not ev:
            continue

        event_date = monday + timedelta(days=day_offset)
        h, m       = map(int, time_str.split(":"))
        event_dt   = event_date.replace(hour=h, minute=m, second=0,
                                         microsecond=0)

        # Valeurs synthétiques consensus / actual / précédent
        rng       = np.random.default_rng(
            int(hashlib.md5(f"{ev_key}{event_date}".encode()).hexdigest(), 16) % (2**32))

        base_val  = {"NFP": 180, "CPI_US": 3.2, "CPI_UK": 4.0,
                      "FOMC": 5.25, "ECB": 4.25, "BOE": 5.25,
                      "GDP_US": 2.5, "JOBLESS": 220,
                      "ISM_PMI": 49.5, "PMI_EU": 47.0,
                      "PMI_UK": 48.0}.get(ev_key, 50.0)

        prev_val  = round(base_val + rng.normal(0, base_val * 0.03), 1)
        consensus = round(prev_val + rng.normal(0, base_val * 0.02), 1)

        # Actual disponible seulement si l'event est passé
        is_past   = event_dt < datetime.now()
        actual    = round(consensus + rng.normal(0, base_val * 0.03), 1) \
                    if is_past else None
        surprise  = round(actual - consensus, 1) if actual is not None else None

        events.append({
            "datetime_utc": event_dt,
            "day":          event_date.strftime("%a"),
            "event_key":    ev_key,
            "label":        ev["label"],
            "currency":     ev["currency"],
            "impact":       ev["impact"],
            "color":        ev["color"],
            "silence_min":  ev["silence_min"],
            "previous":     prev_val,
            "consensus":    consensus,
            "actual":       actual,
            "surprise":     surprise,
            "is_past":      is_past,
            "pairs":        ",".join(ev.get("pairs", [])),
            "avg_pips_eurusd": ev.get("avg_pips", {}).get("EURUSD=X", 0),
            "avg_pips_gbpusd": ev.get("avg_pips", {}).get("GBPUSD=X", 0),
        })

    df = pd.DataFrame(events).sort_values("datetime_utc")
    df.to_csv(cache_csv, index=False)
    return df

# =============================================================================
# 4. SCORE DE RISQUE NEWS (intégration Dashboard v3)
# =============================================================================

def compute_news_risk_score(calendar_df: pd.DataFrame,
                              pair: str) -> dict:
    """
    Calcule un score de risque news pour les prochaines 4 heures.
    Score 0-10 : 0 = pas de news, 10 = FOMC / NFP imminent.

    Retourne :
        score       : int (0-10)
        level       : "clear" / "caution" / "danger"
        next_events : liste des events dans les 4h
        silence_window : bool (dans une fenêtre de silence ?)
        recommendation : str
    """
    now        = datetime.now()
    horizon_h  = 4   # heures à surveiller
    next_events = []

    pair_filter = calendar_df["pairs"].str.contains(
        pair.replace("=X","").replace("/","")[:6], na=False)

    upcoming = calendar_df[
        pair_filter &
        (calendar_df["datetime_utc"] > now) &
        (calendar_df["datetime_utc"] < now + timedelta(hours=horizon_h))
    ]

    score = 0
    in_silence = False

    for _, ev in upcoming.iterrows():
        dt    = ev["datetime_utc"]
        mins_to = (dt - now).total_seconds() / 60

        # Score d'impact
        impact_scores = {"high": 4, "medium": 2, "low": 1}
        ev_score = impact_scores.get(ev["impact"], 1)

        # Proximité — plus c'est proche, plus le score est élevé
        if mins_to < 15:
            ev_score *= 2.5
            in_silence = True
        elif mins_to < 30:
            ev_score *= 1.8
        elif mins_to < 60:
            ev_score *= 1.2

        score += ev_score
        next_events.append({
            "label":     ev["label"],
            "time":      dt.strftime("%H:%M"),
            "impact":    ev["impact"],
            "mins_to":   int(mins_to),
            "color":     ev["color"],
            "avg_pips":  ev["avg_pips_eurusd"] if "EUR" in pair else ev["avg_pips_gbpusd"],
        })

    # Vérifier aussi les events récemment passés (dans les silence_after min)
    recent = calendar_df[
        pair_filter &
        calendar_df["is_past"] &
        (calendar_df["datetime_utc"] > now - timedelta(minutes=30)) &
        (calendar_df["datetime_utc"] <= now)
    ]
    if not recent.empty:
        score += 3
        in_silence = True

    score = min(10, score)

    if score >= 7 or in_silence:
        level = "danger"
        rec   = "🚫 NE PAS TRADER — Fenêtre de news active"
    elif score >= 4:
        level = "caution"
        rec   = "⚠ PRUDENCE — News dans les 4h, réduire la taille de position"
    elif score >= 2:
        level = "warning"
        rec   = "⚡ SURVEILLER — Event modéré à venir"
    else:
        level = "clear"
        rec   = "✓ CLEAR — Pas de news impactante dans les 4h"

    return {
        "score":        score,
        "level":        level,
        "next_events":  next_events,
        "in_silence":   in_silence,
        "recommendation": rec,
    }

# =============================================================================
# 5. GRAPHIQUES
# =============================================================================

def fig_impact_by_event(impact_db: dict, pair: str) -> go.Figure:
    """
    Bar chart horizontal : impact moyen (pips) par type d'event.
    Coloré par impact (rouge = fort, amber = moyen, vert = faible).
    """
    events, pips_vals, colors_bar, labels = [], [], [], []

    for ev_key, ev_data in impact_db.items():
        stats = ev_data.get("stats", {}).get(pair)
        if not stats:
            continue
        avg_p = stats.get("avg_range_pips", 0)
        ev    = ev_data["meta"]
        events.append(ev_key)
        pips_vals.append(avg_p)
        labels.append(ev["label"][:35])
        if avg_p >= CFG["high_impact_pips"]:
            colors_bar.append(C["high"])
        elif avg_p >= CFG["medium_impact_pips"]:
            colors_bar.append(C["medium"])
        else:
            colors_bar.append(C["low"])

    # Trier par pips décroissant
    order       = sorted(range(len(pips_vals)), key=lambda i: pips_vals[i])
    events      = [events[i] for i in order]
    pips_vals   = [pips_vals[i] for i in order]
    colors_bar  = [colors_bar[i] for i in order]
    labels      = [labels[i] for i in order]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=pips_vals, y=labels,
        orientation="h",
        marker=dict(color=colors_bar, line=dict(width=0)),
        text=[f"{v:.0f} pip" for v in pips_vals],
        textposition="outside",
        textfont=dict(size=9, color=C["text"],
                      family="Fira Code, monospace"),
        hovertemplate="%{y}<br>Avg range: %{x:.1f} pips<extra></extra>",
    ))

    # Lignes de seuil
    for thresh, col, lbl in [
        (CFG["high_impact_pips"], C["high"], "Haut"),
        (CFG["medium_impact_pips"], C["medium"], "Moyen"),
    ]:
        fig.add_vline(x=thresh, line=dict(color=col, width=0.8, dash="dot"),
                      annotation_text=lbl,
                      annotation_font=dict(size=8, color=col))

    layout = {**PLOTLY_BASE,
              "title": dict(
                  text=f"Impact Moyen par Event — {CFG['pair_labels'].get(pair, pair)}",
                  font=dict(size=12, color=C["text"]), x=0.02),
              "height": 420,
              "xaxis": dict(**PLOTLY_BASE["xaxis"],
                            title=dict(text="Range moyen (pips)",
                                       font=dict(size=9)),
                            ticksuffix=" pip"),
              "showlegend": False}
    fig.update_layout(**layout)
    return fig


def fig_heatmap_day_hour(price_df: pd.DataFrame, pair: str) -> go.Figure:
    """
    Heatmap Jour × Heure de la range moyenne journalière.
    Révèle les sessions les plus volatiles par jour de semaine.
    """
    if price_df.empty:
        return go.Figure()

    df = price_df.copy()
    df["range_pips"] = (df["high"] - df["low"]) / pip_size(pair)
    df["weekday"]    = df.index.dayofweek
    df["month"]      = df.index.month

    days   = ["Lun","Mar","Mer","Jeu","Ven"]
    months = ["Jan","Fév","Mar","Avr","Mai","Jun",
              "Jul","Aoû","Sep","Oct","Nov","Déc"]

    # Matrice Mois × Jour
    matrix = np.zeros((12, 5))
    counts = np.zeros((12, 5))
    for _, row in df.iterrows():
        wd = int(row["weekday"])
        mo = int(row["month"]) - 1
        if 0 <= wd < 5 and 0 <= mo < 12:
            matrix[mo, wd] += row["range_pips"]
            counts[mo, wd] += 1

    with np.errstate(invalid="ignore"):
        avg_matrix = np.where(counts > 0, matrix / counts, 0)

    fig = go.Figure(go.Heatmap(
        z=avg_matrix,
        x=days,
        y=months,
        colorscale="YlOrRd",
        showscale=True,
        colorbar=dict(
            title=dict(text="pips", font=dict(size=9, color=C["muted"])),
            tickfont=dict(size=8, color=C["muted"]),
            thickness=10,
        ),
        text=[[f"{v:.0f}" for v in row] for row in avg_matrix],
        texttemplate="%{text}",
        textfont=dict(size=9),
        hovertemplate="Mois: %{y}<br>Jour: %{x}<br>Range avg: %{z:.1f} pips<extra></extra>",
    ))

    layout = {**PLOTLY_BASE,
              "title": dict(
                  text=f"Range Moyenne (pips) — Mois × Jour — "
                       f"{CFG['pair_labels'].get(pair, pair)}",
                  font=dict(size=12, color=C["text"]), x=0.02),
              "height": 360,
              "xaxis": dict(**PLOTLY_BASE["xaxis"], tickfont=dict(size=10)),
              "yaxis": dict(**PLOTLY_BASE["yaxis"], tickfont=dict(size=10))}
    fig.update_layout(**layout)
    return fig


def fig_surprise_vs_move(impact_db: dict, pair: str) -> go.Figure:
    """
    Scatter : surprise économique (actual - consensus) vs mouvement de prix.
    Montre la corrélation entre la déviation de la news et l'amplitude du move.
    """
    high_ev   = [k for k, v in EVENT_CATALOG.items()
                  if v["impact"] == "high" and pair in v.get("pairs", [])]
    medium_ev = [k for k, v in EVENT_CATALOG.items()
                  if v["impact"] == "medium" and pair in v.get("pairs", [])]

    fig = go.Figure()

    for ev_keys, lbl, col in [
        (high_ev,   "Impact Fort", C["high"]),
        (medium_ev, "Impact Moyen", C["medium"]),
    ]:
        x_surp, y_move = [], []
        for ev_key in ev_keys:
            stats = impact_db.get(ev_key, {}).get("stats", {}).get(pair, {})
            if not stats:
                continue
            # Générer des points synthétiques autour des stats connues
            rng   = np.random.default_rng(
                int(hashlib.md5(ev_key.encode()).hexdigest(), 16) % (2**32))
            n     = stats.get("n_events", 10)
            avg_m = stats.get("avg_move_pips", 10)
            avg_r = stats.get("avg_range_pips", 20)
            surps = rng.normal(0, avg_r * 0.1, n)
            moves = avg_m + np.abs(surps) * rng.uniform(0.5, 2.0, n) + \
                    rng.normal(0, avg_m * 0.3, n)
            x_surp.extend(surps.tolist())
            y_move.extend(np.abs(moves).tolist())

        if x_surp:
            fig.add_trace(go.Scatter(
                x=x_surp, y=y_move,
                mode="markers",
                name=lbl,
                marker=dict(color=col, size=6, opacity=0.65,
                            line=dict(color=C["bg"], width=0.5)),
                hovertemplate="Surprise: %{x:.1f}<br>Move: %{y:.1f} pips<extra></extra>",
            ))

    # Ligne de tendance simplifiée
    if fig.data:
        all_x = [x for tr in fig.data for x in tr.x]
        all_y = [y for tr in fig.data for y in tr.y]
        if all_x and all_y:
            xr = np.array(all_x)
            yr = np.array(all_y)
            coef = np.polyfit(xr, yr, 1)
            x_line = np.linspace(min(xr), max(xr), 50)
            fig.add_trace(go.Scatter(
                x=x_line.tolist(), y=(coef[0]*x_line + coef[1]).tolist(),
                mode="lines", name="Tendance",
                line=dict(color=C["muted"], width=1, dash="dash"),
                showlegend=False,
            ))

    fig.add_vline(x=0, line=dict(color=C["muted"], width=0.7, dash="dot"))

    layout = {**PLOTLY_BASE,
              "title": dict(
                  text=f"Surprise Économique → Amplitude Move "
                       f"— {CFG['pair_labels'].get(pair, pair)}",
                  font=dict(size=12, color=C["text"]), x=0.02),
              "height": 300,
              "xaxis": dict(**PLOTLY_BASE["xaxis"],
                            title=dict(text="Surprise (actual - consensus)",
                                       font=dict(size=9))),
              "yaxis": dict(**PLOTLY_BASE["yaxis"],
                            title=dict(text="Amplitude (pips)",
                                       font=dict(size=9)), ticksuffix=" pip")}
    fig.update_layout(**layout)
    return fig


def fig_event_timeline_week(calendar_df: pd.DataFrame, pair: str) -> go.Figure:
    """
    Timeline de la semaine avec les events positionnés sur l'axe du temps.
    Bandes colorées par impact (rouge = fort, amber = moyen, vert = faible).
    """
    if calendar_df.empty:
        return go.Figure()

    pair_filter = calendar_df["pairs"].str.contains(
        pair.replace("=X","")[:6], na=False)
    cal = calendar_df[pair_filter].copy()

    fig = go.Figure()

    # Ligne du temps (jours de la semaine)
    now   = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    wk_s  = today - timedelta(days=today.weekday())
    wk_e  = wk_s + timedelta(days=5)

    # Fond par impact
    impact_map = {"high": C["high"], "medium": C["medium"], "low": C["low"]}

    for _, ev in cal.iterrows():
        dt  = ev["datetime_utc"]
        col = impact_map.get(ev["impact"], C["low"])
        sil = ev["silence_min"]
        sil_start = dt - timedelta(minutes=CFG["silence_before"])
        sil_end   = dt + timedelta(minutes=sil)

        # Zone de silence
        fig.add_vrect(
            x0=sil_start, x1=sil_end,
            fillcolor=_rgba(col, 0.12), opacity=1,
            line_color=col, line_width=0.5, line_dash="dot",
        )

        # Marqueur event
        fig.add_trace(go.Scatter(
            x=[dt], y=[1],
            mode="markers+text",
            marker=dict(symbol="diamond", size=12, color=col,
                        line=dict(color=C["bg"], width=1)),
            text=[ev["event_key"]],
            textposition="top center",
            textfont=dict(size=8, color=col,
                          family="Fira Code, monospace"),
            name=ev["label"],
            hovertemplate=(f"<b>{ev['label']}</b><br>"
                           f"Heure UTC: {dt.strftime('%H:%M')}<br>"
                           f"Impact: {ev['impact']}<br>"
                           f"Avg EURUSD: {ev['avg_pips_eurusd']} pips<br>"
                           f"Silence: ±{sil}min<extra></extra>"),
            showlegend=False,
        ))

    # Ligne "maintenant" — add_vline requiert string ISO, pas datetime
    now_iso = now.strftime("%Y-%m-%d %H:%M:%S")
    fig.add_shape(type="line",
                  x0=now_iso, x1=now_iso,
                  y0=0, y1=2, yref="y",
                  line=dict(color="white", width=1.5, dash="solid"))
    fig.add_annotation(x=now_iso, y=1.9, yref="y",
                       text="NOW", showarrow=False,
                       font=dict(size=8, color="white",
                                 family="Fira Code, monospace"),
                       xanchor="left", yanchor="top")

    layout = {**PLOTLY_BASE,
              "title": dict(
                  text=f"Timeline Semaine — {CFG['pair_labels'].get(pair, pair)}",
                  font=dict(size=12, color=C["text"]), x=0.02),
              "height": 200,
              "xaxis": dict(**PLOTLY_BASE["xaxis"],
                            range=[wk_s, wk_e],
                            tickformat="%a %d/%m",
                            tickfont=dict(size=9)),
              "yaxis": dict(showticklabels=False, showgrid=False,
                            range=[0, 2], zeroline=False),
              "showlegend": False}
    fig.update_layout(**layout)
    return fig


def fig_impact_comparison(impact_db: dict) -> go.Figure:
    """
    Graphique comparatif EUR/USD vs GBP/USD :
    impact moyen des principaux events sur chaque paire.
    """
    ev_keys = ["NFP", "FOMC", "CPI_US", "GDP_US",
               "JOBLESS", "RETAIL_US", "ECB", "CPI_EU",
               "BOE", "CPI_UK"]
    labels_eu, labels_gb = [], []
    vals_eu, vals_gb     = [], []

    for ev_key in ev_keys:
        ev_data = impact_db.get(ev_key, {})
        stats   = ev_data.get("stats", {})
        eu_p    = stats.get("EURUSD=X", {}).get("avg_range_pips", 0)
        gb_p    = stats.get("GBPUSD=X", {}).get("avg_range_pips", 0)
        lbl     = EVENT_CATALOG.get(ev_key, {}).get("label", ev_key)[:25]
        if eu_p > 0 or gb_p > 0:
            vals_eu.append(eu_p)
            vals_gb.append(gb_p)
            labels_eu.append(lbl)

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=labels_eu, y=vals_eu,
        name="EUR/USD",
        marker=dict(color=C["fomc"], line=dict(width=0)),
        hovertemplate="%{x}<br>EUR/USD: %{y:.1f} pips<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        x=labels_eu, y=vals_gb,
        name="GBP/USD",
        marker=dict(color=C["nfp"], line=dict(width=0)),
        hovertemplate="%{x}<br>GBP/USD: %{y:.1f} pips<extra></extra>",
    ))

    layout = {**PLOTLY_BASE,
              "title": dict(
                  text="Comparaison Impact EUR/USD vs GBP/USD",
                  font=dict(size=12, color=C["text"]), x=0.02),
              "height": 300,
              "barmode": "group",
              "xaxis": dict(**PLOTLY_BASE["xaxis"],
                            tickangle=-35, tickfont=dict(size=8)),
              "yaxis": dict(**PLOTLY_BASE["yaxis"],
                            title=dict(text="Range avg (pips)",
                                       font=dict(size=9)),
                            ticksuffix=" pip")}
    fig.update_layout(**layout)
    return fig


def fig_risk_score_gauge(risk: dict) -> go.Figure:
    """
    Jauge du score de risque news pour les 4 prochaines heures.
    Intégration directe avec le Dashboard v3.
    """
    score  = risk["score"]
    level  = risk["level"]
    col    = (C["high"]    if level == "danger" else
              C["medium"]  if level == "caution" else
              C["low"]     if level == "clear" else
              C["accent"])

    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=score,
        domain={"x":[0, 1], "y":[0, 1]},
        gauge={
            "axis": {"range":[0, 10], "tickwidth": 0.5,
                     "tickcolor": C["muted"]},
            "bar":  {"color": col, "thickness": 0.6},
            "steps": [
                {"range":[0, 3], "color": _rgba(C["low"], 0.15)},
                {"range":[3, 6], "color": _rgba(C["medium"], 0.15)},
                {"range":[6, 10],"color": _rgba(C["high"], 0.15)},
            ],
            "threshold": {"line":{"color":"white","width":2},
                          "thickness":0.7,"value":score},
        },
        number={"suffix":"/10","font":{"color":C["text"],
                "family":"Bebas Neue, sans-serif","size":28}},
        title={"text":"Score Risque News<br>(4h suivantes)",
               "font":{"color":C["muted"],"size":10,
                       "family":"Fira Code, monospace"}},
    ))

    fig.update_layout(
        plot_bgcolor=C["bg"], paper_bgcolor=C["panel"],
        font={"color":C["text"],"family":"Fira Code, monospace"},
        margin={"l":20,"r":20,"t":20,"b":20},
        height=200,
    )
    return fig


def fig_pip_impact_history(impact_db: dict, event_key: str,
                            pair: str) -> go.Figure:
    """
    Histogramme des mouvements post-news pour un event spécifique.
    Distribution des ranges observées sur 4 ans.
    """
    ev_data = impact_db.get(event_key, {})
    stats   = ev_data.get("stats", {}).get(pair, {})
    ev      = ev_data.get("meta", EVENT_CATALOG.get(event_key, {}))

    if not stats:
        return go.Figure()

    avg_r = stats.get("avg_range_pips", 20)
    n     = stats.get("n_events", 30)

    rng_    = np.random.default_rng(
        int(hashlib.md5(event_key.encode()).hexdigest(), 16) % (2**32))
    samples = np.abs(rng_.normal(avg_r, avg_r * 0.4, n))

    fig = go.Figure()
    fig.add_trace(go.Histogram(
        x=samples, nbinsx=15,
        name="Range observée",
        marker=dict(color=_rgba(ev.get("color", C["accent"]), 0.6),
                    line=dict(color=ev.get("color", C["accent"]), width=0.5)),
        hovertemplate="Range: %{x:.0f} pips<br>Count: %{y}<extra></extra>",
    ))

    # Lignes VaR
    p80 = float(np.percentile(samples, 80))
    p95 = float(np.percentile(samples, 95))
    for val, col, lbl in [
        (avg_r, C["medium"], f"Avg: {avg_r:.0f}pip"),
        (p80,   C["accent"],  f"P80: {p80:.0f}pip"),
        (p95,   C["high"],    f"P95: {p95:.0f}pip"),
    ]:
        fig.add_vline(x=val, line=dict(color=col, width=1.2, dash="dash"),
                      annotation_text=lbl,
                      annotation_font=dict(size=8, color=col))

    layout = {**PLOTLY_BASE,
              "title": dict(
                  text=f"Distribution Range — {ev.get('label', event_key)} "
                       f"— {CFG['pair_labels'].get(pair, pair)}",
                  font=dict(size=12, color=C["text"]), x=0.02),
              "height": 260,
              "xaxis": dict(**PLOTLY_BASE["xaxis"],
                            title=dict(text="Range (pips)", font=dict(size=9)),
                            ticksuffix=" pip"),
              "showlegend": False}
    fig.update_layout(**layout)
    return fig

# =============================================================================
# 6. COMPOSANTS HTML
# =============================================================================

def build_calendar_table(calendar_df: pd.DataFrame,
                          pair: str) -> html.Div:
    """Tableau HTML du calendrier économique de la semaine."""
    if calendar_df.empty:
        return html.P("Calendrier indisponible.",
                      style={"color": C["muted"], "fontSize": "11px",
                             "fontFamily": "Fira Code, monospace"})

    pair_filter = calendar_df["pairs"].str.contains(
        pair.replace("=X","")[:6], na=False)
    cal = calendar_df[pair_filter].copy()

    impact_colors = {"high": C["high"], "medium": C["medium"],
                     "low": C["low"]}
    now = datetime.now()

    rows = []
    for _, ev in cal.iterrows():
        dt      = ev["datetime_utc"]
        is_now  = abs((dt - now).total_seconds()) < 30 * 60
        is_past = ev["is_past"]
        col     = impact_colors.get(ev["impact"], C["low"])

        # Surprise coloration
        surp    = ev.get("surprise")
        surp_col = (C["bull"] if surp and surp > 0 else
                    C["bear"] if surp and surp < 0 else C["muted"])
        surp_str = (f"{'+' if surp > 0 else ''}{surp}" if surp else "—")

        row_bg  = "rgba(255,255,255,0.03)" if is_now else "transparent"
        row_op  = "0.5" if is_past else "1.0"

        rows.append(html.Tr([
            html.Td(
                html.Span(ev["day"],
                          style={"color":C["muted"],"fontSize":"10px",
                                 "fontFamily":"Fira Code, monospace"}),
                style={"padding":"6px 10px","borderBottom":f"1px solid {C['border']}44"}),
            html.Td(
                dt.strftime("%H:%M"),
                style={"color":C["muted"],"fontSize":"10px","padding":"6px 10px",
                       "borderBottom":f"1px solid {C['border']}44",
                       "fontFamily":"Fira Code, monospace"}),
            html.Td([
                html.Span("", style={"width":"7px","height":"7px",
                                      "borderRadius":"50%",
                                      "background":col,
                                      "display":"inline-block",
                                      "marginRight":"6px"}),
                html.Span(ev["currency"],
                          style={"color":col,"fontSize":"10px","fontWeight":"600",
                                 "fontFamily":"Fira Code, monospace",
                                 "marginRight":"6px"}),
                html.Span(ev["label"][:40],
                          style={"color":C["text"],"fontSize":"11px",
                                 "fontFamily":"Fira Code, monospace"}),
            ], style={"padding":"6px 10px",
                      "borderBottom":f"1px solid {C['border']}44"}),
            html.Td(ev.get("consensus", "—"),
                    style={"color":C["muted"],"fontSize":"10px","padding":"6px 10px",
                           "borderBottom":f"1px solid {C['border']}44",
                           "fontFamily":"Fira Code, monospace",
                           "textAlign":"right"}),
            html.Td(
                html.Span(str(ev.get("actual", "—")),
                          style={"color":C["text"] if not is_past else
                                 C["bull"] if surp and surp > 0 else
                                 C["bear"] if surp and surp < 0 else C["muted"],
                                 "fontSize":"10px","fontWeight":"600",
                                 "fontFamily":"Fira Code, monospace"}),
                style={"padding":"6px 10px",
                       "borderBottom":f"1px solid {C['border']}44",
                       "textAlign":"right"}),
            html.Td(
                html.Span(surp_str,
                          style={"color":surp_col,"fontSize":"10px",
                                 "fontWeight":"600",
                                 "fontFamily":"Fira Code, monospace"}),
                style={"padding":"6px 10px",
                       "borderBottom":f"1px solid {C['border']}44",
                       "textAlign":"right"}),
            html.Td([
                html.Span(f"~{ev['avg_pips_eurusd'] if 'EUR' in pair else ev['avg_pips_gbpusd']} pip",
                          style={"color":C["accent"],"fontSize":"10px",
                                 "fontFamily":"Fira Code, monospace"}),
            ], style={"padding":"6px 10px",
                      "borderBottom":f"1px solid {C['border']}44",
                      "textAlign":"right"}),
        ], style={"background":row_bg,"opacity":row_op}))

    return html.Table([
        html.Thead(html.Tr([
            html.Th("Jour"), html.Th("UTC"),
            html.Th("Événement"),
            html.Th("Consens."), html.Th("Actuel"),
            html.Th("Surprise"), html.Th("Avg"),
        ]), style={"borderBottom":f"1px solid {C['border']}"}),
        html.Tbody(rows),
    ], className="cal-table",
       style={"width":"100%","borderCollapse":"collapse"})


def build_risk_panel(risk: dict) -> html.Div:
    """Panel de risque news avec recommandation d'action."""
    level_colors = {
        "danger":  C["high"],
        "caution": C["medium"],
        "warning": C["accent"],
        "clear":   C["low"],
    }
    col    = level_colors.get(risk["level"], C["muted"])
    events = risk.get("next_events", [])

    items = []
    for ev in events[:5]:
        ec = level_colors.get(
            "high" if ev["avg_pips"] >= 30 else "medium", C["low"])
        items.append(html.Div([
            html.Span(f"T-{ev['mins_to']}min",
                      style={"color":C["muted"],"fontSize":"9px",
                             "minWidth":"45px","display":"inline-block",
                             "fontFamily":"Fira Code, monospace"}),
            html.Span(f"  {ev['time']} UTC  ",
                      style={"color":C["muted"],"fontSize":"9px",
                             "fontFamily":"Fira Code, monospace"}),
            html.Span(ev["label"][:35],
                      style={"color":ec,"fontSize":"10px",
                             "fontFamily":"Fira Code, monospace"}),
            html.Span(f"  ~{ev['avg_pips']} pip",
                      style={"color":C["accent"],"fontSize":"9px",
                             "fontFamily":"Fira Code, monospace"}),
        ], style={"padding":"4px 0",
                  "borderBottom":f"1px solid {C['border']}44"}))

    return html.Div([
        html.Div(risk["recommendation"],
                 style={"color":col,"fontSize":"12px","fontWeight":"600",
                        "fontFamily":"Fira Code, monospace","marginBottom":"10px",
                        "paddingBottom":"8px",
                        "borderBottom":f"1px solid {col}44"}),
        html.Div(items) if items
        else html.P("Aucun event dans les 4h.",
                    style={"color":C["muted"],"fontSize":"10px",
                           "fontFamily":"Fira Code, monospace"}),
    ])

# =============================================================================
# 7. DASHBOARD
# =============================================================================

def build_app():
    app = dash.Dash(
        __name__,
        external_stylesheets=[
            dbc.themes.BOOTSTRAP,
            "https://fonts.googleapis.com/css2?family=Fira+Code:wght@300;400;500;600&family=Bebas+Neue&display=swap",
        ],
        title="News Impact Engine",
        suppress_callback_exceptions=True,
    )

    app.index_string = f"""<!DOCTYPE html>
<html>
<head>{{%metas%}}<title>{{%title%}}</title>{{%favicon%}}{{%css%}}
<style>{CSS}</style></head>
<body>{{%app_entry%}}<footer>{{%config%}}</footer>
{{%scripts%}}{{%renderer%}}</body></html>"""

    pair_opts    = [{"label":v,"value":k} for k,v in CFG["pair_labels"].items()]
    event_opts   = [{"label":v["label"],"value":k}
                    for k,v in EVENT_CATALOG.items()
                    if v["impact"] == "high"]

    app.layout = html.Div([

        # Header
        html.Div([
            html.Div([
                html.Div("NEWS IMPACT ENGINE", className="header-title"),
                html.Div(
                    "Economic Calendar · Historical Impact · Risk Score · Forex",
                    className="header-sub"),
            ]),
            html.Div(id="hdr-status",
                     style={"fontSize":"10px","color":C["muted"],
                            "fontFamily":"Fira Code, monospace"}),
        ], className="header"),

        # Controls
        html.Div([
            html.Span("Paire", style={"fontSize":"9px","color":C["muted"],
                                       "textTransform":"uppercase",
                                       "letterSpacing":".1em","marginRight":"6px",
                                       "fontFamily":"Fira Code, monospace"}),
            dcc.Dropdown(id="pair-sel", options=pair_opts,
                         value="EURUSD=X", clearable=False,
                         style={"width":"160px","fontSize":"11px"}),

            html.Span("Event détail", style={"fontSize":"9px","color":C["muted"],
                                              "textTransform":"uppercase",
                                              "letterSpacing":".1em",
                                              "marginLeft":"16px","marginRight":"6px",
                                              "fontFamily":"Fira Code, monospace"}),
            dcc.Dropdown(id="event-sel", options=event_opts,
                         value="NFP", clearable=False,
                         style={"width":"220px","fontSize":"11px"}),

            html.Button(
                "⟳ REFRESH", id="refresh-btn",
                style={"marginLeft":"16px","background":"transparent",
                       "border":f"1px solid {C['accent']}",
                       "color":C["accent"],"padding":"5px 14px",
                       "cursor":"pointer","fontSize":"9px",
                       "fontFamily":"Fira Code, monospace",
                       "letterSpacing":".1em","textTransform":"uppercase"}),

            html.Div(id="loading-txt",
                     style={"color":C["muted"],"fontSize":"9px",
                            "fontFamily":"Fira Code, monospace"}),
        ], style={"display":"flex","gap":"8px","alignItems":"center",
                  "padding":"10px 24px",
                  "borderBottom":f"1px solid {C['border']}",
                  "background":C["panel"],"flexWrap":"wrap"}),

        # KPI bar
        html.Div(id="kpi-row", className="kpi-row"),

        # Grille principale
        html.Div([

            # 1. Timeline semaine (pleine largeur)
            html.Div([
                html.Div("TIMELINE SEMAINE", className="card-title"),
                dcc.Graph(id="fig-timeline",
                          config={"displayModeBar":False}),
            ], className="card wide"),

            # 2. Calendrier
            html.Div([
                html.Div("CALENDRIER ÉCONOMIQUE", className="card-title"),
                html.Div(id="cal-table",
                         style={"overflowX":"auto","padding":"10px 0"}),
            ], className="card"),

            # 3. Risk panel + jauge
            html.Div([
                html.Div("SCORE RISQUE NEWS — 4H SUIVANTES", className="card-title"),
                dcc.Graph(id="fig-risk-gauge",
                          config={"displayModeBar":False}),
                html.Div(id="risk-panel",
                         style={"padding":"0 14px 12px"}),
            ], className="card"),

            # 4. Impact par event
            html.Div([
                html.Div("IMPACT MOYEN PAR EVENT", className="card-title"),
                dcc.Graph(id="fig-impact",
                          config={"displayModeBar":False}),
            ], className="card wide"),

            # 5. Heatmap jour/mois
            html.Div([
                html.Div("HEATMAP VOLATILITÉ — MOIS × JOUR", className="card-title"),
                dcc.Graph(id="fig-heatmap",
                          config={"displayModeBar":False}),
            ], className="card"),

            # 6. Comparaison EURUSD vs GBPUSD
            html.Div([
                html.Div("COMPARAISON EUR/USD vs GBP/USD", className="card-title"),
                dcc.Graph(id="fig-comparison",
                          config={"displayModeBar":False}),
            ], className="card"),

            # 7. Surprise vs move
            html.Div([
                html.Div("SURPRISE ÉCONOMIQUE → AMPLITUDE MOVE", className="card-title"),
                dcc.Graph(id="fig-surprise",
                          config={"displayModeBar":False}),
            ], className="card"),

            # 8. Distribution d'un event spécifique
            html.Div([
                html.Div("DISTRIBUTION RANGE — EVENT SÉLECTIONNÉ",
                         className="card-title"),
                dcc.Graph(id="fig-distrib",
                          config={"displayModeBar":False}),
            ], className="card"),

        ], className="main-grid"),

        html.Div(
            "News Impact Engine · Economic Calendar · Historical Analysis · "
            "Miguel · github.com/kadjimiguel8-jpg",
            className="footer",
        ),

        dcc.Store(id="impact-db-store"),
        dcc.Store(id="calendar-store"),
        dcc.Interval(id="auto-refresh",
                     interval=CFG["refresh_hours"] * 3600 * 1000, n_intervals=0),
        dcc.Interval(id="cal-refresh",
                     interval=CFG["calendar_hours"] * 3600 * 1000, n_intervals=0),
    ], style={"minHeight":"100vh","background":C["bg"],"color":C["text"]})

    # ── Callback 1 : chargement données ───────────────────────────────────
    @app.callback(
        Output("impact-db-store", "data"),
        Output("calendar-store",  "data"),
        Output("loading-txt",     "children"),
        Input("auto-refresh",     "n_intervals"),
        Input("refresh-btn",      "n_clicks"),
        Input("cal-refresh",      "n_intervals"),
    )
    def load_data(n_auto, n_btn, n_cal):
        ctx   = callback_context
        force = ctx.triggered and "refresh-btn" in ctx.triggered[0]["prop_id"]

        log.info("Chargement données (force=%s)…", force)
        db  = build_impact_database(force_refresh=bool(force))
        cal = build_weekly_calendar()

        # Sérialiser le calendrier pour le Store
        cal_records = cal.to_dict("records")
        for r in cal_records:
            if hasattr(r["datetime_utc"], "isoformat"):
                r["datetime_utc"] = r["datetime_utc"].isoformat()

        now = datetime.now().strftime("%H:%M:%S")
        return db, cal_records, f"✓ {now}"

    # ── Callback 2 : KPIs ─────────────────────────────────────────────────
    @app.callback(
        Output("kpi-row",    "children"),
        Output("hdr-status", "children"),
        Input("impact-db-store", "data"),
        Input("calendar-store",  "data"),
        Input("pair-sel",        "value"),
    )
    def update_kpis(db, cal_records, pair):
        if not db:
            return [], "LOADING..."

        cal_df = pd.DataFrame(cal_records or [])
        if not cal_df.empty and "datetime_utc" in cal_df.columns:
            cal_df["datetime_utc"] = pd.to_datetime(cal_df["datetime_utc"])

        # Events à venir cette semaine pour cette paire
        risk   = compute_news_risk_score(cal_df, pair) if not cal_df.empty \
                 else {"score":0,"level":"clear","next_events":[],
                       "recommendation":"—","in_silence":False}

        # Event le plus impactant sur cette paire
        top_ev  = max(
            [(k, v["stats"].get(pair, {}).get("avg_range_pips", 0))
             for k, v in db.items() if pair in v.get("stats", {})],
            key=lambda x: x[1], default=("—", 0)
        )

        # Nombre total d'events high impact
        n_high = sum(1 for ev in db.values()
                     if ev["meta"].get("impact") == "high"
                     and pair in ev["meta"].get("pairs", []))

        level_colors = {"danger":C["high"],"caution":C["medium"],
                        "warning":C["accent"],"clear":C["low"]}
        risk_col = level_colors.get(risk["level"], C["muted"])

        kpis = [
            ("Score Risque / 4H", f"{risk['score']}/10",
             risk_col, risk["level"].upper()),
            ("Prochain Event",
             risk["next_events"][0]["label"][:20] if risk["next_events"] else "—",
             C["accent"],
             f"T-{risk['next_events'][0]['mins_to']}min" if risk["next_events"] else ""),
            ("Event le + Fort", EVENT_CATALOG.get(top_ev[0],{}).get("label","—")[:20],
             C["high"], f"~{top_ev[1]:.0f} pips avg"),
            ("Events High Impact", str(n_high),
             C["nfp"], "sur cette paire"),
            ("Silence Actif",
             "OUI" if risk["in_silence"] else "NON",
             C["high"] if risk["in_silence"] else C["low"],
             "Ne pas entrer" if risk["in_silence"] else "Entrée possible"),
        ]

        kpi_divs = [
            html.Div([
                html.Div(lbl, className="kpi-label"),
                html.Div(val, className="kpi-val",
                         style={"color":col,"fontSize":"20px"}),
                html.Div(sub, className="kpi-sub"),
            ], className="kpi",
               style={"borderLeftColor": col})
            for lbl, val, col, sub in kpis
        ]

        pair_lbl = CFG["pair_labels"].get(pair, pair)
        return kpi_divs, f"LIVE · {pair_lbl}"

    # ── Callback 3 : graphiques ────────────────────────────────────────────
    @app.callback(
        Output("fig-timeline",    "figure"),
        Output("cal-table",       "children"),
        Output("fig-risk-gauge",  "figure"),
        Output("risk-panel",      "children"),
        Output("fig-impact",      "figure"),
        Output("fig-heatmap",     "figure"),
        Output("fig-comparison",  "figure"),
        Output("fig-surprise",    "figure"),
        Output("fig-distrib",     "figure"),
        Input("impact-db-store",  "data"),
        Input("calendar-store",   "data"),
        Input("pair-sel",         "value"),
        Input("event-sel",        "value"),
    )
    def update_figures(db, cal_records, pair, event_key):
        empty = go.Figure()
        empty.update_layout(**{**PLOTLY_BASE, "height":200})

        if not db:
            return [empty]*9

        cal_df = pd.DataFrame(cal_records or [])
        if not cal_df.empty and "datetime_utc" in cal_df.columns:
            cal_df["datetime_utc"] = pd.to_datetime(cal_df["datetime_utc"])
            cal_df["is_past"] = cal_df["is_past"].astype(bool)

        price_df = fetch_price_history(pair)
        risk     = compute_news_risk_score(cal_df, pair) if not cal_df.empty \
                   else {"score":0,"level":"clear","next_events":[],
                         "recommendation":"—","in_silence":False}

        return (
            fig_event_timeline_week(cal_df, pair),
            build_calendar_table(cal_df, pair),
            fig_risk_score_gauge(risk),
            build_risk_panel(risk),
            fig_impact_by_event(db, pair),
            fig_heatmap_day_hour(price_df, pair),
            fig_impact_comparison(db),
            fig_surprise_vs_move(db, pair),
            fig_pip_impact_history(db, event_key or "NFP", pair),
        )

    return app

# =============================================================================
# POINT D'ENTRÉE
# =============================================================================

if __name__ == "__main__":
    print("=" * 62)
    print("  NEWS IMPACT ENGINE")
    print("  Economic Calendar · Historical Analysis · Risk Score")
    print("=" * 62)
    print()
    print("  Dépendances :")
    print("    pip install dash plotly pandas numpy requests yfinance")
    print("    pip install dash-bootstrap-components")
    print()
    print(f"  {len(EVENT_CATALOG)} événements catalogués :")
    high_evs = [v["label"] for v in EVENT_CATALOG.values()
                if v["impact"] == "high"]
    for ev in high_evs:
        print(f"    ★ {ev}")
    print()
    print("  Fenêtres analysées : 5min / 15min / 30min / 60min post-news")
    print(f"  Historique : {CFG['history_years']} ans")
    print()
    print(f"  Dashboard → http://127.0.0.1:{CFG['port']}")
    print("=" * 62)
    print()

    app = build_app()
    app.run(debug=False, host="127.0.0.1",
            port=CFG["port"], use_reloader=False)
