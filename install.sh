#!/usr/bin/env bash
# Install knowledge-kit locally: the `kp` engine (with the MCP server), where the template is, and the
# five Claude Code skills as symlinks in ~/.claude/skills. Safe to run again. Publishes nothing.
#   ./install.sh [mallens-sökväg]      (standard: ../knowledge-package-template)
# On Windows, use install.ps1 in PowerShell instead: Git Bash cannot make the skill links.
set -euo pipefail
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    echo "På Windows: kör install.ps1 i PowerShell (pwsh -File install.ps1). Git Bash kan inte länka skillsen." >&2
    exit 1 ;;
esac
KIT="$(cd "$(dirname "$0")" && pwd)"
TEMPLATE="$(cd "${1:-$KIT/../knowledge-package-template}" && pwd)"
SKILLS_DIR="${CLAUDE_SKILLS_DIR:-${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills}"

echo "1/3 Installerar motorn kp (med MCP) från $KIT/engine"
uv tool install --force --editable "$KIT/engine[mcp]" >/dev/null
command -v kp >/dev/null || { echo "kp finns inte i PATH – lägg till $(uv tool dir --bin) i PATH"; exit 1; }
kp --version

echo "2/3 Mallen: $TEMPLATE"
kp config set template-dir "$TEMPLATE" >/dev/null
(cd "$TEMPLATE" && git describe --tags --abbrev=0 2>/dev/null | sed 's/^/    senaste mallversion: /') || true

echo "3/3 Skills i $SKILLS_DIR"
mkdir -p "$SKILLS_DIR"
for s in create-knowledge-package create-knowledge-mcp create-knowledge-review-web distribute-knowledge-package maintain-knowledge-package; do
  link="$SKILLS_DIR/$s"; target="$KIT/skills/$s"
  if [ -L "$link" ] && [ "$(readlink "$link")" = "$target" ]; then
    echo "    /$s finns redan"
  elif [ -e "$link" ] || [ -L "$link" ]; then
    echo "    VARNING: $link finns redan och är inte vår länk – lämnas orörd"
  else
    ln -s "$target" "$link" && echo "    /$s installerad"
  fi
done
echo "Klart. Starta om Claude Code (eller en ny session) för att se kommandona."
