"""Detect a smile in a single frame without retaining the image."""
from pathlib import Path


def _cv_model_path(path: Path) -> Path:
    """OpenCV 在 Windows 上读不了含中文的路径；必要时复制到纯 ASCII 临时目录再加载。"""
    try:
        str(path).encode("ascii")
        return path
    except UnicodeEncodeError:
        pass
    import shutil
    import tempfile
    cache = Path(tempfile.gettempdir()) / "robot_face_models"
    cache.mkdir(parents=True, exist_ok=True)
    dst = cache / path.name
    try:
        if (not dst.is_file()) or dst.stat().st_size != path.stat().st_size:
            shutil.copy2(path, dst)
    except OSError:
        pass
    return dst


def detect_smile(raw, model_dir):
    import cv2
    import numpy as np

    frame = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None or max(frame.shape[:2]) > 1280:
        raise ValueError("JPEG 无法解码或画面尺寸超过 1280 像素。")

    width, height = frame.shape[1], frame.shape[0]
    try:
        face_model = cv2.FaceDetectorYN.create(
            str(_cv_model_path(Path(model_dir) / "face_detection_yunet_2023mar.onnx")), "", (width, height), 0.85
        )
        smile_model = cv2.CascadeClassifier(str(Path(cv2.data.haarcascades) / "haarcascade_smile.xml"))
        if smile_model.empty():
            raise RuntimeError("OpenCV smile cascade is missing")
        _, faces = face_model.detect(frame)
        if faces is None or len(faces) != 1:
            return None

        face = faces[0]
        x, y, face_width, face_height = map(int, face[:4])
        mouth = frame[max(0, y + face_height // 2):min(height, y + face_height),
                      max(0, x):min(width, x + face_width)]
        if min(mouth.shape[:2]) < 25:
            return None
        gray = cv2.cvtColor(mouth, cv2.COLOR_BGR2GRAY)
        if len(smile_model.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=15)) == 0:
            return None
    except cv2.error as error:
        raise RuntimeError("OpenCV expression detection failed") from error

    # YuNet returns two eyes, the nose tip and two mouth corners.
    landmarks = face[4:14].reshape(5, 2)
    return np.clip(landmarks / [width, height], 0, 1).tolist()
