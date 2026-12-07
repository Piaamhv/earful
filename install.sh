#!/bin/bash
# Earful installer for macOS. Run it from Terminal:  bash install.sh
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="$HOME/Library/Application Support/Earful"
APP_DIR="$HOME_DIR/app"
APP="$HOME/Applications/Earful.app"

say_step() { printf "\n\033[1m%s\033[0m\n" "$1"; }

say_step "🎧 Installing Earful"
[[ "$(uname)" == "Darwin" ]] || echo "(Note: this installer is made for macOS; on other systems run: python -m earful)"

# 1. uv: a fast Python installer. It brings its own Python, so your system stays untouched.
if ! command -v uv >/dev/null 2>&1; then
  say_step "1/4  Installing uv (Python manager)…"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
else
  say_step "1/4  uv found ✓"
fi

# 2. Copy the app and set up its private Python environment.
say_step "2/4  Setting up Earful…"
mkdir -p "$APP_DIR"
rm -rf "$APP_DIR/earful"
cp -R "$SRC/earful" "$SRC/requirements.txt" "$APP_DIR/"
cd "$APP_DIR"
[[ -x .venv/bin/python ]] || uv venv --quiet --python 3.12 .venv
uv pip install --quiet --python .venv/bin/python -r requirements.txt

# 3. Download the local voice model once (~350 MB).
say_step "3/4  Downloading the voice model (one time, ~350 MB)…"
.venv/bin/python - <<'PY'
import sys
from earful.voices import download_kokoro, kokoro_ready
if kokoro_ready():
    print("Voices already downloaded ✓")
else:
    download_kokoro(lambda f, m: (sys.stdout.write(f"\r   {m}          "), sys.stdout.flush()))
    print("\n   Done ✓")
PY

# 4. Build Earful.app so it lives in Applications, Launchpad and Spotlight.
say_step "4/4  Creating Earful.app…"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/MacOS/Earful" <<SH
#!/bin/bash
mkdir -p "\$HOME/Library/Logs"
cd "$APP_DIR" && exec ./.venv/bin/python -m earful >> "\$HOME/Library/Logs/Earful.log" 2>&1
SH
chmod +x "$APP/Contents/MacOS/Earful"
cat > "$APP/Contents/Info.plist" <<'PL'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Earful</string>
  <key>CFBundleDisplayName</key><string>Earful</string>
  <key>CFBundleIdentifier</key><string>app.earful.desktop</string>
  <key>CFBundleVersion</key><string>0.12.1</string>
  <key>CFBundleShortVersionString</key><string>0.12.1</string>
  <key>CFBundleExecutable</key><string>Earful</string>
  <key>CFBundleIconFile</key><string>Earful</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
PL
if command -v iconutil >/dev/null 2>&1; then
  ICONSET="$(mktemp -d)/Earful.iconset"; mkdir -p "$ICONSET"
  for size in 16 32 128 256 512; do
    sips -z $size $size "$SRC/assets/icon.png" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
    sips -z $((size*2)) $((size*2)) "$SRC/assets/icon.png" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
  done
  iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/Earful.icns"
fi
touch "$APP"

say_step "✅ Earful is installed!"
echo "   Open it from Launchpad, Spotlight (⌘ Space, type Earful) or ~/Applications."
echo "   First time: open Settings in the app, pick your AI provider and paste your API key."
command -v ffmpeg >/dev/null 2>&1 || echo "   Tip: episodes save as .m4a. For .mp3 instead, install ffmpeg (brew install ffmpeg)."
[[ "$(uname)" == "Darwin" ]] && open "$APP" || true
