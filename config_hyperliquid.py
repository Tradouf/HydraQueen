"""
Configuration Hyperliquid pour le projet SalleDesMarches.

Ce module regroupe :
- les URLs API mainnet / testnet,
- le chemin du fichier de config wallet,
- le choix du réseau,
- les frais de base (tier 0) utiles pour les calculs PnL.
"""

# ============================================================
# Hyperliquid API
# ============================================================

# URL REST de base (réseau principal)
HL_MAINNET_URL = "https://api.hyperliquid.xyz"

# URL REST de base (testnet)
HL_TESTNET_URL = "https://api.hyperliquid-testnet.xyz"

# Fichier de configuration du wallet (clé privée séparée)
# Format attendu (exemple) :
# {
#   "address": "0x....",
#   "private_key": "0x...."
# }
HL_WALLET_CONFIG = "hl_config.json"

# Basculer entre testnet et mainnet
# True  -> utilise HL_TESTNET_URL
# False -> utilise HL_MAINNET_URL
USE_TESTNET = True

# ============================================================
# Frais Hyperliquid (Tier 0, < $5M 14d volume)
# ============================================================

# Maker: 0.010%
MAKER_FEE = 0.0001

# Taker: 0.035%
TAKER_FEE = 0.00035

