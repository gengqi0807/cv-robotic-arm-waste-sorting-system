"""PC-only face login for standalone use. Never authorizes robot commands."""
from pathlib import Path
import secrets
import threading

from flask import jsonify, request
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

ACCOUNTS = {
    'geng-qi': ('耿绮', 'manager', '班组长'),
    'zuo-yiwei': ('左逸伟', 'maintainer', '维护员'),
    'fei-xianghong': ('费翔鸿', 'operator', '操作员'),
    'liu-tianyue': ('刘天悦', 'operator', '操作员'),
}
COOKIE = 'sorting_local_session'


def _cv_model_path(path):
    """OpenCV 在 Windows 上读不了含中文的路径；必要时复制到纯 ASCII 临时目录再加载。"""
    import shutil
    import tempfile
    try:
        str(path).encode('ascii')
        return path
    except UnicodeEncodeError:
        pass
    cache = Path(tempfile.gettempdir()) / 'robot_face_models'
    cache.mkdir(parents=True, exist_ok=True)
    dst = cache / path.name
    try:
        if (not dst.is_file()) or dst.stat().st_size != path.stat().st_size:
            shutil.copy2(path, dst)
    except OSError:
        pass
    return dst


class LocalFaces:
    def __init__(self):
        import cv2
        import numpy as np
        directory = Path(__file__).resolve().parents[1] / 'data/faces'
        with np.load(directory / 'face_embeddings.npz', allow_pickle=False) as archive:
            self.ids = archive['operator_ids'].tolist()
            self.vectors = archive['vectors']
        if set(self.ids) != set(ACCOUNTS) or self.vectors.shape != (4,128) or not np.isfinite(self.vectors).all():
            raise ValueError('本机人脸登记模型格式不正确。')
        self.detector = cv2.FaceDetectorYN.create(str(_cv_model_path(directory/'face_detection_yunet_2023mar.onnx')), '', (320,320), .85)
        self.extractor = cv2.FaceRecognizerSF.create(str(_cv_model_path(directory/'face_recognition_sface_2021dec_int8.onnx')), '')

    def predict(self, image):
        import numpy as np
        self.detector.setInputSize((image.shape[1], image.shape[0]))
        _, faces = self.detector.detect(image)
        minimum = max(32, .12 * min(image.shape[:2]))
        faces = [] if faces is None else [f for f in faces if min(f[2:4]) >= minimum]
        if len(faces) != 1:
            return None, None
        feature = self.extractor.feature(self.extractor.alignCrop(image, faces[0])).reshape(-1)
        norm = np.linalg.norm(feature)
        if not np.isfinite(norm) or norm <= 0:
            return None, None
        scores = self.vectors @ (feature / norm)
        index = int(np.argmax(scores))
        return self.ids[index], 1 - float(np.clip(scores[index], -1, 1))


def register_local_auth(app):
    signer = URLSafeTimedSerializer(secrets.token_hex(32), salt='local-face-only')
    lock = threading.Lock()

    def local_user():
        try:
            identifier = signer.loads(request.cookies.get(COOKIE, ''), max_age=8*3600)
            name, role, role_name = ACCOUNTS[identifier]
            return dict(operator_id=identifier, name=name, role=role, role_name=role_name, local_only=True)
        except (BadSignature, SignatureExpired, KeyError, TypeError):
            return None

    @app.post('/api/local/auth/face/image')
    def local_face_login():
        origin = request.headers.get('Origin')
        if origin and origin.rstrip('/') != request.host_url.rstrip('/'):
            return jsonify(error='跨来源请求已拒绝。'), 403
        image = request.files.get('image')
        if image is None:
            return jsonify(error='请上传人脸图片。'), 400
        raw = image.read(2*1024*1024+1)
        if not raw or len(raw) > 2*1024*1024:
            return jsonify(error='图片为空或超过2MB。'), 413
        try:
            import cv2
            import numpy as np
            frame = cv2.imdecode(np.frombuffer(raw,dtype=np.uint8),cv2.IMREAD_COLOR)
            if frame is None:
                return jsonify(error='图片解码失败。'),400
            if max(frame.shape[:2]) > 1280:
                frame = cv2.resize(frame, (round(frame.shape[1]*1280/max(frame.shape[:2])),round(frame.shape[0]*1280/max(frame.shape[:2]))))
            with lock:
                model = app.extensions.get('local_face_recognizer')
                if model is None:
                    model = LocalFaces()
                    app.extensions['local_face_recognizer'] = model
                identifier, distance = model.predict(frame)
        except Exception as error:
            app.logger.warning('本机人脸模型不可用: %s',type(error).__name__)
            return jsonify(error='本机人脸模型不可用，请检查 data/faces 和 OpenCV 依赖。'),503
        if identifier is None:
            return jsonify(authorized=False,message='请保证画面中只有一张清晰、大小合适的有效人脸。'),422
        if identifier not in ACCOUNTS or distance is None or not np.isfinite(distance) or distance >= .45:
            return jsonify(authorized=False,message='未匹配到登记人员。'),401
        name, role, role_name = ACCOUNTS[identifier]
        response = jsonify(authorized=True,operator_id=identifier,name=name,role=role,role_name=role_name,local_only=True)
        response.set_cookie(COOKIE,signer.dumps(identifier),httponly=True,samesite='Lax',max_age=8*3600)
        response.headers['Cache-Control']='no-store'
        return response

    return local_user
