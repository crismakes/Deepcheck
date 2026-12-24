#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_SRC="$REPO_DIR/skills/deepcheck"
SKILL_NAME="deepcheck"

TARGET="all"
MODE="link"

usage() {
  cat <<'EOF'
Usage: ./install.sh [--target all|codex|claude|antigravity] [--copy]

Options:
  --target <name>  Install target (default: all detected agent directories)
  --copy           Copy files instead of creating symlinks
  -h, --help       Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      TARGET="${2:-}"
      shift 2
      ;;
    --copy)
      MODE="copy"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

install_to() {
  local base_dir="$1"
  local label="$2"
  mkdir -p "$base_dir"
  local dest="$base_dir/$SKILL_NAME"

  if [[ "$MODE" == "copy" ]]; then
    rm -rf "$dest"
    cp -R "$SKILL_SRC" "$dest"
    chmod +x "$dest/scripts/scope_probe.py"
    echo "Copied $SKILL_NAME -> $dest ($label)"
  else
    if [[ -e "$dest" && ! -L "$dest" ]]; then
      echo "Refusing to overwrite non-symlink directory: $dest (remove it manually or use --copy)" >&2
      exit 1
    fi
    ln -sfn "$SKILL_SRC" "$dest"
    echo "Linked $SKILL_NAME -> $dest ($label)"
  fi
}

case "$TARGET" in
  codex)
    install_to "$HOME/.agents/skills" "Codex / shared agents"
    ;;
  claude)
    install_to "$HOME/.claude/skills" "Claude Code"
    ;;
  antigravity)
    install_to "$HOME/.gemini/config/skills" "Antigravity"
    ;;
  all)
    install_to "$HOME/.agents/skills" "Codex / shared agents"
    if [[ -d "$HOME/.claude" ]]; then
      install_to "$HOME/.claude/skills" "Claude Code"
    fi
    if [[ -d "$HOME/.gemini/config" ]]; then
      install_to "$HOME/.gemini/config/skills" "Antigravity"
    fi
    ;;
  *)
    echo "Invalid --target: $TARGET (expected all|codex|claude|antigravity)" >&2
    exit 1
    ;;
esac
