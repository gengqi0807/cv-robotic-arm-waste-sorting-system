# Source from bash. Reuse the known-working ROS interfaces when necessary.
ROBOT_ENV_WS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
conda activate ros-arm-env || return 1
source /opt/ros/humble/setup.bash || return 1
robot_overlay_complete() {
    local root="$1" package
    [ -f "$root/setup.bash" ] || return 1
    for package in dofbot_info dofbot_moveit; do
        [ -f "$root/$package/share/$package/local_setup.bash" ] ||
        [ -f "$root/share/$package/local_setup.bash" ] || return 1
    done
}
ROBOT_ENV_OVERLAY="${ROBOT_ROS_OVERLAY:-}"
if [ -n "$ROBOT_ENV_OVERLAY" ]; then
    robot_overlay_complete "$ROBOT_ENV_OVERLAY" || { echo "Invalid ROBOT_ROS_OVERLAY: $ROBOT_ENV_OVERLAY" >&2; return 1; }
elif robot_overlay_complete "$ROBOT_ENV_WS/install"; then
    ROBOT_ENV_OVERLAY="$ROBOT_ENV_WS/install"
elif robot_overlay_complete /home/HwHiAiUser/RobotArm/ros2_dofbot_ws/install; then
    ROBOT_ENV_OVERLAY=/home/HwHiAiUser/RobotArm/ros2_dofbot_ws/install
    echo "[ROS] RobotArm-a overlay incomplete; using original RobotArm interfaces/server."
else
    echo "[ROS] No complete overlay: build dofbot_info and dofbot_moveit on this robot." >&2
    return 1
fi
source "$ROBOT_ENV_OVERLAY/setup.bash" || return 1
export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}:/usr/lib:/usr/lib/aarch64-linux-gnu:/usr/local/lib"
/usr/bin/python3 -c 'from dofbot_info.srv import Kinemarics; print("[ROS] Kinemarics interface ready")' || {
    echo "[ROS] Interface import failed; use a fresh SSH shell and rebuild the selected overlay on Linux." >&2
    return 1
}
echo "[ROS] overlay: $ROBOT_ENV_OVERLAY"
unset -f robot_overlay_complete
