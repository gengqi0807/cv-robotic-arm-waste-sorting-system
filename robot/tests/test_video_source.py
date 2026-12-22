"""Offline tests: no device, listening socket or stream processes."""
import ast
import importlib.util
from pathlib import Path
import queue
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5'
spec = importlib.util.spec_from_file_location('robot_video', SRC / 'video_source.py')
video = importlib.util.module_from_spec(spec)
spec.loader.exec_module(video)


class VideoTests(unittest.TestCase):
    def test_latest_frame_replaces_queued_frame(self):
        source = video.VideoSource.__new__(video.VideoSource)
        source.pending = queue.Queue(maxsize=1)
        source.stopped = threading.Event()
        source.submit([1])
        source.submit([2])
        self.assertEqual(source.pending.get_nowait(), [2])

    def test_jpeg_mode_does_not_start_server(self):
        with patch.dict(video.os.environ, {'ROBOT_VIDEO_MODE': 'jpeg'}), \
             patch.object(video, 'ThreadingHTTPServer') as server:
            self.assertIsNone(video.VideoSource.from_env('test'))
        server.assert_not_called()

    def test_source_rejects_missing_token_without_binding(self):
        with patch.object(video, 'ThreadingHTTPServer') as server:
            with self.assertRaises(ValueError):
                video.VideoSource(token='')
        server.assert_not_called()

    def test_video_capture_is_independent_of_inference(self):
        captured = threading.Event()
        frames = iter([[1], [2], [3]])
        capture = Mock()
        def read():
            frame = next(frames, None)
            if frame is None:
                captured.set()
                return False, None
            return True, frame
        capture.read.side_effect = read
        source = Mock()
        camera = video.LatestCamera(capture, source)
        try:
            self.assertTrue(captured.wait(1))
            self.assertEqual(source.submit_capture.call_count, 3)
            self.assertEqual(camera.read(), (True, [3]))
        finally:
            camera.release()
        capture.release.assert_called_once()

    def test_detection_frame_is_published_then_expires(self):
        import numpy as np
        source = video.VideoSource.__new__(video.VideoSource)
        source.pending = queue.Queue(maxsize=1)
        source.stopped = threading.Event()
        source.overlay_lock = threading.Lock()
        source.overlay_frame = None
        source.overlay_updated = 0
        annotated = np.ones((2,2,3),dtype=np.uint8)
        raw = np.zeros_like(annotated)
        source.submit_annotated(annotated)
        source.submit_capture(raw)
        np.testing.assert_array_equal(source.pending.get_nowait(),annotated)
        source.overlay_updated -= 2
        source.submit_capture(raw)
        np.testing.assert_array_equal(source.pending.get_nowait(),raw)

    def test_current_entry_keeps_retry_and_tasks_and_finally_releases_camera(self):
        text = (SRC / 'main.py').read_text(encoding='utf8')
        tree = ast.parse(text)
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
        self.assertIn('install_arm_write_retry(arm)', text)
        self.assertIn('runner.run(top_color=top', text)
        self.assertIn('runner.run_carry(top_color=top', text)
        guarded = [node for node in ast.walk(main) if isinstance(node, ast.Try)
                   and 'capture.release()' in '\n'.join(ast.unparse(item) for item in node.finalbody)]
        self.assertEqual(len(guarded), 1)
        self.assertIn('LatestCamera(capture, video_source)', ast.unparse(guarded[0]))
        self.assertIn('video_source.close()', '\n'.join(ast.unparse(item) for item in guarded[0].finalbody))


if __name__ == '__main__':
    unittest.main()
