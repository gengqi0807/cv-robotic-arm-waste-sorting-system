#!/usr/bin/env bash
# Robot client only; business API and database run on the PC.
set -e
ROBOT_SYSTEM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec /usr/bin/python3 -u "$ROBOT_SYSTEM_ROOT/tools/start_system.py" "$@"
