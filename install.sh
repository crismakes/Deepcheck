#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_NAME="deepcheck"
SKILL_SRC="$REPO_DIR/skills/$SKILL_NAME"

TARGET="all"
MODE="link"
FORCE=0

usage() {
  cat <<'USAGE'
Usage: ./install.sh [--target all|codex|claude|antigravity] [--copy] [--force]

Options:
  --target <name>  Install target (default: all, i.e. every agent detected in $HOME)
  --copy           Copy files instead of creating symlinks
  --force          Replace an existing deepcheck directory that differs from this version
  -h, --help       Show this help message
USAGE
}

fail() {
  echo "error: $1" >&2
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      [[ $# -ge 2 ]] || { usage >&2; fail "--target needs a value"; }
      TARGET="$2"
      shift 2
      ;;
    --target=*) TARGET="${1#*=}"; shift ;;
    --copy) MODE="copy"; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; fail "unknown option: $1" ;;
  esac
done

CODEX_DIR="$HOME/.agents/skills"
CLAUDE_DIR="$HOME/.claude/skills"
ANTIGRAVITY_DIR="$HOME/.gemini/config/skills"

DIRS=()
case "$TARGET" in
  codex) DIRS=("$CODEX_DIR") ;;
  claude) DIRS=("$CLAUDE_DIR") ;;
  antigravity) DIRS=("$ANTIGRAVITY_DIR") ;;
  all)
    if [[ -d "$HOME/.agents" || -d "$HOME/.codex" ]]; then DIRS+=("$CODEX_DIR"); fi
    if [[ -d "$HOME/.claude" ]]; then DIRS+=("$CLAUDE_DIR"); fi
    if [[ -d "$HOME/.gemini/config" ]]; then DIRS+=("$ANTIGRAVITY_DIR"); fi
    [[ ${#DIRS[@]} -gt 0 ]] || fail "no supported agent found in $HOME; choose one with --target"
    ;;
  *) usage >&2; fail "invalid --target: $TARGET" ;;
esac

# True when the skills directory already leads to this checkout; replacing it would delete the source.
is_source() {
  [[ -d "$1" && ! -L "$1" && "$1" -ef "$SKILL_SRC" ]]
}

# Check every destination before touching any, so a conflict never leaves a partial install.
for dir in "${DIRS[@]}"; do
  dest="$dir/$SKILL_NAME"
  if [[ -e "$dest" && ! -L "$dest" && $FORCE -eq 0 ]] \
    && ! diff -rq -x __pycache__ -x .DS_Store "$SKILL_SRC" "$dest" >/dev/null 2>&1; then
    diff -rq -x __pycache__ -x .DS_Store "$SKILL_SRC" "$dest" >&2 || true
    fail "$dest already exists and differs from this version. Nothing was changed. Save any edits you need, then rerun with --force to replace it."
  fi
done

for dir in "${DIRS[@]}"; do
  dest="$dir/$SKILL_NAME"
  if is_source "$dest"; then
    echo "Already in place: $dest"
    continue
  fi
  mkdir -p "$dir"
  if [[ "$MODE" == "copy" ]]; then
    # Finish the copy first; only then replace the old version.
    staging="$(mktemp -d "$dir/.$SKILL_NAME.XXXXXX")"
    trap 'rm -rf "$staging"' EXIT
    cp -R "$SKILL_SRC" "$staging/$SKILL_NAME"
    rm -rf "$staging/$SKILL_NAME/scripts/__pycache__"
    rm -rf "$dest"
    mv "$staging/$SKILL_NAME" "$dest"
    rm -rf "$staging"
    echo "Copied $SKILL_NAME -> $dest"
  else
    rm -rf "$dest"
    ln -s "$SKILL_SRC" "$dest"
    echo "Linked $SKILL_NAME -> $dest"
  fi
done
