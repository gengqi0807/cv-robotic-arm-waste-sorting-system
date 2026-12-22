import sys
from pathlib import Path
import unittest
from unittest.mock import Mock
import numpy as np
import cv2
SRC=Path(__file__).resolve().parents[1]/'ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5'
sys.path.insert(0,str(SRC))
from grasp_planner import settings,plan,apply_rotation
from vertical_grasp import prepare_grasp
class DefaultPolicyTests(unittest.TestCase):
    def test_adjacent_pair_uses_default_without_rotating_or_planning_vertical(self):
        cfg=settings();image=np.zeros((200,200,3),dtype=np.uint8)
        cv2.rectangle(image,(50,50),(100,100),(0,0,255),-1)
        choices=plan(image,[50,50,100,100],[[100,50,150,100]],cfg)
        pose=[82,25,84,1,84,30];rotate=Mock();vertical=Mock()
        result,path=prepare_grasp(pose,{'candidates':choices},cfg,rotate,vertical)
        self.assertEqual(result,pose);self.assertIsNone(path)
        rotate.assert_not_called();vertical.assert_not_called()
        self.assertFalse(cfg['vertical_90']['enabled'])
    def test_stale_ninety_candidate_cannot_enter_vertical_or_rotated_execution(self):
        cfg=settings();pose=[82,25,84,1,84,30];vertical=Mock()
        result,path=prepare_grasp(pose,{'candidates':[{'mode':'orthogonal','delta':90}]},cfg,lambda:[82,21,91,0,173,30],vertical)
        self.assertEqual(result,pose);self.assertIsNone(path);vertical.assert_not_called()
    def test_isolated_diagonal_keeps_existing_correction(self):
        cfg=settings();pose=[81,9,113,2,86,30];vertical=Mock()
        choices=[{'mode':'diagonal','delta':-45}]
        result,path=prepare_grasp(pose,{'candidates':choices},cfg,lambda:apply_rotation(pose,choices,cfg),vertical)
        self.assertEqual(result,[80,5,113,9,42,30]);self.assertIsNone(path);vertical.assert_not_called()
