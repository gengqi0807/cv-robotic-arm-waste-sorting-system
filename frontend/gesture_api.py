"""PC-local gesture endpoint; only authentication context goes to robot API."""
from flask import jsonify, request


def register_gesture_api(app, view_context):
    gesture_intents = {
        'thumb_up': ('previous_feature', '上一功能'),
        'thumb_down': ('next_feature', '下一功能'),
        'palm': ('confirm', '确认'),
        'fist': ('start', '启动'),
    }

    @app.post('/api/gesture/recognize')
    def recognize_test_gesture():
        """Computer-camera test only: predicts intent; never queues commands."""
        origin = request.headers.get('Origin')
        if origin and origin.rstrip('/') != request.host_url.rstrip('/'):
            return jsonify(error='跨来源请求已拒绝。'), 403
        context = view_context()
        if context['auth_required'] and not context['user']:
            return jsonify(error='请先登录。'), 401
        if request.mimetype != 'image/jpeg':
            return jsonify(error='手势测试只接受 image/jpeg。'), 415
        if request.content_length is not None and request.content_length > 1024 * 1024:
            return jsonify(error='图片不能超过 1 MB。'), 413
        raw = request.get_data(cache=False)
        if not raw or len(raw) > 1024 * 1024:
            return jsonify(error='图片为空或超过 1 MB。'), 413
        try:
            import cv2
            import numpy as np
            frame = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                return jsonify(error='JPEG 图片无法解码。'), 400
            if frame.shape[0] > 1280 or frame.shape[1] > 1280:
                return jsonify(error='请将摄像头帧缩放到 1280 像素以内。'), 413
            recognizer = load_gesture_model(app)
            result = recognizer.recognize(frame)
        except ImportError:
            return jsonify(error='请在电脑当前 Python 环境安装 requirements-gesture.txt。'), 503
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            app.logger.exception('静态手势识别不可用')
            return jsonify(error='手势模型不可用：%s' % str(error)[:160]), 503
        intent, intent_name = gesture_intents.get(result.get('gesture'), (None, ''))
        return jsonify({**result, 'intent': intent, 'intent_name': intent_name,
                        'test_mode': True, 'actions_bound': False,
                        'message': '仅识别和显示映射，未发送任务命令。'})



def load_gesture_model(app):
    with app.extensions['gesture_recognizer_lock']:
        recognizer = app.extensions.get('static_gesture_recognizer')
        if recognizer is None:
            from .gesture_recognition import StaticGestureRecognizer
            recognizer = StaticGestureRecognizer(threshold=float(app.config['GESTURE_CONFIDENCE_THRESHOLD']))
            app.extensions['static_gesture_recognizer'] = recognizer
        return recognizer


def warmup_gesture_model(app):
    target = app.extensions.get('gesture_frontend', app)
    try:
        recognizer = load_gesture_model(target)
        import numpy as np
        recognizer.recognize(np.zeros((480, 640, 3), dtype=np.uint8))
        app.logger.info('Gesture model ready')
    except Exception as error:
        app.logger.exception('Gesture startup warmup failed')
        target.extensions['gesture_startup_error'] = str(error)
        print('[Gesture] Model unavailable; install PC requirements-gesture.txt or check model files.', flush=True)
