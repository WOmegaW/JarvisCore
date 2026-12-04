#!/usr/bin/env bash
# В начале каждой сессии показывает Claude главный хендофф, последний хендофф сессии
# и напоминает подобрать агентов ECC под цель. Ничего не меняет, только печатает.
cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" || exit 0
H=docs/handoff

echo "=== НАЧАЛО СЕССИИ: память проекта ==="
if [ -f "$H/MASTER_HANDOFF.md" ]; then
  echo "--- $H/MASTER_HANDOFF.md ---"
  cat "$H/MASTER_HANDOFF.md"
fi
LAST=$(ls -1 "$H/sessions/"*.md 2>/dev/null | sort | tail -1)
if [ -n "$LAST" ]; then
  echo "--- последний хендофф: $LAST ---"
  cat "$LAST"
fi
cat <<'EOF'
--- что сделать ---
1. Понять цель владельца на эту сессию.
2. Подобрать под неё лучших агентов и навыки ECC (плагин ecc@ecc; список — /agents,
   таблица «Цель → агенты» в MASTER_HANDOFF.md) и работать через них.
3. В конце сессии: новый файл docs/handoff/sessions/ГГГГ-ММ-ДД-тема.md
   и обновить docs/handoff/MASTER_HANDOFF.md, затем commit + push.
EOF
exit 0
