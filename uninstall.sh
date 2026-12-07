#!/usr/bin/env bash
# Remove what install.sh added: the skill symlinks that point here, and the kp tool. Packages are not touched.
set -euo pipefail
KIT="$(cd "$(dirname "$0")" && pwd)"
SKILLS_DIR="${CLAUDE_SKILLS_DIR:-${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills}"
for s in create-knowledge-package create-knowledge-mcp create-knowledge-review-web distribute-knowledge-package maintain-knowledge-package; do
  link="$SKILLS_DIR/$s"
  if [ -L "$link" ] && [ "$(readlink "$link")" = "$KIT/skills/$s" ]; then rm "$link" && echo "tog bort /$s"; fi
done
uv tool uninstall knowledge-kit-engine 2>/dev/null && echo "tog bort kp" || true
