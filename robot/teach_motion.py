#!/usr/bin/env python3
"""Record hand-positioned DOFBOT waypoints and replay them on request."""

import argparse
from contextlib import redirect_stdout
import io
import json
import math
from pathlib import Path
import sys
import time


JOINT_LIMITS = (180, 180, 180, 180, 270, 180)
POSITION_TOLERANCE = 5

DIAGONAL_IMAGE_DELTA = 45
GRASP_PACKAGE = (Path(__file__).resolve().parent /
                 "ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5")
GUIDE = """按你要做的事，复制一条命令：
  python3 teach_motion.py calibrate-parallel parallel_grasp.json
      两块积木靠得很近时夹歪了。看录像，量夹爪需要往哪边挪几毫米。
  python3 teach_motion.py calibrate-diagonal diagonal_grasp.json
      积木斜着放时夹爪方向不对。摆两次夹爪，让程序记住该往哪边转。
  python3 teach_motion.py record demo.json
      用手摆出一套动作，把每个姿势存下来。
  python3 teach_motion.py play demo.json
      回放存好的动作，输入 play 才会开始移动。
"""


def read_pose(arm):
    pose = []
    for joint, limit in enumerate(JOINT_LIMITS, 1):
        for _ in range(5):
            try:
                angle = arm.Arm_serial_servo_read(joint)
            except OSError:
                angle = None
            if type(angle) in (int, float) and 0 <= angle <= limit:
                pose.append(round(angle))
                time.sleep(0.04)
                break
            time.sleep(0.15)
        else:
            raise RuntimeError(f"无法读取 {joint} 号舵机的有效角度。")
    return pose


def set_learning_mode(arm, enabled):
    mode = int(enabled)
    for attempt in range(1, 4):
        output = io.StringIO()
        try:
            with redirect_stdout(output):
                result = arm.Arm_Button_Mode(mode)
            message = output.getvalue().strip()
            if result is False or any(word in message.lower() for word in ("i2c", "iic", "error", "失败")):
                raise OSError(message or "扩展板返回失败")
            if message:
                print(message)
            time.sleep(0.8)
            return
        except OSError as error:
            last_error = error
            print(f"Arm_Button_Mode({mode}) 第 {attempt}/3 次发送失败。{error}", flush=True)
            if attempt < 3:
                time.sleep(0.3)
    action = "进入" if enabled else "退出"
    raise RuntimeError(f"无法{action}学习模式，请托住机械臂并检查扩展板。{last_error}") from last_error


def capture_pose(arm):
    print("第一步 · 托住手臂。关节一松，手臂可能会往下掉。可以请同伴帮忙按键。")
    if input("托稳了就按回车松开关节，输入 q 结束 > ").strip().lower() == "q":
        return None
    try:
        while True:
            set_learning_mode(arm, True)
            print("第二步 · 已发出松开关节的指令。托住手臂，轻轻试一下。")
            print("能轻松摆动就照上面的样子摆。关节还紧，就输入 r 再松一次，或输入 q 退出。")
            answer = input("摆好后继续扶着，按回车让舵机锁住并记下这个姿势 > ").strip().lower()
            if answer != "r":
                break
    finally:
        print("第三步 · 正在恢复舵机的支撑力。请继续扶住，等关节稳住再松手。")
        set_learning_mode(arm, False)
    if answer == "q":
        return None
    print("正在记下六个关节的角度。")
    return read_pose(arm)


def check_teaching_connection(arm):
    print("\n开始前 · 先停止分拣程序，再托稳机械臂。第一次回车只检查能不能读到各关节的角度。")
    if input("确认已准备好后按回车检查，输入 q 退出 > ").strip().lower() == "q":
        return False
    print("正在恢复舵机的支撑力，读取六个关节的角度。")
    set_learning_mode(arm, False)
    print(f"六轴读值 {read_pose(arm)}。可以开始手动示教。")
    return True


def record(arm, path):
    if path.exists():
        raise FileExistsError(f"{path} 已存在，请为新动作指定另一个文件名。")
    poses = []
    print(f"\n自由学习模式 · 保存到 {path.resolve()}")
    print("先想好要录哪几个姿势。比如准备姿势可以这样摆：夹爪张开，手臂抬高，让夹爪离开桌面和积木。")
    print("每录一个姿势，先托住再按回车松开关节，摆好扶稳后再按一次回车记录。录完输入 q 保存。")
    try:
        while True:
            print(f"\n准备记录第 {len(poses) + 1} 个姿态。")
            pose = capture_pose(arm)
            if pose is None:
                break
            poses.append(pose)
            print(f"已记录第 {len(poses)} 个姿态。1–6 号舵机角度 {pose}")
    except (KeyboardInterrupt, EOFError):
        print("\n结束录制。")
    finally:
        if poses:
            with path.open("x", encoding="utf-8") as output:
                json.dump({"version": 1, "poses": poses}, output, indent=2)
                output.write("\n")
            print(f"录制结束，已保存 {len(poses)} 个姿态到 {path.resolve()}。")
            print(f'回放命令：python3 teach_motion.py play "{path}"')
        else:
            print("录制结束，尚未成功记录姿态，未创建文件。")


def record_diagonal_calibration(arm, path):
    """Learn only the camera-to-wrist direction mapping for diagonal targets."""
    if path.exists():
        raise FileExistsError(f"{path} 已存在，请先备份或指定新文件名。")
    samples = []
    waypoints = (
        ("横着放，摆第一个姿势", (
            "拿一块长方形积木。看校正后的俯视图，把积木摆成长边从左到右，并标出积木中心。",
            "手动把夹爪摆到积木正上方，爪尖朝下，像平时准备抓积木那样张开。",
            "留出能在空中转动夹爪的高度。两根夹指分别悬在两条长边上方，中间对准积木中心。",
        )),
        ("斜着放，摆第二个姿势", (
            "先把积木原地转约 45°。看俯视图，长边像一条从左上到右下的斜线，积木中心留在原处。",
            "等关节松开后托住手臂，让底座、手臂的弯曲程度和夹爪高度都保持上一步的样子。",
            "只转靠近夹爪、能让夹爪在空中转向的那个关节（5 号）。"
            "夹爪继续张开，让两根夹指再次分别对着积木的两条长边。",
        )),
    )
    print(f"\n斜放抓取校准 · 保存到 {path.resolve()}")
    print("只摆两个姿势。先对齐横放的积木，再对齐斜放的积木。夹爪一直留在积木上方。")
    try:
        for index, (name, instructions) in enumerate(waypoints, 1):
            print(f"\n{'=' * 50}\n第 {index}/{len(waypoints)} 个姿势 · {name}")
            for instruction in instructions:
                print(f"  {instruction}")
            print("=" * 50)
            pose = capture_pose(arm)
            if pose is None:
                break
            samples.append(pose)
            print(f"已记录「{name}」。1–6 号舵机角度 {pose}")
    except (KeyboardInterrupt, EOFError):
        print("\n中止校准。")

    if len(samples) != 2:
        raise RuntimeError("斜放校准需要完整记录水平基准和右下斜45°两个点，没有生成校准文件。")
    print("\n两个姿势都记下了。正在检查手臂是否保持在原处、夹爪是否转了约 45°。")
    wrist_delta = samples[1][4] - samples[0][4]
    if any(abs(a-b) > 5 for a, b in zip(samples[0][:4], samples[1][:4])):
        raise ValueError("两次摆位的前四轴变化超过5°，请保持相同的高位姿态。")
    if not 30 <= abs(wrist_delta) <= 60:
        raise ValueError("两个点的5号腕转舵机角度差应约为45°（允许30°–60°）。")
    data = {
        "version": 1,
        "reference_wrist_deg": samples[0][4],
        "diagonal_wrist_deg": samples[1][4],
        "image_delta_deg": DIAGONAL_IMAGE_DELTA,
        "servo_sign": 1 if wrist_delta > 0 else -1,
    }
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, indent=2)
        output.write("\n")
    print(f"斜放校准完成，角度差 {wrist_delta:+d}°，已保存到 {path.resolve()}。")
    print("将文件以 diagonal_grasp.json 放在 grasp_planner.py 同目录，重启分拣程序后复测。")


def load_poses(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("动作文件版本无效。")
    poses = data.get("poses")
    if not isinstance(poses, list) or not poses:
        raise ValueError("动作文件没有示教点。")
    for index, pose in enumerate(poses, 1):
        if (not isinstance(pose, list) or len(pose) != len(JOINT_LIMITS)
                or any(type(angle) is not int or not 0 <= angle <= limit
                       for angle, limit in zip(pose, JOINT_LIMITS))):
            raise ValueError(f"第 {index} 个示教点包含无效舵机角度。")
    return poses


def record_parallel_calibration(path):
    """Record the measured translation needed after a 90-degree wrist turn."""
    if path.exists():
        raise FileExistsError(f"{path} 已存在，请先备份或指定新文件名。")
    sys.path.insert(0, str(GRASP_PACKAGE))
    from grasp_planner import MAX_COMPACT_OFFSET_MM, compact_offsets

    print(
        "\n紧凑并排抓取 · 量旋转后夹爪要往哪边挪\n"
        f"终端只收你量出的数字。结果会保存到 {path.resolve()}。\n"
        "\n第 1/3 步 · 看原来的抓取\n"
        "  用已有的无补偿分拣流程观察一次。两块同高度的积木左右靠着放，"
        "摆在平时容易夹歪的位置，从上方录下那次抓取。\n"
        "  回看夹爪已经转过 90°、降到积木侧面、两指即将合拢的那一帧。\n"
        "\n第 2/3 步 · 在这一帧找两个点\n"
        "  点 A 是积木上你想夹住的位置，通常是积木中心。\n"
        "  点 B 是两根夹指内侧之间的正中间，也就是现在实际要夹的位置。\n"
        "  把两个点都投到桌面上，用桌面的刻度量。"
        "如果夹指碰到了邻块或桌面，先检查夹指有没有空间和下降高度。\n"
        "\n第 3/3 步 · 填从 B 挪到 A 的距离\n"
        "  想象站在机械臂底座后面，面对点 A。先写左右，再写前后，中间加一个空格。\n"
        "  右边写正数，左边写负数。离底座远写正数，靠近底座写负数。\n"
        "  比如夹爪要往右挪 4 毫米，再朝底座挪 2 毫米，就输入 4 -2。"
        "两点重合就填 0 0。\n"
        "  看那次抓取的 [抓取方向] 日志。按日志中的实际转角填写 ±45° 或 ±90°；未测方向跳过。"
        "例如 wrist=89 -> 179 填在 +90°。\n"
        f"  每个数字最多填到 ±{MAX_COMPACT_OFFSET_MM} 毫米，没测的方向直接按回车跳过。\n"
    )
    offsets = {}
    for turn in (-90, -45, 45, 90):
        answer = input(f"{turn:+d}° 这次该挪多少？填「左右毫米数 前后毫米数」，没测就按回车 > ").strip()
        if answer:
            offsets[str(turn)] = [float(value) for value in answer.split()]
    data = {"version": 1, "offsets_mm": offsets}
    compact_offsets(data)
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, indent=2)
        output.write("\n")
    print(f"并排校准完成，已保存到 {path.resolve()}。")
    print("将文件以 parallel_grasp.json 放在 grasp_planner.py 同目录，重启分拣程序。"
          "先在原位置复测，再换一个位置验证。")


def play(arm, poses):
    print("\n动作回放模式 · 请先停止分拣程序。")
    current = read_pose(arm)
    print(f"当前姿态 {current}，第一个示教点 {poses[0]}，共 {len(poses)} 个点。")
    print("机械臂会从当前位置依次移动到示教点。确认各段路径畅通并把手移开。")
    if input("输入 play 确认回放 > ").strip() != "play":
        print("已取消回放。")
        return
    for index, target in enumerate(poses, 1):
        distance = max(abs(angle - goal) for angle, goal in zip(current, target))
        duration_ms = max(1200, math.ceil(distance * 1000 / 25))
        arm.Arm_serial_servo_write6_array(target, duration_ms)
        time.sleep(duration_ms / 1000 + 0.25)
        current = read_pose(arm)
        if any(abs(angle - goal) > POSITION_TOLERANCE for angle, goal in zip(current, target)):
            raise RuntimeError(f"第 {index} 个示教点未确认到位。目标 {target}，反馈 {current}。")
        print(f"已到第 {index} 个示教点 {current}")
    print(f"回放结束，共到达 {len(poses)} 个示教点。")


def main():
    parser = argparse.ArgumentParser(description="手动示教并回放机械臂关节姿态。",
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=GUIDE)
    parser.add_argument("mode", choices=("record", "play", "calibrate-diagonal", "calibrate-parallel"),
                        help="自由录制、回放、斜放腕转校准或并排抓取偏移校准")
    parser.add_argument("file", type=Path, help="动作或校准 JSON 文件")
    if len(sys.argv) == 1:
        parser.print_help()
        return 0
    args = parser.parse_args()
    try:
        if args.mode == "calibrate-parallel":
            record_parallel_calibration(args.file)
            return 0
        poses = load_poses(args.file) if args.mode == "play" else None
        from Arm_Lib import Arm_Device
        from arm_retry import install_arm_write_retry

        arm = install_arm_write_retry(Arm_Device())
        if poses is None:
            if not check_teaching_connection(arm):
                print("已取消示教。")
                return 0
            if args.mode == "calibrate-diagonal":
                record_diagonal_calibration(arm, args.file)
            else:
                record(arm, args.file)
        else:
            play(arm, poses)
    except (KeyboardInterrupt, EOFError):
        message = "回放已终止，已下发的当前动作可能仍在执行。" if args.mode == "play" else "校准或录制已中止。"
        print(f"\n{message}", file=sys.stderr)
        return 130
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        print(f"示教失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
