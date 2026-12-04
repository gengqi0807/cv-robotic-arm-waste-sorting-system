"""Process transient smile frames and debounce a smile per web session."""

from threading import Lock
from time import monotonic

EXPRESSION_ACTIONS = {"smile_wave", "smile_nod"}
SMILE_CASCADE = "haarcascade_smile.xml"
START_DEADLINE_MS = 1000


class SmileDetector:
    def __init__(self, model_dir):
        import cv2
        from pathlib import Path
        from .train_face_model import DETECTOR_FILENAME

        self.cv2 = cv2
        face_model = model_dir / DETECTOR_FILENAME
        paths = (model_dir / SMILE_CASCADE, Path(cv2.data.haarcascades) / SMILE_CASCADE)
        smile_model = next((path for path in paths if path.is_file()), None)
        if not face_model.is_file() or smile_model is None:
            raise RuntimeError("缺少 YuNet 或 OpenCV 笑脸检测器，请按 README 配置。")
        try:
            self.face = cv2.FaceDetectorYN.create(str(face_model), "", (320, 240), 0.85)
            self.smile = cv2.CascadeClassifier(str(smile_model))
        except cv2.error as error:
            raise RuntimeError("OpenCV 笑脸检测器无法加载。") from error
        if self.smile.empty():
            raise RuntimeError("OpenCV 笑脸检测器无法加载。")
        self.lock = Lock()

    def detect(self, frame):
        import numpy as np
        from .train_face_model import NoFaceError, single_face

        cv2 = self.cv2
        try:
            image = cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR)
        except cv2.error as error:
            raise ValueError("无法读取摄像头画面。") from error
        if image is None or min(image.shape[:2]) < 32:
            raise ValueError("无法读取摄像头画面。")
        h, w = image.shape[:2]
        scale = min(1, 480 / max(h, w))
        if scale < 1:
            image = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))),
                               interpolation=cv2.INTER_AREA)
        h, w = image.shape[:2]
        with self.lock:
            try:
                x, y, width, height = single_face(self.face, image)[:4]
            except NoFaceError:
                return None
            except cv2.error as error:
                raise RuntimeError("YuNet 无法处理摄像头画面。") from error
            left, right = max(0, round(x + width * 0.12)), min(w, round(x + width * 0.88))
            top, bottom = max(0, round(y + height * 0.50)), min(h, round(y + height * 0.98))
            mouth = image[top:bottom, left:right]
            if mouth.size == 0:
                return None
            gray = cv2.equalizeHist(cv2.cvtColor(mouth, cv2.COLOR_BGR2GRAY))
            boxes = self.smile.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=18,
                                               minSize=(max(18, gray.shape[1] // 3), 9))
            return len(boxes) > 0


class SmileGate:
    def __init__(self):
        self.lock = Lock()
        self.sessions = {}

    def observe(self, session_id, smiling):
        now = monotonic()
        with self.lock:
            for key, (seen, _, _, _) in list(self.sessions.items()):
                if now - seen > 120:
                    del self.sessions[key]
            seen, positive, neutral, held = self.sessions.get(session_id, (now, 0, 0, False))
            if now - seen > 1.5:
                positive = neutral = 0
            positive = positive + 1 if smiling is True else 0
            neutral = neutral + 1 if smiling is False else 0
            if neutral >= 3:
                held = False
            trigger = positive >= 2 and not held
            self.sessions[session_id] = (now, positive, neutral, held or trigger)
            return trigger
