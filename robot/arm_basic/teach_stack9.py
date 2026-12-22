#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
叠罗汉 9 点示教（快速版）

只学 9 个位置：
    ready          高处准备位（高于所有木块，不挡视线）
    pick_yellow    抓取：黄色（右前）
    pick_red       抓取：红色（左前）
    pick_green     抓取：绿色（右后）
    pick_blue      抓取：蓝色（左后）
    place_layer1   放置：第 1 层（贴桌面）
    place_layer2   放置：第 2 层
    place_layer3   放置：第 3 层
    place_layer4   放置：第 4 层（最顶）

_above（上方过渡点）不单独学，自动由主点 j3 减 ABOVE_OFFSET 生成。
这样 9 个点就能凑出 stack_runner.py 需要的 17 个点。

用法（板子上）：
    cd /home/HwHiAiUser/RobotArm-a/arm_basic
    /usr/bin/python3 teach_stack9.py
"""
import json
import time

from Arm_Lib import Arm_Device
from arm_retry import install_arm_write_retry

POSES_FILE = "stack_poses.json"
ABOVE_OFFSET = 12          # 过渡点比主点抬高 12 度（j3 越小越高）

TEACH_ORDER = [
    ("ready",        "高处准备位：高于所有木块，不挡摄像头视线"),
    ("pick_yellow",  "抓取：黄色（右前）"),
    ("pick_red",     "抓取：红色（左前）"),
    ("pick_green",   "抓取：绿色（右后）"),
    ("pick_blue",    "抓取：蓝色（左后）"),
    ("place_layer1", "放置：第 1 层（积木贴桌面）"),
    ("place_layer2", "放置：第 2 层（放到第 1 块上面）"),
    ("place_layer3", "放置：第 3 层（放到第 2 块上面）"),
    ("place_layer4", "放置：第 4 层（放到第 3 块上面，最顶）"),
]

Arm = Arm_Device()
time.sleep(0.3)
install_arm_write_retry(Arm)


def read5():
    vals = []
    for i in range(1, 6):
        a = Arm.Arm_serial_servo_read(i)
        if a is None:
            Arm.Arm_Button_Mode(0)
            raise RuntimeError(
                "舵机 %d 读不到。检查：① 是否还在学习模式 ② 扩展板电源/蓝灯 "
                "③ 排线 ④ 串口是否被其它程序占用" % i)
        vals.append(int(a))
        time.sleep(0.03)
    return vals


def teach(name, desc):
    Arm.Arm_Button_Mode(1)          # 松扭矩，可以手掰
    print()
    print("=" * 64)
    print("  [%s]" % name)
    print("  %s" % desc)
    print("=" * 64)
    input("  把机械臂掰到该位置，扶稳后按回车记录：")
    Arm.Arm_Button_Mode(0)          # 恢复扭矩，保持住姿势
    time.sleep(0.8)
    angles = read5()
    print("  已记录 %s = %s" % (name, angles))
    return angles


def main():
    print("=" * 64)
    print("  叠罗汉 9 点示教")
    print("  每个点：进学习模式 → 手掰 → 回车 → 自动读角度")
    print("  共 9 个点，大约 5~10 分钟")
    print("=" * 64)

    Arm.Arm_Button_Mode(0)
    time.sleep(0.5)
    probe = [Arm.Arm_serial_servo_read(i) for i in range(1, 7)]
    print("六轴读值：", probe)
    if any(v is None for v in probe):
        raise SystemExit("有舵机读不到，先排查：学习模式/排线/电源/串口占用")
    print("通信正常，开始示教。")

    poses = {}
    for name, desc in TEACH_ORDER:
        poses[name] = teach(name, desc)

    # 自动生成 _above：主点 j3 减 ABOVE_OFFSET（抬高）
    for name in list(poses.keys()):
        if name == "ready":
            continue
        base = poses[name]
        above = list(base)
        above[2] = max(0, base[2] - ABOVE_OFFSET)
        poses[name + "_above"] = above
        print("  自动生成 %s_above = %s" % (name, above))

    with open(POSES_FILE, "w", encoding="utf-8") as f:
        json.dump(poses, f, ensure_ascii=False, indent=2)

    print()
    print("=" * 64)
    print("  已保存 %d 个点到 %s" % (len(poses), POSES_FILE))
    print("=" * 64)
    for k, v in poses.items():
        print("  %-24s %s" % (k, v))

    # 校验：stack_runner.py 需要的 17 个点齐不齐
    need = ["ready"]
    for c in ["red", "blue", "green", "yellow"]:
        need += ["pick_%s_above" % c, "pick_%s" % c]
    for n in range(1, 5):
        need += ["place_layer%d_above" % n, "place_layer%d" % n]
    missing = [n for n in need if n not in poses]
    print()
    if missing:
        print("!! 缺少：", "、".join(missing))
    else:
        print("校验通过：17 个点齐全，可以直接跑叠罗汉。")


if __name__ == "__main__":
    main()
