"""
Salle des Marchés v4 — Point d'entrée principal
Architecture multi-agents IA complète.
"""
from __future__ import annotations

import concurrent.futures
import logging
import os
import signal
import sys
import time
from datetime import datetime, time as dtime

# ── Setup logging ────────────────────────────────────────
fmt = "%(asctime)s [%(levelname)s] %(name)s — %(message)s"
logging.basicConfig(
    level=logging.INFO, format=fmt,
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("supervisor.log", encoding="utf-8"),
    ]
)
logger = logging.getLogger("sdm.main")

# ── Imports internes ─────────────────────────────────────
from exchanges.hyperliquid import HyperliquidExchangeClient
from exchanges.base        import OrderRequest
from memory.shared_memory  import SharedMemory
from config.settings       import (
    SCAN_INTERVAL_SEC, MIN_CONFIDENCE, MAX_OPEN_POSITIONS
)
from agents import (
    AgentOrchestrator, AgentTechnical, AgentNews, AgentWhales,
    AgentBull, AgentBear, AgentTrader, AgentRisk, AgentMemoire
)


class SalleDesMarches:
    """
    Orchestre la salle des marchés complète.
    Chaque cycle :
      1. AgentNews + AgentWhales (parallèle) → mémoire partagée
      2. AgentOrchestrator évalue le régime
      3. Pour chaque symbole (parallèle) :
         a. AgentTechnical analyse
         b. AgentBull et AgentBear débattent
         c. AgentTrader décide
         d. AgentRisk valide (VETO absolu)
         e. AgentOrchestrator arbitre
         f. Execution si approuvé
      4. Monitoring positions ouvertes
      5. AgentMemoire réfléchit (toutes les heures)
    """

    SYMBOLS = ["BTC", "SOL", "ETH", "HYPE", "AVAX", "BNB", "LINK", "WLD", "ZEC", "MON"]

    def __init__(self):
        self._running  = True
        self._last_reflect = 0.0
        self._last_review  = 0.0

        logger.info("═" * 65)
        logger.info(" SALLE DES MARCHÉS v4 — %s", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        logger.info(" Architecture : Multi-Agents IA (Bull/Bear/Trader/Risk/Mémoire)")
        logger.info(" LLM Backend  : LocalAI (Qwen3.5-9b + Qwen2.5-7b)")
        logger.info("═" * 65)

        # ── Clients ──────────────────────────────────────
        self.exchange = HyperliquidExchangeClient(enable_trading=True)
        self.memory   = SharedMemory()

        # ── Agents ───────────────────────────────────────
        self.orchestrator = AgentOrchestrator(self.memory)
        self.technical    = AgentTechnical(self.memory, self.exchange)
        self.news         = AgentNews(self.memory)
        self.whales       = AgentWhales(self.memory)
        self.bull         = AgentBull(self.memory)
        self.bear         = AgentBear(self.memory)
        self.trader 	  = AgentTrader(self.memory, self.exchange)
        self.risk         = AgentRisk(self.memory, self.exchange)
        self.mem_agent    = AgentMemoire(self.memory)

        # ── Synchro positions/ordres au démarrage ────────
        self._sync_from_exchange()

        # ── Signaux système ──────────────────────────────
        signal.signal(signal.SIGINT,  self._stop)
        signal.signal(signal.SIGTERM, self._stop)

        # ── Reset PnL journalier à minuit ────────────────
        self._last_day = datetime.now().day

    # ──────────────────────────────────────────────────────
    # Boucle principale
    # ──────────────────────────────────────────────────────

    def _sync_from_exchange(self):
        """Synchronise la mémoire interne avec les positions/ordres réels sur Hyperliquid."""
        try:
            positions = self.exchange.get_positions()
            open_orders = self.exchange._client.get_open_orders(coin=None) if hasattr(self.exchange._client, 'get_open_orders') else []

            # Injecte les positions réelles
            for p in positions:
                side  = "sell" if p.qty < 0 else "buy"
                entry = p.entry_price
                # SL 2% / TP 4% par défaut si non connus
                sl = entry * 1.02 if side == "sell" else entry * 0.98
                tp = entry * 0.96 if side == "sell" else entry * 1.04
                self.memory.update_position(p.symbol, {
                    "side":     side,
                    "entry":    entry,
                    "qty":      abs(p.qty),
                    "sl":       sl,
                    "tp":       tp,
                    "order_id": "",
                    "reason":   "Restauré au démarrage depuis Hyperliquid",
                })
            logger.info("🔄 Synchro boot: %d positions, %d ordres ouverts restaurés",
                        len(positions), len(open_orders))
            if positions:
                for p in positions:
                    logger.info("  📌 %s %s qty=%.4f @ %.4f PnL=%.4f",
                                p.symbol, "SHORT" if p.qty < 0 else "LONG",
                                abs(p.qty), p.entry_price, p.unrealized_pnl)
            if open_orders:
                for o in open_orders:
                    logger.info("  📋 Ordre ouvert: %s %s @ %s",
                                o.get('coin'), o.get('side'), o.get('limitPx'))
        except Exception as e:
            logger.error("Erreur synchro boot: %s", e)

    def run(self):
        logger.info("Boucle H24 démarrée. Cycle toutes les %ds.", SCAN_INTERVAL_SEC)
        last_cycle = 0.0

        while self._running:
            now = time.time()

            # Reset PnL si nouveau jour
            if datetime.now().day != self._last_day:
                self.risk.reset_daily()
                self._last_day = datetime.now().day

            if now - last_cycle >= SCAN_INTERVAL_SEC:
                try:
                    self._full_cycle()
                except Exception as e:
                    logger.error("Erreur cycle: %s", e, exc_info=True)
                last_cycle = time.time()

            # Monitoring positions toutes les 30s
            try:
                self._monitor_positions()
            except Exception as e:
                logger.error("Erreur monitoring: %s", e)

            # Review positions toutes les 30 min par le trader
            if now - self._last_review >= 1800:
                try:
                    self._review_positions()
                except Exception as e:
                    logger.error("Erreur review positions: %s", e)
                self._last_review = now

            # Réflexion toutes les heures
            if now - self._last_reflect >= 3600:
                try:
                    result = self.mem_agent.reflect()
                    logger.info("📊 Réflexion: WR=%.0f%% PF=%.2f",
                                result.get("winrate",0)*100,
                                result.get("profit_factor",0))
                except Exception as e:
                    logger.error("Erreur réflexion: %s", e)
                self._last_reflect = now

            time.sleep(10)

        logger.info("Salle des Marchés arrêtée proprement.")

    # ──────────────────────────────────────────────────────
    # Cycle complet
    # ──────────────────────────────────────────────────────


    def _resync_positions(self):
        """Synchronise la mémoire avec les positions réelles sur Hyperliquid."""
        try:
            positions = self.exchange.get_positions()
            real = {}
            mem_pos = self.memory.get_positions()
            for p in positions:
                qty   = float(p.qty)
                entry = float(p.entry_price)
                side  = "sell" if qty < 0 else "buy"
                real[p.symbol] = {"side": side, "qty": abs(qty), "entry": entry}

                # Préserver SL/TP existants si déjà en mémoire et cohérents
                existing = mem_pos.get(p.symbol, {})
                existing_sl = existing.get("sl")
                existing_tp = existing.get("tp")
                existing_side = existing.get("side", "").lower()

                # Toujours préserver les SL/TP définis par le trader
                if existing_sl and existing_tp:
                    sl, tp = existing_sl, existing_tp
                else:
                    # Position inconnue — SL/TP temporaires larges en attendant le trader
                    sl = entry * 1.03 if side == "sell" else entry * 0.97
                    tp = entry * 0.95 if side == "sell" else entry * 1.05

                self.memory.update_position(p.symbol, {
                    "side": side, "entry": entry, "qty": abs(qty),
                    "sl": sl, "tp": tp, "order_id": existing.get("order_id", ""),
                    "reason": existing.get("reason", "Resynchro auto")
                })
                logger.debug("Resynchro %s %s entry=%.4f SL=%.4f TP=%.4f", p.symbol, side, entry, sl, tp)

            # Supprime positions clôturées
            for sym in list(self.memory.get_positions().keys()):
                if sym not in real:
                    self.memory.update_position(sym, None)
                    logger.info("🗑️  %s clôturé sur HL, retiré de la mémoire", sym)
            logger.debug("Resynchro positions: %d actives", len(real))
        except Exception as e:
            logger.warning("Resynchro positions échouée: %s", e)

    def _full_cycle(self):
        logger.info("─" * 50)
        logger.info("Nouveau cycle — %s", datetime.now().strftime("%H:%M:%S"))
        self._resync_positions()

        capital = self._get_capital()
        if capital < 15:
            logger.warning("Capital insuffisant: %.2f USDT", capital)
            return
        logger.info("Capital: %.2f USDT", capital)

        # 1. News + Whales en parallèle
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            f_news   = ex.submit(self.news.analyze,   self.SYMBOLS)
            f_whales = ex.submit(self.whales.analyze,  self.SYMBOLS)
            news_result   = f_news.result()
            whales_result = f_whales.result()

        # 2. Régime de marché
        market_data = {
            "symbols": self.SYMBOLS,
            "news_sentiment": news_result.get("overall_sentiment"),
            "whale_sentiment": whales_result.get("sentiment"),
            "positions_count": len(self.memory.get_positions()),
        }
        regime = self.orchestrator.assess_regime(market_data)

        # 3. Analyse + décision par symbole (parallèle, max 4 workers)
        open_positions = self.memory.get_positions()
        candidates     = [s for s in self.SYMBOLS
                         if len(open_positions) < MAX_OPEN_POSITIONS
                         or s in open_positions]

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futures = {ex.submit(self._analyze_symbol, s, capital): s
                      for s in candidates[:8]}  # max 8 symboles par cycle
            for future in concurrent.futures.as_completed(futures):
                sym = futures[future]
                try:
                    future.result()
                except Exception as e:
                    logger.error("Erreur analyse %s: %s", sym, e)

    # ──────────────────────────────────────────────────────
    # Analyse complète d'un symbole
    # ──────────────────────────────────────────────────────

    def _analyze_symbol(self, symbol: str, capital: float):
        # Vérifier la directive de l'orchestrateur
        regime = self.memory.get_regime()
        directive = regime.get("directive", "").lower()
        risk_appetite = regime.get("risk_appetite", "medium")

        # Circuit breaker uniquement si risk_appetite=high ET directive d'arrêt
        if risk_appetite == "high" and any(w in directive for w in ["arrêt", "stop", "circuit", "interdit"]):
            logger.debug("Circuit breaker actif sur %s — directive: %s", symbol, directive[:60])
            return

        # a. Analyse technique
        tech = self.technical.analyze(symbol)
        if not tech:
            return

        # b. Débat Bull / Bear
        self.bull.argue(symbol)
        self.bear.argue(symbol)

        # c. Décision Trader
        decision = self.trader.decide(symbol)
        if not decision:
            return

        side       = decision.get("side", "wait")
        confidence = decision.get("confidence", 0.0)

        if side == "wait" or confidence < MIN_CONFIDENCE:
            return

        # d. Validation Risk (VETO ABSOLU)
        price   = tech.get("indicators", {}).get("price", 0)
        atr     = tech.get("indicators", {}).get("atr", price * 0.02)
        sl_atr  = decision.get("sl_atr", 2.0)
        size_pct = decision.get("size_pct", 0.08)

        if price <= 0:
            return

        risk_dec = self.risk.validate(
            symbol=symbol, side=side, size_pct=size_pct,
            capital=capital, price=price, atr=atr, sl_atr=sl_atr
        )

        # e. Arbitrage Orchestrateur
        arb = self.orchestrator.arbitrate(symbol, decision,
                                          risk_dec.approved, risk_dec.reason)
        if arb["action"] != "execute":
            logger.info("❌ %s %s annulé: %s", side.upper(), symbol, arb["reason"])
            return

        # f. Exécution
        self._execute(symbol, side, risk_dec, decision, price, atr, sl_atr, capital, size_pct)

    # ──────────────────────────────────────────────────────
    # Exécution de l'ordre
    # ──────────────────────────────────────────────────────

    def _execute(self, symbol, side, risk_dec, decision,
                 price, atr, sl_atr, capital, size_pct):
        tp_atr   = decision.get("tp_atr", 4.0)
        tp_price = decision.get("tp_price")
        if side == "buy":
            sl = price - sl_atr * atr
            tp = float(tp_price) if tp_price and float(tp_price) > price else price + tp_atr * atr
        else:
            sl = price + sl_atr * atr
            tp = float(tp_price) if tp_price and float(tp_price) < price else price - tp_atr * atr
        # Garantir R/R minimum 1.5:1
        rr = abs(tp - price) / max(abs(sl - price), 1e-9)
        if rr < 1.5:
            tp = price + 3.0 * atr if side == "buy" else price - 3.0 * atr
            logger.debug("R/R %.1f < 1.5 → TP recalculé @ %.4f", rr, tp)

        req = OrderRequest(
            symbol=symbol, side=side,
            qty=risk_dec.adjusted_qty,
            order_type="limit", price=round(price, 4),
            leverage=risk_dec.adjusted_leverage or 3.0,
        )
        try:
            # ── Garde anti-schizophrénie: ne pas ouvrir contre une position existante
            existing = self.memory.get_positions().get(symbol)
            if existing:
                existing_side = existing.get("side", "")
                if existing_side and existing_side != side:
                    logger.warning("⛔ ANNULÉ %s: position %s déjà ouverte, signal %s ignoré", symbol, existing_side.upper(), side.upper())
                    return

            result = self.exchange.place_order(req)
            logger.info("✅ ORDRE %s %s qty=%.6f @ %.4f [risk=%.0f%% lev=%.0fx] %s",
                       side.upper(), symbol, req.qty, req.price,
                       size_pct*100, req.leverage, decision.get("reason","")[:50])

            self.memory.update_position(symbol, {
                "side": side, "entry": price,
                "sl": sl, "tp": tp,
                "qty": risk_dec.adjusted_qty,
                "size_pct": size_pct,
                "order_id": result.order_id,
                "reason": decision.get("reason",""),
                "atr":    atr,
            })
            # TP/SL placés après confirmation fill via _monitor_positions → _place_tp_sl()
            logger.info("🕐 TP=%.4f SL=%.4f en attente de fill pour %s", tp, sl, symbol)
        except Exception as e:
            logger.error("Erreur ordre %s %s: %s", side, symbol, e)

    # ──────────────────────────────────────────────────────
    # Monitoring SL/TP
    # ──────────────────────────────────────────────────────

    def _review_positions(self):
        """Le trader LLM réévalue chaque position ouverte et décide hold/close/adjust."""
        positions = self.memory.get_positions()
        if not positions:
            return
        logger.info("🔍 Review agent: %d positions ouvertes", len(positions))
        for symbol, pos in list(positions.items()):
            try:
                ticker = self.exchange._client.get_ticker(symbol)
                price  = float(ticker.get("price", pos.get("entry", 0)))
            except Exception:
                continue
            try:
                review = self.trader.review_position(symbol, pos, price)
                action = review.get("action", "hold")

                if action == "close":
                    pnl = (pos["entry"] - price) / pos["entry"] if pos.get("side") == "sell" else (price - pos["entry"]) / pos["entry"]
                    logger.info("🤖 CLOSE %s @ %.4f PnL=%+.2f%% — %s",
                                symbol, price, pnl*100, review.get("reason","")[:80])
                    try:
                        self._market_close_with_retry(symbol)
                    except Exception as e:
                        logger.error("Fermeture %s: %s", symbol, e)
                    self.memory.update_position(symbol, None)
                    self.memory.add_trade({
                        "symbol": symbol, "side": pos.get("side"),
                        "entry": pos["entry"], "exit": price, "pnl": pnl,
                        "result": "AGENT_CLOSE"
                    })
                    self.risk.update_daily_pnl(pnl)

                elif action == "adjust_sl" and review.get("new_sl"):
                    new_sl = float(review["new_sl"])
                    self.memory.update_position(symbol, {**pos, "sl": new_sl})
                    logger.info("🎚️  %s SL ajusté: %.4f → %.4f — %s",
                                symbol, pos.get("sl",0), new_sl, review.get("reason","")[:60])

                elif action == "adjust_tp" and review.get("new_tp"):
                    new_tp = float(review["new_tp"])
                    self.memory.update_position(symbol, {**pos, "tp": new_tp})
                    logger.info("🎯 %s TP ajusté: %.4f → %.4f — %s",
                                symbol, pos.get("tp",0), new_tp, review.get("reason","")[:60])

                # hold = on ne fait rien
            except Exception as e:
                logger.warning("Review %s échouée: %s", symbol, e)

    def _place_tp_sl(self, symbol: str, pos: dict, real_qty: float) -> None:
        """Place TP et SL réels sur HL après confirmation du fill."""
        side = pos.get("side", "buy")
        tp   = pos.get("tp", 0)
        sl   = pos.get("sl", 0)
        if tp > 0 and not pos.get("tp_placed"):
            try:
                tp_side = "sell" if side == "buy" else "buy"
                self.exchange._client.place_order(
                    coin=symbol, is_buy=(tp_side == "buy"),
                    sz=real_qty, limit_px=round(tp, 6),
                    order_type="limit", reduce_only=True, tif="Gtc",
                )
                pos["tp_placed"] = True
                self.memory.update_position(symbol, pos)
                logger.info("🎯 TP placé %s @ %.6f qty=%.6f", symbol, tp, real_qty)
            except Exception as e:
                logger.warning("⚠️  TP échoué %s: %s", symbol, e)
                if "Reduce only order would increase position" in str(e):
                    logger.warning("TP %s abandonné — position réduite/inversée", symbol)
                    pos["tp_placed"] = True  # stoppe les tentatives futures
        if sl > 0 and not pos.get("sl_placed"):
            try:
                sl_side = "sell" if side == "buy" else "buy"
                self.exchange._client.exchange.order(
                    symbol, is_buy=(sl_side == "buy"), sz=real_qty,
                    limit_px=round(sl, 6),
                    order_type={"trigger": {"triggerPx": round(sl, 6), "isMarket": True, "tpsl": "sl"}},
                    reduce_only=True,
                )
                pos["sl_placed"] = True
                self.memory.update_position(symbol, pos)
                logger.info("🛡️  SL placé %s @ %.6f qty=%.6f", symbol, sl, real_qty)
            except Exception as e:
                logger.warning("⚠️  SL échoué %s: %s", symbol, e)

    def _monitor_positions(self):
        positions = self.memory.get_positions()
        if not positions:
            return

        # Positions réelles sur HL pour détecter les fills
        try:
            real_positions = {p.symbol: p for p in self.exchange.get_positions()}
        except Exception:
            real_positions = {}

        for symbol, pos in list(positions.items()):
            # Fill détecté → placer TP/SL si pas encore fait
            if symbol in real_positions and (not pos.get("tp_placed") or not pos.get("sl_placed")):
                self._place_tp_sl(symbol, pos, abs(real_positions[symbol].qty))
            try:
                ticker = self.exchange._client.get_ticker(symbol)
                price  = float(ticker.get("price", pos.get("entry", 0)))
            except Exception:
                continue

            sl   = pos.get("sl", 0)
            tp   = pos.get("tp", 0)
            side = pos.get("side", "buy")
            entry = pos.get("entry", price)

        # ── Trailing stop intelligent (suit le prix à 1.5x ATR) ──
        atr_trail = pos.get("atr", price * 0.015)
        if side == "buy" and price > pos.get("entry", price):
            new_sl = price - 1.5 * atr_trail
            if new_sl > sl:
                self.memory.update_position(symbol, {**pos, "sl": new_sl})
                logger.info("📈 Trailing SL %s: %.4f → %.4f (+%.2f%%)",
                    symbol, sl, new_sl, (new_sl - sl) / sl * 100 if sl else 0)
                sl = new_sl
        elif side == "sell" and price < pos.get("entry", price):
            new_sl = price + 1.5 * atr_trail
            if new_sl < sl or sl == 0:
                self.memory.update_position(symbol, {**pos, "sl": new_sl})
                logger.info("📉 Trailing SL %s: %.4f → %.4f", symbol, sl, new_sl)
                sl = new_sl

            hit_sl = (side == "buy" and price <= sl) or (side == "sell" and price >= sl)
            hit_tp = (side == "buy" and price >= tp) or (side == "sell" and price <= tp)

            if hit_sl or hit_tp:
                reason = "TP" if hit_tp else "SL"
                pnl    = (price - entry) / entry if side == "buy" else (entry - price) / entry
                logger.info("%s %s @ %.4f PnL=%+.2f%% (%s)",
                           "🎯" if hit_tp else "🛑", symbol, price, pnl*100, reason)
                try:
                    self._market_close_with_retry(symbol)
                except Exception as e:
                    logger.error("Fermeture %s: %s", symbol, e)

                self.memory.update_position(symbol, None)
                self.memory.add_trade({
                    "symbol": symbol, "side": side,
                    "entry": entry, "exit": price, "pnl": pnl,
                    "result": reason
                })
                self.risk.update_daily_pnl(pnl)

    # ──────────────────────────────────────────────────────
    # Utilitaires
    # ──────────────────────────────────────────────────────


    def _market_close_with_retry(self, symbol: str, max_retries: int = 3) -> bool:
        """Ferme une position avec retry sur erreur réseau."""
        for attempt in range(1, max_retries + 1):
            try:
                self._market_close_with_retry(symbol)
                return True
            except Exception as e:
                logger.warning("Fermeture %s tentative %d/%d: %s", symbol, attempt, max_retries, e)
                if attempt < max_retries:
                    time.sleep(2 * attempt)
        logger.error("❌ Impossible de fermer %s après %d tentatives", symbol, max_retries)
        return False

    def _get_capital(self) -> float:
        # Retourne le TOTAL BALANCE = marginSummary.accountValue (cash + unrealizedPnL)
        try:
            state = self.exchange._client.get_user_state()
            return float(state.get("marginSummary", {}).get("accountValue", 0))
        except Exception:
            return 0.0

    def _stop(self, signum, frame):
        logger.info("Arrêt en cours...")
        self._running = False


if __name__ == "__main__":
    SalleDesMarches().run()
