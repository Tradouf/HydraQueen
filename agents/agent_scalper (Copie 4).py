"""
AgentScalper V8 — compatible main_v5.py

Compatible avec l'appel:
    decide(symbol, side, technical, regime, consensus)

Retourne toujours:
    "entry": float,
    "sl": float,
    "tp": float,
    "confidence": float,
    "reason": str

Nouveauté V8:
- TP calculé à partir d'un objectif de PnL/ROE net
- prise en compte d'un buffer de frais aller-retour
- conversion ROE cible -> mouvement de prix selon le levier
- garde-fous sur SL mini et ratio TP/SL mini
"""

from __future__ import annotations

import logging
from typing import Dict, Optional

from .base_agent import BaseAgent
from memory.shared_memory import SharedMemory

logger = logging.getLogger("sdm.scalper")

DEFAULT_LEVERAGE = 5.0
MIN_SL_PCT = 0.0035
TARGET_NET_ROE_PCT = 0.00500
ROUND_TRIP_FEES_ROE_PCT = 0.0040
RATIO_MIN = 1.20


class AgentScalper(BaseAgent):
    def __init__(self, memory: SharedMemory) -> None:
        super().__init__("scalper", memory)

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

    @staticmethod
    def _target_tp_move_pct(leverage: float) -> float:
        lev = leverage if leverage and leverage > 0 else DEFAULT_LEVERAGE
        target_gross_roe_pct = TARGET_NET_ROE_PCT + ROUND_TRIP_FEES_ROE_PCT
        return target_gross_roe_pct / lev

    @classmethod
    def _fallback_prices(cls, side: str, price: float, atr: float, leverage: float = DEFAULT_LEVERAGE) -> Dict:
        if price <= 0:
            return {"entry": 0.0, "sl": 0.0, "tp": 0.0, "confidence": 0.0, "reason": "prix invalide"}

        if atr <= 0:
            atr = price * 0.003

        side = (side or "wait").lower()
        if side not in {"buy", "sell"}:
            return {"entry": 0.0, "sl": 0.0, "tp": 0.0, "confidence": 0.0, "reason": "side wait"}

        entry = price
        sl_dist = max(atr * 1.0, price * MIN_SL_PCT)
        tp_move_pct = cls._target_tp_move_pct(leverage)
        tp_dist = max(price * tp_move_pct, RATIO_MIN * sl_dist)

        if side == "buy":
            sl = entry - sl_dist
            tp = entry + tp_dist
        else:
            sl = entry + sl_dist
            tp = entry - tp_dist

        roe_target = tp_move_pct * leverage * 100.0
        return {
            "entry": round(entry, 8),
            "sl": round(sl, 8),
            "tp": round(tp, 8),
            "confidence": 0.40,
            "reason": f"fallback ROE target≈{roe_target:.2f}%",
        }

    @classmethod
    def _normalize(cls, side: str, entry: float, sl: float, tp: float, leverage: float = DEFAULT_LEVERAGE) -> Optional[Dict]:
        side = (side or "").lower()
        if entry <= 0 or sl <= 0 or tp <= 0:
            return None

        if side == "buy":
            if not (sl < entry < tp):
                return None
            sl_dist = entry - sl
            tp_dist = tp - entry
        elif side == "sell":
            if not (tp < entry < sl):
                return None
            sl_dist = sl - entry
            tp_dist = entry - tp
        else:
            return None

        if sl_dist <= 0:
            return None

        min_sl_dist = entry * MIN_SL_PCT
        if sl_dist < min_sl_dist:
            sl_dist = min_sl_dist
            if side == "buy":
                sl = entry - sl_dist
            else:
                sl = entry + sl_dist

        min_tp_dist = max(entry * cls._target_tp_move_pct(leverage), RATIO_MIN * sl_dist)
        if tp_dist < min_tp_dist:
            tp_dist = min_tp_dist
            if side == "buy":
                tp = entry + tp_dist
            else:
                tp = entry - tp_dist

        return {"entry": round(entry, 8), "sl": round(sl, 8), "tp": round(tp, 8)}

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
        bb_pos = float(ind.get("bb_position", ind.get("bbposition", 50)) or 50)

        cons_conf = float(consensus.get("confidence", 0) or 0)
        ob = orderbook or {}
        spread_pct = float(ob.get("spread_pct", 0) or 0)
        is_liquid = bool(ob.get("is_liquid_enough", True))
        book_entry = float(ob.get("recommended_entry_price", price) or price)

        if price <= 0:
            return {"entry": 0.0, "sl": 0.0, "tp": 0.0, "confidence": 0.0, "reason": "prix invalide"}

        leverage = DEFAULT_LEVERAGE
        atr_pct = atr / price * 100 if atr > 0 else 0.0
        target_move_pct = self._target_tp_move_pct(leverage) * 100.0
        target_gross_roe_pct = (TARGET_NET_ROE_PCT + ROUND_TRIP_FEES_ROE_PCT) * 100.0

        system = (
            "Tu es un agent scalper crypto autonome. "
            "Le side est imposé. "
            "Tu dois proposer UNIQUEMENT des prix cohérents d'entrée, SL et TP. "
            f"Le TP doit viser au minimum environ {TARGET_NET_ROE_PCT * 100:.2f}% de PnL net, "
            f"avec buffer de frais de {ROUND_TRIP_FEES_ROE_PCT * 100:.2f}% de ROE, "
            f"sur un levier de {leverage:.1f}x. "
            f"Cela correspond à un mouvement de prix minimum d'environ {target_move_pct:.3f}% pour le TP. "
            f"Le SL doit être à au moins {MIN_SL_PCT * 100:.2f}% de l'entrée. "
            f"Le ratio TP/SL doit être >= {RATIO_MIN:.2f}. "
            "Réponds UNIQUEMENT en JSON strict avec: entry_price, sl_price, tp_price, confidence, reason."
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
            f"Régime: trend={regime.get('trend','?')} vol={regime.get('volatility','?')} risk={regime.get('risk','?')}\n\n"
            f"Contraintes:\n"
            f"- levier de référence: {leverage:.1f}x\n"
            f"- objectif ROE brut mini: {target_gross_roe_pct:.2f}%\n"
            f"- objectif ROE net visé: {TARGET_NET_ROE_PCT * 100:.2f}%\n"
            f"- mouvement prix mini au TP: {target_move_pct:.3f}%\n"
            f"- SL mini: {MIN_SL_PCT * 100:.2f}%\n"
            f"- ratio TP/SL mini: {RATIO_MIN:.2f}\n"
            "Scalp court: TP réaliste, SL raisonnable, pas de texte hors JSON.\n"
            "Exemple:\n"
            "{"
            "\"entry_price\": 100.0, "
            "\"sl_price\": 99.65, "
            "\"tp_price\": 100.47, "
            "\"confidence\": 0.63, "
            "\"reason\": \"rebond court terme\""
            "}"
        )

        raw = None
        try:
            raw = self.llm(system, user, temperature=0.15, max_tokens=300) if hasattr(self, "llm") else self._llm(system, user, temperature=0.15, max_tokens=300)
        except Exception as e:
            logger.warning("SCALPER %s LLM error: %r", symbol, e)

        parsed = self._safe_parse(raw)

        if not parsed:
            result = self._fallback_prices(side, book_entry or price, atr, leverage)
            logger.info(
                "SCALPER %s → FALLBACK %s | entry=%.6f sl=%.6f tp=%.6f | conf=%.2f | %s",
                symbol, side.upper(), result["entry"], result["sl"], result["tp"], result["confidence"], result["reason"],
            )
            return result

        entry = float(parsed.get("entry_price") or parsed.get("entry") or book_entry or price)
        sl = float(parsed.get("sl_price") or parsed.get("sl") or 0)
        tp = float(parsed.get("tp_price") or parsed.get("tp") or 0)
        confidence = float(parsed.get("confidence", cons_conf) or cons_conf)
        reason = str(parsed.get("reason", "") or "")[:300]

        norm = self._normalize(side, entry, sl, tp, leverage)
        if not norm:
            result = self._fallback_prices(side, book_entry or price, atr, leverage)
            result["confidence"] = max(result["confidence"], min(confidence, 1.0))
            result["reason"] = reason or "fallback après incohérence prix"
            logger.info(
                "SCALPER %s → FALLBACK %s | entry=%.6f sl=%.6f tp=%.6f | conf=%.2f | %s",
                symbol, side.upper(), result["entry"], result["sl"], result["tp"], result["confidence"], result["reason"][:120],
            )
            return result

        result = {
            "entry": norm["entry"],
            "sl": norm["sl"],
            "tp": norm["tp"],
            "confidence": max(0.0, min(1.0, confidence)),
            "reason": reason or f"scalp {side}",
        }

        sl_move_pct = abs(result["entry"] - result["sl"]) / result["entry"] if result["entry"] > 0 else 0.0
        tp_move_pct = abs(result["tp"] - result["entry"]) / result["entry"] if result["entry"] > 0 else 0.0
        roe_sl = sl_move_pct * leverage
        roe_tp = tp_move_pct * leverage

        logger.info(
            "SCALPER %s → ENTER %s | entry=%.6f sl=%.6f (%.3f%% prix / %.2f%% ROE) tp=%.6f (%.3f%% prix / %.2f%% ROE) | conf=%.2f | %s",
            symbol,
            side.upper(),
            result["entry"],
            result["sl"],
            sl_move_pct * 100,
            roe_sl * 100,
            result["tp"],
            tp_move_pct * 100,
            roe_tp * 100,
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
