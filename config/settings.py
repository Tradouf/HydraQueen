"""
Configuration centrale — SalleDesMarches V5.8
Live prudent + adaptatif — LocalAI + Hyperliquid mainnet

[FIX v5.8] MODELS: accolades fermées correctement (bug syntaxe Python)
[FIX v5.8] SCALP_WATCHLIST: liste fermée correctement (bug syntaxe Python)
[FIX v5.8] TP_ARM_PCT relevé à 0.0060 (cohérent avec main_v5.py V5.8)
[FIX v5.8] TRAIL_CHECK_SEC = 15 (réactivité accrue)
[FIX v5.8] MIN_CONSENSUS supprimé (plus utilisé depuis V5.8 — LLM décide)
[FIX v5.8] orchestrator utilise le modèle le plus capable pour decide_entry()
"""

# ── LocalAI ──────────────────────────────────────────────────────────────────
LOCALAI_BASE_URL = "http://localhost:8080/v1"

MODELS = {
    "orchestrator": "qwen3.5-9b",       # modèle le plus fort — décide les entrées en V5.8
    "bull":         "qwen2.5-7b-trader",
    "bear":         "qwen2.5-7b-trader",
    "scalper":      "qwen2.5-7b-trader",
    "technical":    "qwen2.5-7b-trader",
    "news":         "qwen2.5-7b-trader",
    "whales":       "qwen2.5-7b-trader",
    "trader":       "qwen2.5-7b-trader",
    "watchlist":    "qwen2.5-7b-trader",
}  # ← accolade fermée (était manquante → crash au démarrage)

# ── Timing ───────────────────────────────────────────────────────────────────
SCAN_INTERVAL_SEC     = 30
NEWS_REFRESH_SEC      = 900
WHALES_REFRESH_SEC    = 1200
BULL_BEAR_REFRESH_SEC = 300

# ── Trailing stop software (ROE réel = brut × levier) ────────────────────────
# Tous les seuils sont en % du prix d'entrée (brut).
# Avec MAX_LEVERAGE=5x : SL=-0.20% brut = -1.0% ROE, TP_ARM=+0.60% brut = +3.0% ROE
TRAIL_CHECK_SEC = 2        # check toutes les 15s (était 10, aligné sur V5.8)
TP_ARM_PCT      =  0.00080   # +0.60% brut = +3.0% ROE avec 5x (était 0.0030 → trop bas)
TRAIL_STEP_ROE = 0.002
TRAIL_BREAKEVEN_ROE = 0.00

# ── Watchlist scalping ───────────────────────────────────────────────────────
SCALP_WATCHLIST = [
    "BTC", "ETH", "SOL", 
]  # ← crochet fermé (était manquant → crash au démarrage)

SYMBOLS = SCALP_WATCHLIST

FREEZE_LOOKBACK_TRADES = 5
FREEZE_MIN_TRADES = 3
FREEZE_CONSEC_LOSSES = 2
FREEZE_BAD_COUNT = 3
FREEZE_WINRATE_MAX = 0.34
FREEZE_PNL_SUM_MAX = -0.0040   # -0.40%
FREEZE_SEC_SHORT = 3600        # 1h
FREEZE_SEC_LONG = 4 * 3600     # 4h

DEFENSIVE_CUT_ENABLED = True
DEFENSIVE_REGIME_CUT_ON_TREND_CHANGE = True
DEFENSIVE_REGIME_CUT_ON_RISK_HIGH = True
DEFENSIVE_CUT_MIN_AGE_SEC = 45
DEFENSIVE_CUT_FLAT_PNL_MAX = 0.0015  # +0.15%

# ── Séquencement symboles ────────────────────────────────────────────────────
SYMBOLS_PER_CYCLE = 4

# ── Stratégie scalping ───────────────────────────────────────────────────────
SCALP_TARGET_PCT        = 0.002
SCALP_BE_BUFFER_PCT     = 0.008
SCALP_TRAILING_ATR_MIN  = 0.8
SCALP_TRAILING_ATR_MAX  = 1.2
SCALP_MAX_DURATION_MIN  = 30

SCALP_TP_PNL_PCT = 0.03   # TP à +6% ROE
SCALP_SL_PNL_PCT = 0.015  # SL à -3.5% ROE

# ── Filtres pré-LLM ──────────────────────────────────────────────────────────
SCALP_MIN_ATR_PCT = 0.003
SCALP_MIN_SR_DIST = 0.004
MAX_SPREAD_PCT    = 0.0008

# ── Seuils de confiance ──────────────────────────────────────────────────────
# MIN_CONSENSUS supprimé : depuis V5.8, c'est le LLM (orchestrator.decide_entry)
# qui produit directement la confidence — plus de vote Python avec MIN_CONSENSUS.
MIN_CONFIDENCE = 0.6   # seuil sous lequel le bot ne trade pas (filtrage final)


# ── Filtre volume ────────────────────────────────────────────────────────────
MIN_VOLRATIO = 0.003

# ── Risk management ──────────────────────────────────────────────────────────
MAX_OPEN_POSITIONS    = 6
MAX_CONCURRENT_TRADES = 4
CONSECUTIVE_STOPS     = 2
SYMBOL_COOLDOWN_MIN   = 35
DAILY_LOSS_LIMIT_PCT  = 0.03
COOLDOWN_SEC          = 360

# ── Sizing ───────────────────────────────────────────────────────────────────
MAX_POSITION_PCT  = 0.008
RISK_PER_TRADE_PCT = MAX_POSITION_PCT
MAX_LEVERAGE      = 5.0
MAX_NOTIONAL_PCT  = 0.08
DEFAULT_LEVERAGE  = 3

# ── Compatibilité V4 ─────────────────────────────────────────────────────────
MAX_RISK_PER_TRADE = 0.008
MAX_DAILY_DRAWDOWN = 0.03
VAR_LIMIT_PCT      = 0.015
MAX_CONCENTRATION  = 0.25

# ── NEWS / RSS sources ───────────────────────────────────────────────────────
NEWS_URL_COINDESK      = "https://www.coindesk.com/arc/outboundfeeds/rss/"
NEWS_URL_COINTELEGRAPH = "https://cointelegraph.com/rss"
NEWS_URL_DECRYPT       = "https://decrypt.co/feed"
NEWS_URL_THEBLOCK      = "https://www.theblock.co/rss"

WHALES_API_KEY = "3gD6CElj0tdMGqi3XLCMUdl5qhvx1Z43"
WHALES_MIN_USD = 500_000

NEWS_MAX_ITEMS    = 40
NEWS_HTTP_TIMEOUT = 5.0

# ── Mémoire partagée ─────────────────────────────────────────────────────────
SHARED_MEMORY_FILE = "memory/shared_memory.json"
TRADE_HISTORY_FILE = "memory/trade_history.json"
METRICS_FILE       = "memory/metrics_v5.json"

# ── Mode simulation ──────────────────────────────────────────────────────────
SIMULATION_MODE     = False
RESET_SIM_POSITIONS = False

# ── Divers / compatibilité legacy ────────────────────────────────────────────
DEBUG_SKIPS    = True
CYCLE_SEC      = SCAN_INTERVAL_SEC
CYCLE_SECONDS  = SCAN_INTERVAL_SEC
