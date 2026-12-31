#!/bin/sh
set -eu
exec /usr/bin/python3 -B -X utf8 /opt/route-all-pcb/harbor/verifier/verifier_entry.py "$@"
