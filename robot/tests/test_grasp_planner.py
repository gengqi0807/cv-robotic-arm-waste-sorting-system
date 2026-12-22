import importlib.util
from pathlib import Path
import unittest
import cv2
import numpy as np
ROOT=Path(__file__).resolve().parents[1]/'ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5'
spec=importlib.util.spec_from_file_location('planner',ROOT/'grasp_planner.py');p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.image=np.zeros((200,200,3),dtype=np.uint8)
        corners=cv2.boxPoints(((100,100),(40,25),30)).astype(np.int32)
        cv2.fillConvexPoly(self.image,corners,(0,0,255))
        self.cfg={**p.settings(),'calibrated':True,'open_span_px':65,'finger_length_px':35,'require_rotation_compensation':False}
        self.cfg.pop('uniform_taught_rotation',None)
    def test_slanted_contour_yaw(self):
        candidates=p.plan(self.image,[75,75,125,125],[],self.cfg)
        joints=p.apply_rotation([90,90,30,40,90,30],candidates,self.cfg)
        self.assertGreater(abs(joints[4]-90),20)
    def test_surrounded_target_rejected(self):
        with self.assertRaises(p.Ungraspable):
            p.plan(self.image,[75,75,125,125],[[50,50,150,150]],self.cfg)
    def test_uncalibrated_isolated_preserves_wrist(self):
        cfg={**self.cfg,'calibrated':False}
        candidates=p.plan(self.image,[75,75,125,125],[],cfg)
        joints=[90,90,30,40,89,30]
        self.assertEqual(p.apply_rotation(joints,candidates,cfg),joints)
    def orthogonal_scene(self):
        image=np.zeros((200,200,3),dtype=np.uint8)
        cv2.rectangle(image,(75,75),(125,125),(0,0,255),-1)
        return image,{**self.cfg,'calibrated':False}
    def test_horizontal_neighbour_selects_ninety(self):
        image,cfg=self.orthogonal_scene()
        candidates=p.plan(image,[75,75,125,125],[[128,75,178,125]],cfg)
        self.assertTrue(all(abs(c['delta'])==90 for c in candidates))
        joints=p.apply_rotation([90,90,30,40,89,30],candidates,cfg)
        self.assertEqual(joints[4],179)
    def test_vertical_neighbour_keeps_original_direction(self):
        image,cfg=self.orthogonal_scene()
        candidates=p.plan(image,[75,75,125,125],[[75,128,125,178]],cfg)
        self.assertEqual(candidates[0]['delta'],0)
    def test_both_directions_blocked_rejected(self):
        image,cfg=self.orthogonal_scene()
        with self.assertRaisesRegex(p.Ungraspable,'NO_CLEAR_DIRECTION'):
            p.plan(image,[75,75,125,125],[[128,75,178,125],[75,128,125,178]],cfg)

    def test_compact_rotation_uses_corrected_ik_only_for_configured_turn(self):
        cfg = {**self.cfg, 'calibrated': False, 'compact_offsets_mm': {'90': [4, -3]}}
        cfg['servo_max_deg'] = 180
        original = [90, 90, 30, 40, 89, 30]
        corrected = [92, 91, 29, 42, 88, 30]
        seen = []

        def solve(offset):
            seen.append(offset)
            return corrected

        candidates = [{'delta': -90, 'mode': 'orthogonal'}]
        result = p.apply_rotation(original, candidates, cfg, solve)
        self.assertEqual(result, [92, 91, 29, 42, 178, 30])
        self.assertEqual(seen, [[4, -3]])
        self.assertEqual(p.apply_rotation(original, [{'delta': 0, 'legacy': True}], cfg, solve), original)
        self.assertEqual(p.apply_rotation(original, [{'delta': 0, 'mode': 'orthogonal'}], cfg, solve), original)
        self.assertEqual(len(seen), 1)
        with self.assertRaisesRegex(p.Ungraspable, 'COMPACT_IK'):
            p.apply_rotation(original, candidates, cfg, lambda _: None)

    def test_compact_offset_rotates_with_target_bearing(self):
        for pos, expected in (((0, .1), (.004, .097)), ((.1, 0), (.097, -.004))):
            actual = p.compensated_xy(pos, pos, [4, -3])
            np.testing.assert_allclose(actual, expected)
    def test_overlap_rejected(self):
        image,cfg=self.orthogonal_scene()
        with self.assertRaises(p.Ungraspable):
            p.plan(image,[75,75,125,125],[[120,75,170,125]],cfg)
    def test_equivalent_rotation_respects_joint_limit(self):
        cfg={**self.cfg,'servo_max_deg':180}
        result=p.apply_rotation([90,90,30,40,89,30],[{'delta':-90}],cfg)
        self.assertEqual(result[4],179)
    def test_joint_limit_rejected(self):
        with self.assertRaisesRegex(p.Ungraspable,'WRIST_LIMIT'):
            p.apply_rotation([90,90,0,0,260,30],[{'delta':50}],self.cfg)
    def test_no_contour_rejected(self):
        with self.assertRaises(p.Ungraspable):
            p.plan(np.zeros_like(self.image),[75,75,125,125],[],self.cfg)

    def test_blocked_first_target_yields_to_another_stable_target_with_clearance(self):
        targets = {'Red': (0, .02), 'Blue': (.03, .03)}
        blocked = {'error': 'UNGRASPABLE_NO_CLEAR_DIRECTION'}
        clear = {'xy': targets['Blue'], 'candidates': [{'delta': 90}]}
        self.assertEqual(p.choose_stable_target(targets, {'Red': blocked, 'Blue': clear}), 'Blue')
        self.assertEqual(p.choose_stable_target(targets, {'Red': clear, 'Blue': clear}), 'Red')
        self.assertEqual(p.choose_stable_target(targets, {'Red': blocked}), 'Red')
        self.assertEqual(p.choose_stable_target(targets, {
            'Red': blocked, 'Blue': {**clear, 'xy': (.01, .02)},
        }), 'Red')

    def test_diagonal_calibration_uses_detected_angle_at_different_locations(self):
        cfg = {**self.cfg, 'calibrated': False, 'diagonal_servo_sign': -1}
        for center in ((55, 65), (140, 125)):
            image = np.zeros_like(self.image)
            corners = cv2.boxPoints((center, (44, 24), 45)).astype(np.int32)
            cv2.fillConvexPoly(image, corners, (0, 0, 255))
            x, y = center
            candidates = p.plan(image, [x-30, y-30, x+30, y+30], [], cfg)
            self.assertTrue(all(candidate['mode'] == 'diagonal' for candidate in candidates))
            result = p.apply_rotation([90, 90, 30, 40, 90, 30], candidates, cfg)
            self.assertAlmostEqual(abs(result[4] - 90), 45, delta=3)

    def test_diagonal_calibration_preserves_ordinary_and_parallel_grasps(self):
        image, cfg = self.orthogonal_scene()
        box = [75, 75, 125, 125]
        for neighbours in ([], [[128, 75, 178, 125]]):
            self.assertEqual(
                p.plan(image, box, neighbours, cfg),
                p.plan(image, box, neighbours, {**cfg, 'diagonal_servo_sign': -1}),
            )


class TouchingAndOffsetTests(PlannerTests):
    def test_zero_gap_pair_can_rotate(self):
        image,cfg=self.orthogonal_scene()
        choices=p.plan(image,[75,75,125,125],[[125,75,175,125]],cfg)
        self.assertTrue(all(abs(c['delta'])==90 for c in choices))
    def test_row_of_three_has_clear_orthogonal_direction(self):
        image,cfg=self.orthogonal_scene()
        self.assertTrue(p.plan(image,[75,75,125,125],[[25,75,75,125],[125,75,175,125]],cfg))
    def test_each_target_in_tight_two_by_two_is_blocked(self):
        boxes=[[50,50,100,100],[100,50,150,100],[50,100,100,150],[100,100,150,150]]
        for i,box in enumerate(boxes):
            image=np.zeros((200,200,3),dtype=np.uint8)
            cv2.rectangle(image,tuple(box[:2]),tuple(box[2:]),(0,0,255),-1)
            with self.assertRaisesRegex(p.Ungraspable,'NO_CLEAR_DIRECTION'):
                p.plan(image,box,[b for j,b in enumerate(boxes) if j!=i],{**self.cfg,'calibrated':False})
    def test_three_in_L_has_at_least_one_accessible_target(self):
        boxes=[[50,50,100,100],[100,50,150,100],[50,100,100,150]]
        accessible=0
        for i,box in enumerate(boxes):
            image=np.zeros((200,200,3),dtype=np.uint8)
            cv2.rectangle(image,tuple(box[:2]),tuple(box[2:]),(0,0,255),-1)
            try:
                p.plan(image,box,[b for j,b in enumerate(boxes) if j!=i],{**self.cfg,'calibrated':False})
                accessible+=1
            except p.Ungraspable:pass
        self.assertGreater(accessible,0)
    def test_45_enabled_without_separate_sign_file(self):
        cfg={**self.cfg,'calibrated':False,'diagonal_enabled':True}
        image=np.zeros_like(self.image)
        corners=cv2.boxPoints(((100,100),(44,24),45)).astype(np.int32)
        cv2.fillConvexPoly(image,corners,(0,0,255))
        candidates=p.plan(image,[70,70,130,130],[],cfg)
        self.assertTrue(all(c['mode']=='diagonal' for c in candidates))
    def test_measured_45_offset_recomputes_all_ik_axes(self):
        cfg={**self.cfg,'compact_offsets_mm':{'45':[3,-2]}}
        from unittest.mock import Mock
        solve=Mock(return_value=[92,85,35,42,90,30])
        actual=p.apply_rotation([90,90,30,40,90,30],[{'delta':45,'mode':'diagonal'}],cfg,solve)
        solve.assert_called_once_with([3,-2])
        self.assertEqual(actual,[92,85,35,42,135,30])
    def test_eccentricity_interpolation_and_signed_samples(self):
        cfg={'compact_offsets_mm':{'90':[4,-3],'-90':[-3,-4]}}
        np.testing.assert_allclose(p.rotation_offset(90,cfg),[4,-3])
        self.assertIsNotNone(p.rotation_offset(45,cfg))
        self.assertNotEqual(p.rotation_offset(45,cfg),p.rotation_offset(-45,cfg))
        self.assertIsNone(p.rotation_offset(-45,{'compact_offsets_mm':{'90':[4,-3]}}))
    def test_strict_mode_reports_missing_measurement(self):
        with self.assertRaisesRegex(p.Ungraspable,'COMPENSATION_MISSING'):
            p.apply_rotation([90,90,30,40,90,30],[{'delta':45,'mode':'diagonal'}],{**self.cfg,'require_rotation_compensation':True})


class MeasuredOffsetTests(unittest.TestCase):
    def test_exact_samples_tolerate_contour_noise_without_unmeasured_interpolation(self):
        cfg={'compact_offsets_mm':{'45':[3,-2],'90':[4,-3]},'interpolate_rotation_offsets':False}
        np.testing.assert_allclose(p.rotation_offset(44.6,cfg),[3,-2])
        self.assertIsNone(p.rotation_offset(30,cfg))
        self.assertIsNone(p.rotation_offset(-45,cfg))


    def test_powered_calibration_loads_direction_and_requires_measured_offsets(self):
        import tempfile
        import json
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            (folder/'grasp_rotation.json').write_text(json.dumps({'servo_sign':1,'reference_image_deg':0}))
            (folder/'parallel_grasp.json').write_text(json.dumps({'version':1,'offsets_mm':{'45':[3,-2]},'measurement':'powered_wrist_manual_ruler','servo_sign':-1,'reference_image_deg':90}))
            with patch.object(p,'__file__',str(folder/'grasp_planner.py')):
                cfg=p.settings()
            self.assertEqual(cfg['servo_sign'],-1)
            self.assertEqual(cfg['diagonal_servo_sign'],-1)
            self.assertEqual(cfg['reference_image_deg'],90)
            self.assertTrue(cfg['require_rotation_compensation'])
            self.assertFalse(cfg['interpolate_rotation_offsets'])


class UserTaughtPairTests(unittest.TestCase):
    def setUp(self):
        self.cfg={**p.settings(),'require_rotation_compensation':True}
    def test_reproduces_first_five_axes_and_preserves_gripper(self):
        actual=p.apply_rotation([81,9,113,2,86,30],[{'delta':-45,'mode':'diagonal'}],self.cfg)
        self.assertEqual(actual,[80,5,113,9,42,30])
    def test_outside_taught_region_does_not_apply(self):
        self.assertIsNone(p.taught_diagonal([110,60,40,30,86,30],-45,self.cfg))
    def test_opposite_direction_does_not_apply(self):
        self.assertIsNone(p.taught_diagonal([81,9,113,2,86,30],45,self.cfg))
    def test_ninety_does_not_apply(self):
        self.assertIsNone(p.taught_diagonal([81,9,113,2,86,30],-90,self.cfg))
    def test_nearby_negative_joint_rejected(self):
        with self.assertRaisesRegex(p.Ungraspable,'JOINT_LIMIT'):
            p.taught_diagonal([81,3,113,2,86,30],-45,{**self.cfg,'taught_diagonal_pairs':[{'normal':[81,9,113,2,86,115],'diagonal':[80,5,113,9,42,106],'pose_tolerance_deg':6}]})


class UniformTrialTests(unittest.TestCase):
    def setUp(self):self.cfg=p.settings()
    def test_near_robot_ninety_reproduces_latest_measured_pose(self):
        result=p.apply_rotation([82,25,84,1,84,30],[{'mode':'orthogonal','delta':90}],self.cfg)
        self.assertEqual(result,[82,21,91,0,173,30])
    def test_center_negative_fortyfive(self):
        result=p.apply_rotation([81,9,113,2,86,30],[{'mode':'diagonal','delta':-45}],self.cfg)
        self.assertEqual(result,[80,5,113,9,42,30])
    def test_opposite_reuses_translation_but_reverses_wrist(self):
        result=p.apply_rotation([81,9,113,2,86,30],[{'mode':'diagonal','delta':45}],self.cfg)
        self.assertEqual(result,[80,5,113,9,130,30])
    def test_workspace_trial_has_no_pose_neighbourhood_gate(self):
        result=p.apply_rotation([100,60,50,30,90,30],[{'mode':'diagonal','delta':-45}],self.cfg)
        self.assertEqual(result,[99,56,50,37,46,30])
    def test_limits_are_not_clamped_or_bypassed(self):
        with self.assertRaisesRegex(p.Ungraspable,'JOINT_LIMIT'):
            p.apply_rotation([81,2,113,2,86,30],[{'mode':'diagonal','delta':-45}],self.cfg)
    def test_regular_grasp_unchanged(self):
        pose=[81,9,113,2,86,30]
        self.assertEqual(p.apply_rotation(pose,[{'legacy':True,'delta':0}],self.cfg),pose)


class DiagonalClassificationTests(unittest.TestCase):
    def test_noisy_fortyfive_matches_teaching_after_clearance_at_actual_direction(self):
        cfg=p.settings()
        for angle in (34,39,42,45,48,52,56):
            image=np.zeros((220,220,3),dtype=np.uint8)
            corners=cv2.boxPoints(((110,110),(50,30),angle)).astype(np.int32)
            cv2.fillConvexPoly(image,corners,(0,0,255))
            candidates=p.plan(image,[70,70,150,150],[],cfg)
            self.assertTrue(candidates)
            self.assertTrue(all(abs(c['delta'])==45 for c in candidates))
            actual=p.apply_rotation([81,9,113,2,86,30],candidates,cfg)
            self.assertIn(actual[4],(42,130))
            self.assertEqual(actual[:4],[80,5,113,9])
    def test_noisy_case_with_obstacle_still_rejected(self):
        cfg=p.settings()
        image=np.zeros((220,220,3),dtype=np.uint8)
        corners=cv2.boxPoints(((110,110),(50,30),42)).astype(np.int32)
        cv2.fillConvexPoly(image,corners,(0,0,255))
        with self.assertRaises(p.Ungraspable):
            p.plan(image,[70,70,150,150],[[60,60,160,160]],cfg)
    def test_nominal_ninety_uses_measured_eightynine(self):
        cfg=p.settings();cfg['uniform_taught_rotation']['angle_tolerance_deg']=.1
        result=p.apply_rotation([82,25,84,1,84,30],[{'mode':'orthogonal','delta':90}],cfg)
        self.assertEqual(result,[82,21,91,0,173,30])


class OffCenterPairTests(unittest.TestCase):
    def test_left_center_right_staggered_pair_requires_orthogonal_grasp(self):
        cfg=p.settings()
        # A neighbour touching the side near one corner used to miss the
        # middle-only finger strip and incorrectly leave the zero-turn option.
        for x in (40,280,480):
            for y in (40,200,340):
                for dy in (-40,0,40):
                    image=np.zeros((480,640,3),dtype=np.uint8)
                    box=[x,y,x+50,y+50]
                    cv2.rectangle(image,(x,y),(x+50,y+50),(0,0,255),-1)
                    neighbour=[x+50,y+dy,x+100,y+dy+50]
                    candidates=p.plan(image,box,[neighbour],cfg)
                    self.assertTrue(all(abs(c['delta'])==90 for c in candidates),(box,dy,candidates))
                    result=p.apply_rotation([100,60,50,30,90,30],candidates,cfg)
                    self.assertEqual(result[4],179)
    def test_vertical_pair_keeps_horizontal_closing_direction(self):
        cfg=p.settings()
        for x in (40,480):
            image=np.zeros((480,640,3),dtype=np.uint8)
            cv2.rectangle(image,(x,200),(x+50,250),(0,0,255),-1)
            choices=p.plan(image,[x,200,x+50,250],[[x,250,x+50,300]],cfg)
            self.assertEqual(choices[0]['delta'],0)
