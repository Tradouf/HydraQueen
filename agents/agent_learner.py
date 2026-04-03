from __future__ import annotations
import logging
from statistics import mean
from typing import Dict, List, Optional

from .base_agent import BaseAgent
from memory.shared_memory import SharedMemory

logger = logging.getLogger("sdm.learner")


class AgentLearner(BaseAgent):
    """
    AgentLearner
    ------------
    Apprend des trades réels (et plus tard des backtests) pour
    ajuster les profils de scalping par symbole + régime.

    - Lit trade_history dans SharedMemory
    - Calcule winrate et pnl moyen par symbole
    - Combine avec un éventuel profil existant + résultats de backtest
    - Met à jour les profils scalper (sl_atr_mult, tp_atr_mult, etc.)
    """

    def __init__(self, memory: SharedMemory) -> None:
        super().__init__("learner", memory)

    # ─────────────────────────────────────────────────────────────
    def _regime_key(self, regime: Optional[Dict]) -> str:
        if not regime:
            regime = self.memory.get_regime()
        trend = regime.get("trend", "range")
        vol   = regime.get("volatility", "medium")
        return f"{trend}_{vol}"

    def _base_defaults(self) -> Dict:
        # mêmes valeurs que dans AgentScalper
        from .agent_scalper import AgentScalper
        return {
            "sl_atr_mult": AgentScalper.DEFAULT_SL_ATR,
            "tp_atr_mult": AgentScalper.DEFAULT_TP_ATR,
            "trailing_atr_mult": AgentScalper.DEFAULT_TRAIL_ATR,
            "winrate": 0.0,
            "avg_pnl": 0.0,
            "samples": 0,
        }

    # ─────────────────────────────────────────────────────────────
    def learn(self, symbol: Optional[str] = None, lookback: int = 200):
        """
        Met à jour les profils scalper à partir de l'historique de trades
        + (optionnel) des résultats de backtest.

        Args:
            symbol   : si fourni, n'apprendre que pour ce symbole.
            lookback : nombre max de trades à considérer (FIFO).
        """
        all_trades: List[Dict] = self.memory.get("trade_history", [])[-lookback:]
        if not all_trades:
            logger.info("Learner: aucun trade pour apprendre.")
            return

        # Regroupe les trades par symbole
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

        from .agent_scalper import AgentScalper

        regime = self.memory.get_regime()
        regime_key = self._regime_key(regime)

        for sym, trades in per_symbol.items():
            pnls = [float(t.get("pnl", 0.0) or 0.0) for t in trades]
            if not pnls:
                continue

            winrate = sum(1 for p in pnls if p > 0) / len(pnls)
            avg_pnl = mean(pnls)

            # Profil existant ou defaults
            current = self.memory.get_scalper_profile(sym, regime_key) or self._base_defaults()

            sl    = float(current.get("sl_atr_mult",       AgentScalper.DEFAULT_SL_ATR))
            tp    = float(current.get("tp_atr_mult",       AgentScalper.DEFAULT_TP_ATR))
            trail = float(current.get("trailing_atr_mult", AgentScalper.DEFAULT_TRAIL_ATR))

            # Blend avec backtest si dispo
            bt = self.memory.get(f"backtest_{sym}", None)
            if bt:
                bt_sl = float(bt.get("sl_atr_mult", sl) or sl)
                bt_tp = float(bt.get("tp_atr_mult", tp) or tp)
                # simple blend 50/50 backtest / live
                sl = (sl + bt_sl) / 2.0
                tp = (tp + bt_tp) / 2.0

            # Règles simples d'adaptation en fonction de l'expérience live
            # On limite les ajustements à de petits pas pour éviter l'instabilité.
            if winrate > 0.55 and avg_pnl > 0:
                # ça marche bien → on peut pousser un peu plus le TP
                tp += 0.2
            elif winrate < 0.45 and avg_pnl <= 0:
                # ça marche mal → on réduit un peu le TP, et on peut resserrer le SL
                tp -= 0.2
                sl = max(sl - 0.1, AgentScalper.MIN_SL_ATR)

            # clamp dans les bornes globales
            sl = max(AgentScalper.MIN_SL_ATR, min(AgentScalper.MAX_SL_ATR, sl))
            tp = max(AgentScalper.MIN_TP_ATR, min(AgentScalper.MAX_TP_ATR, tp))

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
                "winrate=%.0f%%, avg_pnl=%.3f (n=%d)",
                sym, regime_key,
                sl, tp,
                winrate * 100, avg_pnl, len(trades),
            )
