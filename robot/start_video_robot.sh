#!/usr/bin/env bash
# Use the latest RobotArm-a source, not a previously installed main.py.
set -e
ROBOT_RUN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROBOT_RUN_ROOT/ros2_dofbot_ws"
# Non-interactive bash may not inherit the conda shell function.
if ! command -v conda >/dev/null 2>&1; then
    source /root/miniconda3/etc/profile.d/conda.sh
elif ! declare -F conda >/dev/null; then
    source "$(conda info --base)/etc/profile.d/conda.sh"
fi
ROBOT_RUN_BRIDGE_URL="${ROBOT_BRIDGE_URL:?Missing PC bridge URL}"
source ./setenv.sh
# Keep the PC selected by the launcher even if an old ROS hook exports a URL.
export ROBOT_BRIDGE_URL="$ROBOT_RUN_BRIDGE_URL"
export ROBOT_BRIDGE_LOCAL=0
export ROBOT_VIDEO_MODE=webrtc
echo "本次连接电脑：${ROBOT_BRIDGE_URL:?Missing PC bridge URL}"
ROBOT_RUN_SITE="${CONDA_PREFIX:?Activate ros-arm-env first}/lib/python3.10/site-packages"
for ROBOT_RUN_EGG in "$ROBOT_RUN_SITE"/*.egg; do
    [ ! -e "$ROBOT_RUN_EGG" ] || export PYTHONPATH="$ROBOT_RUN_EGG:${PYTHONPATH:-}"
done
export PYTHONPATH="$ROBOT_RUN_SITE:$ROBOT_RUN_ROOT:${PYTHONPATH:-}"
# Load the retained token exactly as main.py does; never print it.
ROBOT_RUN_PACKAGE="$ROBOT_RUN_ROOT/ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5"
export PYTHONPATH="$ROBOT_RUN_PACKAGE:$PYTHONPATH"
export ROBOT_SPEECH_SERVER="$ROBOT_RUN_ROOT/speech_recognition/server.py"
mkdir -p "$ROBOT_RUN_ROOT/runtime"
/usr/bin/python3 -u -c 'from robot_bridge import load_bridge_env; load_bridge_env(); import runpy,os; runpy.run_path(os.environ["ROBOT_SPEECH_SERVER"],run_name="__main__")' > "$ROBOT_RUN_ROOT/runtime/speech.log" 2>&1 &
ROBOT_RUN_SPEECH_PID=$!
trap 'kill "$ROBOT_RUN_SPEECH_PID" 2>/dev/null || true' EXIT
/usr/bin/python3 -u src/dofbot_garbage_yolov5/dofbot_garbage_yolov5/main.py
