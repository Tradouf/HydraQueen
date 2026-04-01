"""
Configuration centrale — Salle des Marchés v4
"""

# ── LocalAI ──────────────────────────────────────────────
LOCALAI_BASE_URL = "http://localhost:8080/v1"

# Modèles par agent (tous via LocalAI)
MODELS = {
    "orchestrator": "qwen3.5-9b",
    "trader":       "qwen3.5-9b",
    "bull":         "qwen3.5-9b",
    "bear":         "qwen3.5-9b",
    "technical":    "qwen3.5-9b",
    "sentiment":    "qwen3.5-9b",
    "news":         "qwen3.5-9b",
    "whales":       "qwen3.5-9b",
    "risk":         "qwen3.5-9b",
}

# ── Whales Alert ─────────────────────────────────────────
WHALES_API_KEY  = "3gD6CElj0tdMGqi3XLCMUdl5qhvx1Z43"          # à remplir dans .env
WHALES_MIN_USD  = 500_000     # seuil minimum transaction whale

# ── Trading ──────────────────────────────────────────────
SCAN_INTERVAL_SEC     = 300   # cycle toutes les 5 min
MAX_OPEN_POSITIONS    = 5
MAX_RISK_PER_TRADE    = 0.10  # 10% du capital max par trade
MAX_DAILY_DRAWDOWN    = 0.05  # stop trading si -5% sur la journée
MIN_CONFIDENCE        = 0.65

# ── Risk limits ──────────────────────────────────────────
VAR_LIMIT_PCT         = 0.02  # VaR 2% max du portefeuille
MAX_CONCENTRATION     = 0.25  # 25% max sur un seul actif

# ── Sources news ─────────────────────────────────────────
CRYPTOPANIC_URL = "https://cryptopanic.com/api/free/v1/posts/?auth_token=pub_free&kind=news&filter=hot"
REDDIT_URL      = "https://www.reddit.com/r/CryptoCurrency/hot.json"

# ── Mémoire partagée ─────────────────────────────────────
SHARED_MEMORY_FILE = "memory/shared_memory.json"
TRADE_HISTORY_FILE = "memory/trade_history.json"
