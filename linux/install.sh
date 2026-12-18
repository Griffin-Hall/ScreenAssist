#!/bin/sh
# Install the KDE launcher for this checkout (no root needed).
set -eu
dir=$(cd "$(dirname "$0")/.." && pwd)
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$apps"
sed "s|@PROJECT_DIR@|$dir|g" "$dir/linux/org.screenassist.Panel.desktop.in" \
  > "$apps/org.screenassist.Panel.desktop"
echo "Installed $apps/org.screenassist.Panel.desktop"
