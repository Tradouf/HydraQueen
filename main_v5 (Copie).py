"""
SalleDesMarches V5 — main_v5.py
"""

from __future__ import annotations

import logging
import math
import time
from typing import Dict, List, Optional

# ──────────────────────────────────────────────────────
# Logging & Settings
# ──────────────────────────────────────────────────────


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )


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
SCAN_INTERVAL_SEC = int(
    getattr(
        SETTINGS,
        "SCAN_INTERVAL_SEC",
        getattr(SETTINGS, "CYCLE_SEC", getattr(SETTINGS, "CYCLE_SECONDS", 30)),
    )
)
MAX_OPEN_POSITIONS = int(getattr(SETTINGS, "MAX_OPEN_POSITIONS", 5))
MIN_CONFIDENCE = float(getattr(SETTINGS, "MIN_CONFIDENCE", 0.55))
SIMULATION_MODE = bool(getattr(SETTINGS, "SIMULATION_MODE", False))
RESET_SIM_POSITIONS = bool(getattr(SETTINGS, "RESET_SIM_POSITIONS", False))
DEBUG_SKIPS = bool(getattr(SETTINGS, "DEBUG_SKIPS", True))
COOLDOWN_SEC = int(getattr(SETTINGS, "COOLDOWN_SEC", 900))
NEWS_REFRESH_SEC = int(getattr(SETTINGS, "NEWS_REFRESH_SEC", 1800))
WHALES_REFRESH_SEC = int(getattr(SETTINGS, "WHALES_REFRESH_SEC", 1800))
MIN_VOLRATIO = float(getattr(SETTINGS, "MIN_VOLRATIO", 0.005))
RISK_PER_TRADE_PCT = float(getattr(SETTINGS, "RISK_PER_TRADE_PCT", 0.01))
MAX_LEVERAGE = float(getattr(SETTINGS, "MAX_LEVERAGE", 3.0))
MAX_NOTIONAL_PCT = float(getattr(SETTINGS, "MAX_NOTIONAL_PCT", 0.10))
SYMBOLS_PER_CYCLE = int(getattr(SETTINGS, "SYMBOLS_PER_CYCLE", 2))
BULL_BEAR_REFRESH_SEC = int(getattr(SETTINGS, "BULL_BEAR_REFRESH_SEC", 300))

# ──────────────────────────────────────────────────────
# Imports internes
# ──────────────────────────────────────────────────────

from memory.shared_memory import SharedMemory
from exchanges.base import OrderRequest, OrderResult
from exchanges.hyperliquid import HyperliquidExchangeClient
from agents.agent_orchestrator import AgentOrchestrator
from agents.agent_technical import AgentTechnical
from agents.agent_bull import AgentBull
from agents.agent_bear import AgentBear
from agents.agent_news import AgentNews
from agents.agent_whales import AgentWhales
from agents.agent_orderbook import AgentOrderbook
from agents.agent_scalper import AgentScalper
from agents.agent_learner import AgentLearner

# ──────────────────────────────────────────────────────
# Consensus Bull/Bear/Technical
# ──────────────────────────────────────────────────────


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


# ──────────────────────────────────────────────────────
# SalleDesMarches V5
# ──────────────────────────────────────────────────────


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
        self.news = AgentNews(self.memory)
        self.whales = AgentWhales(self.memory)
        self.orderbook = AgentOrderbook(self.exchange)
        self.scalper = AgentScalper(self.memory)
        self.learner = AgentLearner(self.memory)

        self.last_entry_ts: Dict[str, float] = {}
        self.last_news_ts = 0.0
        self.last_whales_ts = 0.0
        self.last_learn_ts = 0.0

        self._bull_cache: Dict[str, Dict] = {}
        self._bear_cache: Dict[str, Dict] = {}
        self._bb_ts: Dict[str, float] = {}
        self._tick_decimals: Dict[str, int] = {}

        if self.simulation and RESET_SIM_POSITIONS:
            self._reset_sim_positions()

    # ── Helpers mémoire / positions ───────────────────

    def _reset_sim_positions(self) -> None:
        try:
            current = self.memory.get_positions() or {}
            for sym in list(current.keys()):
                self.memory.update_position(sym, None)
            logger.info("[SIM] Positions reset (%d supprimées)", len(current))
        except Exception as e:
            logger.warning("[SIM] reset positions error: %r", e)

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
                    else:
                        symbol = getattr(p, "symbol", None)
                        qty = float(getattr(p, "qty", 0) or 0)
                        entry = float(getattr(p, "entry_price", 0) or 0)
                    if symbol and abs(qty) > 0:
                        out[str(symbol)] = {"qty": qty, "entry": entry}
                except Exception:
                    continue
            return out
        except Exception as e:
            logger.warning("get_positions error: %r", e)
            return {}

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

    def _skip_reason(
        self, symbol: str, tech: Dict, open_positions: Dict[str, Dict]
    ) -> Optional[str]:
        if symbol in open_positions:
            return "position déjà ouverte"

        now = time.time()
        last = self.last_entry_ts.get(symbol)
        if last is not None and (now - last) < COOLDOWN_SEC:
            return f"cooldown actif ({int(COOLDOWN_SEC - (now - last))}s)"

        if len(open_positions) >= MAX_OPEN_POSITIONS:
            return f"MAX_OPEN_POSITIONS atteint ({MAX_OPEN_POSITIONS})"

        volratio = self._extract_volratio(tech)
        if volratio < MIN_VOLRATIO:
            return f"vol_ratio trop faible ({volratio:.3f} < {MIN_VOLRATIO:.3f})"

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

    def _get_tick_decimals(self, symbol: str) -> int:
        if symbol in self._tick_decimals:
            return self._tick_decimals[symbol]
        try:
            meta = self.exchange._client.get_meta()
            universe = meta.get("meta", {}).get("universe", [])
            for u in universe:
                if str(u.get("name", "")).upper() == symbol.upper():
                    sz_dec = int(u.get("szDecimals", 3) or 3)
                    px_dec = max(0, 6 - sz_dec)
                    self._tick_decimals[symbol] = px_dec
                    return px_dec
        except Exception:
            pass
        fallback = {
            "BTC": 1,
            "ETH": 2,
            "SOL": 3,
            "AVAX": 3,
            "ARB": 4,
            "HYPE": 4,
        }.get(symbol.upper(), 4)
        self._tick_decimals[symbol] = fallback
        return fallback

    def _round_px(self, symbol: str, px: float) -> float:
        dec = self._get_tick_decimals(symbol)
        return round(float(px), dec)

    # ── Position sizing ───────────────────────────────

    def _compute_position_size(self, symbol: str, entry: float, sl: float) -> float:
        equity = self._get_account_value_usdt()
        if equity <= 0 or entry <= 0 or sl <= 0 or entry == sl:
            return 0.0

        risk_usdt = max(1.0, equity * RISK_PER_TRADE_PCT)
        diff = abs(entry - sl)
        if diff <= 0:
            return 0.0

        qty_raw = risk_usdt / diff

        max_notional = equity * MAX_NOTIONAL_PCT
        if qty_raw * entry > max_notional:
            qty_raw = max_notional / entry

        qty = max(0.0, round(qty_raw, 6))
        margin = qty * entry / MAX_LEVERAGE

        logger.info(
            "SIZING %s | equity=%.2f risk=%.2f diff=%.5f => qty=%.6f notional=%.2f margin=%.2f (%.1f%%)",
            symbol,
            equity,
            risk_usdt,
            diff,
            qty,
            qty * entry,
            margin,
            margin / equity * 100 if equity > 0 else 0,
        )

        return qty

    # ── TP / SL natifs Hyperliquid ────────────────────

    def _place_tpsl(self, symbol: str, side: str, qty: float, tp: float, sl: float) -> None:
        """
        Attache TP/SL natifs via HyperliquidExchangeClient.place_tpsl_native.

        Plus aucun fallback d'ordres SL/TP manuels ici pour éviter les "faux" SL.
        """
        try:
            res = self.exchange.place_tpsl_native(symbol, side, qty, tp, sl)
            logger.info(
                "[LIVE] TP/SL natifs attachés %s | side=%s qty=%.6f tp=%.4f sl=%.4f resp=%s",
                symbol,
                side,
                qty,
                tp,
                sl,
                res,
            )
        except Exception as e:
            logger.warning("[LIVE] TP/SL natifs ECHEC %s: %r", symbol, e)

    # ── Envoi d'ordre live ────────────────────────────

    def _send_live_order(
        self,
        symbol: str,
        side: str,
        entry: float,
        sl: float,
        tp: float,
        leverage: float = 3.0,
    ) -> Optional[OrderResult]:
        if not math.isfinite(entry) or entry <= 0:
            logger.warning("LIVE %s: entry invalide %s", symbol, entry)
            return None

        leverage = min(float(leverage), MAX_LEVERAGE)
        qty = self._compute_position_size(symbol, entry, sl)
        if qty <= 0:
            logger.warning(
                "LIVE %s: taille calculee nulle (entry=%.4f sl=%.4f)",
                symbol,
                entry,
                sl,
            )
            return None

        side = side.lower()
        if side not in {"buy", "sell"}:
            logger.warning("LIVE %s: side invalide %s", symbol, side)
            return None

        req = OrderRequest(
            symbol=symbol,
            side=side,
            qty=qty,
            order_type="market",
            price=entry,
            leverage=leverage,
            reduce_only=False,
            client_id=None,
        )

        margin_est = qty * entry / leverage
        equity_est = self._get_account_value_usdt()

        logger.info(
            "[LIVE] ENVOI ORDER %s %s qty=%.6f entry=%.4f sl=%.4f tp=%.4f lev=%.1fx | margin=%.2f USDT (%.1f%% equity)",
            side.upper(),
            symbol,
            qty,
            entry,
            sl,
            tp,
            leverage,
            margin_est,
            margin_est / equity_est * 100 if equity_est > 0 else 0,
        )

        try:
            res = self.exchange.place_order(req)
        except Exception as e:
            logger.warning("place_order %s %s: %r", symbol, side, e)
            return None

        logger.info(
            "[LIVE] Resultat ordre: status=%s id=%s price=%.4f",
            getattr(res, "status", "?"),
            getattr(res, "order_id", getattr(res, "oid", "")),
            getattr(res, "price", getattr(res, "avg_px", 0.0)) or 0.0,
        )

        # TP / SL natifs
        self._place_tpsl(symbol, side, qty, tp, sl)
        return res

    # ── Sélection de symboles par cycle ───────────────

    def _current_cycle_symbols(self) -> List[str]:
        if not self.symbols:
            return []
        n = max(1, min(SYMBOLS_PER_CYCLE, len(self.symbols)))
        start = self._symbol_idx % len(self.symbols)
        selected = [
            self.symbols[(start + i) % len(self.symbols)] for i in range(n)
        ]
        self._symbol_idx = (start + n) % len(self.symbols)
        return selected

    # ── Boucle principale ─────────────────────────────

    def run_forever(self) -> None:
        logger.info("SalleDesMarches V5 — SIMULATION=%s", self.simulation)
        logger.info(
            "LocalAI: %s | models=%s",
            LOCALAI_BASE_URL,
            list(MODELS.keys())[:10],
        )
        logger.info("Symboles: %s", self.symbols)
        logger.info(
            "Boucle demarre (cycle=%ss cooldown=%ss max_pos=%d min_conf=%.2f "
            "risk/trade=%.2f%% lev_max=%.1fx notional_max=%.0f%% min_volratio=%.3f syms/cycle=%d)",
            SCAN_INTERVAL_SEC,
            COOLDOWN_SEC,
            MAX_OPEN_POSITIONS,
            MIN_CONFIDENCE,
            RISK_PER_TRADE_PCT * 100,
            MAX_LEVERAGE,
            MAX_NOTIONAL_PCT * 100,
            MIN_VOLRATIO,
            SYMBOLS_PER_CYCLE,
        )

        while True:
            t0 = time.time()

            # News & Whales périodiques
            if (t0 - self.last_news_ts) > NEWS_REFRESH_SEC:
                try:
                    self.news.analyze(self.symbols)
                except Exception as e:
                    logger.warning("news analyze: %r", e)
                self.last_news_ts = t0

            if (t0 - self.last_whales_ts) > WHALES_REFRESH_SEC:
                try:
                    self.whales.analyze(self.symbols)
                except Exception as e:
                    logger.warning("whales analyze: %r", e)
                self.last_whales_ts = t0

            # Régime de marché
            market_data = {"symbols": self.symbols, "ts": int(t0)}
            try:
                regime = self.orchestrator.assess_regime(market_data)
            except Exception as e:
                logger.warning("assess_regime: %r", e)
                regime = self.memory.get_regime() or {
                    "trend": "range",
                    "volatility": "medium",
                    "risk": "medium",
                }

            open_positions = self._get_open_positions()
            stats = {"analyzed": 0, "skipped": 0, "entered": 0}

            cycle_symbols = self._current_cycle_symbols()
            logger.info("Cycle symboles: %s", cycle_symbols)

            for symbol in cycle_symbols:
                try:
                    tech = self.technical.analyze(symbol) or {}
                    if not tech:
                        continue

                    stats["analyzed"] += 1

                    sr = self._skip_reason(symbol, tech, open_positions)
                    if sr:
                        stats["skipped"] += 1
                        if DEBUG_SKIPS:
                            logger.info("SKIP %s — %s", symbol, sr)
                        continue

                    now = time.time()
                    last_bb = self._bb_ts.get(symbol, 0.0)
                    if (
                        (now - last_bb) > BULL_BEAR_REFRESH_SEC
                        or symbol not in self._bull_cache
                    ):
                        # On enregistre l'analyse technique dans la mémoire partagée
                        self.memory.update_analysis(
                            symbol, "technical", {"data": tech}
                        )

                        bull_args = self.bull.argue(symbol) or {}
                        bear_args = self.bear.argue(symbol) or {}

                        self._bull_cache[symbol] = bull_args
                        self._bear_cache[symbol] = bear_args
                        self._bb_ts[symbol] = now
                    else:
                        bull_args = self._bull_cache.get(symbol, {}) or {}
                        bear_args = self._bear_cache.get(symbol, {}) or {}

                    cons = _consensus(bull_args, bear_args, tech)
                    logger.info(
                        "CONSENSUS %s | side=%s conf=%.2f | %s",
                        symbol,
                        cons["side"],
                        cons["confidence"],
                        cons["reason"],
                    )

                    if cons["confidence"] < MIN_CONFIDENCE or cons["side"] == "wait":
                        if DEBUG_SKIPS:
                            logger.info(
                                "SKIP %s — conf trop faible (%.2f < %.2f) ou côté=%s",
                                symbol,
                                cons["confidence"],
                                MIN_CONFIDENCE,
                                cons["side"],
                            )
                        continue

                    ob = self.orderbook.analyze(symbol)
                    decision = self.scalper.decide(
                        symbol=symbol,
                        technical=tech,
                        regime=regime,
                        consensus=cons,
                        orderbook=ob,
                    )

                    if not decision or decision.get("action") != "ENTER":
                        continue

                    self.last_entry_ts[symbol] = time.time()
                    stats["entered"] += 1

                    side = str(
                        decision.get("side", cons["side"]) or cons["side"]
                    ).lower()
                    entry = float(
                        decision.get("entry_price")
                        or ob.get("recommended_entry_price")
                        or 0
                    )
                    sl = float(decision.get("sl_price") or 0)
                    tp = float(decision.get("tp_price") or 0)
                    reason = str(decision.get("reason", "") or "")

                    if self.simulation:
                        logger.info(
                            "[SIM] ENTER %s %s | entry=%.4f sl=%.4f tp=%.4f | conf=%.2f | %s",
                            side.upper(),
                            symbol,
                            entry,
                            sl,
                            tp,
                            cons["confidence"],
                            reason[:160],
                        )
                        self.memory.update_position(
                            symbol,
                            {
                                "side": side,
                                "entry": entry,
                                "sl": sl,
                                "tp": tp,
                                "qty": 0,
                                "sim": True,
                                "reason": reason[:200],
                            },
                        )
                        open_positions = self._get_open_positions()
                    else:
                        res = self._send_live_order(
                            symbol, side, entry, sl, tp, leverage=MAX_LEVERAGE
                        )
                        if res is None:
                            continue
                        fill_price = (
                            getattr(res, "price", getattr(res, "avg_px", entry))
                            or entry
                        )
                        fill_qty = getattr(
                            res,
                            "qty",
                            getattr(res, "total_sz", 0),
                        )

                        self.memory.update_position(
                            symbol,
                            {
                                "side": side,
                                "entry": fill_price,
                                "sl": sl,
                                "tp": tp,
                                "qty": fill_qty,
                                "sim": False,
                                "reason": reason[:200],
                            },
                        )
                        open_positions = self._get_open_positions()
                        logger.info(
                            "[LIVE] ENTER %s %s | entry=%.4f sl=%.4f tp=%.4f | conf=%.2f | %s",
                            side.upper(),
                            symbol,
                            fill_price,
                            sl,
                            tp,
                            cons["confidence"],
                            reason[:160],
                        )

                except Exception as e:
                    logger.warning("cycle %s: %r", symbol, e)

            # Appel périodique de l'agent Learner
            if (t0 - self.last_learn_ts) > 900:
                try:
                    self.learner.learn()
                except Exception as e:
                    logger.warning("Learner error: %r", e)
                self.last_learn_ts = t0

            if DEBUG_SKIPS:
                logger.info(
                    "Stats cycle: analyzed=%d skipped=%d entered=%d open=%d",
                    stats["analyzed"],
                    stats["skipped"],
                    stats["entered"],
                    len(open_positions),
                )

            elapsed = time.time() - t0
            time.sleep(max(0.0, SCAN_INTERVAL_SEC - elapsed))


# ──────────────────────────────────────────────────────
# Entrée
# ──────────────────────────────────────────────────────


def main() -> None:
    _setup_logging()
    symbols = list(
        getattr(SETTINGS, "SYMBOLS", ["BTC", "ETH", "SOL", "AVAX", "ARB"])
    )
    bot = SalleDesMarchesV5(symbols=symbols, simulation=SIMULATION_MODE)
    bot.run_forever()


if __name__ == "__main__":
    main()
