import importlib.util
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout

ROOT = Path(__file__).resolve().parents[1]
def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class RetryTests(unittest.TestCase):
    def test_all_copies_and_interfaces(self):
        for relative in ('arm_retry.py', 'arm_basic/arm_retry.py', 'ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5/arm_retry.py'):
            retry = load(ROOT / relative, 'retry')
            for name, args in [('Arm_serial_servo_write',(6,125,1000)), ('Arm_serial_servo_write6',(90,90,90,90,90,30,1000)), ('Arm_serial_servo_write6_array',([90]*6,1000))]:
                for kind in ('printed', 'raised', 'permanent'):
                    calls = []
                    def vendor(*actual):
                        calls.append(actual)
                        if len(calls) == 1 or kind == 'permanent':
                            if kind == 'raised':
                                raise OSError(5, 'Input/output error')
                            print('Arm_serial_servo_write I2C error')
                    arm = type('Arm', (), {})()
                    setattr(arm, name, vendor)
                    retry.install_arm_write_retry(arm, delay=0)
                    wrapped = getattr(arm, name)
                    retry.install_arm_write_retry(arm, delay=0)
                    self.assertIs(wrapped, getattr(arm, name))
                    with redirect_stdout(io.StringIO()):
                        if kind == 'permanent':
                            with self.assertRaises(retry.ArmWriteError):
                                wrapped(*args)
                        else:
                            wrapped(*args)
                    self.assertEqual(calls, [args, args])
    def test_argument_errors_are_not_retried(self):
        retry = load(ROOT / 'arm_retry.py', 'retry')
        arm = type('Arm', (), {})()
        def vendor(joints, duration):
            raise TypeError('bad pose')
        arm.Arm_serial_servo_write6_array = vendor
        retry.install_arm_write_retry(arm, delay=0)
        with self.assertRaises(TypeError):
            arm.Arm_serial_servo_write6_array([], 1000)

class LauncherTests(unittest.TestCase):
    def test_selected_pc_and_direct_precheck(self):
        launcher = load(ROOT / 'tools/start_system.py', 'launcher')
        for argv, env, expected in [([], {'SSH_CONNECTION':'192.168.137.101 1 192.168.137.100 22'}, '192.168.137.101'), (['--pc-ip','192.168.137.104'], {'SSH_CLIENT':'192.168.137.101 1 22'}, '192.168.137.104'), ([], {'ROBOT_BRIDGE_URL':'http://192.168.137.103:5000'}, '192.168.137.103')]:
            with patch.dict(os.environ, env, clear=True), patch('sys.argv', ['start_system.py'] + argv), patch.object(launcher.os, 'execvp') as execute:
                launcher.main()
                self.assertEqual(execute.call_args.args[1][-1], expected)
        response = io.BytesIO(json.dumps({'auth_required':True}).encode())
        with patch.dict(os.environ, {'SSH_CLIENT':'192.168.137.102 1 22'}, clear=True), patch('sys.argv',['start_system.py','--check-only']), patch.object(launcher.urllib.request,'build_opener') as build, redirect_stdout(io.StringIO()):
            build.return_value.open.return_value.__enter__.return_value = response
            launcher.main()
            self.assertEqual(build.call_args.args[0].proxies, {})
            self.assertEqual(build.return_value.open.call_args.args[0], 'http://192.168.137.102:5000/api/web/context')

if __name__ == '__main__':
    unittest.main()
