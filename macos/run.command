#!/bin/bash
# Claude Desktop model launcher - macOS double-click starter
# First run: right-click -> Open -> Open (macOS requires one confirmation for unsigned scripts).
cd "$(dirname "$0")" || exit 1

# Pick the best python3: python.org build (has tkinter native window) ->
# Homebrew / MacPorts -> Apple system python (web UI in browser).
PY=""
for c in \
  "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3" \
  "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3" \
  "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3" \
  "/opt/homebrew/bin/python3" \
  "/usr/local/bin/python3" \
  "/usr/bin/python3"; do
  if [ -x "$c" ]; then PY="$c"; break; fi
done

if [ -z "$PY" ]; then
  osascript -e 'display dialog "No python3 found. Please run once: xcode-select --install (Apple one-click install), then double-click this file again." buttons {"OK"} default button "OK"' >/dev/null 2>&1
  exit 1
fi

nohup "$PY" launcher.py >/dev/null 2>&1 &
disown
exit 0
