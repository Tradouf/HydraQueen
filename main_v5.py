"""
SalleDesMarches V5 — main_v5.py

V5.8.3
- recalcul TP/SL post-fill sur fill_price réel
- update_regime(trend, volatility) compatible SharedMemory
- AgentBull/AgentBear/AgentLearner/AgentScalper alignés
- TP/SL via HyperliquidExchangeClient.place_tpsl_native
- Trailing software PROFIT-ONLY
  · aucun SL logiciel
  · TP armé : issu du signal scalper (pnl_tp × levier en ROE)
  · Trailing : sortie si recul de TRAIL_DROP_PCT depuis le pic ROE
  · Fallback : TP_ARM_PCT constant si scalper ne fournit pas la valeur
- Logging fichier : logs/sdm.log (rotation 10 Mo, 5 archives)
"""

from __future__ import annotations

import logging
import logging.handlers
import math
import os
import time
from typing import Dict, List, Optional

from memory.shared_memory import SharedMemory
from exchanges.base import OrderRequest
from exchanges.hyperliquid import HyperliquidExchangeClient
from agents.agent_orchestrator import AgentOrchestrator
from agents.agent_technical import AgentTechnical
from agents.agent_bull import AgentBull
from agents.agent_bear import AgentBear
from agents.agent_news_v2 import AgentNewsV2
from agents.agent_whales import AgentWhales
from agents.agent_orderbook import AgentOrderbook
from agents.agent_scalper import AgentScalper
from agents.agent_learner import AgentLearner
from agents.agent_symbol_selector import AgentSymbolSelector
from agents.agent_trader import AgentTrader


def _setup_logging() -> None:
    os.makedirs("logs", exist_ok=True)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )

    console = logging.StreamHandler()
    console.setFormatter(fmt)

    file_handler = logging.handlers.RotatingFileHandler(
        "logs/sdm.log",
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not root.handlers:
        root.addHandler(console)
        root.addHandler(file_handler)
    else:
        has_file = any(isinstance(h, logging.handlers.RotatingFileHandler) for h in root.handlers)
        if not has_file:
            root.addHandler(file_handler)


_setup_logging()
logger = logging.getLogger("sdm.v5.main")


def _load_settings():
    try:
        from config import settings as s
        return s
    except Exception as e:
        raise RuntimeError(f"Impossible d'importer config/settings.py: {e}")


SETTINGS = _load_settings()

LOCALAI_BASE_URL = getattr(SETTINGS, "LOCALAI_BASE_URL", "http://localhost:8080/v1")
MODELS = getattr(SETTINGS, "MODELS", getattr(SETTINGS, "LOCALAI_MODELS", {}))
SCAN_INTERVAL_SEC = int(getattr(SETTINGS, "SCAN_INTERVAL_SEC",
                         getattr(SETTINGS, "CYCLE_SEC",
                         getattr(SETTINGS, "CYCLE_SECONDS", 30))))
MAX_OPEN_POSITIONS = int(getattr(SETTINGS, "MAX_OPEN_POSITIONS", 5))
MIN_CONFIDENCE = float(getattr(SETTINGS, "MIN_CONFIDENCE", 0.55))
SIMULATION_MODE = bool(getattr(SETTINGS, "SIMULATION_MODE", False))
RESET_SIM_POSITIONS = bool(getattr(SETTINGS, "RESET_SIM_POSITIONS", False))
DEBUG_SKIPS = bool(getattr(SETTINGS, "DEBUG_SKIPS", True))
COOLDOWN_SEC = int(getattr(SETTINGS, "COOLDOWN_SEC", 900))
EXIT_COOLDOWN_SEC = int(getattr(SETTINGS, "EXIT_COOLDOWN_SEC", 300))
NEWS_REFRESH_SEC = int(getattr(SETTINGS, "NEWS_REFRESH_SEC", 1800))
WHALES_REFRESH_SEC = int(getattr(SETTINGS, "WHALES_REFRESH_SEC", 1800))
MIN_VOLRATIO = float(getattr(SETTINGS, "MIN_VOLRATIO", 0.005))
RISK_PER_TRADE_PCT = float(getattr(SETTINGS, "RISK_PER_TRADE_PCT", 0.01))
MAX_LEVERAGE = float(getattr(SETTINGS, "MAX_LEVERAGE", 3.0))
MAX_NOTIONAL_PCT = float(getattr(SETTINGS, "MAX_NOTIONAL_PCT", 0.10))
SYMBOLS_PER_CYCLE = int(getattr(SETTINGS, "SYMBOLS_PER_CYCLE", 2))
BULL_BEAR_REFRESH_SEC = int(getattr(SETTINGS, "BULL_BEAR_REFRESH_SEC", 300))

TRAIL_CHECK_SEC = int(getattr(SETTINGS, "TRAIL_CHECK_SEC", 60))
TP_ARM_PCT = float(getattr(SETTINGS, "TP_ARM_PCT", 0.0060))
TRAIL_DROP_PCT = float(getattr(SETTINGS, "TRAIL_DROP_PCT", 0.0025))


def _consensus(bull: Dict, bear: Dict, technical: Dict) -> Dict:
    bconf = float(bull.get("confidence", 0) or 0)
    risk_lvl = str(bear.get("risk_level", "medium") or "medium").lower()
    tech_conf = float(technical.get("confidence", 0) or 0)
    tech_sig = str(technical.get("signal", "wait") or "wait").lower()

    risk_penalty = {"low": 0.0, "medium": 0.1, "high": 0.25}.get(risk_lvl, 0.1)

    if tech_sig == "buy":
        side = "buy"
        conf = max(bconf, tech_conf) - risk_penalty
    elif tech_sig == "sell":
        side = "sell"
        conf = max(bconf, tech_conf) - risk_penalty
    else:
        side = "wait"
        conf = 0.0

    return {
        "side": side,
        "confidence": max(0.0, min(1.0, conf)),
        "reason": f"bull={bconf:.2f} tech={tech_conf:.2f} bear_risk={risk_lvl}",
    }


class SalleDesMarchesV5:
    def __init__(self, symbols: List[str], simulation: bool = False) -> None:
        self.symbols = symbols
        self.simulation = simulation
        self._symbol_idx = 0

        self.memory = SharedMemory()
        self.exchange = HyperliquidExchangeClient(enable_trading=not simulation)

        self.orchestrator = AgentOrchestrator(self.memory)
        self.technical = AgentTechnical(self.memory, self.exchange)
        self.bull = AgentBull(self.memory)
        self.bear = AgentBear(self.memory)
        self.news = AgentNewsV2(self.memory, SETTINGS)
        self.whales = AgentWhales(self.memory)
        self.orderbook = AgentOrderbook(self.exchange)
        self.scalper = AgentScalper(self.memory)
        self.learner = AgentLearner(self.memory)
        self.symbol_selector = AgentSymbolSelector(self.memory)
        self.trader = AgentTrader(self.memory, self.exchange)

        self.last_entry_ts: Dict[str, float] = {}
        self.last_news_ts = 0.0
        self.last_whales_ts = 0.0
        self.last_learn_ts = 0.0
        self.last_trail_ts = 0.0

        self._trail_guards: Dict[str, Dict] = {}
        self._tick_decimals: Dict[str, int] = {}
        self._prev_open_positions: Dict[str, Dict] = {}
        self._exit_cooldowns: Dict[str, float] = {}

        if self.simulation and RESET_SIM_POSITIONS:
            self._reset_sim_positions()

        try:
            meta = self.exchange._client.get_meta()
            universe = meta.get("meta", {}).get("universe", []) or meta.get("universe", [])
            active = self.symbol_selector.refresh_from_meta(universe)
            if active:
                self.symbols = active
            logger.info("SymbolSelector init: symboles actifs=%s", self.symbols)
        except Exception as e:
            logger.warning("SymbolSelector init error: %r", e)

    def _mark_trade_exit(self, symbol: str, reason: str = "exit") -> None:
        self._exit_cooldowns[symbol] = time.time()
        logger.info("[COOLDOWN] %s exit marqué (%s), cooldown %ds", symbol, reason, EXIT_COOLDOWN_SEC)

    def _reset_sim_positions(self) -> None:
        try:
            current = self.memory.get_positions() or {}
            for sym in list(current.keys()):
                self.memory.update_position(sym, None)
            logger.info("[SIM] Positions reset (%d supprimées)", len(current))
        except Exception as e:
            logger.warning("[SIM] reset positions error: %r", e)

    def _sync_manual_closures(self, current_open: Dict[str, Dict]) -> None:
        previous_open = dict(self._prev_open_positions)

        for symbol in list(previous_open.keys()):
            if symbol not in current_open:
                self._mark_trade_exit(symbol, "external_exit")
                self._trail_guards.pop(symbol, None)

        self._prev_open_positions = dict(current_open)

    def _get_open_positions(self) -> Dict[str, Dict]:
        if self.simulation:
            return self.memory.get_positions() or {}
        try:
            pos_list = self.exchange.get_positions()
            out: Dict[str, Dict] = {}
            for p in pos_list:
                try:
                    if isinstance(p, dict):
                        pos = p.get("position", p)
                        symbol = pos.get("coin") or pos.get("symbol")
                        qty = float(pos.get("szi") or pos.get("qty") or 0)
                        entry = float(pos.get("entryPx") or pos.get("entry_price") or 0)
                        side = "buy" if qty > 0 else "sell"
                    else:
                        symbol = getattr(p, "symbol", None)
                        qty = float(getattr(p, "qty", 0) or 0)
                        entry = float(getattr(p, "entry_price", 0) or 0)
                        side = "buy" if qty > 0 else "sell"
                    if symbol and abs(qty) > 0:
                        out[str(symbol)] = {"qty": qty, "entry": entry, "side": side}
                except Exception:
                    continue
            return out
        except Exception as e:
            logger.warning("get_positions error: %r", e)
            return {}

    def _get_current_price(self, symbol: str, fallback: float) -> float:
        try:
            ticker = self.exchange._client.get_ticker(symbol)
            return float(ticker.get("price", fallback))
        except Exception:
            return fallback

    def _monitor_trailing(self) -> None:
        if self.simulation:
            return

        open_pos = self._get_open_positions()

        for symbol, guard in list(self._trail_guards.items()):
            if symbol not in open_pos:
                self._trail_guards.pop(symbol, None)
                continue

            entry = guard["entry"]
            side = guard["side"]
            leverage = float(guard.get("leverage", MAX_LEVERAGE))
            tp_arm = float(guard.get("tp_arm", TP_ARM_PCT))

            if entry <= 0:
                continue

            price = self._get_current_price(symbol, entry)
            pnl_brut = (price - entry) / entry if side == "buy" else (entry - price) / entry
            pnl_pct = pnl_brut * leverage

            if pnl_pct > guard["best_pnl_pct"]:
                guard["best_pnl_pct"] = pnl_pct

            best = guard["best_pnl_pct"]

            if not guard["trail_armed"] and best >= tp_arm:
                guard["trail_armed"] = True
                logger.info(
                    "TRAIL ARM %s ROE_pic=%.3f%% (TP_arm=%.2f%%)",
                    symbol,
                    best * 100,
                    tp_arm * 100,
                )

            reason = None
            if guard["trail_armed"] and (best - pnl_pct) >= TRAIL_DROP_PCT:
                reason = (
                    f"TRAIL (ROE={pnl_pct*100:.3f}% "
                    f"pic={best*100:.3f}% "
                    f"recul={(best-pnl_pct)*100:.3f}%)"
                )

            if reason:
                logger.warning(
                    "SORTIE TRAIL %s %s ROE=%.3f%% — %s",
                    side.upper(),
                    symbol,
                    pnl_pct * 100,
                    reason,
                )
                self._close_position_market(symbol, open_pos[symbol])
                try:
                    self.trader.cancel_all_tpsl(symbol)
                except Exception as e:
                    logger.warning("cancel_all_tpsl %s: %r", symbol, e)
                try:
                    self.trader.record_result(
                        symbol=symbol,
                        side=side,
                        entry=entry,
                        exit_price=price,
                        reason=reason,
                    )
                except Exception:
                    pass
                self._trail_guards.pop(symbol, None)
            else:
                logger.info(
                    "TRAIL %s %s ROE=%.3f%% best=%.3f%% armed=%s | TP_arm=%.2f%% lev=%.1fx brut=%.3f%%",
                    side.upper(),
                    symbol,
                    pnl_pct * 100,
                    best * 100,
                    guard["trail_armed"],
                    tp_arm * 100,
                    leverage,
                    pnl_brut * 100,
                )

    def _register_trail_guard(
        self,
        symbol: str,
        side: str,
        entry: float,
        leverage: float,
        scalper_prices: Optional[Dict] = None,
    ) -> None:
        tp_arm = TP_ARM_PCT
        raw_tp = None

        if scalper_prices:
            try:
                raw_tp = scalper_prices.get("pnl_tp")
                raw_tp_f = float(raw_tp or 0)
                if raw_tp_f > 0:
                    tp_arm = (raw_tp_f / 100.0) * leverage
                logger.info(
                    "TRAIL INPUT %s | raw_tp=%s lev=%.1fx -> tp_arm=%.4f",
                    symbol,
                    raw_tp,
                    leverage,
                    tp_arm,
                )
            except Exception as e:
                logger.warning(
                    "_register_trail_guard: impossible de lire pnl_tp (raw_tp=%r): %r",
                    raw_tp,
                    e,
                )

        self._trail_guards[symbol] = {
            "side": side,
            "entry": entry,
            "leverage": float(leverage),
            "tp_arm": tp_arm,
            "best_pnl_pct": 0.0,
            "trail_armed": False,
        }

        logger.info(
            "TRAIL GUARD enregistré %s %s | entry=%.4f lev=%.1fx TP_arm=%.2f%% ROE",
            side.upper(),
            symbol,
            entry,
            leverage,
            tp_arm * 100,
        )

    def _extract_volratio(self, tech: Dict) -> float:
        ind = tech.get("indicators", {}) if isinstance(tech, dict) else {}
        for key in ("vol_ratio", "volratio"):
            v = ind.get(key)
            if v is not None:
                try:
                    return float(v)
                except Exception:
                    pass
        return 0.0

    def _skip_reason(self, symbol: str, tech: Dict, open_positions: Dict[str, Dict], new_side: str) -> Optional[str]:
        existing = open_positions.get(symbol)
        if existing:
            existing_side = existing.get("side", "")
            if existing_side == new_side:
                return f"position déjà ouverte dans le même sens ({existing_side})"

        now = time.time()
        last = self.last_entry_ts.get(symbol)
        if last is not None and (now - last) < COOLDOWN_SEC and not existing:
            return f"cooldown actif ({int(COOLDOWN_SEC - (now - last))}s)"

        if not existing and len(open_positions) >= MAX_OPEN_POSITIONS:
            return f"MAX_OPEN_POSITIONS atteint ({MAX_OPEN_POSITIONS})"

        volratio = self._extract_volratio(tech)
        if volratio < MIN_VOLRATIO:
            return f"vol_ratio trop faible ({volratio:.3f} < {MIN_VOLRATIO:.3f})"

        exit_ts = self._exit_cooldowns.get(symbol)
        if exit_ts is not None and (now - exit_ts) < EXIT_COOLDOWN_SEC:
            return f"cooldown post-exit ({int(EXIT_COOLDOWN_SEC - (now - exit_ts))}s)"

        return None

    def _get_account_value_usdt(self) -> float:
        try:
            bals = self.exchange.get_balances()
            if not bals:
                return 0.0
            if isinstance(bals, dict):
                return float(bals.get("USDT", 0.0) or 0.0)
            first = bals[0]
            return float(getattr(first, "free", 0) or 0)
        except Exception as e:
            logger.warning("get_balances error: %r", e)
            return 0.0