#!/bin/bash
# Fresh local installation only; never replaces an existing workspace.
set -euo pipefail
umask 077
[ "$(uname -s)" = Darwin ] || { echo 'This installer currently supports macOS.'; exit 1; }
for tool in git python3.13 docker ollama; do
  command -v "$tool" >/dev/null || { echo "Install $tool first, then run this command again."; exit 1; }
done
docker info >/dev/null 2>&1 || { echo 'Start Docker Desktop first.'; exit 1; }
target="$HOME/Applications/Airlock"
[ ! -e "$target" ] || { echo 'Airlock already exists at ~/Applications/Airlock. Use Settings → General → Software updates; do not reinstall over it.'; exit 1; }
mkdir -p "$HOME/Applications"
GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null git -c http.followRedirects=false clone --branch work-pilot --single-branch https://github.com/Perti-Laboratories/Airlock.git "$target"
cd "$target"
python3.13 scripts/work_laptop.py
