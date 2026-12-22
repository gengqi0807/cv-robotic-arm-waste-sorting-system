import cv2
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge
import Arm_Lib
from garbage_identify import garbage_identify, XYT_path
import time
import subprocess
import threading
import json
import os
import urllib.request
import urllib.error
import numpy as np
from video_source import VideoSource, LatestCamera

# 本地 Web 前端（零依赖，备用）
from web_server import SharedState, start_web_server

# 叠罗汉 / 积木搬运工执行器
from stack_runner import StackRunner, StackAborted
from arm_retry import install_arm_write_retry
from grasp_planner import Ungraspable
from startup_auth import face_pose, move_verified

# 联调模式：连电脑上的 Flask（同学的 robot_bridge.py，会自动读 robot_bridge.env）
try:
    from robot_bridge import RobotBridge
except Exception:
    RobotBridge = None

# (1) 导入包
# (2) 定义全局变量
dp = [] # 存放透视变换四个顶点的坐标



# 注意：RobotBridge 由上面的 from robot_bridge import RobotBridge 提供（同学那版，会读 robot_bridge.env）。
# 之前这里有一份内置的简化版 RobotBridge 类，会把导入的类覆盖掉，导致永远用 127.0.0.1，已删除。

def read_XYT(rf_path):
    """
    (3) 读取 XYT_config.txt 文件中相机校准后 1号、2号舵机的角度值
    """
    dict_val = {}
    try:
        with open(rf_path, "r") as rf:
            for line in rf.readlines():
                if '=' in line:
                    index = line.find('=')
                    # 去除空格和换行
                    key = line[:index].strip()
                    val = line[index+1:].strip()
                    dict_val[key] = val
        xy = [int(dict_val['x']), int(dict_val['y'])]
        return xy
    except Exception as e:
        print("Read XYT_config Error !!!", e)
        return [90, 130] # 默认值

# (3.5) 读取透视变换参数(课程任务5要求,原代码遗漏)
def load_dp():
    """
    从 config/dp.bin 读取相机校准时保存的十字标定板四个角点。

    课程任务5「任务指导」要求:"读取透视变换参数,并调用 Perspective_transform
    函数对图像进行透视变换"。原代码只有 Perspective_transform 函数,没有读取
    参数的代码,dp 一直是空列表,导致透视变换被跳过、画面始终是原始斜视图。

    dp.bin 由 camera.ipynb 标定时生成,内容为 4 个 int32 坐标(共 8 个整数)。
    读取失败时 dp 保持为空,Perspective_transform 会自动跳过,行为与改动前一致,
    不会让程序崩溃。
    """
    global dp
    dp_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config', 'dp.bin')

    if not os.path.exists(dp_path):
        print("[警告] dp.bin 不存在,透视变换将被跳过:", dp_path)
        return False

    try:
        raw = np.fromfile(dp_path, dtype=np.int32)
        if raw.size < 8:
            print("[警告] dp.bin 数据不足(需要 8 个整数,实际 %d 个),透视变换跳过" % raw.size)
            return False

        # 文件末尾可能带多余字节(如换行符 0x0a),按 int32 读取时会被自动忽略
        pts = raw[:8].reshape(4, 2).astype(np.float32)

        # 按坐标重新排成"左上、左下、右下、右上",防止文件里点的存放顺序变化导致画面画歪
        by_x = pts[np.argsort(pts[:, 0])]       # 按 x 升序:前两个在左,后两个在右
        left, right = by_x[:2], by_x[2:]
        left = left[np.argsort(left[:, 1])]     # 左侧按 y 升序:上是左上,下是左下
        right = right[np.argsort(right[:, 1])]  # 右侧同理
        dp = [left[0], left[1], right[1], right[0]]

        print("已加载标定四角(左上,左下,右下,右上):")
        for _n, _p in zip(["左上", "左下", "右下", "右上"], dp):
            print("    %s = (%.0f, %.0f)" % (_n, _p[0], _p[1]))
        return True
    except Exception as e:
        print("[警告] 读取 dp.bin 失败,透视变换跳过:", e)
        return False

# (4) 定义透视变换方法
def Perspective_transform(image):
    global dp
    if len(dp) != 4:
        return image

    # 原图像4个顶点坐标
    pts1 = np.float32([dp[0], dp[1], dp[2], dp[3]])
    # 期望变换后的4个顶点坐标
    pts2 = np.float32([[0, 0], [0, 480], [640, 480], [640, 0]])

    # 计算透视变换矩阵 M
    M = cv2.getPerspectiveTransform(pts1, pts2)
    # 应用透视变换
    Transform_img = cv2.warpPerspective(image, M, (640, 480))
    return Transform_img

# (5) 实现垃圾分拣主程序
def main():
    # Login is mandatory; the historical zero-auth local console cannot start tasks.
    if RobotBridge is None:
        raise RuntimeError('认证桥接模块不可用，禁止进入本地自动分拣模式。')
    bridge = RobotBridge()
    if not bridge.token or not bridge.connect():
        raise RuntimeError('请先在电脑启动 python app.py --video，并确认 ROBOT_BRIDGE_URL、原有固定令牌和电脑 5000 端口；认证服务不可达，禁止动作。')
    arm = Arm_Lib.Arm_Device()
    install_arm_write_retry(arm)
    login_pose = face_pose()
    try:
        move_verified(arm, login_pose)
        if not bridge.auth_ready():
            raise RuntimeError('未能登记认证观察位，禁止启动后续任务。')
    except Exception:
        bridge.task_state = bridge.robot_state = 'fault'
        bridge.status(message='人脸观察位未确认，禁止认证与后续任务。')
        raise
    # ====== 新增：在同一个终端后台启动逆解服务 ======
    print("正在后台启动逆解服务...")
    # 替换为你实际启动逆解的包名和节点名！
    service_process = subprocess.Popen(["ros2", "run", "dofbot_moveit", "dofbot_server"])
    time.sleep(2) # 给服务一点启动时间

    # 初始化 ROS
    rclpy.init()

    # 调用 read_XYT 读取 1号、2号舵机角度值
    xy = read_XYT(XYT_path)
    print("Read xy is:", xy)

    # 读取标定四角,启用透视变换
    # (dp.bin 缺失或损坏时自动跳过,行为与改动前一致)
    load_dp()

    # 利用读取的角度值初始化机械臂
    joints_0 = [xy[0], xy[1], 0, 0, 90, 30]

    # 实例化垃圾识别与抓取类
    garbage_robot = garbage_identify()

    # Authentication API is mandatory; never fall back to an anonymous console.
    state = None
    bridge.task_state = 'idle'
    bridge.robot_state = 'idle'
    bridge.message = '已到达人脸观察位，等待认证；操作员认证后点击启动。'
    bridge.status(message=bridge.message)
    print('[认证模式] API=%s；等待认证，不自动分拣。' % bridge.base_url)

    # 动作结果的“粘性消息”：动作结束后把它的提示保持 30 秒，
    # 否则主循环的状态提示（人脸观察位/任务运行中/已识别到积木…）每 50ms 就会把它覆盖掉。
    _msg_hold = {"msg": None, "until": 0.0}
    # 标记“当前线程是不是动作线程”（在 _run 里设置），用来区分动作结果和主循环的状态提示
    _action_thread = threading.local()

    # 统一的状态/画面上报入口，主循环只调这里
    def report(**kw):
        if bridge is not None:
            dets = kw.get("detections")
            busy = kw.get("is_busy", False)
            msg = kw.get("message") or bridge.message
            from_action = getattr(_action_thread, "active", False)
            # 动作线程发出的消息（读舵机角度/蜂鸣器/RGB…）记成粘性消息，保持 30 秒
            if kw.get("message") and not busy and from_action:
                _msg_hold["msg"] = msg
                _msg_hold["until"] = time.monotonic() + 30.0
            # 粘性消息有效期间，主循环的状态提示不能把动作结果盖掉
            if (not from_action and _msg_hold["msg"]
                    and time.monotonic() < _msg_hold["until"]):
                msg = _msg_hold["msg"]
            bridge.status(detections=dets, busy=busy, message=msg)
        elif state is not None:
            state.set_status(**kw)

    video_source = None

    last_preview_upload = 0.0

    def push_frame(frame_out):
        nonlocal last_preview_upload
        # 注意：frame_out 是 numpy 图像（原始帧），不是已编码的 bytes。
        #   联调模式：robot_bridge.upload_frame 内部自己 cv2.imencode，必须传 numpy。
        #   本地模式：SharedState 存的是 bytes，这里自己编码。
        if video_source is not None:
            # LatestCamera feeds fresh frames to WebRTC independently of inference.
            if bridge is not None and time.monotonic() - last_preview_upload >= 1:
                bridge.upload_frame(frame_out, 'preview_%d' % int(time.time() * 1000))
                last_preview_upload = time.monotonic()
            return  # Keep a low-rate JPEG fallback alongside WebRTC.
        elif bridge is not None:
            bridge.upload_frame(frame_out, "frame_%d" % int(time.time() * 1000))
        elif state is not None:
            ok, jpeg = cv2.imencode(".jpg", frame_out, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
            if ok:
                state.set_frame(jpeg.tobytes())

    def get_task_state():
        if bridge is not None:
            if not bridge.authorization_ok and bridge.task_state == 'running':
                return 'paused'
            return bridge.task_state
        return state.task_state

    # ================= 抓取事件上报 =================
    # 同学 Flask 的记录页读的是 /api/events 表，板子必须 POST 才有数据。
    # 注意：app.py 里 class_id 只接受 recyclable / kitchen / hazardous / other，
    #       传颜色名（Red/Blue/...）会 400，一条都存不进去。
    # garbage_identify.get_pos 返回的 arm_xy = ((px-320)/4000, (480-py)/3000)，
    # 这里反推像素坐标；置信度模型没返回，先用 0.95 占位。
    COLOR_TO_CLASS = {
        "Red": "hazardous",     # 有害垃圾
        "Blue": "recyclable",   # 可回收物
        "Green": "kitchen",     # 厨余垃圾
        "Yellow": "other",      # 其他垃圾
    }

    def post_event(class_id, arm_xy, duration_ms, result="success", error_code=None):
        if bridge is None:
            return
        try:
            u_px = arm_xy[0] * 4000 + 320
            v_px = 480 - arm_xy[1] * 3000
            mapped = COLOR_TO_CLASS.get(str(class_id), "other")
            payload = {
                "event_id": "evt_%d_%s" % (int(time.time() * 1000), mapped),
                "task_id": "sort_%d" % int(time.time()),
                "timestamp_ms": int(time.time() * 1000),
                "class_id": mapped,
                "confidence": 0.95,
                "u_px": round(u_px, 1),
                "v_px": round(v_px, 1),
                "target_x_m": round(arm_xy[0], 4),
                "target_y_m": round(arm_xy[1], 4),
                "target_z_m": None,
                "result": result,
                "error_code": error_code,
                "duration_ms": int(duration_ms),
                "calibration_id": "calib_local",
            }
            req = urllib.request.Request(
                bridge.base_url + "/api/events",
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json", "Authorization": "Bearer " + bridge.token},
            )
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=3) as resp:
                print("[记录] 已上报 %s(%s) %s -> HTTP %d"
                      % (class_id, mapped, result, resp.status))
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "ignore")[:200]
            except Exception:
                pass
            print("[记录] 上报被拒 HTTP %s: %s" % (e.code, body))
        except Exception as e:
            print("[记录] 上报失败:", e)

    # ================= 课程任务动作 =================
    # 前端点“课程任务演示”里的按钮 -> /api/tasks/action -> 入队 ->
    # 板子 poll 到 command="action" -> 这里执行。
    # 简单动作（读舵机/蜂鸣器/RGB/摆动）直接在这里做；
    # 复杂动作（叠罗汉/搬运/跳舞/语音）调用仓库里的脚本或留给后续。
    _action_lock = threading.Lock()

    def handle_action(action, args):
        if not _action_lock.acquire(blocking=False):
            print("[动作] 上一个动作还没结束，忽略:", action)
            report(message="上一个动作还在执行，请稍候。")
            return

        expression_action = action in ("smile_wave", "smile_nod")
        if expression_action or action in ("stack", "carry", "dance", "wave"):
            bridge.task_state = bridge.robot_state = "running"

        def _run():
            nonlocal at_face_pose
            _action_thread.active = True
            try:
                print("[动作] 开始:", action)
                report(message="执行中：%s" % action, is_busy=True)
                if reset_seq is not None:
                    return
                if action == "read_servo":
                    vals = [arm.Arm_serial_servo_read(i) for i in range(1, 7)]
                    txt = "舵机角度 1-6: %s" % vals
                    print("[动作]", txt)
                    report(message=txt)

                elif action == "learn_mode":
                    # 学习模式：松扭矩，手掰调角度；先暂停任务，避免自动抓取
                    bridge.task_state = bridge.robot_state = "paused"
                    arm.Arm_Button_Mode(1)
                    print("[学习模式] 已进入：扭矩关闭，可手掰调角度")
                    report(message="已进入学习模式：扭矩已关闭，可手掰调角度；再点「读取舵机位置」看角度")

                elif action == "learn_exit":
                    arm.Arm_Button_Mode(0)
                    # 不要回 idle：idle 会立刻触发“回人脸观察位”的 move_verified，
                    # 手掰后的姿态可能到不了观察位，主循环会抛异常退出。
                    # 保持 paused：不回位、不自动抓取，可以继续「读取当前角度」。
                    bridge.task_state = bridge.robot_state = "paused"
                    print("[学习模式] 已退出：扭矩已恢复")
                    report(message="已退出学习模式：扭矩已恢复，可点「读取当前角度」；要回初始位请点「停止当前动作 · 结束任务」")

                elif action == "apply_pose":
                    # 学习模式记录的角度回放：6 个舵机直接走到记录的位置
                    joints = (args or {}).get("joints")
                    valid = isinstance(joints, (list, tuple)) and len(joints) == 6
                    if valid:
                        for i, v in enumerate(joints):
                            limit = 270 if i == 4 else 180
                            if type(v) not in (int, float) or not 0 <= v <= limit:
                                valid = False
                                break
                    if not valid:
                        raise ValueError("apply_pose 需要 6 个合法角度（1-4/6 号 0-180，5 号 0-270）")
                    target = [int(round(v)) for v in joints]
                    arm.Arm_serial_servo_write6_array(target, 1000)
                    time.sleep(1.2)
                    label = (args or {}).get("label", "")
                    print("[学习模式] 演示记录角度 %s: %s" % (label, target))
                    report(message="已演示第 %s 组角度：%s" % (label, target))

                elif action == "recover":
                    # 从“未到人脸观察位/回初始位失败”的故障里恢复：
                    # 重新走到观察位并重新登记 auth-ready（backend 对这个动作放行 gate）
                    move_verified(arm, login_pose)
                    at_face_pose = True
                    _recent_msgs.clear()
                    bridge.task_state = bridge.robot_state = "idle"
                    if not bridge.auth_ready():
                        raise RuntimeError("恢复后 auth-ready 登记失败")
                    print("[恢复] 已回到人脸观察位，可以继续使用")
                    report(message="已恢复：回到人脸观察位，可以正常使用。")

                elif action == "buzzer":
                    arm.Arm_Buzzer_On(1)
                    time.sleep(0.15)
                    arm.Arm_Buzzer_Off()
                    report(message="蜂鸣器响了一声")

                elif action == "rgb":
                    done = False
                    for cname, rgb in (("红", (255, 0, 0)), ("绿", (0, 255, 0)), ("蓝", (0, 0, 255))):
                        try:
                            arm.Arm_RGB_set(*rgb)
                            done = True
                        except TypeError:
                            try:
                                arm.Arm_RGB_set(rgb)
                                done = True
                            except Exception as e:
                                print("[RGB] 调用失败:", e)
                                break
                        time.sleep(0.7)
                    report(message="RGB 灯已演示（红/绿/蓝）" if done else "RGB 调用失败，检查扩展板")

                elif expression_action:
                    wave = action == "smile_wave"
                    joint = 1 if wave else 4
                    angle = arm.Arm_serial_servo_read(joint)
                    if not isinstance(angle, (int, float)) or not 0 <= angle <= 180:
                        raise RuntimeError("无法读取表情动作所需的舵机角度")
                    base = int(round(angle))
                    swing = 30
                    if wave:
                        targets = (max(0, base - swing), min(180, base + swing)) * 2 + (base,)
                    else:
                        dip = base + (swing if base <= 90 else -swing)
                        targets = (dip, base, dip, base)
                    previous = base
                    for target in targets:
                        if get_task_state() != "running":
                            break
                        # Keep the former sweep speed of at most 16 degrees per 500 ms.
                        duration = max(500, (abs(target - previous) * 500 + 15) // 16)
                        arm.Arm_serial_servo_write(joint, target, duration)
                        time.sleep(duration / 1000 + 0.1)
                        previous = target
                    else:
                        actual = arm.Arm_serial_servo_read(joint)
                        if not isinstance(actual, (int, float)) or not abs(actual - base) <= 5:
                            raise RuntimeError("表情动作结束后未确认回到起始角度")

                elif action == "wave":
                    base = [arm.Arm_serial_servo_read(i) for i in range(1, 7)]
                    base = [v if v is not None else 90 for v in base]
                    seq = [
                        [base[0] - 20, base[1], base[2], base[3], 90, base[5]],
                        [base[0] + 20, base[1], base[2], base[3], 90, base[5]],
                        [base[0], base[1] + 15, base[2], base[3], 90, base[5]],
                        [base[0], base[1] - 15, base[2], base[3], 90, base[5]],
                        base,
                    ]
                    for pose in seq:
                        if get_task_state() != "running":
                            return
                        arm.Arm_serial_servo_write6_array(pose, 700)
                        time.sleep(0.9)
                    report(message="上下左右摆动完成")

                elif action == "dance":
                    seq = [
                        [70, 120, 30, 30, 90, 30],
                        [110, 120, 30, 30, 90, 120],
                        [90, 90, 60, 50, 90, 30],
                        [70, 100, 40, 40, 90, 120],
                        [110, 100, 40, 40, 90, 30],
                        [90, 120, 30, 30, 90, 60],
                    ]
                    for _ in range(2):
                        for pose in seq:
                            if get_task_state() != "running":
                                return
                            arm.Arm_serial_servo_write6_array(pose, 600)
                            time.sleep(0.75)
                    report(message="跳舞动作完成")

                elif action == "stack":
                    try:
                        runner = StackRunner(arm,
                                             should_continue=lambda: get_task_state() == "running")
                        top = (args or {}).get("top_color", "yellow")
                        runner.run(top_color=top, on_log=lambda s: print("[叠罗汉]", s))
                        report(message="叠罗汉完成（最顶 = %s）" % top)
                    except StackAborted as e:
                        print("[叠罗汉] 已中断:", e)
                        report(message="叠罗汉已中断：%s" % e)
                    except Exception as e:
                        print("[叠罗汉] 失败:", e)
                        report(message="叠罗汉失败：%s" % e)

                elif action == "carry":
                    try:
                        runner = StackRunner(arm,
                                             should_continue=lambda: get_task_state() == "running")
                        top = (args or {}).get("top_color", "yellow")
                        runner.run_carry(top_color=top,
                                         on_log=lambda s: print("[搬运工]", s))
                        report(message="积木搬运工完成（已搬回四周）")
                    except StackAborted as e:
                        print("[搬运工] 已中断:", e)
                        report(message="积木搬运工已中断：%s" % e)
                    except Exception as e:
                        print("[搬运工] 失败:", e)
                        report(message="积木搬运工失败：%s" % e)

                elif action == "asr":
                    report(message="语音识别：请在终端按 常用命令.md 第四节跑")

                elif action == "grab_once":
                    bridge.task_mode = 'single'
                    bridge.task_state = bridge.robot_state = 'running'
                    # 先把机械臂送回识别位，让摄像头重新对准工作区，
                    # 否则它会停在叠罗汉/搬运工结束时的姿态上，识别框全偏。
                    arm.Arm_serial_servo_write6_array(
                        [xy[0], xy[1], 0, 0, 90, 30], 1000)
                    time.sleep(1.2)
                    report(message="已回到识别位，等分拣循环识别到目标就会抓",
                           robot_state="running")

                else:
                    report(message="未知动作：%s" % action)

                print("[动作] 完成:", action)
            except Exception as e:
                if expression_action:
                    bridge.task_state = bridge.robot_state = "fault"
                print("[动作] 失败:", action, e)
                report(message="动作失败：%s" % e)
            finally:
                try:
                    if expression_action and bridge.task_state == "running":
                        bridge.task_state = "finished"
                        bridge.robot_state = "idle"
                    report(is_busy=False)
                except Exception:
                    pass
                _action_thread.active = False
                _action_lock.release()

        threading.Thread(target=_run, daemon=True).start()

    # 打开摄像头
    capture = cv2.VideoCapture(int(os.environ.get("ROBOT_CAMERA_INDEX", "0")))
    frame_count = 0
    grab_lock = threading.Lock()
    _grab_wait_since = None   # 先近后远：等更近目标稳定的计时起点
    GRAB_SETTLE_SECONDS = float(os.environ.get('ROBOT_GRAB_SETTLE_SECONDS', '2.0'))
    SAME_ROW_B_TOL = 0.01     # b 差 ≤ 0.01 算同一水平线 → 先左后右
    last_wait_message = None
    _fps_t0 = time.time()
    _fps_n = 0
    _poll_counter = 0
    # 多帧确认参数：连续 STABLE_FRAMES 帧同一颜色 + 坐标差 <= POS_TOL（米）才抓
    STABLE_FRAMES = 3
    POS_TOL = 0.02
    _recent_msgs = []
    at_face_pose = True
    last_auth_frame = 0
    reset_seq = None

    # 新增：定义抓取线程函数，防止阻塞画面刷新
    def run_grab(msg):
        garbage_robot.garbage_grap(msg, xy)

    try:
        if capture.isOpened():
            if bridge is not None:
                video_source = VideoSource.from_env(bridge.token)
            if video_source is not None:
                capture = LatestCamera(capture, video_source)
            while rclpy.ok():
                # ---- 每 10 帧轮询一次前端命令（start/pause/resume/finish/action）----
                _poll_counter += 1
                if bridge is not None and _poll_counter % 10 == 0:
                    try:
                        for _cmd in bridge.poll():
                            _name = _cmd.get("command")
                            print("[收到命令] seq=%s command=%s" % (_cmd.get("seq"),_name),flush=True)
                            if not bridge.accept_command(_cmd):
                                bridge.message = '任务拒绝：启动编号或登录授权校验失败，请重新登录。'
                                print('[命令拒绝] '+bridge.message,flush=True)
                                continue
                            if (_name in ('start', 'resume', 'action') and
                                    (reset_seq is not None or _action_lock.locked() or grab_lock.locked() or garbage_robot.is_busy)):
                                bridge.message = '当前动作尚未结束，拒绝启动另一动作。'
                                continue
                            if _name == "start":
                                if at_face_pose:
                                    try:
                                        move_verified(arm, joints_0)
                                    except Exception:
                                        bridge.task_state = bridge.robot_state = 'fault'
                                        bridge.message = '返回分拣观察位失败，禁止后续动作。'
                                        raise
                                    at_face_pose = False
                                    _recent_msgs.clear()
                                bridge.task_id = _cmd.get('task_id')
                                bridge.task_mode = _cmd.get('task_mode', 'continuous')
                                bridge.task_state = "running"
                                bridge.robot_state = "running"
                                bridge.message = "任务运行中。"
                                print("[命令已接受] start，开始识别稳定目标",flush=True)
                            elif _name == "pause":
                                bridge.task_state = "paused"
                                bridge.robot_state = "paused"
                                bridge.message = "已暂停后续抓取。"
                            elif _name == "resume":
                                bridge.task_state = "running"
                                bridge.robot_state = "running"
                                bridge.message = "任务已继续。"
                            elif _name == "finish":
                                if _cmd.get("return_to_initial"):
                                    reset_seq = _cmd["seq"]
                                if bridge.robot_state != "fault" or reset_seq is None:
                                    bridge.task_state = "finished"
                                    bridge.robot_state = "idle"
                                bridge.message = "等待当前动作退出并回初始位。" if reset_seq is not None else "任务已结束。"
                            elif _name == "action":
                                if (_cmd.get("action") in ("smile_wave", "smile_nod") and
                                        (bridge.task_state not in ("idle", "finished") or bridge.robot_state != "idle")):
                                    continue
                                at_face_pose = False
                                handle_action(_cmd.get("action"), _cmd.get("args") or {})
                    except Exception as _e:
                        print("[poll] 轮询失败:", _e)

                if reset_seq is not None:
                    if _action_lock.locked() or grab_lock.locked() or garbage_robot.is_busy:
                        if bridge.robot_state != "fault":
                            bridge.task_state = "finished"
                        report(is_busy=True)
                        time.sleep(0.05)
                        continue
                    try:
                        if bridge.robot_state == "fault":
                            raise RuntimeError("设备处于故障状态")
                        move_verified(arm, login_pose)
                    except Exception as error:
                        bridge.task_state = bridge.robot_state = "fault"
                        bridge.message = f"回初始位失败：{error}"
                        print("[回初始位失败]", error, flush=True)
                    else:
                        at_face_pose = True
                        _recent_msgs.clear()
                        last_auth_frame = 0
                        last_wait_message = None
                        bridge.task_id = None
                        bridge.task_state, bridge.robot_state = "finished", "idle"
                        bridge.message = "上一任务已结束，已确认回到初始观察位。"
                        print("[已回初始位] seq=%s" % reset_seq, flush=True)
                    bridge.completed_reset_seq = reset_seq
                    reset_seq = None
                    report()
                    continue

                ret, frame = capture.read()
                if not ret:
                    time.sleep(0.05)
                    continue

                frame = cv2.resize(frame, (640, 480))

                if bridge.robot_state == 'fault':
                    report(detections=[], message=bridge.message)
                    time.sleep(0.1)
                    continue

                if bridge.session_id and time.monotonic() - bridge._auth_checked >= 2:
                    if not bridge.check_authorization():
                        if bridge.task_state == 'running':
                            bridge.task_state = 'paused'
                            bridge.robot_state = 'paused'
                        bridge.message = '授权已失效或服务断开，停止后续动作，请重新认证。'
                # Authentication uses the unwarped view. Never run garbage detection
                # at the face pose or reuse its coordinates for picking.
                if (bridge.task_state in ('idle', 'finished') and not garbage_robot.is_busy
                        and not _action_lock.locked() and not grab_lock.locked()
                        and bridge.robot_state != 'fault'):
                    if not at_face_pose:
                        try:
                            move_verified(arm, login_pose)
                        except Exception as _e:
                            # 不再让整个 main.py 崩掉：转 fault，界面显示原因
                            bridge.task_state = bridge.robot_state = 'fault'
                            bridge.message = '回人脸观察位失败：%s' % _e
                            print('[回人脸观察位失败]', _e, flush=True)
                            time.sleep(0.2)
                            continue
                        at_face_pose = True
                        _recent_msgs.clear()
                        last_auth_frame = time.monotonic()
                        continue  # discard the frame captured before moving
                    if time.monotonic() - last_auth_frame >= 1:
                        bridge.upload_frame(frame, 'auth_%d' % int(time.time() * 1000))
                        last_auth_frame = time.monotonic()
                    _face_msg = '人脸观察位：请登录认证，操作员认证后启动任务。'
                    if _msg_hold["msg"] and time.monotonic() < _msg_hold["until"]:
                        _face_msg = _msg_hold["msg"]   # 动作刚结束，先显示动作结果 30 秒
                    report(detections=[], message=_face_msg)
                    time.sleep(0.05)
                    continue

                # 执行透视变换
                transform_frame = Perspective_transform(frame)

                # 执行垃圾识别
                frame_out, msg = garbage_robot.garbage_run(transform_frame)

                # 推流(WebRTC/FFmpeg)也用模型画好的画面（带识别框的 frame_out）
                if video_source is not None:
                    video_source.submit(frame_out)
                    video_source.annotated_at = time.monotonic()

                # ---- 多帧确认：过滤单帧误检 ----
                # NPU 偶尔会在某一帧把绿色认成红色、或者把桌面当成积木。
                # 只凭一帧就抓，机械臂会直接跑去错误位置。
                # 做法：按“每个颜色分别判断”——
                #   该颜色在最近 STABLE_FRAMES 帧里都出现，且坐标波动 <= POS_TOL，
                #   才算稳定目标。画面里同时有多块积木时，各自独立判断，
                #   稳定的那几块一起交给 garbage_grap，它会一块一块抓。
                _recent_msgs.append(dict(msg))
                if len(_recent_msgs) > STABLE_FRAMES:
                    _recent_msgs.pop(0)
                stable_msg = None
                if len(_recent_msgs) == STABLE_FRAMES:
                    _common = set(_recent_msgs[0].keys())
                    for _m in _recent_msgs[1:]:
                        _common &= set(_m.keys())
                    _stable = {}
                    for _name in _common:
                        _xs = [_m[_name][0] for _m in _recent_msgs]
                        _ys = [_m[_name][1] for _m in _recent_msgs]
                        if (max(_xs) - min(_xs) <= POS_TOL) and (max(_ys) - min(_ys) <= POS_TOL):
                            _stable[_name] = _recent_msgs[-1][_name]
                    if _stable:
                        stable_msg = _stable
                _stability = "+".join(stable_msg.keys()) if stable_msg else "确认中"

                # ---- 同步状态给前端 ----
                # 动作执行期间（叠罗汉/搬运工/读舵机…）不要覆盖它自己的提示，
                # 否则页面永远显示“任务运行中，正在识别并等待可抓取目标”。
                _busy_action = _action_lock.locked()
                if msg and get_task_state() != "running":
                    current_state = get_task_state()
                    if current_state == 'paused':
                        action_hint = '任务已暂停，请查看上一条失败原因；处理后点击继续'
                    elif current_state == 'fault':
                        action_hint = '设备故障，禁止继续动作'
                    else:
                        action_hint = '尚未收到有效启动命令，请在页面启动'
                    wait_message = '已识别到积木：%s（%s）；状态=%s；%s。原因：%s' % (
                        ', '.join(msg.keys()), _stability, current_state, action_hint, bridge.message)
                    if wait_message != last_wait_message:
                        print(wait_message)
                        last_wait_message = wait_message
                    report(detections=list(msg.keys()), is_busy=garbage_robot.is_busy,
                           message=wait_message, robot_state="idle")
                elif not _busy_action:
                    if stable_msg:
                        _m = "任务运行中，目标已稳定（%s）" % "+".join(stable_msg.keys())
                    elif msg:
                        _m = "任务运行中，目标确认中（需连续 %d 帧一致）" % STABLE_FRAMES
                    else:
                        _m = "任务运行中，正在识别并等待可抓取目标。"
                    report(detections=list(msg.keys()), is_busy=garbage_robot.is_busy,
                           message=_m)
                    last_wait_message = None
                else:
                    # 动作进行中：只更新识别结果，保留动作自己的 message
                    report(detections=list(msg.keys()), is_busy=True)

                # 帧率和画面（每 3 帧推一帧给前端，省带宽）
                _fps_n += 1
                _el = time.time() - _fps_t0
                _fps = 0.0
                if _el >= 1.0:
                    _fps = _fps_n / _el
                    _fps_t0 = time.time()
                    _fps_n = 0
                if frame_count % 3 == 0:
                    push_frame(frame_out)

                # Browser is the default display; opt in to a desktop window.
                _key = 255
                if os.environ.get('ROBOT_SHOW_LOCAL_WINDOW', '0') == '1':
                    try:
                        cv2.imshow('Garbage Identify', frame_out)
                        _key = cv2.waitKey(1) & 0xFF
                    except cv2.error:
                        pass

                # 每隔 5 帧执行一次抓取（且必须多帧确认稳定）
                if frame_count % 5 == 0:
                    # 分拣抓取：叠罗汉/搬运工/跳舞等动作执行期间必须暂停，
                    # 否则两条线程同时下发 servo_write6，机械臂会抽风。
                    # stable_msg 为 None 时不抓：避免单帧误识别（绿变红、桌面变积木）导致抓错位置。
                    _grab_ok = (stable_msg and not garbage_robot.is_busy
                                and get_task_state() == "running"
                                and not _action_lock.locked())
                    if _grab_ok:
                        if _grab_wait_since is None:
                            _grab_wait_since = time.monotonic()
                            print('[先近后远] 已稳定: %s，先等 %.1f 秒看有没有更近的目标稳定…' % (
                                '+'.join(stable_msg.keys()), GRAB_SETTLE_SECONDS), flush=True)
                    else:
                        _grab_wait_since = None
                    if (_grab_ok and _grab_wait_since is not None
                            and time.monotonic() - _grab_wait_since >= GRAB_SETTLE_SECONDS
                            and grab_lock.acquire(blocking=False)):
                        _grab_wait_since = None
                        print("Start Grab:", stable_msg)
                        # 先近后远：arm_xy 第二分量 b 越小越近（b=(480-point_y)/3000，画面下方=近）。
                        # 同一水平线（|Δb| ≤ SAME_ROW_B_TOL）时不再按 b 的微小噪声比 → 先左后右（a 小 = 画面左）。
                        _names = list(stable_msg)
                        _bmin = min(stable_msg[_n][1] for _n in _names)
                        _row = [_n for _n in _names if stable_msg[_n][1] <= _bmin + SAME_ROW_B_TOL]
                        _grab_name = min(_row, key=lambda _n: stable_msg[_n][0])
                        _grab_msg = {_grab_name: stable_msg[_grab_name]}
                        _grasp_plans = dict(garbage_robot.grasp_plans)
                        def grab_and_report():
                            _t0 = time.time()
                            target_name = next(iter(_grab_msg))
                            arm_xy = _grab_msg[target_name]
                            try:
                                # 抓之前先回固定观察位：保证每次都从同一个起点出发，
                                # 否则上一次抓完停在别处，这一次的视觉/逆解都会偏。
                                try:
                                    arm.Arm_serial_servo_write6_array(
                                        [xy[0], xy[1], 0, 0, 90, 30], 1000)
                                    time.sleep(1.2)
                                except Exception as _e:
                                    print("[回位] 失败:", _e)
                                garbage_robot.garbage_grap(_grab_msg, xy, _grasp_plans)
                                report(is_busy=False, message="动作完成，实际抓取待核验。")
                                if bridge is not None:
                                    bridge.complete_motion(None)
                                post_event(target_name, arm_xy,
                                           int((time.time() - _t0) * 1000),
                                           result="unverified")
                            except Ungraspable as error:
                                bridge.message = '本次无有效抓取解，已跳过并继续任务：%s' % error
                                print('[跳过本次目标]', error, flush=True)
                                report(is_busy=False, message=bridge.message)
                                post_event(target_name, arm_xy, int((time.time()-_t0)*1000),
                                           result='failed', error_code=str(error)[:60])
                            except Exception as error:
                                print("抓取执行失败:", error)
                                report(robot_state="fault", is_busy=False,
                                       message="抓取执行失败：%s" % error)
                                if bridge is not None:
                                    bridge.complete_motion(error)
                                post_event(target_name, arm_xy,
                                           int((time.time() - _t0) * 1000),
                                           result="failed",
                                           error_code=str(error)[:60])
                            finally:
                                grab_lock.release()
                        threading.Thread(target=grab_and_report, daemon=True).start()

                # 如果机械臂正在抓取，暂停几帧的显示更新，防止镜头晃动造成视觉误判
                if garbage_robot.is_busy:
                    if _key == 27:
                        break
                    continue
                frame_count += 1

                if _key == 27:
                    break
        else:
            print("Camera Open Failed!")

    finally:
        capture.release()
        if video_source is not None:
            video_source.close()

    cv2.destroyAllWindows()

    # ====== 新增：退出时清理后台进程 ======
    service_process.terminate()
    if bridge is not None:
        bridge.task_state = "finished"
        bridge.robot_state = "idle"
        bridge.status(busy=False, message="机械臂客户端已停止。")
    if state is not None:
        state.set_status(task_state="finished", robot_state="idle",
                         is_busy=False, message="机械臂客户端已停止。")
    rclpy.shutdown()

if __name__ == '__main__':
    main()
