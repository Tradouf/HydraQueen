"""
AgentNews — scrape CryptoPanic + Reddit sans clé API.
Analyse le sentiment des nouvelles et alimente la mémoire partagée.
"""
from __future__ import annotations
import logging
import requests
from typing import Dict, List
from .base_agent import BaseAgent
from memory.shared_memory import SharedMemory
from config.settings import CRYPTOPANIC_URL, REDDIT_URL

logger = logging.getLogger("sdm.news")

HEADERS = {"User-Agent": "SalleDesMarches/4.0 (trading bot; contact@sdm.local)"}

class AgentNews(BaseAgent):

    def __init__(self, memory: SharedMemory):
        super().__init__("news", memory)

    def analyze(self, symbols: List[str]) -> Dict:
        news    = self._fetch_cryptopanic(symbols)
        reddit  = self._fetch_reddit(symbols)
        all_items = news + reddit

        if not all_items:
            self.logger.warning("Aucune news récupérée")
            return {"sentiment": "neutral", "headlines": []}

        headlines = "\n".join([f"  - {item}" for item in all_items[:25]])

        system = (
            "Tu es analyste macro spécialisé crypto. "
            "Tu lis des headlines de news et forums pour évaluer le sentiment de marché. "
            "Réponds UNIQUEMENT en JSON."
        )
        user = (
            f"Headlines récentes:\n{headlines}\n\n"
            f"Symboles à analyser: {', '.join(symbols)}\n\n"
            "JSON:\n"
            '{"overall_sentiment":"bullish"|"bearish"|"neutral",'
            '"fear_greed":0-100,'
            '"symbols":[{"symbol":"BTC","sentiment":"bullish","key_event":"..."}],'
            '"summary":"résumé 1 phrase"}'
        )

        result = self._parse_json(self._llm(system, user, temperature=0.1, max_tokens=500))
        if not result:
            result = {"overall_sentiment": "neutral", "fear_greed": 50, "symbols": [], "summary": "N/A"}

        result["headlines_count"] = len(all_items)
        self.memory.update_analysis("MARKET", "news", result)

        # Signaux forts vers le trader
        for sym in result.get("symbols", []):
            if sym.get("sentiment") != "neutral":
                self._send_message("trader",
                    f"NEWS {sym['symbol']}: {sym['sentiment'].upper()} — {sym.get('key_event','')}")

        self.logger.info("News: %d headlines, sentiment=%s, fear/greed=%s",
                        len(all_items), result.get("overall_sentiment"), result.get("fear_greed"))
        return result

    def _fetch_cryptopanic(self, symbols: List[str]) -> List[str]:
        try:
            resp = requests.get(CRYPTOPANIC_URL, headers=HEADERS, timeout=10)
            posts = resp.json().get("results", [])
            items = []
            for p in posts[:30]:
                title = p.get("title", "")
                currencies = [c.get("code","") for c in p.get("currencies", [])]
                if not symbols or any(s in currencies for s in symbols):
                    items.append(f"[CryptoPanic] {title}")
            return items
        except Exception as e:
            self.logger.debug("CryptoPanic: %s", e)
            return []

    def _fetch_reddit(self, symbols: List[str]) -> List[str]:
        try:
            resp = requests.get(REDDIT_URL, headers=HEADERS, timeout=10)
            posts = resp.json().get("data", {}).get("children", [])
            items = []
            for p in posts[:20]:
                title = p.get("data", {}).get("title", "")
                if any(s.upper() in title.upper() for s in symbols) or not symbols:
                    items.append(f"[Reddit] {title}")
            return items
        except Exception as e:
            self.logger.debug("Reddit: %s", e)
            return []
