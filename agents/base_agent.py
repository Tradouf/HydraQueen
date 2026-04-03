"""
Agent de base — tous les agents héritent de cette classe.
"""
from __future__ import annotations
import json
import logging
import requests
from typing import Any, Dict, Optional
from config.settings import LOCALAI_BASE_URL, MODELS
from memory.shared_memory import SharedMemory

import threading
_LLM_SEMAPHORE = threading.Semaphore(1)


class BaseAgent:
    def __init__(self, name: str, memory: SharedMemory):
        self.name   = name
        self.memory = memory
        self.logger = logging.getLogger(f"sdm.{name}")
        self.model  = MODELS.get(name, MODELS["trader"])
        self._url   = f"{LOCALAI_BASE_URL}/chat/completions"

    # ------------------------------------------------------------------
    # Implémentation interne LLM
    # ------------------------------------------------------------------
    def _llm(self, system: str, user: str, temperature: float = 0.2, max_tokens: int = 500) -> Optional[str]:
        with _LLM_SEMAPHORE:
            for attempt in range(2):
                try:
                    resp = requests.post(
                        self._url,
                        json={
                            "model": self.model,
                            "messages": [
                                {"role": "system", "content": system},
                                {"role": "user",   "content": user},
                            ],
                            "temperature": temperature,
                            "max_tokens":  max_tokens,
                        },
                        timeout=30,
                    )
                    return resp.json()["choices"][0]["message"]["content"].strip()
                except Exception as e:
                    self.logger.error("LLM error: %s", e)
                    if attempt == 0:
                        import time
                        time.sleep(3)
            return None

    # ------------------------------------------------------------------
    # Implémentation interne parse_json
    # ------------------------------------------------------------------
    def _parse_json(self, text: str) -> Optional[Dict]:
        """Parse JSON robuste — gère markdown, texte avant/après."""
        if not text:
            return None
        # Cherche entre ```json ... ``` ou { ... }
        import re
        # Bloc markdown
        m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        if m:
            text = m.group(1)
        else:
            s = text.find("{")
            e = text.rfind("}") + 1
            if s == -1 or e == 0:
                return None
            text = text[s:e]
        try:
            return json.loads(text)
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Wrappers publics (compatibilité avec AgentScalper & co)
    # ------------------------------------------------------------------
    def llm(self, system: str, user: str, temperature: float = 0.2, max_tokens: int = 500) -> Optional[str]:
        """
        Wrapper public autour de _llm pour les agents qui appellent self.llm().
        """
        return self._llm(system, user, temperature, max_tokens)

    def parse_json(self, text: str) -> Optional[Dict]:
        """
        Wrapper public autour de _parse_json pour les agents qui appellent self.parse_json().
        """
        return self._parse_json(text)

    # ------------------------------------------------------------------
    # Mémoire / messagerie entre agents
    # ------------------------------------------------------------------
    def _send_message(self, to: str, content: str):
        self.memory.send_message(self.name, to, content)
