"""
AgentOrchestrator (CEO/CIO) — coordonne tous les agents,
arbitre les conflits, déclenche les modes d'urgence.
Autorité maximale.
"""
from __future__ import annotations
import logging
from typing import Dict, List, Optional
from .base_agent import BaseAgent
from memory.shared_memory import SharedMemory

logger = logging.getLogger("sdm.orchestrator")

class AgentOrchestrator(BaseAgent):

    def __init__(self, memory: SharedMemory):
        super().__init__("orchestrator", memory)

    def assess_regime(self, market_data: Dict) -> Dict:
        """
        Analyse le régime de marché global et met à jour la mémoire partagée.
        Détermine quelles stratégies activer.
        """
        news   = self.memory.get_analysis("MARKET").get("news", {})
        whales = self.memory.get_analysis("MARKET").get("whales", {})

        system = (
            "Tu es le CIO d'une salle des marchés crypto sur Hyperliquid futures perpétuels. "
            "Tu analyses le régime de marché global et organises le trading "
            "pour maximiser les profits en encadrant le risque. "
            "RÈGLES ABSOLUES : "
            "1. Ne jamais ordonner l'arrêt total du trading — même en bear, il existe des opportunités (shorts, scalps, mean-reversion). "
            "2. La directive doit être UNE instruction concrète pour les agents (ex: 'favoriser les shorts', 'scalps courts SL serrés', 'eviter les altcoins faible volume'). "
            "3. risk_appetite=low en bear/high-vol, medium en range, high en bull/low-vol. "
            "Réponds UNIQUEMENT en JSON valide."
        )
        user = (
            f"Données marché global:\n{market_data}\n\n"
            f"Sentiment news: {news.get('overall_sentiment','N/A')} | "
            f"Fear/Greed: {news.get('fear_greed','N/A')}\n"
            f"Sentiment whales: {whales.get('sentiment','N/A')}\n"
            f"Messages des agents:\n"
            + "\n".join([f"  [{m['from']}]: {m['content']}"
                        for m in self.memory.get_messages_for("orchestrator")[-5:]])
            + "\n\nDétermine le régime et la stratégie. JSON:\n"
            '{"trend":"bull"|"bear"|"range",'
            '"volatility":"low"|"medium"|"high",'
            '"active_strategies":["trend","momentum","mean_reversion"],'
            '"risk_appetite":"low"|"medium"|"high",'
            '"max_positions":1-5,'
            '"directive":"instruction courte pour les agents"}'
        )

        result = self._parse_json(self._llm(system, user, temperature=0.1, max_tokens=300))
        if not result:
            result = {"trend": "range", "volatility": "medium",
                     "active_strategies": ["trend"], "risk_appetite": "low",
                     "max_positions": 3, "directive": "prudence"}

        self.memory.update_regime(result.get("trend","range"), result.get("volatility","medium"))

        # Diffuse la directive à tous les agents
        directive = result.get("directive","")
        if directive:
            self._send_message("all", f"DIRECTIVE CEO: {directive}")

        self.logger.info("Régime: trend=%s volatility=%s risk=%s | %s",
                        result.get("trend"), result.get("volatility"),
                        result.get("risk_appetite"), directive[:60])
        return result

    def arbitrate(self, symbol: str, trader_decision: Dict,
                  risk_approved: bool, risk_reason: str) -> Dict:
        """
        Arbitrage final si conflit entre agents.
        Le Risk a un veto absolu — l'orchestrateur ne peut pas l'outrepasser.
        """
        if not risk_approved:
            self.logger.info("Arbitrage %s: RISK VETO — %s", symbol, risk_reason)
            return {"action": "cancel", "reason": f"Risk veto: {risk_reason}"}

        confidence = trader_decision.get("confidence", 0)
        conviction = trader_decision.get("conviction", "low")

        if confidence < 0.60:
            return {"action": "cancel", "reason": f"Confiance insuffisante: {confidence:.2f}"}

        if conviction == "low" and confidence < 0.70:
            return {"action": "cancel", "reason": "Conviction trop faible"}

        return {"action": "execute", "reason": f"Approuvé: conf={confidence:.2f} conv={conviction}"}
