#!/bin/bash
PROJECT_DIR="$HOME/SalleDesMarches"
AIDER_BIN="$(command -v aider 2>/dev/null || echo "$HOME/.local/bin/aider")"

echo "═══════════════════════════════════════════════════════"
echo "  HYDRAQUEEN — Aider Architect"
echo "  Architect : DeepSeek Chat V3 (cloud)"
echo "  Editor    : Qwen3.5-9B (LocalAI local)"
echo "═══════════════════════════════════════════════════════"
echo ""

if [ -z "$DEEPSEEK_API_KEY" ]; then
    echo "✗ DEEPSEEK_API_KEY non définie !"
    exit 1
fi
echo "✓ DEEPSEEK_API_KEY définie"

# Vérifie le code HTTP (200 = OK) au lieu du body JSON
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 http://localhost:8080/readyz 2>/dev/null)
if [ "$HTTP_CODE" = "200" ]; then
    echo "✓ LocalAI opérationnel (HTTP 200)"
else
    echo "⚠ LocalAI non disponible (HTTP $HTTP_CODE) — restart..."
    docker restart local-ai
    sleep 15
    echo "✓ LocalAI redémarré"
fi

if [ ! -f "$AIDER_BIN" ] && ! command -v aider &>/dev/null; then
    echo "✗ Aider non trouvé. Lancez d'abord : ./install-aider.sh"
    exit 1
fi
echo "✓ Aider trouvé : $AIDER_BIN"

echo ""
echo "▶ Lancement dans : $PROJECT_DIR"
echo ""
cd "$PROJECT_DIR"
exec "$AIDER_BIN" "$@"
