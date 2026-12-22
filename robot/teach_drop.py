#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
只重测四个桶的投放位置（drop_red / drop_blue / drop_green / drop_yellow）

做法和 teach_garbage.py 一样：
    进学习模式(松扭矩) -> 用手掰 -> 回车 -> 退出学习模式(扭矩锁住) -> 等稳 -> 读角度

结果会：
  1. 更新到 garbage_poses.json（保留原有其它示教点，只覆盖这 4 个）
  2. 打印出可以直接填进 garbage_grap.py 的 target_joints

用法：
    cd /home/HwHiAiUser/RobotArm-a
    . /home/HwHiAiUser/RobotArm-a/ros2_dofbot_ws/setenv.sh
    /root/miniconda3/envs/ros-arm-env/bin/python3 teach_drop.py
"""
import json
import os
import time
from Arm_Lib import Arm_Device
from arm_retry import install_arm_write_retry

POSES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "garbage_poses.json")

DROPS = [
    ("drop_red",    "红桶正上方：爪子朝下，离桶口约 10cm"),
    ("drop_blue",   "蓝桶正上方"),
    ("drop_green",  "绿桶正上方"),
    ("drop_yellow", "黄桶正上方"),
]

arm = Arm_Device()
time.sleep(0.2)
install_arm_write_retry(arm)
poses = {}


def ping(i):
    try:
        arm.Arm_ping_servo(i)
        time.sleep(0.06)
    except Exception:
        pass


def enter_learn(retry=5):
    for k in range(retry):
        try:
            arm.Arm_Button_Mode(1)
            time.sleep(0.8)
            return True
        except Exception as e:
            print("    [重试 %d] 进学习模式报错: %s" % (k + 1, e))
            time.sleep(0.6)
    return False


def exit_learn(retry=8, wait=1.0):
    for k in range(retry):
        try:
            arm.Arm_Button_Mode(0)
        except Exception as e:
            print("    [重试 %d] 退出学习模式报错: %s" % (k + 1, e))
            time.sleep(0.8)
            continue
        time.sleep(wait)
        ping(1)
        try:
            if arm.Arm_serial_servo_read(1) is not None:
                return True
        except Exception:
            pass
        print("    [重试 %d] 还没退出学习模式，再试" % (k + 1))
        time.sleep(0.8)
    return False


def read_joints(retry=12, gap=0.18):
    angles = []
    for i in range(1, 7):
        a = None
        for k in range(retry):
            try:
                a = arm.Arm_serial_servo_read(i)
            except Exception:
                a = None
            if a is not None:
                break
            ping(i)
            time.sleep(gap)
        if a is None:
            exit_learn(retry=3)
            raise RuntimeError("舵机 %d 读不到角度（I2C 不稳，断电重启扩展板再试）" % i)
        limit = 270 if i == 5 else 180
        if not (0 <= a <= limit):
            raise RuntimeError("%d 号舵机角度 %s 超出 0~%d" % (i, a, limit))
        angles.append(int(a))
        time.sleep(0.03)
    return angles


def teach(name, desc):
    print("\n" + "-" * 60)
    print("【%s】" % name)
    print("  %s" % desc)
    if not enter_learn():
        raise RuntimeError("无法进入学习模式")
    input("  掰好后扶稳，按回车记录... ")
    if not exit_learn():
        raise RuntimeError("无法退出学习模式，断电重启扩展板再试")
    angles = read_joints()
    poses[name] = angles
    print("  已记录 %s = %s" % (name, angles))
    return angles


def main():
    print("=" * 60)
    print(" 只重测四个桶的投放位置")
    print("=" * 60)

    # 自检
    if not exit_learn(retry=4):
        raise RuntimeError("自检失败：退不出学习模式")
    print("\n六轴读值: %s" % read_joints())
    print("通信正常，开始示教。\n")

    # 先读已有的 garbage_poses.json（保留其它点）
    if os.path.exists(POSES_FILE):
        try:
            with open(POSES_FILE, encoding="utf-8") as f:
                poses.update(json.load(f))
            print("已加载现有示教点 %d 个（其它点会保留）" % len(poses))
        except Exception as e:
            print("读取现有 json 失败（会新建）:", e)

    for name, desc in DROPS:
        teach(name, desc)
        # 每记一个就存一次
        with open(POSES_FILE, "w", encoding="utf-8") as f:
            json.dump(poses, f, ensure_ascii=False, indent=2)

    exit_learn(retry=3)

    print("\n" + "=" * 60)
    print(" 完成！下面是可直接填进 garbage_grap.py 的值")
    print("=" * 60)
    for name, _ in DROPS:
        a = poses[name]
        print("  %-12s -> [%d, %d, %d, %d, %d]" % (name, a[0], a[1], a[2], a[3], a[4]))

    print("\n已更新: %s" % POSES_FILE)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n中断")
        try:
            arm.Arm_Button_Mode(0)
        except Exception:
            pass
    except Exception as e:
        print("\n出错:", e)
        try:
            arm.Arm_Button_Mode(0)
        except Exception:
            pass
