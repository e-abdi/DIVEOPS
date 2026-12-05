#!/usr/bin/env bash
# Installs the Glider Console desktop launcher for the current user, so it
# shows up in the GNOME Activities overview and can be pinned to the dock.
set -euo pipefail
cd "$(dirname "$0")"

mkdir -p ~/.local/share/applications
cp glider-console.desktop ~/.local/share/applications/glider-console.desktop
chmod +x ~/.local/share/applications/glider-console.desktop
update-desktop-database ~/.local/share/applications >/dev/null 2>&1 || true

echo "Installed. Open Activities, search 'Glider Console', then right-click it and choose 'Add to Favorites' to pin it to the dock."
