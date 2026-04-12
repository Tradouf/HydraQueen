"""
AgentScalper V9 compatible main_v5.py
TP/SL pilotés par objectifs de PnL (ROE) plutôt que par cible ATR/ROE implicite.
Compatible avec l'appel decide(symbol, side, technical, regime, consensus).
Retourne toujours: entry float, sl float, tp float, confidence float, reason str
"""

from __future__ import annotations

import logging
from typing import Dict, Optional

from .base_agent import BaseAgent
from memory.shared_memory import SharedMemory

try:
    from config import settings as SETTINGS
except Exception:
    SETTINGS = None

logger = logging.getLogger("sdm.scalper")


class AgentScalper(BaseAgent):
    def __init__(self, memory: SharedMemory) -> None:
        super().__init__("scalper", memory)
        self.default_leverage = float(getattr(SETTINGS, "DEFAULT_LEVERAGE", 3) or 3)
        self.tp_pnl_pct = float(getattr(SETTINGS, "SCALP_TP_PNL_PCT", 0.012) or 0.012)
        self.sl_pnl_pct = float(getattr(SETTINGS, "SCALP_SL_PNL_PCT", 0.008) or 0.008)

        self.min_sl_pct = 0.0020
        self.max_sl_pct = 0.0080
        self.min_tp_pct = 0.0025
        self.max_tp_pct = 0.00800
        self.ratio_min = 1.20
        self.ratio_max = 2.50

    def _safe_parse(self, raw) -> Optional[Dict]:
        if raw is None:
            return None
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, str):
            try:
                parsed = self.parse_json(raw) if hasattr(self, "parse_json") else self._parse_json(raw)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                return None
        return None

    def _target_tp_price_pct(self, leverage: float) -> float:
        lev = max(1.0, float(leverage or self.default_leverage or 3.0))
        return self.tp_pnl_pct / lev

    def _target_sl_price_pct(self, leverage: float) -> float:
        lev = max(1.0, float(leverage or self.default_leverage or 3.0))
        return self.sl_pnl_pct / lev

    def _clamp_sl_dist(self, entry: float, sl_dist: float, atr: float) -> float:
        if entry <= 0:
            return 0.0
        atr_floor = atr * 0.60 if atr > 0 else entry * self.min_sl_pct
        sl_dist = max(sl_dist, atr_floor, entry * self.min_sl_pct)
        sl_dist = min(sl_dist, entry * self.max_sl_pct)
        return sl_dist

    def _build_prices_from_distances(self, side: str, entry: float, sl_dist: float, tp_dist: float) -> Dict:
        side = (side or "").lower()
        if side == "buy":
            sl = entry - sl_dist
            tp = entry + tp_dist
        elif side == "sell":
            sl = entry + sl_dist
            tp = entry - tp_dist
        else:
            return {"entry": 0.0, "sl": 0.0, "tp": 0.0}
        return {
            "entry": round(entry, 8),
            "sl": round(sl, 8),
            "tp": round(tp, 8),
        }

    def _fallback_prices(self, side: str, price: float, atr: float) -> Dict:
        if price <= 0:
            return {"entry": 0.0, "sl": 0.0, "tp": 0.0, "confidence": 0.0, "reason": "prix invalide"}

        entry = price
        sl_dist = self._clamp_sl_dist(entry, entry * self._target_sl_price_pct(self.default_leverage), atr)
        raw_tp_dist = entry * self._target_tp_price_pct(self.default_leverage)
        tp_floor = max(entry * self.min_tp_pct, sl_dist * self.ratio_min, raw_tp_dist)
        tp_cap = min(entry * self.max_tp_pct, sl_dist * self.ratio_max)
        tp_dist = tp_floor if tp_cap < tp_floor else min(max(raw_tp_dist, tp_floor), tp_cap)
        built = self._build_prices_from_distances(side, entry, sl_dist, tp_dist)
        return {
            "entry": built["entry"],
            "sl": built["sl"],
            "tp": built["tp"],
            "confidence": 0.45,
            "reason": "fallback technique pnl%",
        }

    def _normalize(self, side: str, entry: float, sl: float, tp: float, atr: float, leverage: float) -> Optional[Dict]:
        if entry <= 0 or sl <= 0 or tp <= 0:
            return None

        side = (side or "").lower()
        if side == "buy":
            if not (sl < entry < tp):
                return None
            raw_sl_dist = entry - sl
            raw_tp_dist = tp - entry
        elif side == "sell":
            if not (tp < entry < sl):
                return None
            raw_sl_dist = sl - entry
            raw_tp_dist = entry - tp
        else:
            return None

        if raw_sl_dist <= 0:
            return None

        sl_dist = self._clamp_sl_dist(entry, raw_sl_dist, atr)
        target_tp_dist = entry * self._target_tp_price_pct(leverage)
        tp_floor = max(entry * self.min_tp_pct, sl_dist * self.ratio_min, target_tp_dist)
        tp_cap = min(entry * self.max_tp_pct, sl_dist * self.ratio_max)
        tp_dist = tp_floor if tp_cap < tp_floor else min(max(raw_tp_dist, tp_floor), tp_cap)
        return self._build_prices_from_distances(side, entry, sl_dist, tp_dist)

    def decide(
        self,
        symbol: str,
        side: str,
        technical: Dict,
        regime: Dict,
        consensus: Dict,
        orderbook: Optional[Dict] = None,
    ) -> Dict:
        ind = technical.get("indicators", {}) if isinstance(technical, dict) else {}
        price = float(ind.get("price", 0) or technical.get("price", 0) or 0)
        atr = float(ind.get("atr", 0) or 0)
        rsi = float(ind.get("rsi", 50) or 50)
        volratio = float(ind.get("vol_ratio", ind.get("volratio", 1)) or 1)
        bbpos = float(ind.get("bb_position", 50) or 50)
        cons_conf = float(consensus.get("confidence", 0) or 0)

        ob = orderbook or {}
        spreadpct = float(ob.get("spread_pct", 0) or 0)
        is_liquid = bool(ob.get("is_liquid_enough", True))
        book_entry = float(ob.get("recommended_entry_price", price) or price)

        if price <= 0:
            return {"entry": 0.0, "sl": 0.0, "tp": 0.0, "confidence": 0.0, "reason": "prix indisponible"}

        atr_pct = (atr / price * 100.0) if atr > 0 else 0.0
        tp_price_pct = self._target_tp_price_pct(self.default_leverage) * 100.0
        sl_price_pct = self._target_sl_price_pct(self.default_leverage) * 100.0

        system = (
            "Tu es un agent scalper crypto autonome. Le side est imposé. "
            "Tu dois proposer UNIQUEMENT des prix cohérents d'entrée, SL et TP. "
            "Le TP et le SL doivent être pensés à partir d'objectifs de PnL (ROE) cibles. "
            "Réponds UNIQUEMENT en JSON strict avec entryprice, slprice, tpprice, confidence, reason."
        )

        user = "\n".join([            f"Symbole: {symbol}",
            f"Side imposé: {side}",
            f"Prix spot actuel: {price:.6f}",
            f"Prix d'entrée suggéré orderbook: {book_entry:.6f}",
            f"Confiance consensus: {cons_conf:.2f}",
            f"RSI: {rsi:.1f}",
            f"ATR: {atr:.6f} ({atr_pct:.2f}% du prix)",
            f"Volume ratio: {volratio:.2f}x",
            f"Position Bollinger: {bbpos:.0f}",
            f"Spread: {spreadpct:.3%}",
            f"Liquide: {is_liquid}",
            f"Régime: trend={regime.get('trend', '?')} vol={regime.get('volatility', '?')} risk={regime.get('risk', '?')}",
            f"Levier estimé: {self.default_leverage:.1f}x",
            f"Objectif TP PnL: +{self.tp_pnl_pct*100:.2f}%",
            f"Objectif SL PnL: -{self.sl_pnl_pct*100:.2f}%",
            f"Distance TP prix indicative: {tp_price_pct:.3f}% du prix d'entrée",
            f"Distance SL prix indicative: {sl_price_pct:.3f}% du prix d'entrée",
            "Scalp court terme: entrée proche du marché, SL crédible, TP court. Pas de texte hors JSON.",
            'Exemple JSON: {"entryprice": 100.0, "slprice": 99.7333, "tpprice": 100.4, "confidence": 0.63, "reason": "scalp court terme"}',
        ])

        raw = None
        try:
            raw = self.llm(system, user, temperature=0.15, max_tokens=300) if hasattr(self, "llm") else self._llm(system, user, temperature=0.15, max_tokens=300)
        except Exception as e:
            logger.warning("SCALPER %s LLM error: %r", symbol, e)

        parsed = self._safe_parse(raw)
        if not parsed:
            result = self._fallback_prices(side, book_entry or price, atr)
            logger.info(
                "SCALPER %s FALLBACK %s entry=%.6f sl=%.6f tp=%.6f conf=%.2f %s",
                symbol,
                side.upper(),
                result["entry"],
                result["sl"],
                result["tp"],
                result["confidence"],
                result["reason"],
            )
            return result

        entry = float(parsed.get("entryprice") or parsed.get("entry") or book_entry or price)
        sl = float(parsed.get("slprice") or parsed.get("sl") or 0)
        tp = float(parsed.get("tpprice") or parsed.get("tp") or 0)
        confidence = float(parsed.get("confidence", cons_conf) or cons_conf)
        reason = str(parsed.get("reason", "") or "")[:300]

        norm = self._normalize(side=side, entry=entry, sl=sl, tp=tp, atr=atr, leverage=self.default_leverage)
        if not norm:
            result = self._fallback_prices(side, book_entry or price, atr)
            result["confidence"] = max(result["confidence"], min(confidence, 1.0))
            result["reason"] = reason or "fallback après incohérence prix"
            logger.info(
                "SCALPER %s FALLBACK %s entry=%.6f sl=%.6f tp=%.6f conf=%.2f %s",
                symbol,
                side.upper(),
                result["entry"],
                result["sl"],
                result["tp"],
                result["confidence"],
                result["reason"][:120],
            )
            return result

        result = {
            "entry": norm["entry"],
            "sl": norm["sl"],
            "tp": norm["tp"],
            "confidence": max(0.0, min(1.0, confidence)),
            "reason": reason or f"scalp {side}",
        }

        move_tp = abs(result["tp"] - result["entry"])
        roe_tp = (move_tp / result["entry"] * self.default_leverage) if result["entry"] > 0 else 0.0
        move_sl = abs(result["entry"] - result["sl"])
        roe_sl = (move_sl / result["entry"] * self.default_leverage) if result["entry"] > 0 else 0.0

        logger.info(
            "SCALPER %s ENTER %s entry=%.6f sl=%.6f tp=%.6f | pnl_tp=%.2f%% pnl_sl=%.2f%% conf=%.2f %s",
            symbol,
            side.upper(),
            result["entry"],
            result["sl"],
            result["tp"],
            roe_tp * 100,
            roe_sl * 100,
            result["confidence"],
            result["reason"][:120],
        )

        try:
            if hasattr(self.memory, "add_signal"):
                self.memory.add_signal(
                    "agent_scalper",
                    symbol=symbol,
                    action="ENTER",
                    confidence=result["confidence"],
                    reason=result["reason"][:200],
                )
        except Exception:
            pass

        return result
