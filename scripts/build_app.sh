#!/usr/bin/env sh
# Build the desktop app as an executable and add it to your app menu.
#   sh scripts/build_app.sh
# Result: dist/simforge/simforge (run it directly, or find "simforge" in your app launcher).
# Rebuild after changing anything under gui/. Server code (app/) still updates with
#   docker compose up -d --build
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)

if [ ! -x .venv/bin/python ]; then
  echo "Setting up .venv..."
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
fi
echo "Installing build packages..."
.venv/bin/pip install -q -r requirements-gui.txt pyinstaller
touch .venv/.installed

# Qt modules the app doesn't use; leaving them out roughly halves the size.
EXCLUDE=""
for m in QtWebEngineCore QtWebEngineWidgets QtWebEngineQuick QtWebChannel QtWebSockets \
         QtQuick QtQuick3D QtQuickWidgets QtQml QtQmlModels Qt3DCore Qt3DRender Qt3DInput \
         QtMultimedia QtMultimediaWidgets QtPdf QtPdfWidgets QtCharts QtDataVisualization \
         QtGraphs QtLocation QtPositioning QtSensors QtSerialPort QtBluetooth QtNfc \
         QtSql QtTest QtDesigner QtHelp QtUiTools QtRemoteObjects QtScxml QtSpatialAudio \
         QtTextToSpeech QtVirtualKeyboard QtHttpServer; do
  EXCLUDE="$EXCLUDE --exclude-module PySide6.$m"
done

echo "Building (about a minute)..."
# shellcheck disable=SC2086
.venv/bin/pyinstaller --name simforge --windowed --onedir --noconfirm --clean \
  --add-data "gui/assets/simforge.png:gui/assets" \
  --exclude-module tkinter $EXCLUDE \
  --log-level WARN \
  launcher.py

# Tell the app where this project lives, so "Start server" can run docker compose here.
echo "$ROOT" > dist/simforge/project_dir.txt

# App menu entry
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
cat > "$APPS/simforge.desktop" <<DESKTOP
[Desktop Entry]
Name=simforge
Comment=WoW sims with SimulationCraft
Exec=$ROOT/dist/simforge/simforge
Icon=$ROOT/gui/assets/simforge.png
Terminal=false
Type=Application
Categories=Game;
StartupWMClass=simforge
DESKTOP
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" >/dev/null 2>&1 || true

echo
echo "Done: $(du -sh dist/simforge | cut -f1) in dist/simforge/"
echo "Start it with dist/simforge/simforge, or find \"simforge\" in your app launcher."
