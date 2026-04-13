"""
Configuration centrale — SalleDesMarches V5
Version réglée pour live prudent + adaptatif.
Branchée sur l'infra V4 existante (LocalAI, Hyperliquid mainnet).
"""

# ── LocalAI ──────────────────────────────────────────────────
LOCALAI_BASE_URL = "http://localhost:8080/v1"

MODELS = {
    "orchestrator": "qwen3.5-9b",
    "bull":         "qwen2.5-7b-trader",
    "bear":         "qwen2.5-7b-trader",
    "scalper":      "qwen2.5-7b-trader",
    "technical":    "qwen2.5-7b-trader",
    "news":         "qwen2.5-7b-trader",
    "whales":       "qwen2.5-7b-trader",
    "trader":       "qwen2.5-7b-trader",
    "watchlist":    "qwen2.5-7b-trader",
}

# ── Timing ───────────────────────────────────────────────────
SCAN_INTERVAL_SEC     = 30
NEWS_REFRESH_SEC      = 900
WHALES_REFRESH_SEC    = 1200
TRAILING_POLL_SEC     = 5
BULL_BEAR_REFRESH_SEC = 300

# ── Trailing stop software ───────────────────────────────────
TRAIL_CHECK_SEC = 60
SL_PCT          = -0.0035
TP_ARM_PCT      = 0.0030
TRAIL_DROP_PCT  = 0.0010

# ── Watchlist scalping ───────────────────────────────────────
SCALP_WATCHLIST = [
    "BTC", "ETH", "SOL", "AVAX", "ARB", "HYPE",
    "LINK", "ADA", "BNB", "POLYX", "BERA",
    "LINEA", "BSV", "ETC", "CAKE", "JTO", "ZEC"
]

SYMBOLS = SCALP_WATCHLIST

# ── Séquencement symboles ────────────────────────────────────
SYMBOLS_PER_CYCLE = 4

# ── Stratégie scalping ───────────────────────────────────────
SCALP_TARGET_PCT       = 0.004
SCALP_BE_BUFFER_PCT    = 0.0015
SCALP_TRAILING_ATR_MIN = 0.8
SCALP_TRAILING_ATR_MAX = 1.2
SCALP_MAX_DURATION_MIN = 30

# ── Filtres pré-LLM ──────────────────────────────────────────
SCALP_MIN_ATR_PCT = 0.006
SCALP_MIN_SR_DIST = 0.008
MAX_SPREAD_PCT    = 0.0012

# ── Seuils de confiance ──────────────────────────────────────
MIN_CONFIDENCE = 0.65
MIN_CONSENSUS  = 0.52

# ── Filtre volume ────────────────────────────────────────────
MIN_VOLRATIO = 0.003

# ── Risk management ──────────────────────────────────────────
MAX_OPEN_POSITIONS    = 5
MAX_CONCURRENT_TRADES = 4
CONSECUTIVE_STOPS     = 2
SYMBOL_COOLDOWN_MIN   = 35
DAILY_LOSS_LIMIT_PCT  = 0.03
COOLDOWN_SEC          = 360

# ── Sizing ───────────────────────────────────────────────────
MAX_POSITION_PCT   = 0.004
RISK_PER_TRADE_PCT = MAX_POSITION_PCT
MAX_LEVERAGE       = 5.0
MAX_NOTIONAL_PCT   = 0.08
DEFAULT_LEVERAGE   = 3

# ── Compatibilité V4 ─────────────────────────────────────────
MAX_RISK_PER_TRADE = 0.008
MAX_DAILY_DRAWDOWN = 0.03
VAR_LIMIT_PCT      = 0.015
MAX_CONCENTRATION  = 0.25

# ─────────────────────────────────────────────────────────────
# NEWS / RSS sources pour AgentNewsV2
# ─────────────────────────────────────────────────────────────
NEWS_URL_COINDESK      = "https://www.coindesk.com/arc/outboundfeeds/rss/"
NEWS_URL_COINTELEGRAPH = "https://cointelegraph.com/rss"
NEWS_URL_DECRYPT       = "https://decrypt.co/feed"
NEWS_URL_THEBLOCK      = "https://www.theblock.co/rss"

WHALES_API_KEY = "3gD6CElj0tdMGqi3XLCMUdl5qhvx1Z43"
WHALES_MIN_USD = 500_000

NEWS_MAX_ITEMS    = 40
NEWS_HTTP_TIMEOUT = 5.0

# ── Mémoire partagée ─────────────────────────────────────────
SHARED_MEMORY_FILE = "memory/shared_memory.json"
TRADE_HISTORY_FILE = "memory/trade_history.json"
METRICS_FILE       = "memory/metrics_v5.json"

# ── Mode simulation ──────────────────────────────────────────
SIMULATION_MODE = False
RESET_SIM_POSITIONS = False

# ── Divers / compatibilité legacy ────────────────────────────
DEBUG_SKIPS = True
CYCLE_SEC = SCAN_INTERVAL_SEC
CYCLE_SECONDS = SCAN_INTERVAL_SEC
