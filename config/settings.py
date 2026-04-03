"""
Configuration centrale — SalleDesMarches v5 (scalping +1% HF)
Branchée sur l'infra V4 existante (LocalAI, Hyperliquid mainnet).
"""

# ── LocalAI (inchangé V4) ────────────────────────────────────
LOCALAI_BASE_URL = "http://localhost:8080/v1"

MODELS = {
    "orchestrator": "qwen3.5-9b",       # régime marché (rare)
    "bull":         "qwen2.5-7b-trader",
    "bear":         "qwen2.5-7b-trader",
    "scalper":      "qwen2.5-7b-trader", # décision +1%
    "technical":    "qwen2.5-7b-trader",
    "news":         "qwen2.5-7b-trader",
    "whales":       "qwen2.5-7b-trader",
    "trader":       "qwen2.5-7b-trader", # fallback
    "watchlist":    "qwen2.5-7b-trader", # AgentWatchlist
}

# ── Timing ───────────────────────────────────────────────────
SCAN_INTERVAL_SEC   = 30     # cycle principal
NEWS_REFRESH_SEC    = 900    # 15 min entre refresh News LLM
WHALES_REFRESH_SEC  = 1200   # 20 min entre refresh Whales LLM
TRAILING_POLL_SEC   = 5      # monitoring trailing positions

# ── Watchlist scalping ───────────────────────────────────────
# Utilisée comme fallback si AgentWatchlist échoue
SCALP_WATCHLIST = ["BTC", "ETH", "SOL", "AVAX", "ARB", "HYPE"]
SYMBOLS = SCALP_WATCHLIST   # utilisé par main_v5.py

# ── Stratégie scalping +1% ───────────────────────────────────
SCALP_TARGET_PCT        = 0.010   # +1% → trigger BE + trailing
SCALP_BE_BUFFER_PCT     = 0.001   # SL remonte à entry + 0.1%
SCALP_TRAILING_ATR_MIN  = 1.0     # trailing = 1.0 × ATR (vol faible)
SCALP_TRAILING_ATR_MAX  = 1.5     # trailing = 1.5 × ATR (vol forte)
SCALP_MAX_DURATION_MIN  = 30      # sortie forcée si trade > 30 min

# ── Filtres pré-LLM ──────────────────────────────────────────
SCALP_MIN_ATR_PCT   = 0.006   # ATR ≥ 0.6% du prix
SCALP_MIN_SR_DIST   = 0.012   # distance S/R ≥ 1.2%
MAX_SPREAD_PCT      = 0.001   # spread carnet < 0.1%
MIN_CONSENSUS       = 0.55    # score consensus Bull/Bear minimum

# ── RISK MANAGEMENT (CORRIGÉ) ────────────────────────────────
#
# Exemple avec equity = 180 USDT :
#   risk_usdt      = 180 × 1%   = 1.8 USDT risqué sur SL
#   notionnel max  = 180 × 30%  = 54 USDT par trade
#   margin max     = 54 / 3x    = 18 USDT = 10% de l'equity  ✓
#
RISK_PER_TRADE_PCT  = 0.01   # 1% de l'equity risqué sur la distance SL
MAX_LEVERAGE        = 3.0    # levier max forcé (jamais plus)
MAX_NOTIONAL_PCT    = 0.30   # 30% de l'equity en notionnel max/trade
                             # → margin max/trade = 30%/3x = 10% de l'equity

# Anciens noms conservés pour compatibilité V4
MAX_POSITION_PCT    = RISK_PER_TRADE_PCT
DEFAULT_LEVERAGE    = int(MAX_LEVERAGE)
MAX_RISK_PER_TRADE  = RISK_PER_TRADE_PCT

# ── Positions / drawdown ─────────────────────────────────────
MAX_OPEN_POSITIONS    = 3       # positions ouvertes simultanées
MAX_CONCURRENT_TRADES = 3
DAILY_LOSS_LIMIT_PCT  = 0.04   # hard stop à -4%/jour
CONSECUTIVE_STOPS     = 2      # stops consécutifs → cooldown symbole
SYMBOL_COOLDOWN_MIN   = 60     # blacklist 60 min après CONSECUTIVE_STOPS
MAX_DAILY_DRAWDOWN    = 0.04
VAR_LIMIT_PCT         = 0.02
MAX_CONCENTRATION     = 0.25

# ── Sources news (inchangé V4) ───────────────────────────────
CRYPTOPANIC_URL = "https://cryptopanic.com/api/free/v1/posts/?auth_token=pub_free&kind=news&filter=hot"
REDDIT_URL      = "https://www.reddit.com/r/CryptoCurrency/hot.json"
WHALES_API_KEY  = "3gD6CElj0tdMGqi3XLCMUdl5qhvx1Z43"
WHALES_MIN_USD  = 500_000

# ── Mémoire partagée ─────────────────────────────────────────
SHARED_MEMORY_FILE  = "memory/shared_memory.json"
TRADE_HISTORY_FILE  = "memory/trade_history.json"
METRICS_FILE        = "memory/metrics_v5.json"

# ── Mode simulation ──────────────────────────────────────────
SIMULATION_MODE = False   # False = LIVE, True = simulation sans ordres réels

# ── Ponts V5 main_v5.py ──────────────────────────────────────
MIN_CONFIDENCE  = MIN_CONSENSUS   # 0.55
MIN_VOLRATIO    = 0.02            # vol_ratio minimum
DEBUG_SKIPS     = True            # logs détaillés des SKIP
COOLDOWN_SEC    = 900             # cooldown entre 2 trades sur même paire
