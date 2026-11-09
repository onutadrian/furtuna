#!/bin/zsh
cd "$(dirname "$0")" || exit 1
/usr/bin/python3 -B tools/editor/server.py --open
