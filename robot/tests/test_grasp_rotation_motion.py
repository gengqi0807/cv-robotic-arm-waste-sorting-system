import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch
ROOT=Path(__file__).resolve().parents[1]/'ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5'
class RotationMotionTests(unittest.TestCase):
    def module(self):
        spec=importlib.util.spec_from_file_location('motion_under_test',ROOT/'garbage_grap.py')
        mod=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{'Arm_Lib':Mock(),'arm_retry':Mock()}):spec.loader.exec_module(mod)
        return mod
    def test_high_pose_then_rotation_then_descent(self):
        mod=self.module();move=mod.garbage_grap_move();move.arm=Mock()
        move.arm.Arm_serial_servo_read.side_effect=[89,179]
        high=[90,80,30,45,179,30];low=[90,65,30,35,179,30]
        move.grab_close_joint=125;move.grap_joint=30
        with patch.object(mod.time,'sleep'):move.move(high,low,[44,29,63,29,89,30])
        calls=move.arm.mock_calls
        approach=next(i for i,c in enumerate(calls) if c[0]=='Arm_serial_servo_write6_array')
        rotate=next(i for i,c in enumerate(calls) if c[0]=='Arm_serial_servo_write')
        self.assertEqual(calls[approach].args[0][4],89)
        self.assertLess(approach,rotate)
        self.assertEqual(calls[rotate].args,(5,179,1000))
        self.assertEqual(calls[rotate+2].args[0],low)
    def test_bad_rotation_feedback_prevents_descent(self):
        mod=self.module();move=mod.garbage_grap_move();move.arm=Mock()
        move.arm.Arm_serial_servo_read.side_effect=[89]*9
        with patch.object(mod.time,'sleep'),self.assertRaisesRegex(RuntimeError,'禁止下探'):
            move.move([90,80,30,45,179,30],[90,65,30,35,179,30],[44,29,63,29,89,30])
        self.assertEqual(move.arm.Arm_serial_servo_write6_array.call_count,1)

    def test_read_error_recovers_without_second_write(self):
        mod=self.module();move=mod.garbage_grap_move();move.arm=Mock()
        move.arm.Arm_serial_servo_read.side_effect=[None,OSError(5,'I/O'),179]
        with patch.object(mod.time,'sleep'):move.rotate_wrist_verified(179)
        self.assertEqual(move.arm.Arm_serial_servo_write.call_count,1)
    def test_missing_position_reissues_same_target_once(self):
        mod=self.module();move=mod.garbage_grap_move();move.arm=Mock()
        move.arm.Arm_serial_servo_read.side_effect=[89]*4+[179]
        with patch.object(mod.time,'sleep'):move.rotate_wrist_verified(179)
        self.assertEqual([c.args for c in move.arm.Arm_serial_servo_write.call_args_list],[(5,179,1000)]*2)
    def test_no_feedback_prevents_blind_reissue(self):
        mod=self.module();move=mod.garbage_grap_move();move.arm=Mock()
        move.arm.Arm_serial_servo_read.return_value=None
        with patch.object(mod.time,'sleep'),self.assertRaisesRegex(RuntimeError,'反馈持续不可用'):
            move.rotate_wrist_verified(179)
        self.assertEqual(move.arm.Arm_serial_servo_write.call_count,1)

    def test_logged_wrist_target_is_preserved_during_reissue(self):
        mod=self.module();move=mod.garbage_grap_move();move.arm=Mock()
        target=161.48468704637912
        move.arm.Arm_serial_servo_read.side_effect=[72.484687]*4+[target]
        with patch.object(mod.time,'sleep'):move.rotate_wrist_verified(target)
        self.assertEqual([c.args for c in move.arm.Arm_serial_servo_write.call_args_list],[(5,target,1000)]*2)

    def test_real_ninety_target_survives_i2c_read_and_command_reissue(self):
        mod=self.module();move=mod.garbage_grap_move();move.arm=Mock()
        move.arm.Arm_serial_servo_read.side_effect=[OSError(5,'I2C'),72.5,72.5,72.5,161.5]
        with patch.object(mod.time,'sleep'):move.rotate_wrist_verified(161.5)
        self.assertEqual([c.args for c in move.arm.Arm_serial_servo_write.call_args_list],[(5,161.5,1000)]*2)
        move.arm.Arm_serial_servo_write6_array.assert_not_called()
