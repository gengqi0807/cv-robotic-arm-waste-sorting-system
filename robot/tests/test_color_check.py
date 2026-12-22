import importlib.util
from pathlib import Path
import unittest
import numpy as np
ROOT=Path(__file__).resolve().parents[1]/'ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5'
spec=importlib.util.spec_from_file_location('color_check',ROOT/'color_check.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class ColorTests(unittest.TestCase):
    def test_bgr_colors(self):
        for bgr,name in [((0,0,255),'Red'),((255,0,0),'Blue'),((0,255,0),'Green'),((0,255,255),'Yellow')]:
            frame=np.full((80,80,3),bgr,dtype=np.uint8)
            self.assertEqual(module.observed_color(frame,[0,0,80,80])[0],name)
    def test_gray_is_unknown(self):
        self.assertIsNone(module.observed_color(np.full((80,80,3),128,dtype=np.uint8),[0,0,80,80])[0])
