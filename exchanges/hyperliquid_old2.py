"""
Client Hyperliquid conforme à l'interface ExchangeClient (base.py)
pour le projet SalleDesMarches.

Il wrappe le HyperliquidClient existant (hyperliquid_client-1.py)
et expose une interface standardisée pour les agents IA.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from exchanges.base import (
    Balance,
    CancelResult,
    ExchangeClient,
    JsonDict,
    OrderRequest,
    OrderResult,
    Position,
)
from hyperliquid_client import HyperliquidClient, HyperliquidClientError  # chemin local


# ----------------------------------------------------------------------
# Utilitaires de chemin / config
# ----------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent.parent
HL_CONFIG_PATH = ROOT_DIR / "hl_config.json"


def _load_network_from_config() -> str:
    if not HL_CONFIG_PATH.is_file():
        return "mainnet"
    try:
        with HL_CONFIG_PATH.open("r", encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg.get("network", "mainnet")
    except Exception:
        return "mainnet"


# ----------------------------------------------------------------------
# Implémentation ExchangeClient
# ----------------------------------------------------------------------


class HyperliquidExchangeClient(ExchangeClient):
    """
    Implémentation d'ExchangeClient pour Hyperliquid.

    - utilise ton HyperliquidClient (Info + Exchange)
    - lecture possible sans wallet (get_markets / orderbook / trades)
    - trading nécessite hl_config.json avec private_key renseignée
    """

    def __init__(self, enable_trading: bool = True) -> None:
        network = _load_network_from_config()
        use_testnet = network.lower() == "testnet"

        # Si enable_trading=False, on n'essaie pas de charger le wallet
        if enable_trading:
            config_path = str(HL_CONFIG_PATH)
            self._client = HyperliquidClient(
                wallet_key=None,
                config_path=config_path,
                use_testnet=use_testnet,
            )
        else:
            # force un client "Info only"
            self._client = HyperliquidClient(
                wallet_key=None,
                config_path="__does_not_exist__.json",
                use_testnet=use_testnet,
            )

    # ------------------------
    # Données de marché
    # ------------------------

    def get_markets(self) -> List[JsonDict]:
        """
        Retourne la liste des markets Hyperliquid au format générique.

        Chaque entrée contient au minimum:
        - symbol: "BTC"
        - base_asset: "BTC"
        - quote_asset: "USDT" (perps)
        - max_leverage
        - sz_decimals
        """
        meta = self._client.get_meta()
        universe = meta.get("meta", {}).get("universe", [])
        ctxs = meta.get("asset_ctxs", [])

        markets: List[Dict[str, Any]] = []
        for i, u in enumerate(universe):
            coin = u.get("name")
            sz_decimals = u.get("szDecimals", 3)
            max_lev = u.get("maxLeverage", 50)
            ctx = ctxs[i] if i < len(ctxs) else {}

            markets.append(
                {
                    "symbol": coin,
                    "base_asset": coin,
                    "quote_asset": "USDT",
                    "sz_decimals": sz_decimals,
                    "max_leverage": max_lev,
                    "day_notional_volume": float(ctx.get("dayNtlVlm", 0)),
                    "open_interest": float(ctx.get("openInterest", 0)),
                }
            )
        return markets

    def get_orderbook(self, symbol: str, depth: int = 50) -> JsonDict:
        """
        Orderbook L2 simplifié.

        Retourne:
        {
          "symbol": "BTC",
          "bids": [[px, sz], ...],
          "asks": [[px, sz], ...],
          "time": ...
        }
        """
        book = self._client.get_l2_snapshot(symbol)
        levels = book.get("levels", [[], []])
        bids_raw = levels[0][:depth]
        asks_raw = levels[1][:depth]

        bids = [[float(l.get("px", 0)), float(l.get("sz", 0))] for l in bids_raw]
        asks = [[float(l.get("px", 0)), float(l.get("sz", 0))] for l in asks_raw]

        return {
            "symbol": symbol,
            "bids": bids,
            "asks": asks,
            "time": book.get("time"),
        }

    def get_trades(self, symbol: str, limit: int = 100) -> List[JsonDict]:
        """
        Derniers trades normalisés.

        Hyperliquid n'a pas d'endpoint "trades" direct dans ton wrapper,
        on les approxime via user_fills (si wallet) ou on laisse vide
        pour la première version.
        """
        # Version simple: pas de trades publics exposés par ton wrapper.
        # On renvoie une liste vide pour ne pas bloquer.
        return []

    # ------------------------
    # Comptes & positions
    # ------------------------

    def get_positions(self) -> List[Position]:
        """
        Liste des positions ouvertes au format Position.
        """
        try:
            raw_positions = self._client.get_positions(coin=None)
        except HyperliquidClientError:
            return []

        positions: List[Position] = []
        for p in raw_positions:
            positions.append(
                Position(
                    symbol=p.get("coin", ""),
                    qty=float(p.get("szi", 0)),
                    entry_price=float(p.get("entry_px", 0)),
                    leverage=float(p.get("leverage", 1)),
                    unrealized_pnl=float(p.get("unrealized_pnl", 0)),
                    raw=p,
                )
            )
        return positions

    def get_balances(self) -> List[Balance]:
        """
        Solde unique en USDT basé sur accountValue Hyperliquid.
        """
        try:
            account_value = self._client.get_account_value()
        except HyperliquidClientError:
            return []

        return [
            Balance(
                asset="USDT",
                free=float(account_value),
                locked=0.0,
                raw={"account_value_usdt": account_value},
            )
        ]

    # ------------------------
    # Trading
    # ------------------------

    def place_order(self, req: OrderRequest) -> OrderResult:
        """
        Place un ordre standardisé.

        - req.symbol: "BTC"
        - req.side: "buy" ou "sell"
        - req.qty: taille en coin
        - req.order_type: "limit" ou "market"
        - req.price: obligatoire pour limit
        - req.reduce_only: supporté
        """
        is_buy = req.side.lower() == "buy"
        if req.order_type == "market":
            limit_px = float(req.price or 0)
            if limit_px <= 0:
                # fallback: utiliser mid actuel
                ticker = self._client.get_ticker(req.symbol)
                limit_px = float(ticker.get("price", 0))
            result = self._client.place_order(
                coin=req.symbol,
                is_buy=is_buy,
                sz=float(req.qty),
                limit_px=limit_px,
                order_type="market",
                reduce_only=req.reduce_only,
                tif="Ioc",
            )
        else:
            if req.price is None:
                raise ValueError("price requis pour un ordre limit")
            result = self._client.place_order(
                coin=req.symbol,
                is_buy=is_buy,
                sz=float(req.qty),
                limit_px=float(req.price),
                order_type="limit",
                reduce_only=req.reduce_only,
                tif="Gtc",
            )

        status = "accepted"
        oid = None
        price = req.price

        if result.get("filled"):
            status = "filled"
            price = float(result.get("avg_px", price or 0))
        if "oid" in result and result.get("oid") is not None:
            oid = str(result["oid"])

        return OrderResult(
            order_id=oid or "",
            symbol=req.symbol,
            side=req.side,
            qty=float(req.qty),
            price=price,
            status=status,
            raw=result,
        )

    def cancel_order(self, order_id: str) -> CancelResult:
        """
        Annule un ordre en utilisant l'ID Hyperliquid (oid) et le coin.

        Comme Hyperliquid a besoin du coin + oid, on ne peut pas
        retrouver le coin uniquement avec l'ID ici sans cache.
        Première version: on parcourt les ordres ouverts.
        """
        try:
            open_orders = self._client.get_open_orders(coin=None)
        except HyperliquidClientError as e:
            return CancelResult(order_id=order_id, success=False, raw={"error": str(e)})

        target_coin = None
        oid_int = None
        try:
            oid_int = int(order_id)
        except ValueError:
            pass

        for o in open_orders:
            if oid_int is not None and o.get("oid") == oid_int:
                target_coin = o.get("coin")
                break

        if target_coin is None or oid_int is None:
            return CancelResult(
                order_id=order_id,
                success=False,
                raw={"error": "order_id introuvable dans les ordres ouverts"},
            )

        ok = self._client.cancel_order(target_coin, oid_int)
        return CancelResult(order_id=order_id, success=ok, raw={"coin": target_coin})
