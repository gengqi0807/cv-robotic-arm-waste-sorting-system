import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
import numpy as np
SRC=Path(__file__).resolve().parents[1]/'ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5'
sys.path.insert(0,str(SRC))
from vertical_grasp import VerticalPlanner, prepare_grasp
from grasp_planner import Ungraspable

class VerticalTests(unittest.TestCase):
    def setUp(self):
        self.planner=VerticalPlanner()
        self.original=[90,30,30,30,90,30]
        self.cfg={'servo_min_deg':10,'servo_max_deg':260,'fallback_to_default_grasp':True,'vertical_90':{'enabled':True}}
    def test_same_xy_descending_z_downward_tool_and_joint_limits(self):
        path=self.planner.plan(self.original,179,{})
        target,_=self.planner.fk(self.original,.12)
        zs=[]
        for pose in path:
            xyz,axis=self.planner.fk(pose,.12)
            self.assertLess(np.linalg.norm(xyz[:2]-target[:2]),.001)
            self.assertLess(axis[2],-.999)
            self.assertTrue(all(0<=v<=180 for v in pose[:4]))
            self.assertEqual(pose[4],179)
            zs.append(xyz[2])
        self.assertTrue(all(a>b for a,b in zip(zs,zs[1:])))
        self.assertAlmostEqual(zs[0]-zs[-1],.025,delta=.002)
    def test_former_radius_rejection_now_solves_with_small_tilt(self):
        original=[82,25,84,1,84,30]
        rotated=[82,21,91,0,173,30]
        pose,path=prepare_grasp(original,{'candidates':[{}]},self.cfg,lambda:rotated)
        self.assertIsNotNone(path)
        self.assertEqual(pose[4],173)
        center,_=self.planner.fk(original,.12)
        self.assertGreater(np.linalg.norm(center[:2]),.165)
        for point in path:
            xyz,axis=self.planner.fk(point,.12)
            tilt=np.degrees(np.arccos(np.clip(-axis[2],-1,1)))
            self.assertLessEqual(tilt,26)
            self.assertLess(np.linalg.norm(xyz[:2]-center[:2]),.001)
    def test_invalid_tilt_limit_is_configuration_error(self):
        with self.assertRaisesRegex(Ungraspable,'CONFIG'):
            self.planner.plan(self.original,179,{'max_tool_tilt_deg':80})
    def test_clearance_failure_falls_back_without_rotation_attempt(self):
        rotate=Mock()
        pose,path=prepare_grasp(self.original,{'error':'UNGRASPABLE_NO_CLEAR_DIRECTION'},self.cfg,rotate)
        self.assertEqual(pose,self.original);self.assertIsNone(path);rotate.assert_not_called()
    def test_failed_compensation_falls_back(self):
        def rotate():raise Ungraspable('UNGRASPABLE_ROTATION_COMPENSATION_MISSING')
        self.assertEqual(prepare_grasp(self.original,{'candidates':[{}]},self.cfg,rotate),(self.original,None))
    def test_fortyfive_branch_unchanged(self):
        rotated=[89,26,30,37,134,30]
        factory=Mock()
        self.assertEqual(prepare_grasp(self.original,{'candidates':[{}]},self.cfg,lambda:rotated,factory),(rotated,None))
        factory.assert_not_called()
    def test_invalid_default_cannot_move(self):
        with self.assertRaises(Ungraspable):prepare_grasp(None,None,self.cfg,Mock())
    def test_successful_vertical_passed_to_executor(self):
        path=self.planner.plan(self.original,179,{})
        model=Mock();model.plan.return_value=path
        result,actual=prepare_grasp(self.original,{'candidates':[{}]},self.cfg,lambda:[90,30,30,30,179,30],lambda:model)
        self.assertEqual(result,path[-1]);self.assertIs(actual,path)
    def test_execution_ascends_reverse_path_and_checks_feedback(self):
        spec=importlib.util.spec_from_file_location('vertical_motion',SRC/'garbage_grap.py')
        module=importlib.util.module_from_spec(spec)
        from unittest.mock import patch
        with patch.dict(sys.modules,{'Arm_Lib':Mock(),'arm_retry':Mock()}):spec.loader.exec_module(module)
        mover=module.garbage_grap_move();mover.arm=Mock()
        high=[90,40,30,20,179,30];low=[90,30,30,30,179,30]
        expected=[high,low]
        mover.verify_pose=Mock()
        mover.arm.Arm_serial_servo_read.side_effect=[89,179,125]
        with patch.object(module.time,'sleep'):mover.move(high,low,[44,29,63,29,89,30],vertical_path=expected)
        arrays=[call.args[0] for call in mover.arm.Arm_serial_servo_write6_array.call_args_list]
        self.assertEqual(arrays[1],low)
        self.assertEqual(arrays[2],high[:5]+[125])
        self.assertEqual(mover.verify_pose.call_count,3)

    def test_vertical_io_error_is_not_converted_to_default_grasp(self):
        planner=Mock();planner.plan.side_effect=OSError(5,'I2C error')
        with self.assertRaises(OSError):
            prepare_grasp(self.original,{'candidates':[{}]},self.cfg,lambda:[90,30,30,30,179,30],lambda:planner)
    def test_actual_log_unreachable_uses_horizontal(self):
        original=[71.02,48.115,47.739,16.425,72.484687,30]
        rotated=[71.02,44.115,54.739,15.425,161.484687,30]
        planner=Mock();planner.plan.side_effect=Ungraspable('UNGRASPABLE_VERTICAL_TOO_FAR')
        pose,path=prepare_grasp(original,{'candidates':[{}]},self.cfg,lambda:rotated,lambda:planner)
        self.assertEqual(pose,original);self.assertIsNone(path)

    def test_configuration_error_is_not_treated_as_unreachable(self):
        planner=Mock();planner.plan.side_effect=Ungraspable('UNGRASPABLE_VERTICAL_CONFIG')
        with self.assertRaises(RuntimeError):
            prepare_grasp(self.original,{'candidates':[{}]},self.cfg,lambda:[90,30,30,30,179,30],lambda:planner)
    def test_solver_error_is_not_treated_as_unreachable(self):
        planner=Mock();planner.plan.side_effect=ValueError('bad model')
        with self.assertRaises(ValueError):
            prepare_grasp(self.original,{'candidates':[{}]},self.cfg,lambda:[90,30,30,30,179,30],lambda:planner)
