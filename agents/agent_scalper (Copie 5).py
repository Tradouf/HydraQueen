"""
AgentScalper V8 — compatible main_v5.py

Compatible avec l'appel:
decide(symbol, side, technical, regime, consensus)

Retourne toujours:
{
    "entry": float,
    "sl": float,
    "tp": float,
    "confidence": float,
    "reason": str
}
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

        self.default_leverage = float(getattr(SETTINGS, "DEFAULT_LEVERAGE", 5) or 5)
        self.target_roe_pct = float(getattr(SETTINGS, "SCALP_TARGET_PCT", 0.002) or 0.002)

        self.min_sl_pct = 0.0035
        self.max_sl_pct = 0.0080

        self.min_tp_pct = 0.0002
        self.max_tp_pct = 0.0060

        self.ratio_min = 0.8
        self.ratio_max = 2.0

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

    def _target_tp_pct_from_roe(self, leverage: float) -> float:
        lev = max(1.0, float(leverage or self.default_leverage or 3.0))
        tp_pct = self.target_roe_pct / lev
        return max(self.min_tp_pct, min(self.max_tp_pct, tp_pct))

    def _clamp_sl_dist(self, entry: float, sl_dist: float, atr: float) -> float:
        if entry <= 0:
            return 0.0

        atr_floor = atr * 0.8 if atr > 0 else entry * self.min_sl_pct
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
            return {
                "entry": 0.0,
                "sl": 0.0,
                "tp": 0.0,
            }

        return {
            "entry": round(entry, 8),
            "sl": round(sl, 8),
            "tp": round(tp, 8),
        }

    def _fallback_prices(self, side: str, price: float, atr: float) -> Dict:
        if price <= 0:
            return {
                "entry": 0.0,
                "sl": 0.0,
                "tp": 0.0,
                "confidence": 0.0,
                "reason": "prix invalide",
            }

        entry = price
        sl_dist = self._clamp_sl_dist(entry, atr * 1.0 if atr > 0 else 0.0, atr)
        tp_pct = self._target_tp_pct_from_roe(self.default_leverage)
        tp_dist = max(entry * tp_pct, sl_dist * self.ratio_min)
        tp_dist = min(tp_dist, sl_dist * self.ratio_max, entry * self.max_tp_pct)

        built = self._build_prices_from_distances(side, entry, sl_dist, tp_dist)
        return {
            "entry": built["entry"],
            "sl": built["sl"],
            "tp": built["tp"],
            "confidence": 0.45,
            "reason": "fallback technique ROE",
        }

    def _normalize(
        self,
        side: str,
        entry: float,
        sl: float,
        tp: float,
        atr: float,
        leverage: float,
    ) -> Optional[Dict]:
        side = (side or "").lower()

        if entry <= 0 or sl <= 0 or tp <= 0:
            return None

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

        target_tp_pct = self._target_tp_pct_from_roe(leverage)
        target_tp_dist = entry * target_tp_pct

        tp_floor = max(entry * self.min_tp_pct, sl_dist * self.ratio_min, target_tp_dist)
        tp_cap = min(entry * self.max_tp_pct, sl_dist * self.ratio_max)

        if tp_cap < tp_floor:
            tp_dist = tp_floor
        else:
            tp_dist = min(max(raw_tp_dist, tp_floor), tp_cap)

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
        ind: Dict = technical.get("indicators", {}) if isinstance(technical, dict) else {}

        price = float(ind.get("price", 0) or technical.get("price", 0) or 0)
        atr = float(ind.get("atr", 0) or 0)
        rsi = float(ind.get("rsi", 50) or 50)
        volratio = float(ind.get("vol_ratio", ind.get("volratio", 1)) or 1)
        bb_pos = float(ind.get("bbposition", 50) or 50)

        cons_conf = float(consensus.get("confidence", 0) or 0)

        ob = orderbook or {}
        spread_pct = float(ob.get("spread_pct", 0) or 0)
        is_liquid = bool(ob.get("is_liquid_enough", True))
        book_entry = float(ob.get("recommended_entry_price", price) or price)

        if price <= 0:
            return {
                "entry": 0.0,
                "sl": 0.0,
                "tp": 0.0,
                "confidence": 0.0,
                "reason": "prix invalide",
            }

        atr_pct = atr / price * 100 if atr > 0 else 0.0
        target_tp_pct = self._target_tp_pct_from_roe(self.default_leverage) * 100
        target_roe_pct = self.target_roe_pct * 100

        system = (
            "Tu es un agent scalper crypto autonome. "
            "Le side est imposé. "
            "Tu dois proposer UNIQUEMENT des prix cohérents d'entrée, SL et TP. "
            "Le TP doit être pensé en proportion du PnL / ROE cible, pas comme un prix arbitraire. "
            "Réponds UNIQUEMENT en JSON strict avec: "
            "entry_price, sl_price, tp_price, confidence, reason."
        )

        user = (
            f"Symbole: {symbol}\n"
            f"Side imposé: {side}\n"
            f"Prix spot actuel: {price:.6f}\n"
            f"Prix d'entrée suggéré orderbook: {book_entry:.6f}\n"
            f"Confiance consensus: {cons_conf:.2f}\n"
            f"RSI: {rsi:.1f}\n"
            f"ATR: {atr:.6f} ({atr_pct:.2f}% du prix)\n"
            f"Volume ratio: {volratio:.2f}x\n"
            f"Position Bollinger: {bb_pos:.0f}%\n"
            f"Spread: {spread_pct:.3f}%\n"
            f"Liquide: {is_liquid}\n"
            f"Régime: trend={regime.get('trend', '?')} "
            f"vol={regime.get('volatility', '?')} "
            f"risk={regime.get('risk', '?')}\n"
            f"Levier estimé: {self.default_leverage:.1f}x\n"
            f"Objectif ROE TP visé: {target_roe_pct:.2f}%\n"
            f"Distance TP prix indicative: {target_tp_pct:.3f}% du prix d'entrée\n\n"
            "Scalp court: TP serré, SL raisonnable, pas de texte hors JSON.\n"
            "Le TP doit rester compatible avec un scalp court terme, pas un swing.\n"
            "Exemple:\n"
            "{"
            "\"entry_price\": 100.0, "
            "\"sl_price\": 99.65, "
            "\"tp_price\": 100.30, "
            "\"confidence\": 0.63, "
            "\"reason\": \"rebond court terme\""
            "}"
        )

        raw = None
        try:
            raw = self.llm(system, user, temperature=0.15, max_tokens=300) \
                if hasattr(self, "llm") else \
                self._llm(system, user, temperature=0.15, max_tokens=300)
        except Exception as e:
            logger.warning("SCALPER %s LLM error: %r", symbol, e)

        parsed = self._safe_parse(raw)

        if not parsed:
            result = self._fallback_prices(side, book_entry or price, atr)
            logger.info(
                "SCALPER %s → FALLBACK %s | entry=%.6f sl=%.6f tp=%.6f | conf=%.2f | %s",
                symbol,
                side.upper(),
                result["entry"],
                result["sl"],
                result["tp"],
                result["confidence"],
                result["reason"],
            )
            return result

        entry = float(parsed.get("entry_price") or parsed.get("entry") or book_entry or price)
        sl = float(parsed.get("sl_price") or parsed.get("sl") or 0)
        tp = float(parsed.get("tp_price") or parsed.get("tp") or 0)
        confidence = float(parsed.get("confidence", cons_conf) or cons_conf)
        reason = str(parsed.get("reason", "") or "")[:300]

        norm = self._normalize(
            side=side,
            entry=entry,
            sl=sl,
            tp=tp,
            atr=atr,
            leverage=self.default_leverage,
        )

        if not norm:
            result = self._fallback_prices(side, book_entry or price, atr)
            result["confidence"] = max(result["confidence"], min(confidence, 1.0))
            result["reason"] = reason or "fallback après incohérence prix"
            logger.info(
                "SCALPER %s → FALLBACK %s | entry=%.6f sl=%.6f tp=%.6f | conf=%.2f | %s",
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
        roe_tp = (move_tp / result["entry"]) * self.default_leverage if result["entry"] > 0 else 0.0

        move_sl = abs(result["entry"] - result["sl"])
        roe_sl = (move_sl / result["entry"]) * self.default_leverage if result["entry"] > 0 else 0.0

        logger.info(
            "SCALPER %s → ENTER %s | entry=%.6f sl=%.6f tp=%.6f | ROE_tp≈%.2f%% ROE_sl≈%.2f%% | conf=%.2f | %s",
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
                    agent="scalper",
                    symbol=symbol,
                    action="ENTER",
                    confidence=result["confidence"],
                    reason=result["reason"][:200],
                )
        except Exception:
            pass

        return result
