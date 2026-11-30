#!/bin/sh
# Install redpen into ~/.local/bin. It needs Python 3.10 or newer, nothing else.
#
#   curl -fsSL https://raw.githubusercontent.com/LuozhuZhang/redpen/main/install.sh | sh
set -eu
url="https://github.com/LuozhuZhang/redpen/releases/latest/download/redpen"
dir="${REDPEN_BIN:-$HOME/.local/bin}"

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
  echo "redpen needs Python 3.10 or newer as python3." >&2
  exit 1
fi
mkdir -p "$dir"
tmp="$dir/.redpen.$$"
trap 'rm -f "$tmp"' EXIT
curl -fsSL "$url" -o "$tmp"
chmod 755 "$tmp"
mv "$tmp" "$dir/redpen"
echo "Installed $("$dir/redpen" --version) at $dir/redpen"
case ":$PATH:" in
  *":$dir:"*) ;;
  *) echo "Add $dir to your PATH to run it as redpen." ;;
esac
