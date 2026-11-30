#!/bin/sh
# Build dist/redpen: the whole tool in one file that runs on Python 3.10+.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p dist
cp -R redpen "$work/redpen"
find "$work" -name __pycache__ -prune -exec rm -rf {} +
printf 'from redpen.cli import main\nraise SystemExit(main())\n' > "$work/__main__.py"
python3 -m zipapp "$work" -o dist/redpen -p "/usr/bin/env python3" -c
echo "Built dist/redpen ($(dist/redpen --version))"
