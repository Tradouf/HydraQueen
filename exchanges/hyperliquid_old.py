"""
Client Hyperliquid pour le projet SalleDesMarches.

Ce client s'appuie sur le SDK officiel hyperliquid-python-sdk
et respecte l'interface ExchangeClient définie dans exchanges.base.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from eth_account import Account
from eth_account.signers.local import LocalAccount

from hyperliquid.info import Info
from hyperliquid.exchange import Exchange

from .base import ExchangeClient  # Interface / Protocol du projet
from config_hyperliquid import (
    HL_MAINNET_URL,
    HL_TESTNET_URL,
    HL_WALLET_CONFIG,
    USE_TESTNET,
    MAKER_FEE,
    TAKER_FEE,
)


logger = logging.getLogger(__name__)


class HyperliquidClientError(Exception):
    """Exception spécifique au client Hyperliquid."""


@dataclass
class OrderResult:
    status: str
    oid: Optional[int] = None
    filled: bool = False
    total_sz: Optional[float] = None
    avg_px: Optional[float] = None
    error: Optional[str] = None


class HyperliquidClient(ExchangeClient):
    """
    Implémentation Hyperliquid de l'interface ExchangeClient.

    - Utilise Info pour toutes les lectures (markets, orderbook, trades, positions, account value).
    - Utilise Exchange pour le trading (place/cancel/bulk/leverage/market_close), si un wallet est configuré.
    """

    def __init__(
        self,
        use_testnet: bool | None = None,
        wallet_config_path: str | None = None,
        enable_trading: bool = False,
    ) -> None:
        """
        Initialise le client Hyperliquid.

        :param use_testnet: Force l'utilisation du testnet ou du mainnet.
                            Si None, utilise USE_TESTNET de config_hyperliquid.
        :param wallet_config_path: Chemin vers le fichier hl_config.json.
                                   Si None, utilise HL_WALLET_CONFIG.
        :param enable_trading: Si False, toutes les méthodes de trading lèvent RuntimeError.
        """
        self.use_testnet = USE_TESTNET if use_testnet is None else use_testnet
        self._base_url = HL_TESTNET_URL if self.use_testnet else HL_MAINNET_URL

        self.enable_trading = enable_trading
        self._wallet_config_path = wallet_config_path or HL_WALLET_CONFIG

        # Client info (lecture seule) - pas besoin de wallet
        self.info = Info(self._base_url)

        # Client exchange (trading) - nécessite un wallet
        self.exchange: Optional[Exchange] = None
        self._wallet: Optional[LocalAccount] = None
        self._wallet_address: Optional[str] = None

        if enable_trading:
            self._load_wallet_and_init_exchange()

        logger.info(
            "HyperliquidClient initialisé - base_url=%s, trading=%s",
            self._base_url,
            self.enable_trading,
        )

    # ============================================================
    # Initialisation wallet / exchange
    # ============================================================

    def _load_wallet_and_init_exchange(self) -> None:
        """Charge le wallet depuis le fichier de config et initialise Exchange."""
        try:
            with open(self._wallet_config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except OSError as e:
            raise HyperliquidClientError(
                f"Impossible de lire le fichier wallet {self._wallet_config_path}: {e}"
            ) from e
        except json.JSONDecodeError as e:
            raise HyperliquidClientError(
                f"Fichier wallet {self._wallet_config_path} invalide (JSON): {e}"
            ) from e

        address = data.get("address")
        private_key = data.get("private_key")

        if not address or not private_key:
            raise HyperliquidClientError(
                f"Fichier wallet {self._wallet_config_path} invalide: "
                "champs 'address' et 'private_key' requis."
            )

        self._wallet = Account.from_key(private_key)
        self._wallet_address = address

        # Le SDK Exchange choisit testnet/mainnet via l'URL
        self.exchange = Exchange(self._wallet, self._base_url)

        logger.info(
            "Wallet Hyperliquid chargé: address=%s..., testnet=%s",
            self._wallet_address[:8],
            self.use_testnet,
        )

    def _require_trading_enabled(self) -> None:
        if not self.enable_trading:
            raise RuntimeError("Trading is disabled on this client (enable_trading=False).")

    def _require_exchange(self) -> None:
        if self.exchange is None:
            raise HyperliquidClientError("Exchange non initialisé (wallet manquant ?)")

    # ============================================================
    # Méthodes lecture (interface ExchangeClient)
    # ============================================================

    def get_markets(self) -> List[Dict[str, Any]]:
        """
        Retourne la liste des marchés disponibles.

        Utilise Info.all_markets().
        """
        try:
            markets = self.info.all_markets()
            # Le SDK renvoie déjà une structure exploitable (list de dict)
            return markets
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_markets: {e}") from e

    def get_orderbook(self, symbol: str, depth: int = 50) -> Dict[str, Any]:
        """
        Retourne le carnet d'ordres (orderbook) pour un symbole donné.

        :param symbol: ex: 'BTC', 'ETH'.
        :param depth: profondeur max à retourner.
        """
        try:
            ob = self.info.l2_book(symbol, depth=depth)
            return ob
        except Exception as e:
            raise HyperliquidClientError(
                f"Erreur get_orderbook({symbol}, depth={depth}): {e}"
            ) from e

    def get_trades(self, symbol: str, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Retourne les trades récents pour un symbole.

        :param symbol: ex: 'BTC'.
        :param limit: nombre max de trades.
        """
        try:
            trades = self.info.recent_trades(symbol, n=limit)
            return trades
        except Exception as e:
            raise HyperliquidClientError(
                f"Erreur get_trades({symbol}, limit={limit}): {e}"
            ) from e

    def get_positions(self) -> List[Dict[str, Any]]:
        """
        Retourne les positions ouvertes pour le wallet courant.

        Nécessite un wallet (même en lecture seule côté ExchangeClient).
        """
        if self._wallet_address is None:
            raise HyperliquidClientError("Aucune adresse wallet configurée pour get_positions().")

        try:
            state = self.info.user_state(self._wallet_address)
            positions = state.get("assetPositions", [])
            return positions
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_positions: {e}") from e

    def get_balances(self) -> Dict[str, float]:
        """
        Retourne les soldes (balances) du compte.

        Hyperliquid étant en cross-margin, on s'intéresse surtout à l'account value USDT.
        """
        if self._wallet_address is None:
            raise HyperliquidClientError("Aucune adresse wallet configurée pour get_balances().")

        try:
            state = self.info.user_state(self._wallet_address)
            summary = state.get("crossMarginSummary", {}) or {}
            account_value = float(summary.get("accountValue", 0.0))
            # On renvoie au moins un mapping simple
            return {"USDT": account_value}
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_balances: {e}") from e

    def get_account_value(self) -> float:
        """Valeur totale du compte (USDT)."""
        if self._wallet_address is None:
            raise HyperliquidClientError("Aucune adresse wallet configurée pour get_account_value().")

        try:
            state = self.info.user_state(self._wallet_address)
            summary = state.get("crossMarginSummary", {}) or {}
            return float(summary.get("accountValue", 0.0))
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_account_value: {e}") from e

    # ============================================================
    # Trading (place / cancel / bulk / leverage)
    # ============================================================

    def place_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        price: Optional[float] = None,
        reduce_only: bool = False,
        leverage: Optional[int] = None,
        tif: str = "Gtc",
    ) -> OrderResult:
        """
        Place un ordre sur Hyperliquid.

        :param symbol: coin, ex: 'BTC'.
        :param side: 'buy' ou 'sell'.
        :param quantity: taille de la position (en contrat).
        :param price: prix limite, ou None pour market.
        :param reduce_only: ordre reduce-only.
        :param leverage: levier à appliquer (optionnel).
        :param tif: time-in-force ('Gtc', 'Ioc', etc. selon SDK).
        """
        self._require_trading_enabled()
        self._require_exchange()

        if leverage is not None:
            # On peut faire un update du levier avant l'ordre
            self.update_leverage(symbol, leverage, is_cross=True)

        order = {
            "coin": symbol,
            "isBuy": side.lower() == "buy",
            "sz": str(quantity),
            "reduceOnly": reduce_only,
            "orderType": {
                "limit": {
                    "px": str(price) if price is not None else None,
                    "tif": tif,
                }
                if price is not None
                else {
                    "market": {"tif": tif}
                },
            },
        }

        try:
            result = self.exchange.order(order)  # type: ignore[arg-type]
        except Exception as e:
            raise HyperliquidClientError(
                f"Erreur place_order({symbol}, {side}, {quantity}, {price}): {e}"
            ) from e

        parsed = self._parse_order_response(result)
        return parsed

    def cancel_order(self, symbol: str, oid: int) -> bool:
        """
        Annule un ordre par ID.

        :param symbol: coin, ex: 'BTC'.
        :param oid: ID d'ordre.
        """
        self._require_trading_enabled()
        self._require_exchange()

        try:
            self.exchange.cancel(symbol, oid)  # type: ignore[arg-type]
            return True
        except Exception as e:
            logger.warning("Erreur cancel_order(%s, %d): %s", symbol, oid, e)
            return False

    def cancel_all_orders(self, symbol: Optional[str] = None) -> int:
        """
        Annule tous les ordres ouverts (optionnellement filtrés par symbole).

        :param symbol: coin ou None pour tout annuler.
        :return: nombre d'ordres annulés.
        """
        self._require_trading_enabled()
        self._require_exchange()

        try:
            orders = self.get_open_orders(symbol)
            if not orders:
                return 0

            cancels = [{"coin": o["coin"], "oid": o["oid"]} for o in orders]
            self.exchange.bulk_cancel(cancels)  # type: ignore[arg-type]
            return len(cancels)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur cancel_all_orders: {e}") from e

    def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Retourne les ordres ouverts.

        :param symbol: coin ou None pour tous les coins.
        """
        self._require_trading_enabled()
        self._require_exchange()

        try:
            state = self.info.user_state(self._wallet_address)
            orders = state.get("openOrders", []) or []

            if symbol is not None:
                orders = [o for o in orders if o.get("coin") == symbol]

            return orders
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_open_orders: {e}") from e

    def market_close(self, symbol: str) -> OrderResult:
        """
        Ferme la position sur un coin au marché.
        """
        self._require_trading_enabled()
        self._require_exchange()

        try:
            result = self.exchange.market_close(symbol)  # type: ignore[arg-type]
        except Exception as e:
            raise HyperliquidClientError(f"Erreur market_close({symbol}): {e}") from e

        parsed = self._parse_order_response(result)
        return parsed

    def update_leverage(self, symbol: str, leverage: int, is_cross: bool = True) -> bool:
        """
        Met à jour le levier pour un coin.

        :param symbol: coin, ex: 'BTC'.
        :param leverage: nouveau levier.
        :param is_cross: True pour cross, False pour isolated.
        """
        self._require_trading_enabled()
        self._require_exchange()

        try:
            self.exchange.update_leverage(leverage, symbol, is_cross=is_cross)  # type: ignore[arg-type]
            return True
        except Exception as e:
            logger.warning("Erreur update_leverage(%s, %d): %s", symbol, leverage, e)
            return False

    # ============================================================
    # Helpers internes (parsing réponses SDK)
    # ============================================================

    def _parse_order_response(self, result: Dict[str, Any]) -> OrderResult:
        """
        Parse la réponse d'un ordre Hyperliquid.

        Format SDK:
        {"status": "ok", "response": {"type": "order", "data": {"statuses": [...]}}}
        """
        if result.get("status") != "ok":
            raise HyperliquidClientError(f"Ordre rejeté: {result}")

        response = result.get("response", {})
        if isinstance(response, str):
            try:
                response = json.loads(response)
            except (json.JSONDecodeError, TypeError):
                response = {}

        data = response.get("data", {}) if isinstance(response, dict) else {}
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except (json.JSONDecodeError, TypeError):
                data = {}

        statuses = data.get("statuses", []) or []
        if not statuses:
            return OrderResult(status="ok", oid=None, filled=False)

        s = statuses[0]
        if "resting" in s:
            return OrderResult(
                status="ok",
                oid=s["resting"]["oid"],
                filled=False,
            )
        if "filled" in s:
            return OrderResult(
                status="ok",
                oid=None,
                filled=True,
                total_sz=float(s["filled"].get("totalSz", 0)),
                avg_px=float(s["filled"].get("avgPx", 0)),
            )
        if "error" in s:
            raise HyperliquidClientError(f"Erreur ordre: {s['error']}")

        return OrderResult(status="ok", oid=None, filled=False)

    # ============================================================
    # Infos de frais (facultatif mais utile pour PnL / strat)
    # ============================================================

    def get_fees(self) -> Dict[str, float]:
        """
        Retourne les frais maker / taker utilisés pour les calculs de stratégie.
        """
        return {"maker": MAKER_FEE, "taker": TAKER_FEE}


if __name__ == "__main__":
    # Petit test manuel (lecture seule)
    logging.basicConfig(level=logging.INFO)

    client = HyperliquidClient(enable_trading=False)

    markets = client.get_markets()
    print(f"Nombre de marchés: {len(markets)}")

    if markets:
        first = markets[0]
        symbol = first.get("name") or first.get("coin") or "BTC"
        print("Test orderbook pour:", symbol)
        ob = client.get_orderbook(symbol)
        print(str(ob)[:500])

