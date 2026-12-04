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
