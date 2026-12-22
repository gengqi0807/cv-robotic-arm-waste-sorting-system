import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('powered_rotation',ROOT/'teach_rotation.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class PoweredRotationTests(unittest.TestCase):
    def test_only_wrist_moves_in_small_steps(self):
        arm=Mock();arm.Arm_serial_servo_read.side_effect=[90,100,100,110,110,120,120,130,130,135,135]
        with patch.object(m.time,'sleep'):m.turn_wrist(arm,135)
        self.assertEqual([c.args for c in arm.Arm_serial_servo_write.call_args_list],[(5,100,800),(5,110,800),(5,120,800),(5,130,800),(5,135,800)])
        arm.Arm_Button_Mode.assert_not_called()
        arm.Arm_serial_servo_write6_array.assert_not_called()
    def test_limit_rejects_before_write(self):
        arm=Mock()
        with self.assertRaises(ValueError):m.turn_wrist(arm,280)
        arm.Arm_serial_servo_write.assert_not_called()
    def test_bad_feedback_aborts(self):
        arm=Mock();arm.Arm_serial_servo_read.side_effect=[90]*13
        with patch.object(m.time,'sleep'),self.assertRaises(RuntimeError):m.turn_wrist(arm,135)
        self.assertEqual(arm.Arm_serial_servo_write.call_count,2)
    def test_late_feedback_is_polled_without_new_command(self):
        arm=Mock();arm.Arm_serial_servo_read.side_effect=[90,90,98,100]
        with patch.object(m.time,'sleep'):
            self.assertEqual(m.turn_wrist(arm,100),100)
        self.assertEqual(arm.Arm_serial_servo_write.call_count,1)
    def test_stationary_first_write_retries_identical_target(self):
        arm=Mock();arm.Arm_serial_servo_read.side_effect=[90]+[90]*6+[100,100]
        with patch.object(m.time,'sleep'):m.turn_wrist(arm,100)
        self.assertEqual([c.args for c in arm.Arm_serial_servo_write.call_args_list],[(5,100,800)]*2)
    def test_partial_movement_does_not_retry(self):
        arm=Mock();arm.Arm_serial_servo_read.side_effect=[90]+[93]*6
        with patch.object(m.time,'sleep'),self.assertRaises(RuntimeError):m.turn_wrist(arm,100)
        self.assertEqual(arm.Arm_serial_servo_write.call_count,1)
    def test_wrong_direction_aborts_immediately(self):
        arm=Mock();arm.Arm_serial_servo_read.side_effect=[90,80]
        with patch.object(m.time,'sleep'),self.assertRaisesRegex(RuntimeError,'方向异常'):m.turn_wrist(arm,100)
        self.assertEqual(arm.Arm_serial_servo_write.call_count,1)
    def test_samples_roundtrip_and_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'parallel_grasp.json'
            m.write_samples(path,{'45':[3,-2],'90':[4,-3]},1,0,90)
            first=path.read_bytes()
            m.write_samples(path,{'45':[2,-1]},-1,90,90)
            backups=list(path.parent.glob('*.bak'))
            self.assertEqual(len(backups),1)
            self.assertEqual(backups[0].read_bytes(),first)


class PlacementTests(unittest.TestCase):
    def exercise(self, answers):
        helper=Mock();helper.read_pose.return_value=[90,90,30,40,90,30]
        arm=Mock()
        with patch.dict('sys.modules',{'teach_motion':helper}),patch('builtins.input',side_effect=answers):
            result=m.prepare_position(arm)
        return result,helper,arm
    def test_release_then_lock_before_wrist_commands(self):
        result,helper,arm=self.exercise(['ready','','locked'])
        self.assertTrue(result)
        self.assertEqual([c.args[1] for c in helper.set_learning_mode.call_args_list],[True,False])
        arm.Arm_serial_servo_write.assert_not_called()
    def test_cancel_before_release(self):
        result,helper,_=self.exercise(['q'])
        self.assertFalse(result)
        helper.set_learning_mode.assert_not_called()
    def test_cancel_after_release_still_locks(self):
        result,helper,_=self.exercise(['ready','q'])
        self.assertFalse(result)
        self.assertEqual([c.args[1] for c in helper.set_learning_mode.call_args_list],[True,False])
    def test_interrupt_during_placement_still_locks(self):
        helper=Mock()
        with patch.dict('sys.modules',{'teach_motion':helper}),patch('builtins.input',side_effect=['ready',KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):m.prepare_position(Mock())
        self.assertEqual([c.args[1] for c in helper.set_learning_mode.call_args_list],[True,False])
