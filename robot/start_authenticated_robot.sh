#!/usr/bin/env bash
set -e
ROBOT_AUTH_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The PC owns the business API and database. Never start MySQL/API on the robot.
ROBOT_AUTH_PEER="${SSH_CONNECTION:-${SSH_CLIENT:-}}"
ROBOT_AUTH_PC="${1:-${ROBOT_AUTH_PEER%% *}}"
if [ -z "$ROBOT_AUTH_PC" ]; then
    echo '请通过 SSH 启动，或执行 bash start_system.sh --pc-ip <电脑IP>' >&2
    exit 1
fi
export ROBOT_BRIDGE_URL="http://${ROBOT_AUTH_PC}:5000"
exec bash "$ROBOT_AUTH_ROOT/start_video_robot.sh"
