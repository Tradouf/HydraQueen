"""\
AgentOrderbook V5 — agent_orderbook.py (fichier complet)

Rôle : lire le carnet d'ordres Hyperliquid et retourner des métriques
       utiles pour l'optimisation prix/spread/liquidité.
       AUCUN appel LLM — 100% calcul Python.

Méthode principale :
    analyze(symbol) -> Dict
        {
          "recommended_entry_price": float,
          "spread_pct"             : float,
          "bid_ask_imbalance"      : float,  # >0 = pression achat
          "is_liquid_enough"       : bool,
          "best_bid"               : float,
          "best_ask"               : float,
        }
"""

from __future__ import annotations

import logging
from typing import Dict, Optional

logger = logging.getLogger("sdm.orderbook")

MIN_SPREAD_PCT = 0.05    # % max toléré
MIN_DEPTH_USDT = 3000    # profondeur minimale côté bid OU ask en USDT


class AgentOrderbook:
    def __init__(self, exchange_client) -> None:
        self.client = exchange_client

    def analyze(self, symbol: str, depth: int = 10) -> Dict:
        """
        Lit le L2 Hyperliquid et calcule les métriques.
        Retourne un dict vide sur erreur (main_v5 le gère).
        """
        try:
            ob = self._fetch_orderbook(symbol, depth)
            if not ob:
                return self._empty(symbol, "fetch error")

            bids = ob.get("bids", [])
            asks = ob.get("asks", [])

            if not bids or not asks:
                return self._empty(symbol, "empty orderbook")

            best_bid = float(bids[0][0])
            best_ask = float(asks[0][0])

            if best_bid <= 0 or best_ask <= 0:
                return self._empty(symbol, "prix invalides")

            spread_pct = (best_ask - best_bid) / best_bid * 100

            # Profondeur USDT sur les 10 premiers niveaux
            bid_depth = sum(float(b[0]) * float(b[1]) for b in bids[:depth])
            ask_depth = sum(float(a[0]) * float(a[1]) for a in asks[:depth])

            total_depth = bid_depth + ask_depth
            imbalance = (bid_depth - ask_depth) / total_depth if total_depth > 0 else 0.0

            is_liquid = (
                spread_pct <= MIN_SPREAD_PCT
                and bid_depth >= MIN_DEPTH_USDT
                and ask_depth >= MIN_DEPTH_USDT
            )

            # Entrée recommandée :
            # - LONG → limit légèrement au-dessus du best_bid (maker)
            # - SHORT → limit légèrement sous le best_ask (maker)
            tick = (best_ask - best_bid) / 2
            recommended_entry = best_bid + tick

            result = {
                "recommended_entry_price": round(recommended_entry, 8),
                "spread_pct": round(spread_pct, 4),
                "bid_ask_imbalance": round(imbalance, 4),
                "is_liquid_enough": is_liquid,
                "best_bid": best_bid,
                "best_ask": best_ask,
                "bid_depth_usdt": round(bid_depth, 2),
                "ask_depth_usdt": round(ask_depth, 2),
            }

            logger.debug(
                "OB %s | bid=%.6f ask=%.6f spread=%.3f%% liq=%s imb=%.3f",
                symbol, best_bid, best_ask, spread_pct, is_liquid, imbalance,
            )

            return result

        except Exception as e:
            logger.warning("AgentOrderbook %s: %s", symbol, e)
            return self._empty(symbol, str(e))

    def _fetch_orderbook(self, symbol: str, depth: int = 10) -> Optional[Dict]:
        """
        Tente plusieurs méthodes selon la version du client HL.
        """
        for method_name in ("get_orderbook", "get_l2", "fetch_order_book", "get_l2_snapshot"):
            method = getattr(self.client, method_name, None)
            if method is not None:
                try:
                    return method(symbol, depth=depth)
                except Exception:
                    try:
                        return method(symbol)
                    except Exception:
                        continue
        return None

    @staticmethod
    def _empty(symbol: str, reason: str) -> Dict:
        logger.debug("OB %s vide: %s", symbol, reason)
        return {
            "recommended_entry_price": None,
            "spread_pct": 999.0,
            "bid_ask_imbalance": 0.0,
            "is_liquid_enough": False,
            "best_bid": None,
            "best_ask": None,
            "bid_depth_usdt": 0.0,
            "ask_depth_usdt": 0.0,
        }
