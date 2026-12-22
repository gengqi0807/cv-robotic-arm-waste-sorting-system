#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
姿态记录器 v2 —— 用课程要求的"学习模式"

流程：
  1. 进入学习模式（扭矩关闭，可手动掰动）
  2. 每掰好一个姿态按回车，调用 Arm_Action_Study() 把姿态记到扩展板
  3. 输入 q 退出学习模式（扭矩恢复）
  4. 脚本自动播放刚记录的动作组，边播放边采样读角度
  5. 把每个姿态的 6 个角度保存成 CSV

用法：
    cd /home/HwHiAiUser/RobotArm-a
    . /home/HwHiAiUser/RobotArm-a/ros2_dofbot_ws/setenv.sh
    /root/miniconda3/envs/ros-arm-env/bin/python3 teach_record_v2.py

注意：
  - 进入学习模式后机械臂会因重力下垂，请先托住
  - 播放阶段机械臂会自己动，请清空周围、手拿开
"""
import os
import csv
import time
from Arm_Lib import Arm_Device
from arm_retry import install_arm_write_retry

CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "teach_poses.csv")
SAMPLE_INTERVAL = 0.1
STABLE_NEED = 3
MAX_WAIT = 45


def read6(arm):
    vals = []
    for i in range(1, 7):
        try:
            v = arm.Arm_serial_servo_read(i)
            vals.append(v if v is not None else -1)
        except Exception:
            vals.append(-1)
        time.sleep(0.01)
    return vals


def record_phase(arm):
    print("\n" + "=" * 64)
    print(" 阶段一：学习模式记录")
    print("=" * 64)
    print("\n[注意] 扭矩即将关闭，请先用一只手托住机械臂！")
    input(">>> 准备好后按回车进入学习模式...")

    arm.Arm_Button_Mode(1)
    time.sleep(0.5)
    print("\n已进入学习模式，现在可以手动掰动机械臂")
    print("每摆好一个姿态按回车，脚本会把它记到扩展板；输入 q 结束\n")

    notes = []
    while True:
        try:
            note = input("备注(例: 抓取-近处 / 输入 q 结束)> ").strip()
        except EOFError:
            break
        if note.lower() in ("q", "quit", "exit"):
            break
        try:
            arm.Arm_Action_Study()
        except Exception as e:
            print("  记录失败:", e)
            continue
        notes.append(note or ("姿态%d" % (len(notes) + 1)))
        print("  [OK] 已记录第 %d 组: %s" % (len(notes), notes[-1]))
        if len(notes) >= 20:
            print("  已达上限 20 组，自动结束")
            break

    arm.Arm_Button_Mode(0)
    time.sleep(0.8)
    print("\n已退出学习模式(扭矩恢复)")
    return notes


def replay_phase(arm, notes):
    print("\n" + "=" * 64)
    print(" 阶段二：播放并采样角度")
    print("=" * 64)

    try:
        n = arm.Arm_Read_Action_Num()
    except Exception as e:
        print("读取动作组数量失败:", e)
        n = len(notes)
    print("\n扩展板记录的组数: %s" % n)
    print("你输入的备注数: %d" % len(notes))
    if isinstance(n, int) and n > 0 and len(notes) != n:
        print("[注意] 数量不一致，以扩展板为准，多出的记作 未命名")

    print("\n[注意] 机械臂即将自动播放动作组，请清空周围并把手拿开！")
    input(">>> 准备好后按回车开始播放...")

    arm.Arm_Action_Mode(1)

    captured = []
    prev = None
    stable = 0
    armed = True
    t0 = time.time()
    print("\n开始采样(Ctrl+C 可提前结束)...\n")

    try:
        while time.time() - t0 < MAX_WAIT:
            cur = read6(arm)
            if cur == prev:
                stable += 1
            else:
                stable = 0
                prev = cur
                armed = True
            if armed and stable >= STABLE_NEED:
                captured.append(cur)
                armed = False
                print("  捕获第 %d 个姿态: %s" % (len(captured), cur))
                if isinstance(n, int) and n > 0 and len(captured) >= n:
                    break
            time.sleep(SAMPLE_INTERVAL)
    except KeyboardInterrupt:
        print("\n手动中断采样")

    print("\n采样完成，共捕获 %d 个姿态" % len(captured))
    return captured


def save(notes, captured):
    if not captured:
        print("\n没有捕获到任何姿态")
        return None

    rows = []
    for i, pose in enumerate(captured):
        note = notes[i] if i < len(notes) else ("未命名%d" % (i + 1))
        rows.append([i + 1, note] + list(pose))

    newfile = not os.path.exists(CSV)
    with open(CSV, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if newfile:
            w.writerow(["序号", "备注", "joint1", "joint2", "joint3",
                        "joint4", "joint5", "joint6"])
        w.writerows(rows)

    print("\n" + "=" * 64)
    print(" 采样结果")
    print("=" * 64)
    for r in rows:
        print("  #%-2d %-16s -> %s" % (r[0], r[1], r[2:]))
    print("\n已保存到: %s" % CSV)
    print("把这个文件传回电脑即可。")
    return CSV


def main():
    arm = Arm_Device()
    time.sleep(0.2)
    install_arm_write_retry(arm)

    print("=" * 64)
    print(" 姿态记录器 v2(学习模式)")
    print("=" * 64)
    print("\n当前姿态:", read6(arm))
    print("提示: 1=底座 2=肩 3=肘 4=腕 5=腕转 6=夹爪")

    notes = record_phase(arm)
    if not notes:
        print("\n没有记录任何姿态，退出")
        return

    captured = replay_phase(arm, notes)
    save(notes, captured)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n中断退出")
        try:
            Arm_Device().Arm_Button_Mode(0)
        except Exception:
            pass
