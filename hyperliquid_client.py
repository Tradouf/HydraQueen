"""
HYDRAQUEEN Grid Bot — Client Hyperliquid
Wrapper autour du SDK hyperliquid-python-sdk pour le grid bot.

Les méthodes publiques (Info) fonctionnent sans wallet.
Les méthodes privées (Exchange) nécessitent un wallet configuré.
"""

import json
import logging
import math
import os
import time

HL_MAINNET_URL = "https://api.hyperliquid.xyz"
HL_TESTNET_URL = "https://api.hyperliquid-testnet.xyz"
HL_WALLET_CONFIG = "hl_config.json"
USE_TESTNET = False

logger = logging.getLogger("hydraqueen.hl_client")


class HyperliquidClientError(Exception):
    """Erreur spécifique au client Hyperliquid."""
    pass


class HyperliquidClient:
    """Client Hyperliquid wrappant le SDK pour le grid bot HYDRAQUEEN."""

    def __init__(
        self,
        wallet_key: str | None = None,
        config_path: str | None = None,
        use_testnet: bool | None = None,
    ):
        from hyperliquid.info import Info

        self._testnet = use_testnet if use_testnet is not None else USE_TESTNET
        self._api_url = HL_TESTNET_URL if self._testnet else HL_MAINNET_URL

        _empty_spot_meta = {"universe": [], "tokens": []}
        self.info = Info(self._api_url, skip_ws=True, spot_meta=_empty_spot_meta)

        self.exchange = None
        self.wallet = None
        self._wallet_address: str | None = None

        key = wallet_key
        account_addr = None
        if key is None:
            key, account_addr = self._load_wallet_config(config_path or HL_WALLET_CONFIG)

        if key:
            self._init_exchange(key, account_address=account_addr)

        self._meta_cache: dict | None = None
        self._meta_cache_time: float = 0
        self._META_CACHE_TTL = 300

        net_str = "TESTNET" if self._testnet else "MAINNET"
        auth_str = "authentifié" if self.exchange else "public uniquement"
        logger.info("HyperliquidClient initialisé — %s, %s", net_str, auth_str)

    def _load_wallet_config(self, config_path: str) -> tuple[str | None, str | None]:
        if not os.path.isfile(config_path):
            logger.debug("Fichier config wallet introuvable: %s", config_path)
            return None, None
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
            key = config.get("private_key") or config.get("wallet_key") or config.get("key")
            account = config.get("account_address") or config.get("vault_address")
            if key:
                logger.info("Clé wallet chargée depuis %s", config_path)
            if account:
                logger.info("Compte maître: %s...%s", account[:6], account[-4:])
            return key, account
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Erreur lecture config wallet %s: %s", config_path, e)
            return None, None

    def _init_exchange(self, private_key: str, account_address: str | None = None) -> None:
        try:
            import eth_account
            from hyperliquid.exchange import Exchange

            self.wallet = eth_account.Account.from_key(private_key)
            self._wallet_address = account_address or self.wallet.address
            _empty_spot = {"universe": [], "tokens": []}
            self.exchange = Exchange(
                self.wallet,
                self._api_url,
                account_address=account_address,
                spot_meta=_empty_spot,
            )
            logger.info(
                "Exchange client initialisé — wallet %s...%s",
                self._wallet_address[:6],
                self._wallet_address[-4:],
            )
        except Exception as e:
            logger.error("Échec initialisation Exchange: %s", e)
            self.exchange = None
            self.wallet = None

    def _require_exchange(self) -> None:
        if self.exchange is None:
            raise HyperliquidClientError(
                "Exchange non initialisé — wallet requis pour cette opération"
            )

    @property
    def wallet_address(self) -> str | None:
        return self._wallet_address

    def test_connection(self) -> dict:
        try:
            mids = self.info.all_mids()
            return {
                "ok": True,
                "coins": len(mids),
                "has_wallet": self.exchange is not None,
            }
        except Exception as e:
            raise HyperliquidClientError(f"Échec test_connection: {e}") from e

    def get_all_mids(self) -> dict[str, float]:
        try:
            mids = self.info.all_mids()
            return {k: float(v) for k, v in mids.items()}
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_all_mids: {e}") from e

    def get_meta(self) -> dict:
        now = time.monotonic()
        if self._meta_cache and (now - self._meta_cache_time) < self._META_CACHE_TTL:
            return self._meta_cache

        try:
            result = self.info.meta_and_asset_ctxs()
            meta = result[0]
            ctxs = result[1]
            self._meta_cache = {"meta": meta, "asset_ctxs": ctxs}
            self._meta_cache_time = now
            return self._meta_cache
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_meta: {e}") from e

    def get_universe(self) -> list[dict]:
        meta = self.get_meta()
        return meta.get("meta", {}).get("universe", [])

    def get_asset_ctx(self, coin: str) -> dict | None:
        meta = self.get_meta()
        universe = meta.get("meta", {}).get("universe", [])
        ctxs = meta.get("asset_ctxs", [])

        for i, u in enumerate(universe):
            if u.get("name") == coin and i < len(ctxs):
                return ctxs[i]
        return None

    def get_sz_decimals(self, coin: str) -> int:
        universe = self.get_universe()
        for u in universe:
            if u.get("name") == coin:
                return u.get("szDecimals", 3)
        return 3

    def _get_asset_index(self, coin: str) -> int:
        universe = self.get_universe()
        for i, u in enumerate(universe):
            if str(u.get("name", "")).upper() == coin.upper():
                return i
        raise HyperliquidClientError(f"Asset introuvable dans universe: {coin}")

    @staticmethod
    def format_price(price: float, sz_decimals: int) -> float:
        if price <= 0:
            return 0.0
        max_decimals = 6 - sz_decimals
        formatted = float(f"{price:.5g}")
        formatted = round(formatted, max(0, max_decimals))
        return formatted

    def get_l2_snapshot(self, coin: str) -> dict:
        try:
            return self.info.l2_snapshot(coin)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_l2_snapshot({coin}): {e}") from e

    def get_candles(
        self,
        coin: str,
        interval: str = "1h",
        start_ms: int | None = None,
        end_ms: int | None = None,
        limit: int = 200,
    ) -> list[dict]:
        now_ms = int(time.time() * 1000)
        if end_ms is None:
            end_ms = now_ms

        if start_ms is None:
            interval_ms = {
                "1m": 60_000,
                "5m": 300_000,
                "15m": 900_000,
                "1h": 3_600_000,
                "4h": 14_400_000,
                "1d": 86_400_000,
            }.get(interval, 3_600_000)
            start_ms = end_ms - (limit * interval_ms)

        try:
            raw = self.info.candles_snapshot(coin, interval, start_ms, end_ms)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_candles({coin}): {e}") from e

        candles = []
        for c in raw:
            candles.append(
                {
                    "open": float(c.get("o", 0)),
                    "high": float(c.get("h", 0)),
                    "low": float(c.get("l", 0)),
                    "close": float(c.get("c", 0)),
                    "vol": float(c.get("v", 0)),
                    "time": c.get("t", c.get("T", 0)),
                }
            )
        return candles

    def get_funding_rate(self, coin: str) -> float:
        ctx = self.get_asset_ctx(coin)
        if ctx:
            return float(ctx.get("funding", 0))
        return 0.0

    def get_ticker(self, coin: str) -> dict:
        ctx = self.get_asset_ctx(coin)
        if not ctx:
            raise HyperliquidClientError(f"Asset non trouvé: {coin}")

        mid_px = float(ctx.get("midPx", 0))
        mark_px = float(ctx.get("markPx", 0))
        oracle_px = float(ctx.get("oraclePx", 0))
        volume_24h = float(ctx.get("dayNtlVlm", 0))
        oi = float(ctx.get("openInterest", 0))
        funding = float(ctx.get("funding", 0))
        premium = float(ctx.get("premium", 0))
        prev_day_px = float(ctx.get("prevDayPx", 0))

        bid, ask = 0.0, 0.0
        try:
            book = self.get_l2_snapshot(coin)
            levels = book.get("levels", [[], []])
            if levels[0]:
                bid = float(levels[0][0].get("px", 0))
            if levels[1]:
                ask = float(levels[1][0].get("px", 0))
        except HyperliquidClientError:
            pass

        price = mid_px or mark_px or oracle_px
        mid = (bid + ask) / 2 if bid > 0 and ask > 0 else price
        spread_bps = (
            (ask - bid) / mid * 10000 if mid > 0 and bid > 0 and ask > 0 else 0
        )

        return {
            "coin": coin,
            "price": price,
            "mid": mid_px,
            "mark": mark_px,
            "oracle": oracle_px,
            "volume_24h": volume_24h,
            "open_interest": oi,
            "open_interest_usdt": oi * price if price > 0 else 0,
            "funding_rate": funding,
            "premium": premium,
            "prev_day_price": prev_day_px,
            "bid": bid,
            "ask": ask,
            "spread_bps": round(spread_bps, 2),
        }

    def get_user_state(self) -> dict:
        self._require_exchange()
        try:
            return self.info.user_state(self._wallet_address)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_user_state: {e}") from e

    def get_positions(self, coin: str | None = None) -> list[dict]:
        self._require_exchange()
        try:
            state = self.info.user_state(self._wallet_address)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_positions: {e}") from e

        positions = []
        for ap in state.get("assetPositions", []):
            pos = ap.get("position", {})
            pos_coin = pos.get("coin", "")
            if coin and pos_coin != coin:
                continue
            szi = float(pos.get("szi", 0))
            if szi == 0:
                continue
            positions.append(
                {
                    "coin": pos_coin,
                    "szi": szi,
                    "size": abs(szi),
                    "side": "long" if szi > 0 else "short",
                    "entry_px": float(pos.get("entryPx", 0)),
                    "leverage": float(
                        pos.get("leverage", {}).get("value", 1)
                        if isinstance(pos.get("leverage"), dict)
                        else pos.get("leverage", 1)
                    ),
                    "unrealized_pnl": float(pos.get("unrealizedPnl", 0)),
                    "liquidation_px": float(pos.get("liquidationPx", 0) or 0),
                }
            )
        return positions

    def get_open_orders(self, coin: str | None = None) -> list[dict]:
        self._require_exchange()
        try:
            orders = self.info.open_orders(self._wallet_address)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_open_orders: {e}") from e

        result = []
        for o in orders:
            o_coin = o.get("coin", "")
            if coin and o_coin != coin:
                continue
            side_raw = o.get("side", "")
            side = "buy" if side_raw == "B" else "sell"
            result.append(
                {
                    "coin": o_coin,
                    "oid": o.get("oid"),
                    "side": side,
                    "sz": float(o.get("sz", 0)),
                    "limit_px": float(o.get("limitPx", 0)),
                    "timestamp": o.get("timestamp", 0),
                }
            )
        return result

    def get_user_fills(self, coin: str | None = None, limit: int = 100) -> list[dict]:
        self._require_exchange()
        try:
            fills = self.info.user_fills(self._wallet_address)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_user_fills: {e}") from e

        result = []
        for f in fills:
            f_coin = f.get("coin", "")
            if coin and f_coin != coin:
                continue
            side_raw = f.get("side", "")
            side = "buy" if side_raw == "B" else "sell"
            result.append(
                {
                    "coin": f_coin,
                    "side": side,
                    "sz": float(f.get("sz", 0)),
                    "px": float(f.get("px", 0)),
                    "closed_pnl": float(f.get("closedPnl", 0)),
                    "fee": float(f.get("fee", 0) or 0),
                    "start_position": float(f.get("startPosition", 0) or 0),
                    "dir": f.get("dir", ""),
                    "time": f.get("time", 0),
                    "oid": f.get("oid"),
                    "hash": f.get("hash", ""),
                }
            )
        return result[:limit]

    def get_recent_closed_trade(self, coin: str, since_ms: int, max_wait_sec: float = 5.0) -> dict | None:
        """
        Attend brièvement qu'un fill de clôture apparaisse pour `coin`,
        puis retourne le plus récent fill avec closed_pnl != 0 ou réduction de position.
        """
        self._require_exchange()
        deadline = time.time() + max_wait_sec

        while time.time() < deadline:
            try:
                fills = self.get_user_fills(coin=coin, limit=20)
            except Exception as e:
                logger.warning("get_recent_closed_trade(%s) user_fills error: %s", coin, e)
                fills = []

            candidates = []
            for f in fills:
                if int(f.get("time", 0) or 0) < int(since_ms):
                    continue
                start_pos = abs(float(f.get("start_position", 0) or 0))
                fill_sz = abs(float(f.get("sz", 0) or 0))
                closed_pnl = float(f.get("closed_pnl", 0) or 0)
                is_closing = closed_pnl != 0.0 or (start_pos > 0 and fill_sz <= start_pos)
                if is_closing:
                    candidates.append(f)

            if candidates:
                candidates.sort(key=lambda x: int(x.get("time", 0) or 0), reverse=True)
                return candidates[0]

            time.sleep(0.4)

        return None

    def place_order(
        self,
        coin: str,
        is_buy: bool,
        sz: float,
        limit_px: float,
        order_type: str = "limit",
        reduce_only: bool = False,
        tif: str = "Alo",
    ) -> dict:
        self._require_exchange()

        sz_decimals = self.get_sz_decimals(coin)
        sz_before = sz
        sz = math.floor(sz * 10**sz_decimals) / 10**sz_decimals
        if sz <= 0:
            raise HyperliquidClientError(f"Taille invalide après arrondi: {sz}")

        limit_px = self.format_price(limit_px, sz_decimals)
        notional = sz * limit_px
        logger.debug(
            "place_order(%s): sz_in=%.6f -> sz=%.6f, px=%.4f, notional=%.2f, szDec=%d, tif=%s",
            coin,
            sz_before,
            sz,
            limit_px,
            notional,
            sz_decimals,
            tif,
        )

        if notional < 10.0 and not reduce_only:
            raise HyperliquidClientError(
                f"Notional {notional:.2f} < $10 minimum (sz={sz}, px={limit_px})"
            )

        try:
            if order_type == "market":
                result = self.exchange.market_open(coin, is_buy, sz)
            else:
                ot = {"limit": {"tif": tif}}
                result = self.exchange.order(
                    coin,
                    is_buy=is_buy,
                    sz=sz,
                    limit_px=limit_px,
                    order_type=ot,
                    reduce_only=reduce_only,
                )
        except Exception as e:
            raise HyperliquidClientError(f"Erreur place_order({coin}): {e}") from e

        return self._parse_order_response(result)

    def place_bulk_orders(self, orders: list[dict]) -> list[dict]:
        self._require_exchange()

        bulk = []
        skipped = 0
        for o in orders:
            coin = o["coin"]
            sz_decimals = self.get_sz_decimals(coin)
            sz = math.floor(o["sz"] * 10**sz_decimals) / 10**sz_decimals
            if sz <= 0:
                skipped += 1
                continue
            limit_px = self.format_price(o["limit_px"], sz_decimals)
            notional = sz * limit_px
            if notional < 10.0 and not o.get("reduce_only", False):
                logger.warning(
                    "Ordre %s %s ignoré: notional %.2f < $10 (sz=%.6f, px=%.1f)",
                    coin,
                    "BUY" if o["is_buy"] else "SELL",
                    notional,
                    sz,
                    limit_px,
                )
                skipped += 1
                continue
            tif = o.get("tif", "Alo")
            bulk.append(
                {
                    "coin": coin,
                    "is_buy": o["is_buy"],
                    "sz": sz,
                    "limit_px": limit_px,
                    "order_type": {"limit": {"tif": tif}},
                    "reduce_only": o.get("reduce_only", False),
                }
            )

        if skipped:
            logger.info("Bulk orders: %d ignorés (sz=0 ou notional<$10)", skipped)

        if not bulk:
            return []

        try:
            result = self.exchange.bulk_orders(bulk)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur place_bulk_orders: {e}") from e

        return self._parse_bulk_response(result)

    def cancel_order(self, coin: str, oid: int) -> bool:
        self._require_exchange()
        try:
            self.exchange.cancel(coin, oid)
            return True
        except Exception as e:
            logger.warning("Erreur cancel_order(%s, %d): %s", coin, oid, e)
            return False

    def cancel_all_orders(self, coin: str | None = None) -> int:
        self._require_exchange()
        try:
            orders = self.get_open_orders(coin)
            if not orders:
                return 0

            cancels = [{"coin": o["coin"], "oid": o["oid"]} for o in orders]
            self.exchange.bulk_cancel(cancels)
            return len(cancels)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur cancel_all_orders: {e}") from e

    def market_close(self, coin: str) -> dict:
        self._require_exchange()
        try:
            result = self.exchange.market_close(coin)
        except Exception as e:
            raise HyperliquidClientError(f"Erreur market_close({coin}): {e}") from e

        return self._parse_order_response(result)

    def update_leverage(self, coin: str, leverage: int, is_cross: bool = True) -> bool:
        self._require_exchange()
        try:
            self.exchange.update_leverage(leverage, coin, is_cross=is_cross)
            return True
        except Exception as e:
            logger.warning("Erreur update_leverage(%s, %d): %s", coin, leverage, e)
            return False

    def get_account_value(self) -> float:
        self._require_exchange()
        try:
            state = self.info.user_state(self._wallet_address)
            summary = state.get("marginSummary", {})
            return float(summary.get("accountValue", 0))
        except Exception as e:
            raise HyperliquidClientError(f"Erreur get_account_value: {e}") from e

    def place_position_tpsl(
        self,
        coin: str,
        is_long: bool,
        sz: float,
        tp_price: float,
        sl_price: float,
    ) -> dict:
        self._require_exchange()

        sz_decimals = self.get_sz_decimals(coin)
        sz = math.floor(float(sz) * 10**sz_decimals) / 10**sz_decimals
        if sz <= 0:
            raise HyperliquidClientError(f"Taille TPSL invalide: {sz}")

        tp_price = self.format_price(float(tp_price), sz_decimals)
        sl_price = self.format_price(float(sl_price), sz_decimals)
        asset_index = self._get_asset_index(coin)
        exit_is_buy = not is_long

        action = {
            "type": "order",
            "orders": [
                {
                    "a": asset_index,
                    "b": exit_is_buy,
                    "p": str(tp_price),
                    "s": str(sz),
                    "r": True,
                    "t": {
                        "trigger": {
                            "isMarket": True,
                            "triggerPx": str(tp_price),
                            "tpsl": "tp",
                        },
                    },
                },
                {
                    "a": asset_index,
                    "b": exit_is_buy,
                    "p": str(sl_price),
                    "s": str(sz),
                    "r": True,
                    "t": {
                        "trigger": {
                            "isMarket": True,
                            "triggerPx": str(sl_price),
                            "tpsl": "sl",
                        },
                    },
                },
            ],
            "grouping": "positionTpsl",
        }

        for method_name in ("post_action", "_post_action", "bulk_orders"):
            method = getattr(self.exchange, method_name, None)

            if method_name in ("post_action", "_post_action") and callable(method):
                try:
                    logger.info(
                        "Envoi TPSL natif positionTpsl %s sz=%.6f tp=%.6f sl=%.6f",
                        coin, sz, tp_price, sl_price
                    )
                    return method(action)
                except Exception as e:
                    logger.warning("Échec %s pour positionTpsl: %s", method_name, e)

            if method_name == "bulk_orders" and callable(method):
                try:
                    logger.info(
                        "Fallback bulk_orders TP/SL %s sz=%.6f tp=%.6f sl=%.6f",
                        coin, sz, tp_price, sl_price
                    )
                    result = method(
                        [
                            {
                                "coin": coin,
                                "is_buy": exit_is_buy,
                                "sz": sz,
                                "limit_px": tp_price,
                                "order_type": {
                                    "trigger": {
                                        "isMarket": True,
                                        "triggerPx": tp_price,
                                        "tpsl": "tp",
                                    }
                                },
                                "reduce_only": True,
                            },
                            {
                                "coin": coin,
                                "is_buy": exit_is_buy,
                                "sz": sz,
                                "limit_px": sl_price,
                                "order_type": {
                                    "trigger": {
                                        "isMarket": True,
                                        "triggerPx": sl_price,
                                        "tpsl": "sl",
                                    }
                                },
                                "reduce_only": True,
                            },
                        ]
                    )
                    return {"status": "ok", "response": result, "grouping": "fallback"}
                except Exception as e:
                    logger.warning("Échec fallback bulk_orders TPSL: %s", e)

        raise HyperliquidClientError(
            "Aucune primitive SDK disponible pour envoyer les TP/SL natifs"
        )

    def _parse_order_response(self, result: dict) -> dict:
        if result.get("status") != "ok":
            raise HyperliquidClientError(f"Ordre rejeté: {result}")

        response = result.get("response", {})
        if isinstance(response, str):
            try:
                response = json.loads(response)
            except (json.JSONDecodeError, TypeError):
                response = {}
        data = response.get("data", {}) if isinstance(response, dict) else {}
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except (json.JSONDecodeError, TypeError):
                data = {}
        statuses = data.get("statuses", [])

        if not statuses:
            return {"status": "ok", "oid": None, "filled": False}

        s = statuses[0]
        if "resting" in s:
            return {"status": "ok", "oid": s["resting"]["oid"], "filled": False}
        elif "filled" in s:
            return {
                "status": "ok",
                "oid": None,
                "filled": True,
                "total_sz": float(s["filled"].get("totalSz", 0)),
                "avg_px": float(s["filled"].get("avgPx", 0)),
            }
        elif "error" in s:
            raise HyperliquidClientError(f"Erreur ordre: {s['error']}")

        return {"status": "ok", "oid": None, "filled": False}

    def _parse_bulk_response(self, result: dict) -> list[dict]:
        if result.get("status") != "ok":
            raise HyperliquidClientError(f"Ordres bulk rejetés: {result}")

        response = result.get("response", {})
        if isinstance(response, str):
            try:
                response = json.loads(response)
            except (json.JSONDecodeError, TypeError):
                raise HyperliquidClientError(f"Réponse bulk non-parsable: {response[:200]}")
        data = response.get("data", {}) if isinstance(response, dict) else {}
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except (json.JSONDecodeError, TypeError):
                data = {}
        statuses = data.get("statuses", [])

        results = []
        errors_count = 0
        first_error = None
        for s in statuses:
            if "resting" in s:
                results.append({"status": "ok", "oid": s["resting"]["oid"], "filled": False})
            elif "filled" in s:
                results.append(
                    {
                        "status": "ok",
                        "oid": None,
                        "filled": True,
                        "total_sz": float(s["filled"].get("totalSz", 0)),
                        "avg_px": float(s["filled"].get("avgPx", 0)),
                    }
                )
            elif "error" in s:
                errors_count += 1
                if first_error is None:
                    first_error = s["error"]
                results.append({"status": "error", "error": s["error"]})
            else:
                results.append({"status": "unknown"})

        if errors_count:
            logger.warning(
                "Bulk response: %d/%d erreurs. Première: %s",
                errors_count,
                len(statuses),
                first_error,
            )
        return results
