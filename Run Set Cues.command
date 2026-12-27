#!/bin/bash
# Double-click to run Set Cues. The first run sets it up, which needs the internet.
here="$(cd "$(dirname "$0")" && pwd)"
venv="$here/.venv"

finish() {
  echo
  read -r -p "Finished. Press Return to close this window." _
  exit "$1"
}

find_python() {
  local folder name
  for folder in /opt/homebrew/bin /usr/local/bin /Library/Frameworks/Python.framework/Versions/*/bin ""; do
    for name in python3.14 python3.13 python3.12 python3.11 python3; do
      local candidate="${folder:+$folder/}$name"
      if "$candidate" -c 'import sys; sys.exit(not (3, 11) <= sys.version_info < (3, 15))' 2>/dev/null; then
        echo "$candidate"
        return 0
      fi
    done
  done
  return 1
}

# Set up again after an update, or when the Python it was set up with is gone.
if [ ! -f "$venv/ready" ] || ! "$venv/bin/python" -c "import pyrekordbox" 2>/dev/null || [ "$here/pyproject.toml" -nt "$venv/ready" ]; then
  if ! python="$(find_python)"; then
    echo "Set Cues needs Python 3.11 to 3.14. Install it from https://www.python.org/downloads/ and try again."
    finish 1
  fi
  echo "Setting up Set Cues. This happens once and takes about a minute..."
  if ! { "$python" -m venv --clear "$venv" && "$venv/bin/python" -m pip install --quiet "$here"; }; then
    echo "Setup failed. Check your internet connection and try again."
    finish 1
  fi
  touch "$venv/ready"
fi

PYTHONPATH="$here/src" "$venv/bin/python" -m set_cues --settings "$here/settings.toml" "$@"
finish $?
