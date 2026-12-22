#!/usr/bin/env python3
"""Hand-place the arm, then lock joints and calibrate the powered wrist."""
import argparse
import json
import math
from pathlib import Path
import sys
import time

PACKAGE=Path(__file__).resolve().parent/'ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5'

def feedback(arm):
    value=arm.Arm_serial_servo_read(5)
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=270:
        raise RuntimeError('第五轴反馈无效，停止操作')
    return float(value)

def turn_wrist(arm, target, lower=10, upper=260):
    if not math.isfinite(target) or not lower<=target<=upper:
        raise ValueError('目标超出第五轴配置限位')
    current=feedback(arm)
    for segment in range(40):
        if abs(target-current)<=2:
            return current
        start=current
        step=round(start+max(-10,min(10,target-start)))
        history=[]
        for attempt in range(2):
            print('[第五轴下发] 分段=%d 起点=%.2f 目标=%d 最终=%.2f 第%d次' %
                  (segment+1,start,step,target,attempt+1),flush=True)
            arm.Arm_serial_servo_write(5,step,800)
            time.sleep(1)
            stable=0
            for query in range(6):
                try:
                    actual=feedback(arm)
                except (OSError,RuntimeError) as error:
                    stable=0
                    print('[第五轴反馈异常] %s' % error,flush=True)
                    time.sleep(.2)
                    continue
                history.append(actual)
                print('[第五轴反馈] 目标=%d 实际=%.2f 误差=%.2f' %
                      (step,actual,abs(actual-step)),flush=True)
                if abs(actual-start)>.2 and (actual-start)*(step-start)<0:
                    raise RuntimeError('第五轴反馈方向异常：起点=%.2f 目标=%d 实际=%.2f；禁止继续' % (start,step,actual))
                stable=stable+1 if abs(actual-step)<=5 and abs(actual-start)>=.2 else 0
                if stable>=2:
                    current=actual
                    break
                time.sleep(.2)
            if stable>=2:
                break
            # Reissue only the identical small step when feedback stayed still.
            # Partial movement or unreadable feedback requires inspection.
            stationary=len(history)>=2 and all(abs(v-start)<=1 for v in history)
            if attempt==0 and stationary:
                print('[第五轴原位重发] 反馈仍在起点，仅重发相同分段一次',flush=True)
                continue
            raise RuntimeError('第五轴未确认到位：起点=%.2f 分段目标=%d 最终目标=%.2f 反馈=%s；停止，不保存本次角度' %
                               (start,step,target,history))
    raise RuntimeError('第五轴分段次数超限，停止操作')


def write_samples(path, offsets, sign, image_reference, wrist_reference):
    sys.path.insert(0,str(PACKAGE))
    from grasp_planner import compact_offsets
    data={'version':1,'offsets_mm':offsets,'servo_sign':sign,
          'reference_image_deg':image_reference,'reference_wrist_deg':wrist_reference,
          'measurement':'powered_wrist_manual_ruler','interpolate':False}
    compact_offsets(data)
    if sign not in (-1,1) or not math.isfinite(image_reference):
        raise ValueError('旋转方向或图像参考角无效')
    path=Path(path)
    if path.exists():
        backup=path.with_name(path.name+'.'+str(time.time_ns())+'.bak')
        backup.write_bytes(path.read_bytes())
    temporary=path.with_name(path.name+'.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    temporary.replace(path)

def prepare_position(arm):
    # Reuse the checked learning-mode commands; never send wrist commands
    # while the arm is released. Always request lock again on cancellation.
    from teach_motion import set_learning_mode, read_pose
    print('先托稳机械臂，学习模式下部分关节可能失去支撑。第五轴不要用手强拧。')
    if input('托稳后输入 ready 进入学习模式；其他输入取消：').strip() != 'ready':
        return False
    answer='q'
    try:
        while True:
            set_learning_mode(arm, True)
            print('已发送学习模式指令。仅轻轻手动摆前四轴到目标上方无障碍高位。')
            print('第五轴保持原角度，之后锁定关节再用 turn 指令旋转。')
            answer=input('摆好后继续托住，按回车锁定；r重发松开，q取消：').strip().lower()
            if answer != 'r':
                break
    finally:
        print('正在退出学习模式并恢复支撑，请继续托稳。')
        set_learning_mode(arm, False)
    if answer == 'q':
        return False
    pose=read_pose(arm)
    print('已退出学习模式，六轴反馈：',pose)
    return input('确认姿态稳定、夹爪张开且旋转空间无阻挡，输入 locked：').strip() == 'locked'


def main():
    parser=argparse.ArgumentParser(description='第五轴保持上电，用终端命令转动；尺量XY补偿')
    parser.add_argument('--output',type=Path,default=PACKAGE/'parallel_grasp.json')
    args=parser.parse_args()
    print('先停止 start_system.sh、示教和其他控制程序。')
    print('第一阶段：托住后进入学习模式摆前四轴；第二阶段：锁定后指令旋转第五轴。')
    print('不会自动移动1至4轴、开闭夹爪或回零。')
    from Arm_Lib import Arm_Device
    from arm_retry import install_arm_write_retry
    arm=install_arm_write_retry(Arm_Device());time.sleep(.3)
    if not prepare_position(arm):
        print('已取消，本次不旋转、不保存。')
        return
    cfg=json.loads((PACKAGE/'grasp_rotation.json').read_text(encoding='utf-8'))
    baseline=feedback(arm)
    sign=int(input('第五轴增大时，矫正图像中夹爪闭合方向顺时针转填1，逆时针填-1：'))
    reference=float(input('当前闭合方向图像角度（横向0，纵向90，向下为正）：'))
    if sign not in (-1,1) or not math.isfinite(reference):raise ValueError('无效方向')
    offsets={};delta=0
    print('命令：turn 45 / turn -45 / turn 90 / turn -90 / turn 0；offset 切向毫米 径向毫米；save；q')
    print('turn 是第五轴相对初始角的增量，非图像角。每次逐段旋转10度并检查反馈。')
    print('offset 填“应向哪里平移夹爪才能回到原中心”，不能填漂移方向。')
    print('切向正：从底座看向目标时向右；径向正：远离底座。前四轴、桌面标尺和相机必须不变。')
    print('请用俯视标尺或同高度基准测量，不能从透视视频凭感觉填数；先做单块再做紧邻。')
    while True:
        parts=input('rotation> ').split()
        if not parts:continue
        if parts[0]=='q':
            print('退出，不保存、不自动回位；已发送动作不会被撤销。');return
        if parts[0]=='turn' and len(parts)==2:
            requested=int(parts[1])
            if requested not in (-90,-45,0,45,90):print('仅支持0、±45、±90');continue
            target=baseline+requested
            if input('本次第五轴 %.1f -> %.1f；确认无阻挡输入 move：'%(feedback(arm),target)).strip()!='move':continue
            turn_wrist(arm,target,cfg['servo_min_deg'],cfg['servo_max_deg']);delta=requested
            print('到位。保持前四轴不变，测量本方向的夹取中心偏移。')
        elif parts[0]=='offset' and len(parts)==3:
            if delta==0:print('0度是基准，不记录偏移');continue
            value=[float(v) for v in parts[1:]]
            sys.path.insert(0,str(PACKAGE));from grasp_planner import compact_offsets
            compact_offsets({'version':1,'offsets_mm':{str(delta):value}})
            offsets[str(delta)]=value;print('已暂存',delta,value)
        elif parts==['save']:
            if not offsets:print('没有实测数据');continue
            write_samples(args.output,offsets,sign,reference,baseline)
            print('已保存',args.output,'；重启分拣程序读取。缺测方向不会伪造补偿。');return
        else:print('未知命令')

if __name__=='__main__':
    try:main()
    except (KeyboardInterrupt,EOFError):print('已中止；不自动移动机械臂。')
    except (OSError,ValueError,RuntimeError,ImportError) as error:raise SystemExit(str(error))
