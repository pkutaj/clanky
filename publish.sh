#!/bin/bash
# daily: crawl, commit, push -> https://pavol.kutaj.com/clanky/
export PATH=/Users/mr_paul/.local/bin:/opt/homebrew/bin:/usr/bin:/bin
[ -f "$HOME/.clanky_env" ] && . "$HOME/.clanky_env"
cd "$(dirname "$0")" || exit 1
python3 fetch.py || exit 1
git add -A
git diff --cached --quiet && { echo unchanged; exit 0; }
git commit -qm "articles: $(date +%F)" && git push -q origin HEAD
