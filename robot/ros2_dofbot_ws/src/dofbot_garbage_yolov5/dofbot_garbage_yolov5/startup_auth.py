"""Startup face-observation pose; no ROS/OpenCV imports or automatic grab."""
import json
import math
from pathlib import Path
import time


def face_pose():
    root = Path(__file__).resolve().parents[4]
    path = root / 'arm_basic' / 'stack_poses.json'
    pose = json.loads(path.read_text(encoding='utf-8-sig'))['ready']
    if not isinstance(pose, list) or len(pose) not in (5, 6):
        raise ValueError('stack_poses.json 的 ready 必须包含 5 或 6 个关节角度。')
    # ready has five joints: keep the existing gripper position during login.
    for i, angle in enumerate(pose):
        if type(angle) not in (int, float) or not math.isfinite(angle) or not 0 <= angle <= (270 if i == 4 else 180):
            raise ValueError('ready 中存在超出舵机范围的角度。')
    return pose


def move_verified(arm, pose, duration=2500, sleep=time.sleep, clock=time.monotonic):
    """Never accept SDK return values as proof: confirm feedback before proceeding."""
    actual = []
    for attempt in range(2):
        print('[认证观察位] target=%s, time=%dms%s' % (pose, duration, '' if attempt == 0 else ' (重试)'), flush=True)
        for sid, angle in enumerate(pose, 1):
            arm.Arm_serial_servo_write(sid, int(round(angle)), duration)
            sleep(0.04)
        sleep(duration / 1000.0 + 0.3)
        deadline = clock() + 3
        stable = 0
        while clock() < deadline:
            actual = []
            for sid in range(1, len(pose) + 1):
                actual.append(arm.Arm_serial_servo_read(sid))
                sleep(0.03)
            valid = all(type(a) in (int, float) and math.isfinite(a) and abs(a - target) <= 5
                        for a, target in zip(actual, pose))
            stable = stable + 1 if valid else 0
            if stable >= 2:
                print('[认证观察位已到位] actual=%s' % actual, flush=True)
                return
            sleep(0.15)
        # 手掰过的姿态可能离观察位很远：第一次没到位，再发一次同样目标、再等一轮
    raise RuntimeError('观察位未确认到位，禁止认证和任务：target=%s, actual=%s' % (pose, actual))
