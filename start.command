#!/bin/bash
# Double-click to start the chat and open it; if it already runs, it is just opened.
cd "$(dirname "$0")" || exit 1
exec python3 server.py --open
