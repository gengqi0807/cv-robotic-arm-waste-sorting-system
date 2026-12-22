"""URDF-based local Cartesian descent for the 90-degree grasp only.

Uses the same (servo_degrees - 90) convention as dofbot_server FK.
No motor access; all waypoints must be validated before execution.
"""
import math
from pathlib import Path
import xml.etree.ElementTree as ET
import numpy as np
from grasp_planner import Ungraspable

def rotation(axis, angle):
    axis=np.asarray(axis,dtype=float);axis=axis/np.linalg.norm(axis)
    x,y,z=axis;c=math.cos(angle);s=math.sin(angle);t=1-c
    return np.array([[t*x*x+c,t*x*y-s*z,t*x*z+s*y],[t*x*y+s*z,t*y*y+c,t*y*z-s*x],[t*x*z-s*y,t*y*z+s*x,t*z*z+c]])

class VerticalPlanner:
    def __init__(self, urdf=None):
        urdf=Path(urdf) if urdf else Path(__file__).resolve().parents[2]/'dofbot_moveit/urdf/dofbot.urdf'
        document=ET.parse(urdf).getroot();self.chain=[]
        for i in range(1,6):
            joint=document.find("joint[@name='joint%d']"%i)
            if joint is None:raise Ungraspable('UNGRASPABLE_VERTICAL_URDF')
            origin=joint.find('origin');xyz=list(map(float,origin.get('xyz','0 0 0').split()));rpy=list(map(float,origin.get('rpy','0 0 0').split()))
            transform=np.eye(4)
            transform[:3,:3]=rotation([0,0,1],rpy[2])@rotation([0,1,0],rpy[1])@rotation([1,0,0],rpy[0])
            transform[:3,3]=xyz
            self.chain.append((transform,list(map(float,joint.find('axis').get('xyz').split()))))

    def fk(self, joints, tool):
        transform=np.eye(4)
        for (origin,axis),angle in zip(self.chain,joints[:5]):
            turn=np.eye(4);turn[:3,:3]=rotation(axis,math.radians(angle-90))
            transform=transform@origin@turn
        direction=transform[:3,2]
        return transform[:3,3]+tool*direction,direction

    def solve(self, xyz, wrist, tool, seed, tilt_deg=0):
        # Vertical is s2+s3+s4=90; allow a bounded constant tool tilt.
        # Restrict the solution to the supported elbow branch; no angle clamps
        # are applied to the returned pose.
        best=None
        seeds=[np.asarray(seed[:3],dtype=float)]
        seeds.extend(np.array([seed[0],a,b],dtype=float) for a,b in ((10,30),(20,50),(40,30),(60,20)))
        def pose(q):return [float(q[0]),float(q[1]),float(q[2]),float(90+tilt_deg-q[1]-q[2]),float(wrist),30.0]
        for initial in seeds:
            q=initial.copy()
            for _ in range(100):
                candidate=pose(q);point,axis=self.fk(candidate,tool);error=np.asarray(xyz)-point
                if np.linalg.norm(error)<.0008:
                    if all(0<=v<=180 for v in candidate[:4]) and axis[2]<-math.cos(math.radians(abs(tilt_deg)+1)):
                        cost=float(np.linalg.norm(np.asarray(candidate[:4])-np.asarray(seed[:4])))
                        if best is None or cost<best[0]:best=(cost,candidate)
                    break
                jacobian=np.empty((3,3))
                for i in range(3):
                    shifted=q.copy();shifted[i]+=.05
                    jacobian[:,i]=(self.fk(pose(shifted),tool)[0]-point)/.05
                step=jacobian.T@np.linalg.solve(jacobian@jacobian.T+np.eye(3)*1e-7,error)
                q+=np.clip(step,-4,4)
                q[0]=np.clip(q[0],0,180);q[1:]=np.clip(q[1:],0,180)
        if best is None:raise Ungraspable('UNGRASPABLE_VERTICAL_IK')
        return best[1]

    def plan(self, original, wrist, cfg):
        tool=float(cfg.get('tool_length_m',.12));lift=float(cfg.get('lift_m',.025));spacing=float(cfg.get('step_m',.005))
        max_tilt=float(cfg.get('max_tool_tilt_deg',25))
        if (not .05<=tool<=.2 or not .01<=lift<=.05 or not .002<=spacing<=.01
                or not math.isfinite(max_tilt) or not 0<=max_tilt<=30):
            raise Ungraspable('UNGRASPABLE_VERTICAL_CONFIG')
        center,_=self.fk(original,tool)
        if not np.isfinite(center).all():
            raise Ungraspable('UNGRASPABLE_VERTICAL_CONFIG')
        # A radius cutoff was rejecting targets before an IK attempt. Decide
        # reachability by solving and validating the complete path instead.
        angles=[0.0]
        magnitude=5.0
        while magnitude<max_tilt:
            angles.extend((magnitude,-magnitude));magnitude+=5
        if max_tilt>0:angles.extend((max_tilt,-max_tilt))
        failure=None
        for tilt in angles:
            try:
                path=self.path_at_tilt(center,original,wrist,tool,lift,spacing,tilt)
                print('[90度近垂直轨迹] radius_model_m=%.3f tilt_deg=%.1f wrist=%.2f points=%d' %
                      (np.linalg.norm(center[:2]),tilt,wrist,len(path)),flush=True)
                return path
            except Ungraspable as error:
                failure=error
        print('[近垂直规划无解] 已尝试倾角=%s，最后原因=%s' % (angles,failure),flush=True)
        raise Ungraspable('UNGRASPABLE_VERTICAL_IK')

    def path_at_tilt(self, center, original, wrist, tool, lift, spacing, tilt):
        count=math.ceil(lift/spacing)
        path=[];seed=original
        axis_limit=-math.cos(math.radians(abs(tilt)+1))
        for i in range(count+1):
            target=center+np.array([0,0,lift*(1-i/count)])
            result=self.solve(target,wrist,tool,seed,tilt_deg=tilt)
            point,axis=self.fk(result,tool)
            if np.linalg.norm(point-target)>.001 or axis[2]>axis_limit:
                raise Ungraspable('UNGRASPABLE_VERTICAL_VALIDATION')
            if path:
                previous=path[-1]
                if max(abs(a-b) for a,b in zip(previous[:4],result[:4]))>10:
                    raise Ungraspable('UNGRASPABLE_VERTICAL_JUMP')
                for fraction in (.25,.5,.75):
                    middle=[a+(b-a)*fraction for a,b in zip(previous,result)]
                    position,direction=self.fk(middle,tool)
                    if np.linalg.norm(position[:2]-center[:2])>.0015 or direction[2]>axis_limit:
                        raise Ungraspable('UNGRASPABLE_VERTICAL_INTERPOLATION')
            result[5]=original[5];path.append(result);seed=result
        return path


def prepare_grasp(original, candidate, cfg, rotate, make_vertical=None):
    """Planning failures fall back BEFORE movement; hardware failures do not."""
    if not original or len(original)!=6 or any(not math.isfinite(float(v)) for v in original):
        raise Ungraspable('UNGRASPABLE_IK_UNAVAILABLE')
    if any(not 0<=v<=180 for v in original[:4]) or not cfg['servo_min_deg']<=original[4]<=cfg['servo_max_deg']:
        raise Ungraspable('UNGRASPABLE_DEFAULT_JOINT_LIMIT')
    try:
        if not candidate or candidate.get('error'):
            raise Ungraspable((candidate or {}).get('error','UNGRASPABLE_STALE_PLAN'))
        if any(c.get('default_only') for c in candidate.get('candidates',[])):
            return list(original),None
        rotated=rotate()
        is_ninety = 80<=abs(rotated[4]-original[4])<=100
        if is_ninety and cfg.get('adjacent_default_grasp',False):
            print('[并排90度已停用] 使用原腕角和默认抓取路径',flush=True)
            return list(original),None
        if is_ninety and cfg.get('vertical_90',{}).get('enabled',False):
            try:
                planner=make_vertical() if make_vertical else VerticalPlanner()
                path=planner.plan(original,rotated[4],cfg.get('vertical_90',{}))
                return path[-1],path
            except Ungraspable as error:
                # Only explicit kinematic/path failures allow horizontal fallback.
                # I/O, configuration and solver implementation faults must propagate.
                unreachable = {
                    'UNGRASPABLE_VERTICAL_TOO_FAR', 'UNGRASPABLE_VERTICAL_IK',
                    'UNGRASPABLE_VERTICAL_VALIDATION', 'UNGRASPABLE_VERTICAL_JUMP',
                    'UNGRASPABLE_VERTICAL_INTERPOLATION',
                }
                if str(error) not in unreachable:
                    raise RuntimeError('垂直规划异常，禁止当作不可达回退：%s' % error) from error
                if not cfg.get('fallback_to_default_grasp',True):
                    raise RuntimeError('垂直不可达，默认抓取回退已禁用：%s' % error) from error
                print('[垂直不可达回退] %s；目标wrist=%.2f改为默认横向wrist=%.2f' %
                      (error,rotated[4],original[4]),flush=True)
                return list(original),None
        return rotated,None
    except Ungraspable as error:
        if not cfg.get('fallback_to_default_grasp',True):raise
        print('[默认抓取回退] %s；使用原逆解和原腕角，不暂停任务' % error,flush=True)
        return list(original),None
