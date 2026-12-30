#!/bin/bash
# Double-click to put back the cues from before the last run.
exec "$(cd "$(dirname "$0")" && pwd)/Run Set Cues.command" undo "$@"
