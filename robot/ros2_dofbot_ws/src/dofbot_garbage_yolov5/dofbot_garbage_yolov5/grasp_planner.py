"""Conservative 2-D gripper clearance planner in the rectified camera plane."""
import json
import math
from pathlib import Path
import cv2
import numpy as np

class Ungraspable(RuntimeError):
    pass

MAX_COMPACT_OFFSET_MM = 20


def compact_offsets(data):
    if not isinstance(data, dict) or data.get('version') != 1:
        raise ValueError('并排抓取校准文件版本无效。')
    offsets = data.get('offsets_mm')
    if not isinstance(offsets, dict) or not offsets:
        raise ValueError('并排抓取校准缺少偏移。')
    for turn, offset in offsets.items():
        if (turn not in ('-90', '-45', '45', '90') or not isinstance(offset, list) or len(offset) != 2
                or any(type(value) not in (int, float) or not -MAX_COMPACT_OFFSET_MM <= value <= MAX_COMPACT_OFFSET_MM
                       for value in offset)):
            raise ValueError(f'并排抓取偏移无效。每个分量允许 ±{MAX_COMPACT_OFFSET_MM} mm。')
    return offsets


def compensated_xy(posxy, arm_xy, offset_mm):
    """Project tangential and radial corrections into the existing IK plane."""
    x, y = arm_xy
    radius = math.hypot(x, y)
    if not math.isfinite(radius) or radius <= 0:
        raise Ungraspable('UNGRASPABLE_COMPACT_TARGET')
    tangent, radial = (value / 1000 for value in offset_mm)
    return (posxy[0] + (tangent * y + radial * x) / radius,
            posxy[1] + (-tangent * x + radial * y) / radius)


def settings():
    cfg = json.loads(Path(__file__).with_name('grasp_rotation.json').read_text(encoding='utf-8'))
    calibration = Path(__file__).with_name('diagonal_grasp.json')
    if calibration.is_file():
        try:
            learned = json.loads(calibration.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            learned = {}
        if not isinstance(learned, dict):
            learned = {}
        sign = learned.get('servo_sign')
        reference = learned.get('reference_wrist_deg')
        diagonal = learned.get('diagonal_wrist_deg')
        if (learned.get('version') != 1 or type(sign) is not int or sign not in (-1, 1)
                or type(reference) is not int or not 0 <= reference <= 270
                or type(diagonal) is not int or not 0 <= diagonal <= 270
                or not 30 <= (diagonal - reference) * sign <= 60):
            print('[抓取方向] 斜放校准无效，继续使用原抓取配置。', flush=True)
        else:
            cfg['diagonal_servo_sign'] = sign
    parallel = Path(__file__).with_name('parallel_grasp.json')
    if parallel.is_file():
        try:
            data=json.loads(parallel.read_text(encoding='utf-8'))
            cfg['compact_offsets_mm'] = compact_offsets(data)
            if data.get('measurement') == 'powered_wrist_manual_ruler':
                if type(data.get('servo_sign')) is not int or data['servo_sign'] not in (-1,1):
                    raise ValueError('无效的带电标定旋转方向')
                reference=data.get('reference_image_deg')
                if type(reference) not in (int,float) or not math.isfinite(reference):
                    raise ValueError('无效的图像参考角')
                cfg['servo_sign']=cfg['diagonal_servo_sign']=data['servo_sign']
                cfg['reference_image_deg']=reference
                cfg['interpolate_rotation_offsets']=False
                cfg['require_rotation_compensation']=True
        except (OSError, ValueError) as error:
            print(f'[并排抓取] 校准未加载：{error}', flush=True)
    return cfg

def plan(image, box, neighbours, cfg):
    # 按需求：不再看旁边有没有别的积木（邻居不参与默认回退、阻挡判断）
    neighbours = []
    if cfg.get('calibrated'):
        if cfg.get('servo_sign') not in (-1,1):
            raise Ungraspable('UNGRASPABLE_INVALID_CALIBRATION')
        for key in ('max_object_width_px','open_span_px','finger_length_px','finger_clearance_px','margin_px'):
            if not math.isfinite(float(cfg[key])) or cfg[key] <= 0:
                raise Ungraspable('UNGRASPABLE_INVALID_CALIBRATION')
    x1,y1,x2,y2 = [int(round(v)) for v in box]
    x1,y1=max(0,x1),max(0,y1);x2,y2=min(image.shape[1],x2),min(image.shape[0],y2)
    if x2-x1<8 or y2-y1<8:
        raise Ungraspable('UNGRASPABLE_INVALID_BOX')
    legacy = not cfg.get('calibrated')
    nearby = False
    diagonal_enabled = legacy and cfg.get('diagonal_enabled', True)
    normal = [{'delta': 0.0, 'legacy': True}]
    if legacy:
        clearance = max(x2-x1, y2-y1) * .5
        nearby = any(x1-clearance < c and x2+clearance > a and
                     y1-clearance < d and y2+clearance > b for a,b,c,d in neighbours)
        if nearby and cfg.get('adjacent_default_grasp', False):
            print('[邻近默认抓取] 保留原腕角，不使用90度或垂直路径',flush=True)
            return [{'delta':0.0, 'legacy':True, 'default_only':True}]
        if not nearby and not diagonal_enabled:
            return normal
        if nearby and not cfg.get('orthogonal_enabled', True) and not diagonal_enabled:
            raise Ungraspable('UNGRASPABLE_ORTHOGONAL_DISABLED')
    hsv=cv2.cvtColor(image[y1:y2,x1:x2],cv2.COLOR_BGR2HSV)
    mask=cv2.inRange(hsv,np.array([0,70,45]),np.array([179,255,255]))
    contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    contours=sorted(contours,key=cv2.contourArea,reverse=True)
    if not contours or cv2.contourArea(contours[0]) < (x2-x1)*(y2-y1)*.22:
        _ar = (cv2.contourArea(contours[0]) / float((x2-x1)*(y2-y1)) * 100.0) if contours else 0.0
        print('[轮廓面积不足] 占框 %.1f%% < 22%% -> 不按斜放，退回原腕角' % _ar, flush=True)
        if legacy and not nearby:
            return normal
        raise Ungraspable('UNGRASPABLE_NO_RELIABLE_CONTOUR')
    if len(contours)>1 and cv2.contourArea(contours[1])>.25*cv2.contourArea(contours[0]):
        print('[轮廓不唯一] 第2轮廓/最大=%.0f%% > 25%% -> 退回原腕角' %
              (cv2.contourArea(contours[1])/cv2.contourArea(contours[0])*100.0), flush=True)
        if legacy and not nearby:
            return normal
        raise Ungraspable('UNGRASPABLE_AMBIGUOUS_CONTOUR')
    rect=cv2.minAreaRect(contours[0]); corners=cv2.boxPoints(rect)
    corners+=np.array([x1,y1],dtype=np.float32)
    center=corners.mean(axis=0)
    edge=corners[1]-corners[0]
    angle=math.degrees(math.atan2(float(edge[1]),float(edge[0])))%180
    choices=[]
    reference = float(cfg['reference_image_deg'])
    _diag_lo, _diag_hi = cfg.get('diagonal_window_deg', [30, 60])
    diagonal = diagonal_enabled and _diag_lo <= (angle - reference) % 90 <= _diag_hi
    if legacy and not diagonal and diagonal_enabled:
        print('[未达斜放窗口] observed=%.2f (mod90=%.2f) 窗口=%.0f~%.0f -> 原腕角，不转' %
              (angle, (angle - reference) % 90, _diag_lo, _diag_hi), flush=True)
    if legacy and not diagonal:
        if not nearby:
            return normal
        if not cfg.get('orthogonal_enabled', True):
            raise Ungraspable('UNGRASPABLE_ORTHOGONAL_DISABLED')
    directions = (reference, reference+90) if legacy and not diagonal else (angle,(angle+90)%180)
    if diagonal and cfg.get('continuous_rotation', False):
        # 连续角度模式：直接用实测轮廓角当方向（angle 与 angle+90 两个等效方向，后面按 |delta| 小的优先）
        print('[斜放角度归类] observed=%.2f reference=%.2f -> 按实测角度连续旋转' % (angle,reference),flush=True)
    elif diagonal and cfg.get('uniform_taught_rotation', {}).get('enabled'):
        # A demonstrated 45-degree grasp is a discrete mode. Estimate the
        # contour orientation, then evaluate the ACTUAL taught directions,
        # including clearance at those directions rather than the noisy angle.
        print('[斜放角度归类] observed=%.2f reference=%.2f -> nominal=+/-45' % (angle,reference),flush=True)
        directions=(reference+45, reference+135)
    for direction in directions:
        radians=math.radians(direction)
        u=np.array([math.cos(radians),math.sin(radians)])
        v=np.array([-u[1],u[0]])
        width=float(np.ptp(corners@u));length=float(np.ptp(corners@v))
        if not legacy and width>cfg['max_object_width_px']:
            continue
        # Swept open jaws, finger length and clearance in the calibrated plane.
        if legacy:
            # Uncalibrated orthogonal mode uses a scale-relative estimate,
            # not the sample pixel measurements of the calibrated mode.
            clearance_ratio = float(cfg.get('orthogonal_clearance_ratio', .5))
            lateral_ratio = float(cfg.get('orthogonal_lateral_margin_ratio', .05))
            if not .1 <= clearance_ratio <= 2 or not 0 <= lateral_ratio <= .5:
                raise Ungraspable('UNGRASPABLE_INVALID_CALIBRATION')
            half_u = width/2 + max(width,length)*clearance_ratio
            half_v = length/2 + min(width,length)*lateral_ratio
        else:
            half_u=max(width/2+cfg['finger_clearance_px'],cfg['open_span_px']/2)
            half_v=max(length/2,cfg['finger_length_px']/2)+cfg['margin_px']
        # Only the two finger closing sweeps are occupied. The space between
        # them belongs to the target; full-envelope tests reject touching blocks.
        tip_half = min(length/2, float(cfg.get('finger_contact_half_length_px', length/2)))
        if not math.isfinite(tip_half) or tip_half <= 0:
            raise Ungraspable('UNGRASPABLE_INVALID_CALIBRATION')
        strips=[]
        for side in (-1,1):
            inner=side*width/2
            outer=side*half_u
            strips.append(np.asarray([center+inner*u-tip_half*v,center+outer*u-tip_half*v,
                                      center+outer*u+tip_half*v,center+inner*u+tip_half*v],dtype=np.float32))
        blocked=False
        for neighbour in neighbours:
            a,b,c,d=neighbour
            other=np.asarray([[a,b],[c,b],[c,d],[a,d]],dtype=np.float32)
            # Reject actual overlap with the target, but zero-area contact is OK.
            overlap,_=cv2.intersectConvexConvex(corners.astype(np.float32),other)
            if overlap > float(cfg.get('overlap_tolerance_px2', 1)):
                blocked=True;break
            for strip in strips:
                area,_=cv2.intersectConvexConvex(strip,other)
                if area > .01:
                    blocked=True;break
            if blocked:break
        if blocked:
            continue
        delta=((direction-reference+90)%180)-90
        mode = 'diagonal' if diagonal else 'orthogonal' if legacy else 'calibrated'
        choices.append({'image_angle':direction,'delta':delta,'center':center.tolist(), 'mode':mode})
    if not choices:
        raise Ungraspable('UNGRASPABLE_NO_CLEAR_DIRECTION')
    if diagonal and cfg.get('continuous_rotation', False):
        # 按工作区左右固定旋转方向：画面左半区固定往左转(负delta)，右半区固定往右转(正delta)。
        # （图像坐标 y 向下：正 delta = 顺时针/向右，负 delta = 逆时针/向左）
        # 首选方向的 yaw 超限时，apply_rotation 会自动试另一个等效候选。
        _left = (x1 + x2) / 2.0 < image.shape[1] / 2.0
        ordered = sorted(choices, key=lambda x: (0 if ((x['delta'] < 0) == _left) else 1, abs(x['delta'])))
        print('[斜放旋转方向] 工作区=%s -> 固定往%s转' % ('左' if _left else '右', '左' if _left else '右'),
              flush=True)
    else:
        ordered = sorted(choices,key=lambda x:abs(x['delta']))
    if nearby:
        print('[邻近方向规划] box=%s neighbours=%s candidates=%s' %
              (box, neighbours, [(c['mode'],round(c['delta'],2)) for c in ordered]),flush=True)
    return ordered


def rotation_offset(turn, cfg):
    """Measured signed offsets; interpolate 45 degrees using a rigid eccentricity.

    The 90-degree sample is a correction vector in the local tangent/radial
    plane. This model must be validated at another angle and workspace point.
    """
    if abs(turn) < 1e-6:return None
    offsets=cfg.get('compact_offsets_mm', {})
    key=str(int(round(turn)))
    for measured, offset in offsets.items():
        if abs(turn-float(measured)) <= .75:
            return list(offset)
    if cfg.get('interpolate_rotation_offsets') is False:
        return None
    reference=90 if turn>0 else -90
    sample=offsets.get(str(reference))
    if sample is None or abs(turn)>90:return None
    def matrix(degrees):
        a=math.radians(degrees);c,s=math.cos(a),math.sin(a)
        return np.array([[1-c,s],[-s,1-c]])
    eccentric=np.linalg.solve(matrix(reference),np.asarray(sample,dtype=float))
    correction=matrix(turn)@eccentric
    if not np.isfinite(correction).all() or np.max(np.abs(correction))>MAX_COMPACT_OFFSET_MM:
        raise Ungraspable('UNGRASPABLE_COMPENSATION_LIMIT')
    return correction.tolist()


def choose_stable_target(stable_targets, plans):
    first = next(iter(stable_targets))
    if plans.get(first, {}).get('error') != 'UNGRASPABLE_NO_CLEAR_DIRECTION':
        return first
    for name, xy in stable_targets.items():
        candidate = plans.get(name)
        if (candidate and candidate.get('candidates')
                and max(abs(a - b) for a, b in zip(candidate['xy'], xy)) <= .002):
            return name
    return first


def taught_diagonal(joints, turn, cfg):
    """Local demonstrated joint correction, not a measured Cartesian offset."""
    for pair in cfg.get('taught_diagonal_pairs', []):
        normal, diagonal = pair['normal'], pair['diagonal']
        if len(normal)!=6 or len(diagonal)!=6 or any(not math.isfinite(float(v)) for v in normal+diagonal):
            raise Ungraspable('UNGRASPABLE_INVALID_TAUGHT_PAIR')
        wrist_turn=diagonal[4]-normal[4]
        if abs(turn-wrist_turn)>pair.get('rotation_tolerance_deg',2):
            continue
        if max(abs(joints[i]-normal[i]) for i in range(5))>pair.get('pose_tolerance_deg',5):
            continue
        corrected=[joints[i]+diagonal[i]-normal[i] for i in range(5)]+[joints[5]]
        if any(not 0<=v<=180 for v in corrected[:4]) or not cfg['servo_min_deg']<=corrected[4]<=cfg['servo_max_deg']:
            raise Ungraspable('UNGRASPABLE_TAUGHT_JOINT_LIMIT')
        print('[局部45度示教补偿] first_four_delta=%s wrist_delta=%.1f' %
              ([diagonal[i]-normal[i] for i in range(4)],wrist_turn),flush=True)
        return corrected
    return None


def uniform_taught_rotation(joints, turn, cfg):
    trial=cfg.get('uniform_taught_rotation', {})
    if not trial.get('enabled') or abs(turn)<1e-6:
        return None
    for sample in trial.get('samples', []):
        angle=sample['turn_deg']
        correction=sample['joint_delta_deg']
        if not math.isfinite(float(angle)) or len(correction)!=4 or any(not math.isfinite(float(v)) for v in correction):
            raise Ungraspable('UNGRASPABLE_INVALID_TAUGHT_PAIR')
        nominal=sample.get('nominal_turn_deg',angle)
        if not math.isfinite(float(nominal)):
            raise Ungraspable('UNGRASPABLE_INVALID_TAUGHT_PAIR')
        if abs(turn-nominal)>trial.get('angle_tolerance_deg',2):
            continue
        result=[joints[i]+correction[i] for i in range(4)]+[joints[4]+angle,joints[5]]
        if any(not math.isfinite(float(v)) or not 0<=v<=180 for v in result[:4]) or not cfg['servo_min_deg']<=result[4]<=cfg['servo_max_deg']:
            raise Ungraspable('UNGRASPABLE_TAUGHT_JOINT_LIMIT')
        print('[统一试验示教修正] source=%s joint_delta=%s wrist_delta=%.1f target=%s' %
              (sample.get('source','unknown'),correction,angle,result[:5]),flush=True)
        return result
    return None


def apply_rotation(joints, candidates, cfg, solve_compact=None):
    if not candidates:
        raise Ungraspable('UNGRASPABLE_NO_CLEAR_DIRECTION')
    missing_compensation = False
    for candidate in candidates:
        if candidate.get('legacy') and not cfg.get('calibrated'):
            print('[抓取方向] 孤立目标沿用原腕角=%.2f' % joints[4],flush=True)
            return list(joints)
        delta=float(candidate['delta'])
        if not math.isfinite(delta) or cfg['servo_sign'] not in (-1,1):
            raise Ungraspable('UNGRASPABLE_INVALID_CALIBRATION')
        # +90 and -90 are equivalent jaw directions; choose a reachable one.
        equivalent = (delta, -delta) if candidate.get('mode') != 'diagonal' and abs(abs(delta)-90)<1e-6 else (delta,)
        sign = cfg.get('diagonal_servo_sign', cfg['servo_sign']) if candidate.get('mode') == 'diagonal' else cfg['servo_sign']
        for turn in equivalent:
            yaw=joints[4]+sign*turn
            if math.isfinite(yaw) and cfg['servo_min_deg']<=yaw<=cfg['servo_max_deg']:
                if candidate.get('mode') == 'diagonal' and cfg.get('continuous_rotation', False):
                    # 连续角度：按实测角度转 wrist_delta；前四轴用 45° 实测示教修正的**全量**，不再按比例缩小
                    # （缩小后夹爪中心补不回来，下探时单个手指会戳到积木）
                    wrist_delta = sign * turn
                    result = list(joints)
                    frac = 1.0
                    for _sample in cfg.get('uniform_taught_rotation', {}).get('samples', []):
                        if (abs(float(_sample.get('nominal_turn_deg', 0))) == 45
                                and float(_sample['turn_deg']) * wrist_delta > 0):
                            for i in range(4):
                                result[i] = joints[i] + _sample['joint_delta_deg'][i] * frac
                            break
                    if any(not math.isfinite(float(v)) or not 0 <= v <= 180 for v in result[:4]):
                        continue
                    result[4] = yaw
                    print('[抓取方向] mode=continuous delta=%.2f wrist=%.1f -> %.1f' % (turn, joints[4], yaw), flush=True)
                    return result
                if candidate.get('mode') in ('diagonal','orthogonal'):
                    uniform = uniform_taught_rotation(joints, sign * turn, cfg)
                    if uniform is not None:
                        return uniform
                if candidate.get('mode') == 'diagonal':
                    taught = taught_diagonal(joints, sign * turn, cfg)
                    if taught is not None:
                        return taught
                result = list(joints)
                offset = rotation_offset(sign * turn, cfg)
                if offset is not None and solve_compact is not None:
                    corrected = solve_compact(offset)
                    if (not corrected or len(corrected) != 6
                            or any(not math.isfinite(angle) or not 0 <= angle <= 180 for angle in corrected[:4])):
                        raise Ungraspable('UNGRASPABLE_COMPACT_IK')
                    result = list(corrected)
                    yaw = result[4] + sign * turn
                    if not math.isfinite(yaw) or not cfg['servo_min_deg'] <= yaw <= cfg['servo_max_deg']:
                        continue
                    print('[旋转XY补偿] turn=%.1f offset_mm=%s' % (sign*turn,offset),flush=True)
                elif abs(turn) > 1e-6:
                    print('[旋转XY补偿缺失] turn=%.1f；请使用 teach_rotation.py 实测带电旋转偏移' % (sign*turn),flush=True)
                    if cfg.get('require_rotation_compensation', False):
                        missing_compensation = True
                        continue
                result[4] = yaw
                print('[抓取方向] mode=%s delta=%.1f wrist=%.1f -> %.1f' % (candidate.get('mode','calibrated'),turn,joints[4],yaw),flush=True)
                return result
    if missing_compensation:
        print('[修正未匹配] candidates=%s；检查grasp_rotation.json是否与脚本同步' % [(c.get('mode'),c.get('delta')) for c in candidates],flush=True)
        raise Ungraspable('UNGRASPABLE_ROTATION_COMPENSATION_MISSING')
    raise Ungraspable('UNGRASPABLE_WRIST_LIMIT')
