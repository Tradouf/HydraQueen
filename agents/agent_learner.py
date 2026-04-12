"""
AgentLearner V5 — agent_learner.py

Apprend des trades réels (et plus tard des backtests) pour
ajuster les profils de scalping par symbole + régime.
"""

from __future__ import annotations

import logging
from statistics import mean
from typing import Dict, List, Optional

from .base_agent import BaseAgent
from memory.shared_memory import SharedMemory

logger = logging.getLogger("sdm.learner")

_DEFAULT_SL_ATR = 1.8
_DEFAULT_TP_ATR = 3.0
_DEFAULT_TRAIL = 1.2
_MIN_SL_ATR = 1.2
_MAX_SL_ATR = 3.5
_MIN_TP_ATR = 1.5
_MAX_TP_ATR = 8.0


class AgentLearner(BaseAgent):
    def __init__(self, memory: SharedMemory) -> None:
        super().__init__("learner", memory)

    def _regime_key(self, regime: Optional[Dict]) -> str:
        if not regime:
            regime = self.memory.get_regime()
        trend = regime.get("trend", "range")
        vol = regime.get("volatility", "medium")
        return f"{trend}_{vol}"

    def _base_defaults(self) -> Dict:
        return {
            "sl_atr_mult": _DEFAULT_SL_ATR,
            "tp_atr_mult": _DEFAULT_TP_ATR,
            "trailing_atr_mult": _DEFAULT_TRAIL,
            "winrate": 0.0,
            "avg_pnl": 0.0,
            "samples": 0,
        }

    def learn(self, symbol: Optional[str] = None, lookback: int = 200) -> None:
        """
        Met à jour les profils scalper à partir de l'historique de trades
        + (optionnel) des résultats de backtest.
        """
        all_trades: List[Dict] = self.memory.get("trade_history", [])[-lookback:]
        if not all_trades:
            logger.info("Learner: aucun trade pour apprendre.")
            return

        per_symbol: Dict[str, List[Dict]] = {}
        for t in all_trades:
            sym = t.get("symbol")
            if not sym:
                continue
            if symbol and sym != symbol:
                continue
            per_symbol.setdefault(sym, []).append(t)

        if not per_symbol:
            logger.info("Learner: aucun trade pour le symbole %s", symbol)
            return

        regime = self.memory.get_regime()
        regime_key = self._regime_key(regime)

        for sym, trades in per_symbol.items():
            pnls = [float(t.get("pnl", 0.0) or 0.0) for t in trades]
            if not pnls:
                continue

            winrate = sum(1 for p in pnls if p > 0) / len(pnls)
            avg_pnl = mean(pnls)

            current = self.memory.get_scalper_profile(sym, regime_key) or self._base_defaults()

            sl = float(current.get("sl_atr_mult", _DEFAULT_SL_ATR))
            tp = float(current.get("tp_atr_mult", _DEFAULT_TP_ATR))
            trail = float(current.get("trailing_atr_mult", _DEFAULT_TRAIL))

            bt = self.memory.get(f"backtest_{sym}", None)
            if bt:
                bt_sl = float(bt.get("sl_atr_mult", sl) or sl)
                bt_tp = float(bt.get("tp_atr_mult", tp) or tp)
                sl = (sl + bt_sl) / 2.0
                tp = (tp + bt_tp) / 2.0

            if winrate > 0.55 and avg_pnl > 0:
                tp += 0.2
            elif winrate < 0.45 and avg_pnl <= 0:
                tp -= 0.2
                sl = max(sl - 0.1, _MIN_SL_ATR)

            sl = max(_MIN_SL_ATR, min(_MAX_SL_ATR, sl))
            tp = max(_MIN_TP_ATR, min(_MAX_TP_ATR, tp))

            new_profile = {
                "sl_atr_mult": sl,
                "tp_atr_mult": tp,
                "trailing_atr_mult": trail,
                "winrate": winrate,
                "avg_pnl": avg_pnl,
                "samples": len(trades),
            }

            self.memory.update_scalper_profile(sym, regime_key, new_profile)

            logger.info(
                "Learner: profil mis à jour %s[%s] → SL=%.2f ATR, TP=%.2f ATR, "
                "winrate=%.0f%%, avg_pnl=%.4f (n=%d)",
                sym,
                regime_key,
                sl,
                tp,
                winrate * 100,
                avg_pnl,
                len(trades),
            )

    # API appelée par main_v5
    def update_profiles(self) -> None:
        """
        Méthode façade pour main_v5: apprend sur tous les trades récents.
        """
        self.learn(symbol=None, lookback=200)
