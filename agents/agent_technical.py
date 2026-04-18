"""
AgentTechnique — calcule les indicateurs et demande au LLM d'interpréter.
"""
from __future__ import annotations
import logging
import numpy as np
import pandas as pd
from typing import Dict, List, Optional
from .base_agent import BaseAgent
from memory.shared_memory import SharedMemory
from agents.feature_engine import ohlcv_to_df, compute_price_features
from agents.regime_engine import infer_markov_state, infer_hmm_state

logger = logging.getLogger("sdm.technical")

class AgentTechnical(BaseAgent):

    def __init__(self, memory: SharedMemory, exchange_client):
        super().__init__("technical", memory)
        self._client = exchange_client

    def analyze(self, symbol: str) -> Dict:
        df = self._fetch_ohlcv(symbol)
        if df is None or len(df) < 60:
            return {}

        ind = self._compute_indicators(df)
        advanced = self._compute_advanced_features(df)
        ind.update({k: v for k, v in advanced.items() if k not in ind})

        result = self._interpret(symbol, ind)

        try:
            self.memory.update_analysis(symbol, "technical", result)
        except Exception:
            pass

        try:
            if hasattr(self.memory, "merge_features"):
                self.memory.merge_features(symbol, advanced)
        except Exception as e:
            logger.warning("TECH %s merge_features error %r", symbol, e)

        logger.info(
            "TECH FEATURES %s slope5=%.5f slope20=%.5f slope50=%.5f align=%s vwapdist=%.4f micro=%s persist=%.2f/%s markov=%s(%.2f) hmm=%s(%.2f)",
            symbol,
            float(advanced.get("slope_5", 0.0) or 0.0),
            float(advanced.get("slope_20", 0.0) or 0.0),
            float(advanced.get("slope_50", 0.0) or 0.0),
            advanced.get("slope_alignment", "?"),
            float(advanced.get("vwap_distance_pct", 0.0) or 0.0),
            advanced.get("micro_trend", "?"),
            float(advanced.get("regime_persistence_score", 0.0) or 0.0),
            advanced.get("regime_persistence_side", "?"),
            advanced.get("markov_state", "?"),
            float(advanced.get("markov_confidence", 0.0) or 0.0),
            advanced.get("hmm_state", "?"),
            float(advanced.get("hmm_confidence", 0.0) or 0.0),
        )

        return result

    def _compute_advanced_features(self, df: pd.DataFrame) -> Dict:
        try:
            feat_df = ohlcv_to_df(df) if not isinstance(df, pd.DataFrame) else df
            if feat_df is None or feat_df.empty:
                return {"features_valid": False}
            price_features = compute_price_features(feat_df)
            markov = infer_markov_state(feat_df["close"])
            hmm = infer_hmm_state(feat_df["close"])
            return {
                **price_features,
                **markov,
                **hmm,
            }
        except Exception as e:
            logger.warning("compute_advanced_features error: %r", e)
            return {"features_valid": False}

    def _interpret(self, symbol: str, ind: Dict) -> Dict:
        system = (
            "Tu es analyste technique expert crypto. "
            "Tu analyses des indicateurs et identifies des signaux de trading précis. "
            "Réponds UNIQUEMENT en JSON strict."
        )
        user = (
            f"Symbole: {symbol}\n"
            f"Prix: {ind['price']:.6f}\n"
            f"RSI(14): {ind['rsi']:.1f}\n"
            f"EMA20: {ind['ema20']:.6f} | EMA50: {ind['ema50']:.6f}\n"
            f"EMA croisement: {'HAUSSIER' if ind['ema20']>ind['ema50'] else 'BAISSIER'}\n"
            f"MACD: {ind['macd']:.6f} | Signal: {ind['macd_signal']:.6f}\n"
            f"Bollinger: bas={ind['bb_lower']:.6f} mid={ind['bb_mid']:.6f} haut={ind['bb_upper']:.6f}\n"
            f"Position BB: {ind['bb_position']:.0f}%\n"
            f"ATR: {ind['atr']:.6f}\n"
            f"Volume ratio: {ind['vol_ratio']:.2f}x\n"
            f"Tendance 5 bougies: {ind['trend_5']}\n"
            f"Momentum 5h: {ind['pct_5h']:+.2f}%\n\n"
            "Analyse et donne:\n"
            '{"signal":"buy"|"sell"|"wait",'
            '"confidence":0.0-1.0,'
            '"sl_atr":1.5-3.0,'
            '"tp_atr":2.0-6.0,'
            '"key_levels":{"support":0.0,"resistance":0.0},'
            '"regime":"trending"|"ranging"|"volatile",'
            '"reason":"explication courte"}'
        )

        parsed = self._parse_json(self._llm(system, user, temperature=0.1, max_tokens=300))
        if not parsed:
            return {"signal": "wait", "confidence": 0.0, "reason": "parse error"}

        parsed["indicators"] = ind
        return parsed

    def _fetch_ohlcv(self, symbol: str) -> Optional[pd.DataFrame]:
        try:
            candles = self._client.get_ohlcv(symbol, interval="1h", days=7)
            if not candles:
                return None
            df = pd.DataFrame(candles, columns=["ts","open","high","low","close","volume"])
            df = df.astype({"open":float,"high":float,"low":float,"close":float,"volume":float})
            df.sort_values("ts", inplace=True)
            df.reset_index(drop=True, inplace=True)
            return df
        except Exception as e:
            self.logger.warning("OHLCV %s: %s", symbol, e)
            return None

    def _compute_indicators(self, df: pd.DataFrame) -> Dict:
        close = df["close"]
        price = float(close.iloc[-1])

        # RSI
        delta = close.diff()
        gain  = delta.clip(lower=0)
        loss  = (-delta).clip(lower=0)
        rs    = gain.ewm(com=13, adjust=False).mean() / loss.ewm(com=13, adjust=False).mean().replace(0, np.nan)
        rsi   = float((100 - 100/(1+rs)).iloc[-1])

        # EMAs
        ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
        ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])

        # MACD
        ema12        = close.ewm(span=12, adjust=False).mean()
        ema26        = close.ewm(span=26, adjust=False).mean()
        macd         = float((ema12 - ema26).iloc[-1])
        macd_signal  = float((ema12 - ema26).ewm(span=9, adjust=False).mean().iloc[-1])

        # Bollinger
        bb_mid   = float(close.rolling(20).mean().iloc[-1])
        bb_std   = float(close.rolling(20).std().iloc[-1])
        bb_upper = bb_mid + 2*bb_std
        bb_lower = bb_mid - 2*bb_std
        bb_position = (price - bb_lower) / (bb_upper - bb_lower) * 100 if bb_upper != bb_lower else 50

        # ATR
        hl = df["high"] - df["low"]
        hc = (df["high"] - df["close"].shift()).abs()
        lc = (df["low"]  - df["close"].shift()).abs()
        atr = float(pd.concat([hl,hc,lc], axis=1).max(axis=1).rolling(14).mean().iloc[-1])

        # Volume
        vol_ratio = float((df["volume"] / df["volume"].rolling(20).mean()).iloc[-1])

        # Tendance
        last5   = close.iloc[-5:].tolist()
        pct_5h  = (last5[-1] - last5[0]) / last5[0] * 100
        trend_5 = "hausse" if pct_5h > 0 else "baisse"

        return {
            "price": price, "rsi": rsi if not np.isnan(rsi) else 50.0,
            "ema20": ema20, "ema50": ema50,
            "macd": macd, "macd_signal": macd_signal,
            "bb_upper": bb_upper, "bb_mid": bb_mid, "bb_lower": bb_lower,
            "bb_position": bb_position,
            "atr": atr, "vol_ratio": vol_ratio if not np.isnan(vol_ratio) else 1.0,
            "trend_5": trend_5, "pct_5h": pct_5h,
        }
