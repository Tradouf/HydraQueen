"""
AgentScalper V6 — TP/SL décidés par le LLM

Le LLM renvoie directement :
  - action (ENTER / SKIP)
  - side   (buy / sell)
  - entry_price
  - sl_price
  - tp_price
  - confidence
  - reason

Le code :
  - vérifie cohérence des prix (SL / TP du bon côté),
  - impose juste deux garde-fous doux :
      • SL au moins 0.25 % de l'entry
      • TP au moins 1.2 × plus loin que SL
"""

from __future__ import annotations

import logging
from typing import Dict, Optional

from .base_agent import BaseAgent
from memory.shared_memory import SharedMemory

logger = logging.getLogger("sdm.scalper")


class AgentScalper(BaseAgent):
    def __init__(self, memory: SharedMemory) -> None:
        super().__init__("scalper", memory)

    # ─────────────────────────────────────────────────────────────
    def decide(
        self,
        symbol: str,
        technical: Dict,
        regime: Dict,
        consensus: Dict,
        orderbook: Optional[Dict] = None,
    ) -> Dict:
        """
        Décision scalping pour le symbole.

        Le LLM doit renvoyer directement des PRIX :
          - entry_price
          - sl_price
          - tp_price
        """

        ob = orderbook or {}

        ind: Dict = technical.get("indicators", {}) if isinstance(technical, dict) else {}
        price    = float(ind.get("price", 0) or technical.get("price", 0) or 0)
        atr      = float(ind.get("atr",   0) or 0)
        rsi      = float(ind.get("rsi",  50) or 50)
        volratio = float(ind.get("vol_ratio", ind.get("volratio", 1)) or 1)
        bb_pos   = float(ind.get("bbposition", 50) or 50)

        cons_side = str(consensus.get("side", "wait") or "wait").lower()
        cons_conf = float(consensus.get("confidence", 0) or 0)

        spread_pct  = float(ob.get("spread_pct", 0) or 0)
        is_liquid   = bool(ob.get("is_liquid_enough", True))
        book_entry  = float(ob.get("recommended_entry_price", price) or price)

        if price <= 0:
            return self._skip(symbol, "prix invalide")

        atr_pct = atr / price * 100 if atr > 0 and price > 0 else 0.0

        # ── Prompt LLM ─────────────────────────────────────────────
        system = (
            "Tu es un agent scalper crypto autonome. "
            "Tu dois décider d'un trade (ENTER) ou SKIP, et si tu entres, "
            "tu dois fournir directement les prix d'entrée, de SL et de TP. "
            "Réponds UNIQUEMENT en JSON strict, sans texte autour. "
            "Champs obligatoires si ENTER: "
            "action, side, entry_price, sl_price, tp_price, confidence, reason. "
            "Champs obligatoires si SKIP: action='SKIP', confidence, reason."
        )

        user = (
            f"Symbole: {symbol}\n"
            f"Prix spot actuel: {price:.6f}\n"
            f"Prix d'entrée suggéré par l'orderbook: {book_entry:.6f}\n"
            f"Côté consensus global: {cons_side} (conf={cons_conf:.2f})\n"
            f"RSI: {rsi:.1f}\n"
            f"ATR: {atr:.6f} ({atr_pct:.2f}% du prix)\n"
            f"Volume ratio: {volratio:.2f}x\n"
            f"Position Bollinger: {bb_pos:.0f}%\n"
            f"Spread: {spread_pct:.3f}%\n"
            f"Liquide: {is_liquid}\n"
            f"Régime: trend={regime.get('trend','?')} "
            f"vol={regime.get('volatility','?')} "
            f"risk={regime.get('risk','?')}\n"
            "\n"
            "Objectif: maximiser le profit sur une série de scalps courts, "
            "en acceptant d'avoir tort parfois mais en apprenant au fil des trades.\n"
            "Tu es totalement libre de fixer entry_price, sl_price, tp_price.\n"
            "ATTENTION: garde un SL raisonnable (pas collé au prix) et un TP cohérent.\n"
            "\n"
            "Réponds STRICTEMENT en JSON, par exemple:\n"
            "{\n"
            "  \"action\": \"ENTER\",\n"
            "  \"side\": \"buy\",\n"
            "  \"entry_price\": 66880.5,\n"
            "  \"sl_price\": 66480.0,\n"
            "  \"tp_price\": 67520.0,\n"
            "  \"confidence\": 0.63,\n"
            "  \"reason\": \"scalp long sur rebond\"\n"
            "}\n"
            "ou bien:\n"
            "{ \"action\": \"SKIP\", \"confidence\": 0.4, \"reason\": \"setup trop mauvais\" }\n"
        )

        raw = self.llm(system, user, temperature=0.15, max_tokens=350)
        parsed = self.parse_json(raw) if raw else None

        if not parsed:
            logger.debug("LLM parse error pour %s — SKIP", symbol)
            return self._skip(symbol, "parse error")

        action = str(parsed.get("action", "SKIP") or "SKIP").upper()
        if action != "ENTER":
            return self._skip(symbol, str(parsed.get("reason", "LLM SKIP")))

        # ── Lecture des prix proposés par le LLM ───────────────────
        side = str(parsed.get("side", cons_side) or cons_side).lower()
        entry_price = float(parsed.get("entry_price") or book_entry or price)
        sl_price    = float(parsed.get("sl_price") or 0)
        tp_price    = float(parsed.get("tp_price") or 0)
        confidence  = float(parsed.get("confidence", cons_conf) or cons_conf)
        reason      = str(parsed.get("reason", "") or "")[:300]

        if side not in {"buy", "sell"}:
            return self._skip(symbol, "side invalide du LLM")

        if entry_price <= 0 or sl_price <= 0 or tp_price <= 0:
            return self._skip(symbol, "prix invalides du LLM")

        # ── Garde-fous doux sur SL/TP ───────────────────────────────
        # 1) cohérence directionnelle
        if side == "buy":
            if not (sl_price < entry_price < tp_price):
                return self._skip(symbol, "incohérence buy (SL/TP)")
        else:
            if not (tp_price < entry_price < sl_price):
                return self._skip(symbol, "incohérence sell (SL/TP)")

        # 2) distance minimale SL (0.25 %)
        min_sl_pct = 0.0025  # 0.25 %
        if side == "buy":
            sl_dist = entry_price - sl_price
        else:
            sl_dist = sl_price - entry_price

        if entry_price > 0:
            sl_pct = sl_dist / entry_price
            if sl_pct < min_sl_pct:
                delta = entry_price * min_sl_pct
                if side == "buy":
                    sl_price = entry_price - delta
                else:
                    sl_price = entry_price + delta

        # 3) ratio TP/SL minimal (TP au moins 1.2 × plus loin)
        ratio_min = 0.8
        if side == "buy":
            sl_dist = entry_price - sl_price
            tp_dist = tp_price - entry_price
        else:
            sl_dist = sl_price - entry_price
            tp_dist = entry_price - tp_price

        if sl_dist <= 0:
            return self._skip(symbol, "SL distance nulle ou négative")

        if tp_dist < ratio_min * sl_dist:
            scale = ratio_min * sl_dist / tp_dist if tp_dist > 0 else ratio_min
            if side == "buy":
                tp_price = entry_price + tp_dist * scale
            else:
                tp_price = entry_price - tp_dist * scale

        leverage = 3.0
        move_tp = abs(tp_price - entry_price)
        roe_tp = (move_tp / entry_price) * leverage if entry_price > 0 else 0.0

        result = {
            "action": "ENTER",
            "side": side,
            "entry_price": round(entry_price, 8),
            "sl_price": round(sl_price, 8),
            "tp_price": round(tp_price, 8),
            "confidence": confidence,
            "reason": reason,
        }

        logger.info(
            "SCALPER %s → ENTER %s | entry=%.6f sl=%.6f tp=%.6f | ROE_tp≈%.2f%% | conf=%.2f | %s",
            symbol,
            side.upper(),
            entry_price,
            sl_price,
            tp_price,
            roe_tp * 100,
            confidence,
            reason[:120],
        )

        self.memory.add_signal(
            agent="scalper",
            symbol=symbol,
            action="ENTER",
            confidence=confidence,
            reason=reason[:200],
        )

        return result

    # ─────────────────────────────────────────────────────────────
    @staticmethod
    def _skip(symbol: str, reason: str) -> Dict:
        return {
            "action": "SKIP",
            "side": None,
            "entry_price": None,
            "sl_price": None,
            "tp_price": None,
            "confidence": 0.0,
            "reason": reason,
        }
