#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
实时调姿 + 实时看画面（不用 Jupyter）

原理：
    每轮循环 = 抓一帧 -> 画关节角 -> 显示 -> 读键盘
    按键改变 joints 数组 -> 发给机械臂 -> 摄像头跟着动 -> 下一帧就是新画面

按键：
    a / d     joint1  -1 / +1   （底座左右）
    s / w     joint2  -1 / +1   （肩 上下）
    f / r     joint3  -1 / +1   （肘）
    g / t     joint4  -1 / +1   （腕）
    h / y     joint5  -1 / +1   （腕转）
    A / D     等大写键 = 一次 ±5 度（快速调）
    空格      打印当前六个角度（抄下来用）
    q / ESC   退出

用法：
    先关掉 Jupyter 的 camera.ipynb（否则摄像头被占用）
    cd /home/HwHiAiUser/RobotArm-a
    . /home/HwHiAiUser/RobotArm-a/ros2_dofbot_ws/setenv.sh
    /root/miniconda3/envs/ros-arm-env/bin/python3 live_adjust.py
"""
import time
import cv2
import numpy as np
from Arm_Lib import Arm_Device
from arm_retry import install_arm_write_retry

# 关节限位（课程：除 5 号 90~270，其余 0~180）
LIMITS = [(0, 180), (0, 180), (0, 180), (0, 180), (90, 270), (0, 180)]
NAMES = ["joint1", "joint2", "joint3", "joint4", "joint5", "gripper"]

arm = Arm_Device()
time.sleep(0.2)
install_arm_write_retry(arm)

# 起始姿态：和 camera.ipynb 一样 [89,125,0,0,90,0]
joints = [89, 125, 0, 0, 90, 0]


def clamp(i, v):
    lo, hi = LIMITS[i]
    return max(lo, min(hi, v))


def apply():
    arm.Arm_serial_servo_write6_array(joints, 600)
    time.sleep(0.35)


def key_to_change(k):
    """返回 (关节下标, 增量)，没有匹配返回 None"""
    table = {
        ord('a'): (0, -1), ord('d'): (0, +1),
        ord('s'): (1, -1), ord('w'): (1, +1),
        ord('f'): (2, -1), ord('r'): (2, +1),
        ord('g'): (3, -1), ord('t'): (3, +1),
        ord('h'): (4, -1), ord('y'): (4, +1),
        ord('z'): (5, -5), ord('x'): (5, +5),   # 夹爪：z=张开一点  x=夹紧一点
        ord('A'): (0, -5), ord('D'): (0, +5),
        ord('S'): (1, -5), ord('W'): (1, +5),
        ord('F'): (2, -5), ord('R'): (2, +5),
        ord('G'): (3, -5), ord('T'): (3, +5),
        ord('H'): (4, -5), ord('Y'): (4, +5),
        ord('Z'): (5, -20), ord('X'): (5, +20),  # 夹爪快调：一次 ±20 度
    }
    return table.get(k)


def main():
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("[错误] 摄像头打不开。先在 Jupyter 里点 Exit 释放 /dev/video0")
        return

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    print("=" * 60)
    print(" 实时调姿")
    print("=" * 60)
    print(" a/d=joint1  s/w=joint2  f/r=joint3  g/t=joint4  h/y=joint5")
    print(" z/x=夹爪(张开/夹紧, 每次5度)   Z/X=夹爪快调(每次20度)")
    print(" 大写 = 一次 5 度（快调）；小写 = 1 度（微调）")
    print(" ── 快速操作 ──")
    print("   i = 直接输角度（终端输入 90,120,,,90,30 ；留空=不改）")
    print("   空格 = 打印当前角度（含夹爪）")
    print("   p = 打印可直接复制的姿态列表")
    print("   q = 退出")
    print()
    print(" 夹爪参考:  30=完全张开   60=半开   130=完全闭合")
    print()

    apply()

    while True:
        ok, frame = cap.read()
        if not ok:
            print("[错误] 读帧失败")
            break

        frame = cv2.resize(frame, (640, 480))

        # 顶部：当前关节角（含夹爪）
        line1 = "j1=%3d  j2=%3d  j3=%3d  j4=%3d  j5=%3d  grip=%3d" % (
            joints[0], joints[1], joints[2], joints[3], joints[4], joints[5])
        cv2.rectangle(frame, (0, 0), (640, 62), (0, 0, 0), -1)
        cv2.putText(frame, line1, (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (0, 255, 0), 2)
        cv2.putText(frame, "a/d j1  s/w j2  f/r j3  g/t j4  h/y j5  z/x grip  |  q=quit",
                    (8, 52), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (200, 200, 200), 1)

        cv2.imshow("live_adjust", frame)
        k = cv2.waitKey(1) & 0xFF

        if k in (ord('q'), 27):
            break
        if k == ord(' '):
            print("当前: [%d, %d, %d, %d, %d, %d]" % tuple(joints), flush=True)
            continue

        # ---------- 直接输角度（按 i 或大写 I）----------
        # 比一点点按键快得多：在终端里输入 "j1,j2,j3,j4,j5,grip"，回车生效。
        # 某个位置留空表示"不改"，例如 "90,,,0" 只改 j1 和 j4。
        if k in (ord('i'), ord('I')):
            print("", flush=True)
            print("=" * 62, flush=True)
            print("  当前: [%d, %d, %d, %d, %d, %d]" % tuple(joints), flush=True)
            print("  输入顺序: j1,j2,j3,j4,j5,夹爪   留空=不改", flush=True)
            print("  例: 89,125,0,0,90,30   或   90,,,,,30", flush=True)
            print("  >>> 请切到这个终端窗口输入，输完按回车 <<<", flush=True)
            print("=" * 62, flush=True)
            try:
                s = input("角度 > ").strip()
            except (EOFError, KeyboardInterrupt):
                print("  (取消)", flush=True)
                s = ""
            if s:
                s = s.replace("，", ",").replace(" ", ",")
                parts = [p.strip() for p in s.split(",")]
                changed = []
                for idx2, p in enumerate(parts[:6]):
                    if not p:
                        continue
                    try:
                        v = int(float(p))
                    except ValueError:
                        print("  [跳过] %r 不是数字" % p, flush=True)
                        continue
                    nv = clamp(idx2, v)
                    if nv != joints[idx2]:
                        joints[idx2] = nv
                        changed.append("%s=%d" % (NAMES[idx2], nv))
                if changed:
                    apply()
                    print("  已设置: " + ", ".join(changed), flush=True)
                else:
                    print("  (没有变化)", flush=True)
            continue

        # ---------- 打印可复制的姿态（按 p 或大写 P）----------
        if k in (ord('p'), ord('P')):
            print("", flush=True)
            print("可复制的姿态:", flush=True)
            print("  [%d, %d, %d, %d, %d, %d]" % tuple(joints), flush=True)
            continue

        ch = key_to_change(k)
        if ch is not None:
            idx, delta = ch
            newv = clamp(idx, joints[idx] + delta)
            if newv != joints[idx]:
                joints[idx] = newv
                apply()
                print("  %s = %d" % (NAMES[idx], newv), flush=True)

    cap.release()
    cv2.destroyAllWindows()
    print("\n退出。最终姿态: [%d, %d, %d, %d, %d, %d]" % tuple(joints), flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n中断")
