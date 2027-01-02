#!/usr/bin/env bash
# Session start: shows the project status, the session memory and git. Kept short on purpose.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
echo "== Status (docs/STATUS.md) =="
head -c 3000 docs/STATUS.md 2>/dev/null | sed '/^$/d; s/^/  /'
echo
echo "== Memory (.claude/MEMORY.md) =="
head -c 6000 .claude/MEMORY.md 2>/dev/null | sed '/^$/d; s/^/  /'
echo
echo "== Git =="
echo "  branch: $(git branch --show-current 2>/dev/null)"
git log --oneline -5 2>/dev/null | sed 's/^/  /'
git status --short 2>/dev/null | head -20 | sed 's/^/  /'
exit 0
