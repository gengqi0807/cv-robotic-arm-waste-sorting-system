"""Verify camera images never reach the robot API."""
import unittest
from unittest.mock import Mock
from flask import Response
from frontend.app import create_app


class LocalGestureTests(unittest.TestCase):
    def test_only_login_context_is_forwarded(self):
        import cv2
        import numpy as np
        calls = []
        def robot(method, path, headers, body=b'', query=b''):
            calls.append((method, path, body))
            self.assertEqual((method, path, body), ('GET', '/api/web/context', b''))
            return Response('{"auth_required":true,"user":{"role":"operator","name":"test"}}',
                            mimetype='application/json')
        app = create_app(robot)
        model = Mock()
        model.recognize.return_value = {'gesture':'fist','confidence':.95,'actions_bound':False}
        app.extensions['static_gesture_recognizer'] = model
        photo = cv2.imencode('.jpg', np.zeros((60,80,3),dtype=np.uint8))[1].tobytes()
        response = app.test_client().post('/api/gesture/recognize',data=photo,content_type='image/jpeg')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json['intent'],'start')
        self.assertFalse(response.json['actions_bound'])
        model.recognize.assert_called_once()
        self.assertEqual(len(calls),1)

    def test_remote_backend_exposes_no_gesture_inference(self):
        from app import api_root
        from backend.app import create_app as create_backend
        app = create_backend({'TESTING':True}, connection_factory=lambda: None)
        self.assertEqual(app.test_client().post('/api/gesture/recognize').status_code,404)


class GestureWarmupTests(unittest.TestCase):
    def test_warmup_loads_and_runs_before_serving(self):
        from unittest.mock import patch
        from frontend.gesture_api import warmup_gesture_model, load_gesture_model
        from app import create_app as create_combined
        app = create_combined({'TESTING':True}, connection_factory=lambda:None)
        target = app.extensions['gesture_frontend']
        with patch('frontend.gesture_recognition.StaticGestureRecognizer') as factory:
            warmup_gesture_model(app)
            factory.assert_called_once_with(threshold=.8)
            factory.return_value.recognize.assert_called_once()
            self.assertIs(load_gesture_model(target), factory.return_value)
            factory.assert_called_once()

    def test_warmup_failure_leaves_login_available(self):
        from unittest.mock import patch
        from frontend.gesture_api import warmup_gesture_model
        app = create_app(lambda *a: Response('{"auth_required":true,"user":null}',mimetype='application/json'))
        with patch('frontend.gesture_recognition.StaticGestureRecognizer', side_effect=RuntimeError('missing model')):
            warmup_gesture_model(app)
        self.assertIn('missing model', app.extensions['gesture_startup_error'])
        self.assertEqual(app.test_client().get('/login').status_code,200)
