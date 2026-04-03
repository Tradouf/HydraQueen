"""
Mémoire partagée entre tous les agents.
Chaque agent peut lire ET écrire — c'est leur canal de communication.
"""
from __future__ import annotations
import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("sdm.memory")


class SharedMemory:
    """
    Mémoire commune à tous les agents.
    Thread-safe. Persistée sur disque à chaque écriture.
    
    Structure :
    {
        "market_analysis":   { symbol: {technical, sentiment, news, whales} },
        "debate":            { symbol: {bull_args, bear_args, decision} },
        "positions":         { symbol: {side, entry, sl, tp, pnl} },
        "risk_status":       { var, drawdown, daily_pnl, alerts[] },
        "agent_signals":     [ {agent, symbol, action, confidence, reason, ts} ],
        "trade_history":     [ {symbol, side, entry, exit, pnl, ts} ],
        "regime":            { trend: bull/bear/range, volatility: low/med/high },
        "agent_messages":    [ {from, to, content, ts} ],
        "scalper_profiles":  { symbol: { regime_key: {sl_atr_mult, tp_atr_mult, trailing_atr_mult, ...} } }
    }
    """

    _lock = threading.Lock()

    def __init__(self, filepath: str = "memory/shared_memory.json"):
        self._path = Path(filepath)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._data: Dict[str, Any] = self._load()

    def _load(self) -> Dict:
        if self._path.exists():
            try:
                return json.loads(self._path.read_text())
            except Exception:
                pass
        return {
            "market_analysis":   {},
            "debate":            {},
            "positions":         {},
            "risk_status":       {"var": 0.0, "drawdown": 0.0, "daily_pnl": 0.0, "alerts": []},
            "agent_signals":     [],
            "trade_history":     [],
            "regime":            {"trend": "unknown", "volatility": "medium"},
            "agent_messages":    [],
            "scalper_profiles":  {},   # profils SL/TP par symbole + régime
        }

    def _save(self):
        self._path.write_text(json.dumps(self._data, indent=2, default=str))

    # ── Lecture ──────────────────────────────────────────

    def get(self, key: str, default=None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def get_analysis(self, symbol: str) -> Dict:
        with self._lock:
            return self._data["market_analysis"].get(symbol, {})

    def get_positions(self) -> Dict:
        with self._lock:
            return dict(self._data["positions"])

    def get_regime(self) -> Dict:
        with self._lock:
            return dict(self._data["regime"])

    def get_risk_status(self) -> Dict:
        with self._lock:
            return dict(self._data["risk_status"])

    def get_recent_trades(self, n: int = 10) -> List:
        with self._lock:
            return self._data["trade_history"][-n:]

    def get_debate(self, symbol: str) -> Dict:
        with self._lock:
            return self._data["debate"].get(symbol, {})

    def get_messages_for(self, agent: str) -> List:
        with self._lock:
            return [m for m in self._data["agent_messages"] if m.get("to") in (agent, "all")]

    # ── Profils scalper (SL/TP par paire + régime) ──────

    def get_scalper_profile(self, symbol: str, regime_key: str) -> Dict:
        """
        Retourne le profil scalper pour (symbol, regime_key) ou {} si absent.
        """
        with self._lock:
            profiles = self._data.setdefault("scalper_profiles", {})
            return profiles.get(symbol, {}).get(regime_key, {})

    def update_scalper_profile(self, symbol: str, regime_key: str, profile: Dict):
        """
        Met à jour/ajoute le profil scalper pour (symbol, regime_key).
        """
        with self._lock:
            profiles = self._data.setdefault("scalper_profiles", {})
            if symbol not in profiles:
                profiles[symbol] = {}
            profiles[symbol][regime_key] = profile
            self._save()

    # ── Écriture ─────────────────────────────────────────

    def update_analysis(self, symbol: str, agent: str, data: Dict):
        with self._lock:
            if symbol not in self._data["market_analysis"]:
                self._data["market_analysis"][symbol] = {}
            self._data["market_analysis"][symbol][agent] = {
                **data,
                "ts": datetime.now().isoformat(),
            }
            self._save()

    def update_debate(self, symbol: str, role: str, content: Dict):
        with self._lock:
            if symbol not in self._data["debate"]:
                self._data["debate"][symbol] = {}
            self._data["debate"][symbol][role] = {
                **content,
                "ts": datetime.now().isoformat(),
            }
            self._save()

    def update_position(self, symbol: str, data: Optional[Dict]):
        with self._lock:
            if data is None:
                self._data["positions"].pop(symbol, None)
            else:
                self._data["positions"][symbol] = {
                    **data,
                    "ts": datetime.now().isoformat(),
                }
            self._save()

    def update_regime(self, trend: str, volatility: str):
        with self._lock:
            self._data["regime"] = {
                "trend": trend,
                "volatility": volatility,
                "ts": datetime.now().isoformat(),
            }
            self._save()

    def update_risk(self, **kwargs):
        with self._lock:
            self._data["risk_status"].update(kwargs)
            self._data["risk_status"]["ts"] = datetime.now().isoformat()
            self._save()

    def add_alert(self, message: str):
        with self._lock:
            self._data["risk_status"].setdefault("alerts", []).append(
                {"msg": message, "ts": datetime.now().isoformat()}
            )
            self._save()
        logger.warning("⚠️  ALERTE RISK: %s", message)

    def add_signal(self, agent: str, symbol: str, action: str, confidence: float, reason: str):
        with self._lock:
            self._data["agent_signals"].append(
                {
                    "agent": agent,
                    "symbol": symbol,
                    "action": action,
                    "confidence": confidence,
                    "reason": reason,
                    "ts": datetime.now().isoformat(),
                }
            )
            # Garde les 200 derniers signaux
            self._data["agent_signals"] = self._data["agent_signals"][-200:]
            self._save()

    def add_trade(self, trade: Dict):
        with self._lock:
            self._data["trade_history"].append(
                {**trade, "ts": datetime.now().isoformat()}
            )
            self._save()

    def send_message(self, from_agent: str, to_agent: str, content: str):
        with self._lock:
            self._data["agent_messages"].append(
                {
                    "from": from_agent,
                    "to": to_agent,
                    "content": content,
                    "ts": datetime.now().isoformat(),
                }
            )
            self._data["agent_messages"] = self._data["agent_messages"][-500:]
            self._save()
        logger.debug("📨 %s → %s: %s", from_agent, to_agent, content[:80])
