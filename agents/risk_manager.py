"""
RiskManagerAgent — Salle des Marchés
Valide chaque intention d'ordre avant exécution.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import List, Optional

from exchanges.base import OrderRequest, Position, Balance

logger = logging.getLogger("sdm.risk_manager")

MAX_TRADE_PCT      = 0.15
MAX_EXPOSURE_PCT   = 3.50
MAX_DAILY_LOSS_PCT = 0.05
MAX_LEVERAGE       = 20
MAX_SPREAD_BPS     = 20.0
MAX_POSITIONS      = 5
MIN_NOTIONAL_USDT  = 11.0


@dataclass
class RiskDecision:
    approved:          bool
    reason:            str
    adjusted_qty:      Optional[float] = None
    adjusted_leverage: Optional[float] = None


class RiskManagerAgent:

    def __init__(self, exchange_client):
        self._client = exchange_client
        self._daily_pnl: float = 0.0
        self._daily_reset_time: float = time.time()
        self._session_start_capital: Optional[float] = None

    def validate(self, req: OrderRequest, spread_bps: float = 0.0) -> RiskDecision:
        self._maybe_reset_daily()

        balances  = self._client.get_balances()
        positions = self._client.get_positions()
        capital   = self._get_capital(balances)

        if capital <= 0:
            return RiskDecision(False, "Capital nul ou indisponible")

        if self._session_start_capital is None:
            self._session_start_capital = capital

        # 2) Spread trop large
        if spread_bps > MAX_SPREAD_BPS:
            return RiskDecision(
                False,
                f"Spread trop large: {spread_bps:.1f}bps > {MAX_SPREAD_BPS}bps"
            )  # ← parenthèse fermée ✅

        # 3) Trop de positions ouvertes
        if len(positions) >= MAX_POSITIONS:
            existing_symbols = [p.symbol for p in positions]
            if req.symbol not in existing_symbols:
                return RiskDecision(
                    False,
                    f"Max positions atteint ({MAX_POSITIONS}), impossible d'ouvrir {req.symbol}"
                )  # ← parenthèse fermée ✅

        # 4) Perte journalière max
        daily_loss_pct = self._daily_pnl / self._session_start_capital
        if daily_loss_pct < -MAX_DAILY_LOSS_PCT:
            return RiskDecision(
                False,
                f"Stop journalier atteint: P&L={daily_loss_pct*100:.2f}% < -{MAX_DAILY_LOSS_PCT*100:.0f}%"
            )  # ← parenthèse fermée ✅

        # 5) Taille max par trade
        price = req.price or 0.0
        if price <= 0:
            return RiskDecision(False, "Prix invalide (0 ou None)")

        notional     = float(req.qty) * price
        max_notional = capital * MAX_TRADE_PCT
        adjusted_qty = req.qty

        if notional > max_notional:
            adjusted_qty = max_notional / price
            logger.info(
                "Taille réduite: %.6f → %.6f (notional %.2f > max %.2f)",
                req.qty, adjusted_qty, notional, max_notional
            )  # ← parenthèse fermée ✅

        # 6) Exposition totale max
        total_exposure = self._calc_total_exposure(positions)
        new_exposure   = total_exposure + (adjusted_qty * price)
        max_exposure   = capital * MAX_EXPOSURE_PCT

        if new_exposure > max_exposure:
            allowed = max(0.0, max_exposure - total_exposure)
            if allowed < 10.0:
                return RiskDecision(
                    False,
                    f"Exposition max atteinte: {total_exposure:.0f} + {adjusted_qty*price:.0f} > {max_exposure:.0f} USDT"
                )  # ← parenthèse fermée ✅
            adjusted_qty = allowed / price
            logger.info("Taille réduite pour exposition: %.6f → %.6f", req.qty, adjusted_qty)

        # 7) Leverage max
        leverage          = req.leverage or 1.0
        adjusted_leverage = leverage
        if leverage > MAX_LEVERAGE:
            adjusted_leverage = float(MAX_LEVERAGE)
            logger.info("Levier réduit: %.0fx → %.0fx", leverage, adjusted_leverage)

        # 8) Notional minimum absolu → correction automatique
        if adjusted_qty * price < MIN_NOTIONAL_USDT:
            adjusted_qty = round(MIN_NOTIONAL_USDT / price, 6)
            logger.info(
                "Qty ajustée au notional minimum: %.6f → %.6f (%.2f USDT)",
                req.qty, adjusted_qty, adjusted_qty * price,
            )

        return RiskDecision(
            approved          = True,
            reason            = "OK",
            adjusted_qty      = round(adjusted_qty, 6),
            adjusted_leverage = adjusted_leverage,
        )

    def update_pnl(self, realized_pnl: float) -> None:
        self._daily_pnl += realized_pnl
        logger.info("P&L journalier mis à jour: %.4f USDT", self._daily_pnl)

    def get_daily_pnl(self) -> float:
        return self._daily_pnl

    def get_capital(self) -> float:
        return self._get_capital(self._client.get_balances())

    def _get_capital(self, balances: List[Balance]) -> float:
        for b in balances:
            if b.asset == "USDT":
                return float(b.free)
        return 0.0

    def _calc_total_exposure(self, positions: List[Position]) -> float:
        return sum(abs(p.qty) * p.entry_price for p in positions)

    def _maybe_reset_daily(self) -> None:
        now = time.time()
        if now - self._daily_reset_time > 86400:
            logger.info("Reset P&L journalier (nouveau jour UTC)")
            self._daily_pnl            = 0.0
            self._daily_reset_time     = now
            self._session_start_capital = None
