"""Static gesture recognition only. No task, database, camera or motor actions."""
from pathlib import Path
import math
import threading
import time

ROOT_DIR = Path(__file__).resolve().parents[1]

MODEL_DIR = ROOT_DIR / 'data' / 'gestures'
LABELS_ZH = {'thumb_up': '拇指向上', 'fist': '握拳', 'palm': '五指张开',
             'thumb_down': '拇指向下', 'thumb_index': '拇指与食指捏合',
             'ok': 'OK', 'nine': '数字9（按原模型标签）'}


def _ascii_model_path(path: Path) -> Path:
    """mediapipe 在 Windows 上读不了含中文的路径；必要时复制到纯 ASCII 临时目录再加载。"""
    try:
        str(path).encode('ascii')
        return path
    except UnicodeEncodeError:
        pass
    import shutil
    import tempfile
    cache = Path(tempfile.gettempdir()) / 'robot_gesture_models'
    cache.mkdir(parents=True, exist_ok=True)
    dst = cache / path.name
    try:
        if (not dst.is_file()) or dst.stat().st_size != path.stat().st_size:
            shutil.copy2(path, dst)
    except OSError:
        pass
    return dst


def normalize_landmarks(points):
    """Match car project's hand_utils: wrist origin, wrist-to-middle-MCP scale.

    Feature order is all 21 x, then all y, then all z (not interleaved xyz).
    """
    import numpy as np
    points = np.asarray(points, dtype=np.float32)
    if points.shape != (21, 3) or not np.isfinite(points).all():
        raise ValueError('需要 21 个有效的 xyz 手部关键点。')
    scale = float(np.linalg.norm(points[9] - points[0]))
    if scale < 1e-6:
        raise ValueError('手部关键点尺度无效。')
    return ((points - points[0]) / scale).T.reshape(1, 63)


class StaticGestureRecognizer:
    def __init__(self, model_dir=MODEL_DIR, threshold=0.8):
        if not math.isfinite(threshold) or not 0 < threshold <= 1:
            raise ValueError('threshold 必须在 (0, 1] 内。')
        import joblib
        import mediapipe as mp
        import numpy as np
        from mediapipe.tasks import python
        from mediapipe.tasks.python import vision
        from .gesture_mediapipe_compat import patch_windows_mediapipe_free_symbol
        patch_windows_mediapipe_free_symbol()
        self.mp = mp
        self.threshold = threshold
        self.lock = threading.Lock()
        directory = Path(model_dir)
        # Only load the retained, trusted local model package.
        bundle = joblib.load(directory / 'custom_gesture_classifier_svm.joblib')
        self.model, self.scaler = bundle['model'], bundle['scaler']
        self.labels = [str(label) for label in bundle['label_names']]
        if set(self.labels) != set(LABELS_ZH) or self.scaler.n_features_in_ != 63:
            raise ValueError('手势模型类别或特征格式与配置不一致。')
        if list(self.model.classes_) != list(range(len(self.labels))):
            raise ValueError('手势模型类别索引不匹配。')
        self.detector = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=python.BaseOptions(model_asset_path=str(_ascii_model_path(directory / 'hand_landmarker.task'))),
            running_mode=vision.RunningMode.IMAGE, num_hands=2,
            min_hand_detection_confidence=0.5, min_hand_presence_confidence=0.5))

    def recognize(self, frame):
        import cv2
        import numpy as np
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3 or frame.size == 0:
            raise ValueError('需要有效的 BGR 三通道图片。')
        started = time.perf_counter()
        with self.lock:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = self.detector.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb))
            hands = result.hand_landmarks
            label, candidate, confidence = 'unknown', None, 0.0
            reason = 'NO_HAND' if not hands else 'MULTIPLE_HANDS'
            if len(hands) == 1:
                points = [[point.x, point.y, point.z] for point in hands[0]]
                features = normalize_landmarks(points)
                probabilities = self.model.predict_proba(self.scaler.transform(features))[0]
                index = int(np.argmax(probabilities))
                candidate, confidence = self.labels[index], float(probabilities[index])
                if math.isfinite(confidence) and confidence >= self.threshold:
                    label, reason = candidate, 'RECOGNIZED'
                else:
                    reason = 'LOW_CONFIDENCE'
        return dict(gesture=label, gesture_name=LABELS_ZH.get(label, '未识别'),
                    candidate=candidate, confidence=confidence, reason=reason,
                    landmarks=[[[float(p.x), float(p.y), float(p.z)] for p in hand] for hand in hands],
                    hands=len(hands), inference_ms=round((time.perf_counter()-started)*1000, 1),
                    actions_bound=False)

    def close(self):
        with self.lock:
            self.detector.close()


def main():
    import argparse
    import json
    parser = argparse.ArgumentParser(description='独立静态手势识别：仅输出结果，不绑定任务操作')
    parser.add_argument('--image', type=Path, help='识别本地图片，不打开摄像头')
    parser.add_argument('--list', action='store_true', help='列出已配置类别，不加载模型')
    parser.add_argument('--threshold', type=float, default=0.8)
    args = parser.parse_args()
    if args.list:
        print(json.dumps(LABELS_ZH, ensure_ascii=False, indent=2))
        return
    if not args.image:
        parser.error('请指定 --image 或 --list；此工具不会自动打开共享摄像头。')
    import cv2
    import numpy as np
    frame = cv2.imdecode(np.frombuffer(args.image.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    recognizer = StaticGestureRecognizer(threshold=args.threshold)
    try:
        print(json.dumps(recognizer.recognize(frame), ensure_ascii=False, indent=2))
    finally:
        recognizer.close()


if __name__ == '__main__':
    main()
