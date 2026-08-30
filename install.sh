#!/bin/zsh
# Sets up the Python environment, generates the launch agent, and starts the
# daemon. Safe to re-run: it reuses an existing venv and config.
set -e
HERE="${0:A:h}"
LABEL=net.trieloff.dictated
PLIST_SRC="$HERE/$LABEL.plist"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
MODEL="${DICTATION_MODEL:-mlx-community/whisper-large-v3-turbo}"

# --- dependencies ------------------------------------------------------------
for tool in sox ffmpeg; do
  command -v $tool >/dev/null || {
    echo "missing: $tool -- install with: brew install $tool" >&2; exit 1; }
done
# cliclick is only needed for DELIVERY=type
command -v cliclick >/dev/null || echo "note: cliclick not found (only needed for DELIVERY=type)"

# --- python environment ------------------------------------------------------
if [[ ! -x "$HERE/venv/bin/python" ]]; then
  echo "creating venv..."
  if command -v uv >/dev/null; then
    uv venv --python 3.12 "$HERE/venv"
    uv pip install --python "$HERE/venv/bin/python" mlx-whisper
  else
    python3 -m venv "$HERE/venv"
    "$HERE/venv/bin/pip" install --upgrade pip mlx-whisper
  fi
fi

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.config/dictation"

# --- config ------------------------------------------------------------------
if [[ ! -f "$HOME/.config/dictation/config.env" ]]; then
  cat > "$HOME/.config/dictation/config.env" <<'CFG'
# Overrides for `dictate`. Everything here is optional.
MIN_HOLD_MS=500                # taps shorter than this are ignored
SEND_RETURN=1                  # 0 = insert text without pressing Return
DELIVERY=paste                 # paste (fast, lossless) | type | stdout
SOUNDS=1
# export DICTATION_LANGUAGE="en"    # pin the language, skips auto-detection
# DICTATION_PROMPT is managed by `dictate learn` -- see README
CFG
  echo "wrote ~/.config/dictation/config.env"
fi

# --- launch agent (generated: it needs absolute paths for this machine) ------
# Homebrew's prefix is pinned explicitly because launchd does not inherit PATH,
# and mlx-whisper shells out to ffmpeg to decode audio.
BREW_BIN="$(dirname "$(command -v ffmpeg)")"
cat > "$PLIST_SRC" <<PLEOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$HERE/venv/bin/python</string>
        <string>$HERE/dictated.py</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>$BREW_BIN:/usr/bin:/bin:/usr/sbin:/sbin</string>
        <key>DICTATION_MODEL</key>
        <string>$MODEL</string>
        <key>HOME</key>
        <string>$HOME</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ProcessType</key>
    <string>Interactive</string>
    <key>StandardOutPath</key>
    <string>$HERE/dictated.log</string>
    <key>StandardErrorPath</key>
    <string>$HERE/dictated.log</string>
</dict>
</plist>
PLEOF
plutil -lint "$PLIST_SRC" >/dev/null

cp "$PLIST_SRC" "$PLIST"
launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$UID" "$PLIST"
echo "loaded $LABEL"

echo -n "waiting for the model to load (first run downloads it)"
for _ in {1..300}; do
  [[ -S "$HERE/dictated.sock" ]] && break
  echo -n .
  sleep 1
done
echo
"$HERE/dictate" status
