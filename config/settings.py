"""
Configuration centrale — SalleDesMarches v5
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
    "trader":       "qwen2.5-7b-trader",  # fallback
    "watchlist":    "qwen2.5-7b-trader",
}

# ── Timing ───────────────────────────────────────────────────
SCAN_INTERVAL_SEC    = 30    # cycle principal
NEWS_REFRESH_SEC     = 900   # 15 min entre refresh News LLM
WHALES_REFRESH_SEC   = 1200  # 20 min entre refresh Whales LLM
TRAILING_POLL_SEC    = 5     # monitoring trailing positions (legacy)
BULL_BEAR_REFRESH_SEC = 300  # cache bull/bear (5 min)

# ── Trailing stop software ────────────────────────────────────
TRAIL_CHECK_SEC = 60       # vérification trailing toutes les 60s
SL_PCT          = -0.0035  # -0.35% → stop loss fixe
TP_ARM_PCT      =  0.0030  # +0.60% → arme le trailing
TRAIL_DROP_PCT  =  0.001  # 0.25% de recul depuis le pic → sortie

# ── Watchlist scalping ───────────────────────────────────────
SCALP_WATCHLIST = [
    "BTC", "ETH", "SOL", "AVAX", "ARB", "HYPE",
    "LINK", "ADA", "BNB", "POLYX", "BERA",
    "LINEA", "BSV", "ETC", "CAKE", "JTO"
]

SYMBOLS = SCALP_WATCHLIST  # alias utilisé par main_v5

# ── Séquencement symboles ────────────────────────────────────
SYMBOLS_PER_CYCLE = 3  # nb de symboles analysés par cycle

# ── Stratégie scalping ───────────────────────────────────────
SCALP_TARGET_PCT         = 0.004   # objectif de scalp ~0.8% avant BE/trailing
SCALP_BE_BUFFER_PCT      = 0.0015  # SL remonte à entry + 0.15%
SCALP_TRAILING_ATR_MIN   = 0.8     # trailing mini plus nerveux
SCALP_TRAILING_ATR_MAX   = 1.2     # trailing max plus serré que version initiale
SCALP_MAX_DURATION_MIN   = 30      # sortie forcée si trade > 20 min

# ── Filtres pré-LLM ──────────────────────────────────────────
SCALP_MIN_ATR_PCT = 0.006   # ATR ≥ 0.4% du prix, moins bloquant que 0.6%
SCALP_MIN_SR_DIST = 0.008   # distance mini support/résistance ≥ 0.8%
MAX_SPREAD_PCT    = 0.0012  # spread < 0.12%

# ── Seuil de confiance consensus ─────────────────────────────
MIN_CONFIDENCE = 0.65   # 0.55
MIN_CONSENSUS  = 0.52   # synchronisé avec MIN_CONFIDENCE

# ── Filtre vol_ratio ─────────────────────────────────────────
MIN_VOLRATIO = 0.003

# ── Risk management ──────────────────────────────────────────
MAX_OPEN_POSITIONS    = 5     # 4 réduit vs 6 pour mieux contrôler l'expo
MAX_CONCURRENT_TRADES = 4
CONSECUTIVE_STOPS     = 2
SYMBOL_COOLDOWN_MIN   = 35    # cooldown symbole plus court que 60 min
DAILY_LOSS_LIMIT_PCT  = 0.03  # coupe-circuit daily à -3%
COOLDOWN_SEC          = 360   # 3 min entre 2 trades sur le même symbole

# ── Sizing ───────────────────────────────────────────────────
MAX_POSITION_PCT  = 0.004  # 0.8% equity max / trade
RISK_PER_TRADE_PCT = MAX_POSITION_PCT
MAX_LEVERAGE      = 5.0    # levier max
MAX_NOTIONAL_PCT  = 0.08   # 8% equity max en notionnel / trade
DEFAULT_LEVERAGE  = 3

# ── Compatibilité V4 ─────────────────────────────────────────
MAX_RISK_PER_TRADE  = 0.008
MAX_DAILY_DRAWDOWN  = 0.03
VAR_LIMIT_PCT       = 0.015
MAX_CONCENTRATION   = 0.25

# ─────────────────────────────────────────────────────────────
# NEWS / RSS sources pour AgentNewsV2
# ─────────────────────────────────────────────────────────────
NEWS_URL_COINDESK      = "https://www.coindesk.com/arc/outboundfeeds/rss/"
NEWS_URL_COINTELEGRAPH = "https://cointelegraph.com/rss"
NEWS_URL_DECRYPT       = "https://decrypt.co/feed"
NEWS_URL_THEBLOCK      = "https://www.theblock.co/rss"
WHALES_API_KEY         = "3gD6CElj0tdMGqi3XLCMUdl5qhvx1Z43"
WHALES_MIN_USD         = 500_000

# Limites et timeout
NEWS_MAX_ITEMS    = 40   # nombre max total de news agrégées par cycle
NEWS_HTTP_TIMEOUT = 5.0  # timeout HTTP en secondes

# ── Mémoire partagée ─────────────────────────────────────────
SHARED_MEMORY_FILE = "memory/shared_memory.json"
TRADE_HISTORY_FILE = "memory/trade_history.json"
METRICS_FILE       = "memory/metrics_v5.json"

# ── Mode simulation ──────────────────────────────────────────
SIMULATION_MODE      = False  # False = live réel
RESET_SIM_POSITIONS  = False

# ── Debug ────────────────────────────────────────────────────
DEBUG_SKIPS = True
