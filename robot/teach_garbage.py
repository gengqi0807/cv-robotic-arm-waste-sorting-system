#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抓取姿态示教记录器 v3（带 I2C 容错）

核心顺序（参考 叠罗汉/积木搬运工 的 teach()）：
    进学习模式(松扭矩) -> 用手掰 -> 回车 -> 退出学习模式(扭矩锁住姿势)
    -> 等 1 秒稳 -> 读角度记录

v3 相比之前加了：
  1. Arm_Button_Mode 进出学习模式都带重试（4 号舵机 I2C 不稳定时会报错）
  2. 退出学习模式后验证"真的退出了"（能读到角度才算成功）
  3. 读角度失败时先 ping 唤醒再读（实测 ping 能让 I2C 总线恢复）

用法（终端）：
    cd /home/HwHiAiUser/RobotArm-a
    . /home/HwHiAiUser/RobotArm-a/ros2_dofbot_ws/setenv.sh
    /root/miniconda3/envs/ros-arm-env/bin/python3 teach_garbage.py

用法（Jupyter）：
    %run teach_garbage.py
"""
import json
import math
import os
import time
from Arm_Lib import Arm_Device
from arm_retry import install_arm_write_retry

Arm = Arm_Device()
time.sleep(0.2)
install_arm_write_retry(Arm)

POSES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "garbage_poses.json")
poses = {}

TASKS = [
    ("ready",       "高位准备位：爪子朝下，离桌面 10~15cm，能俯视整个工作区"),
    ("pick_near",   "抓取-近处：积木放在画面【下部】时，能夹住它的姿态"),
    ("pick_mid",    "抓取-中间：积木放在画面【中间】时能夹住它的姿态"),
    ("pick_far",    "抓取-远处：积木放在画面【上部】时能夹住它的姿态"),
    ("pick_left",   "抓取-左侧：积木放在画面【左侧】时能夹住它的姿态"),
    ("pick_right",  "抓取-右侧：积木放在画面【右侧】时能夹住它的姿态"),
    ("drop_red",    "投放-红桶：红桶正上方，爪子朝下，离桶口约 10cm"),
    ("drop_blue",   "投放-蓝桶：蓝桶正上方"),
    ("drop_green",  "投放-绿桶：绿桶正上方"),
    ("drop_yellow", "投放-黄桶：黄桶正上方"),
]


def ping(i):
    """轻量唤醒：ping 一下该舵机，复位 I2C 状态。失败不抛异常。"""
    try:
        Arm.Arm_ping_servo(i)
        time.sleep(0.06)
    except Exception:
        pass


def enter_learn(retry=5):
    """进入学习模式，带重试。"""
    for k in range(retry):
        try:
            Arm.Arm_Button_Mode(1)
            time.sleep(0.8)
            return True
        except Exception as e:
            print("    [重试 %d] 进学习模式报错: %s" % (k + 1, e))
            time.sleep(0.6)
    return False


def exit_learn(retry=8, wait=1.0):
    """退出学习模式，带重试 + 验证（能读到角度才算真的退出）。"""
    for k in range(retry):
        try:
            Arm.Arm_Button_Mode(0)
        except Exception as e:
            print("    [重试 %d] 退出学习模式报错: %s" % (k + 1, e))
            time.sleep(0.8)
            continue
        time.sleep(wait)
        # 验证：ping 后能读到 1 号，说明串口恢复了
        ping(1)
        try:
            if Arm.Arm_serial_servo_read(1) is not None:
                return True
        except Exception:
            pass
        print("    [重试 %d] 还没退出学习模式，再试一次" % (k + 1))
        time.sleep(0.8)
    return False


def read_joints(retry=12, gap=0.18):
    """读 1~6 号角度；失败时先 ping 唤醒再读。"""
    angles = []
    for i in range(1, 7):
        a = None
        for k in range(retry):
            try:
                a = Arm.Arm_serial_servo_read(i)
            except Exception:
                a = None
            if a is not None:
                break
            ping(i)
            time.sleep(gap)
        if a is None:
            probe = []
            for j in range(1, 7):
                try:
                    probe.append(Arm.Arm_serial_servo_read(j))
                except Exception:
                    probe.append("ERR")
            try:
                exit_learn(retry=3)
            except Exception:
                pass
            raise RuntimeError(
                "舵机 %d 读不到角度（本次读到: %s）。\n"
                "  可能原因：\n"
                "    ① 还停在学习模式（已尝试退出）\n"
                "    ② %d 号舵机排线接触不良（I2C error 常见原因）\n"
                "    ③ 扩展板电源不稳" % (i, probe, i))
        limit = 270 if i == 5 else 180
        if not (0 <= a <= limit):
            raise RuntimeError("%d 号舵机角度 %s 超出 0~%d" % (i, a, limit))
        angles.append(int(a))
        time.sleep(0.03)
    return angles


def teach(name, desc):
    print("\n" + "-" * 62)
    print("【%s】" % name)
    print("  %s" % desc)

    if not enter_learn():
        raise RuntimeError("无法进入学习模式，检查扩展板电源/连接")

    input("  掰好后扶稳，按回车记录... ")

    if not exit_learn():
        raise RuntimeError("无法退出学习模式（I2C 一直报错），检查 4 号排线/断电重启扩展板")

    angles = read_joints()
    poses[name] = angles
    print("  已记录 %s = %s" % (name, angles))

    # 每记一个就存一次，防止中途出错全丢
    with open(POSES_FILE, "w", encoding="utf-8") as f:
        json.dump(poses, f, ensure_ascii=False, indent=2)
    return angles


def main():
    print("=" * 62)
    print(" 抓取姿态示教记录器 v3")
    print("=" * 62)

    # 自检
    if not exit_learn(retry=4):
        raise RuntimeError("自检失败：无法退出学习模式")
    print("\n六轴读值: %s" % read_joints())
    print("通信正常，开始示教。\n")
    print("提示：每次会先松扭矩，请用手扶住机械臂再掰；掰好按回车。")
    print("每记录一个点会自动保存一次，中途出错不会全丢。")

    for name, desc in TASKS:
        teach(name, desc)

    exit_learn(retry=3)

    print("\n" + "=" * 62)
    print(" 全部记录完成，共 %d 个姿态" % len(poses))
    print("=" * 62)
    print("\n%-12s %-5s %-5s %-5s %-5s %-5s %-5s" %
          ("名称", "j1", "j2", "j3", "j4", "j5", "j6"))
    for name, _ in TASKS:
        if name in poses:
            a = poses[name]
            print("%-12s %-5d %-5d %-5d %-5d %-5d %-5d" %
                  (name, a[0], a[1], a[2], a[3], a[4], a[5]))

    print("\n已保存到: %s" % POSES_FILE)
    print("把这个 json 文件传回电脑即可。")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n中断退出")
        try:
            Arm.Arm_Button_Mode(0)
        except Exception:
            pass
        if poses:
            with open(POSES_FILE, "w", encoding="utf-8") as f:
                json.dump(poses, f, ensure_ascii=False, indent=2)
            print("已保存已记录的 %d 个姿态到 %s" % (len(poses), POSES_FILE))
    except Exception as e:
        print("\n出错:", e)
        try:
            Arm.Arm_Button_Mode(0)
        except Exception:
            pass
        if poses:
            with open(POSES_FILE, "w", encoding="utf-8") as f:
                json.dump(poses, f, ensure_ascii=False, indent=2)
            print("已保存已记录的 %d 个姿态到 %s" % (len(poses), POSES_FILE))
