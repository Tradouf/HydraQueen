from __future__ import annotations
import logging
from typing import Dict, Optional

from .base_agent import BaseAgent
from memory.shared_memory import SharedMemory

logger = logging.getLogger("sdm.scalper")


class AgentScalper(BaseAgent):
    """
    AgentScalper
    ------------
    Décide ENTER / SKIP pour un scalp sur une paire donnée, en utilisant
    des niveaux SL/TP en multiples d'ATR. Ces niveaux sont adaptatifs :
    - profil par symbole + régime de marché
    - profil mis à jour par AgentLearner à partir des trades réels (et backtests)
    """

    # bornes globales de sécurité pour les multiples d'ATR
    MIN_SL_ATR = 1.0
    MAX_SL_ATR = 3.0
    MIN_TP_ATR = 2.0
    MAX_TP_ATR = 6.0
    MIN_TRAIL_ATR = 0.8
    MAX_TRAIL_ATR = 2.5

    # valeurs par défaut si aucun profil n’existe
    DEFAULT_SL_ATR = 1.8
    DEFAULT_TP_ATR = 3.0
    DEFAULT_TRAIL_ATR = 1.2

    def __init__(self, memory: SharedMemory) -> None:
        super().__init__("scalper", memory)

    # ─────────────────────────────────────────────────────────────
    def _regime_key(self, regime: Dict) -> str:
        """
        Construit une clé de régime simple à partir du régime mémorisé :
        ex: 'uptrend_high', 'range_medium', etc.
        """
        trend = regime.get("trend", "range")
        vol   = regime.get("volatility", "medium")
        return f"{trend}_{vol}"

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
        Décision scalping pour le symbole, avec SL/TP adaptatifs
        par paire + régime de marché (profil appris en mémoire).
        """
        ob = orderbook or {}

        # ── Indicateurs de base ──────────────────────────────────────
        ind: Dict = technical.get("indicators", {}) if isinstance(technical, dict) else {}
        price    = float(ind.get("price", 0) or technical.get("price", 0) or 0)
        atr      = float(ind.get("atr", 0) or 0)
        rsi      = float(ind.get("rsi", 50) or 50)
        volratio = float(ind.get("vol_ratio", ind.get("volratio", 1)) or 1)
        bb_pos   = float(ind.get("bbposition", 50) or 50)

        side = str(consensus.get("side", "wait") or "wait").lower()
        conf = float(consensus.get("confidence", 0) or 0)

        spread_pct = float(ob.get("spread_pct", 0) or 0)
        is_liquid  = bool(ob.get("is_liquid_enough", True))
        entry_price = float(ob.get("recommended_entry_price", price) or price)

        if price <= 0 or atr <= 0 or entry_price <= 0:
            return self._skip(symbol, "prix/ATR invalides")

        # ── Profil de scalping appris pour ce symbole + régime ───────
        regime_key = self._regime_key(regime)
        profile = self.memory.get_scalper_profile(symbol, regime_key) or {}

        base_sl    = float(profile.get("sl_atr_mult",        self.DEFAULT_SL_ATR))
        base_tp    = float(profile.get("tp_atr_mult",        self.DEFAULT_TP_ATR))
        base_trail = float(profile.get("trailing_atr_mult",  self.DEFAULT_TRAIL_ATR))

        # clamp profil dans les bornes globales
        base_sl    = max(self.MIN_SL_ATR,    min(self.MAX_SL_ATR,    base_sl))
        base_tp    = max(self.MIN_TP_ATR,    min(self.MAX_TP_ATR,    base_tp))
        base_trail = max(self.MIN_TRAIL_ATR, min(self.MAX_TRAIL_ATR, base_trail))

        logger.debug(
            "SCALPER %s profil[%s]: SL=%.2f ATR, TP=%.2f ATR, trail=%.2f ATR (winrate=%.2f, avg_pnl=%.3f)",
            symbol, regime_key,
            base_sl, base_tp, base_trail,
            float(profile.get("winrate", 0.0)),
            float(profile.get("avg_pnl", 0.0)),
        )

        atr_pct = atr / price * 100 if price > 0 else 0.0

        # ── Prompt LLM, informé par le profil courant ────────────────
        system = (
            "Tu es un agent scalper expert crypto. "
            "Tu dois décider si un scalp est raisonnable dans ce régime. "
            "Tu proposes des multiples d'ATR autour d'un profil courant, "
            "mais tu peux les ajuster légèrement si les conditions le justifient. "
            "Si le setup est mauvais ou la liquidité insuffisante, réponds SKIP. "
            "Réponds UNIQUEMENT en JSON strict, sans texte autour. "
            "Champs obligatoires: action (ENTER|SKIP), sl_atr_mult, tp_atr_mult, "
            "trailing_atr_mult, confidence (0.0-1.0), reason (string court)."
        )

        user = (
            f"Symbole: {symbol}\n"
            f"Prix: {price:.6f}\n"
            f"Côté consensus: {side} (conf={conf:.2f})\n"
            f"RSI: {rsi:.1f}\n"
            f"ATR: {atr:.6f} ({atr_pct:.2f}% du prix)\n"
            f"Volume ratio: {volratio:.2f}x\n"
            f"Position BB: {bb_pos:.0f}%\n"
            f"Spread: {spread_pct:.3f}%\n"
            f"Liquide: {is_liquid}\n"
            f"Régime: trend={regime.get('trend','?')} "
            f"vol={regime.get('volatility','?')} "
            f"risk={regime.get('risk_appetite','?')}\n"
            f"Profil courant pour ce symbole et ce régime:\n"
            f"  SL ≈ {base_sl:.2f} * ATR, TP ≈ {base_tp:.2f} * ATR, trailing ≈ {base_trail:.2f} * ATR.\n"
            f"Historique: winrate≈{float(profile.get('winrate',0))*100:.0f}% "
            f"avg_pnl≈{float(profile.get('avg_pnl',0)):.3f}.\n"
            "\n"
            "Si le marché est trop violent ou le setup mauvais, réponds SKIP.\n"
            'JSON: {"action":"ENTER|SKIP","sl_atr_mult":%0.2f,"tp_atr_mult":%0.2f,'
            '"trailing_atr_mult":%0.2f,"confidence":0.0,"reason":"courte explication"}'
            % (base_sl, base_tp, base_trail)
        )

        raw = self.llm(system, user, temperature=0.1, max_tokens=250)
        parsed = self.parse_json(raw) if raw else None

        if not parsed:
            logger.debug("LLM parse error pour %s — SKIP", symbol)
            return self._skip(symbol, "parse error")

        action = str(parsed.get("action", "SKIP") or "SKIP").upper()
        if action != "ENTER":
            return self._skip(symbol, parsed.get("reason", "LLM SKIP"))

        # ── Multiples proposés par le LLM ────────────────────────────
        sl_mult_raw    = float(parsed.get("sl_atr_mult",        base_sl)    or base_sl)
        tp_mult_raw    = float(parsed.get("tp_atr_mult",        base_tp)    or base_tp)
        trail_mult_raw = float(parsed.get("trailing_atr_mult",  base_trail) or base_trail)

        # clamp autour du profil + bornes globales
        def clamp(val, lo, hi):
            return max(lo, min(hi, val))

        sl_mult = clamp(
            sl_mult_raw,
            max(self.MIN_SL_ATR, base_sl - 0.5),
            min(self.MAX_SL_ATR, base_sl + 0.5),
        )
        tp_mult = clamp(
            tp_mult_raw,
            max(self.MIN_TP_ATR, base_tp - 1.0),
            min(self.MAX_TP_ATR, base_tp + 1.0),
        )
        trail_mult = clamp(
            trail_mult_raw,
            max(self.MIN_TRAIL_ATR, base_trail - 0.5),
            min(self.MAX_TRAIL_ATR, base_trail + 0.5),
        )

        # ── Calcul des niveaux de prix ───────────────────────────────
        if side == "buy":
            sl_price = entry_price - sl_mult * atr
            tp_price = entry_price + tp_mult * atr
        else:
            sl_price = entry_price + sl_mult * atr
            tp_price = entry_price - tp_mult * atr

        result = {
            "action": "ENTER",
            "side": side,
            "entry_price": round(entry_price, 8),
            "sl_price": round(sl_price, 8),
            "tp_price": round(tp_price, 8),
            "sl_atr_mult": sl_mult,
            "tp_atr_mult": tp_mult,
            "move_sl_to_be": False,
            "trailing_active": False,
            "trailing_atr_mult": trail_mult,
            "confidence": float(parsed.get("confidence", conf) or conf),
            "reason": str(parsed.get("reason", "") or "")[:300],
        }

        logger.info(
            "SCALPER %s → ENTER %s | entry=%.6f sl=%.6f(%.2f ATR) tp=%.6f(%.2f ATR) | conf=%.2f | %s",
            symbol, side.upper(),
            entry_price,
            sl_price, sl_mult,
            tp_price, tp_mult,
            result["confidence"],
            result["reason"][:120],
        )

        self.memory.add_signal(
            agent="scalper",
            symbol=symbol,
            action="ENTER",
            confidence=result["confidence"],
            reason=result["reason"][:200],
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
            "sl_atr_mult": 0.0,
            "tp_atr_mult": 0.0,
            "move_sl_to_be": False,
            "trailing_active": False,
            "trailing_atr_mult": 0.0,
            "confidence": 0.0,
            "reason": reason,
        }
