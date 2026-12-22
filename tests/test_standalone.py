import io
import unittest
from unittest.mock import Mock
from flask import Response
from frontend.app import create_app
from frontend.backend_client import BackendUnavailable


class StandaloneTests(unittest.TestCase):
    def test_no_robot_local_face_login_and_no_remote_command(self):
        import cv2
        import numpy as np
        calls=[]
        def remote(method,path,headers,body=b'',query=b''):
            calls.append((method,path))
            raise BackendUnavailable('offline')
        app=create_app(remote)
        client=app.test_client()
        page=client.get('/login')
        self.assertEqual(page.status_code,200)
        self.assertIn('data-camera-source="browser"',page.text)
        self.assertIn('id="camera-open"',page.text)
        self.assertNotIn('id="password-form"',page.text)
        model=Mock()
        model.predict.return_value=('geng-qi',.1)
        app.extensions['local_face_recognizer']=model
        raw=cv2.imencode('.jpg',np.zeros((100,100,3),dtype=np.uint8))[1].tobytes()
        login=client.post('/api/local/auth/face/image',data={'image':(io.BytesIO(raw),'face.jpg')})
        self.assertEqual(login.status_code,200)
        self.assertTrue(login.json['local_only'])
        self.assertEqual(login.json['name'],'耿绮')
        self.assertIn('sorting_local_session=',login.headers['Set-Cookie'])
        count=len(calls)
        self.assertEqual(client.get('/gesture-test').status_code,200)
        self.assertEqual(client.post('/api/tasks/control',json={'command':'start'}).status_code,409)
        self.assertEqual(len(calls),count)
        self.assertEqual(client.get('/login').location,'/gesture-test')
        client.post('/api/auth/logout')
        self.assertEqual(client.get('/gesture-test').status_code,302)

    def test_ready_robot_preferred_and_unknown_face_rejected(self):
        def remote(method,path,headers,body=b'',query=b''):
            if path=='/api/web/context':
                return Response('{"user":null,"auth_required":true,"face_image_login_enabled":true,"face_camera_source":"robot"}',mimetype='application/json')
            return Response(b'image',mimetype='image/jpeg')
        client=create_app(remote).test_client()
        self.assertIn('data-camera-source="browser"',client.get('/login').text)
        self.assertNotIn('id="password-form"',client.get('/login').text)

    def test_local_face_unknown_does_not_create_session(self):
        import cv2
        import numpy as np
        app=create_app(lambda *a: (_ for _ in ()).throw(BackendUnavailable()))
        client=app.test_client()
        model=Mock();app.extensions['local_face_recognizer']=model
        raw=cv2.imencode('.jpg',np.zeros((100,100,3),dtype=np.uint8))[1].tobytes()
        for value,expected in [((None,None),422),(('geng-qi',.8),401)]:
            model.predict.return_value=value
            result=client.post('/api/local/auth/face/image',data={'image':(io.BytesIO(raw),'face.jpg')})
            self.assertEqual(result.status_code,expected)
            self.assertNotIn('Set-Cookie',result.headers)


class CombinedSessionTests(unittest.TestCase):
    def setUp(self):
        import cv2
        import numpy as np
        from app import create_app as combined_app
        self.app = combined_app({'TESTING':True, 'WEB_AUTH_REQUIRED':True}, connection_factory=lambda: None)
        frontend = self.app.extensions['gesture_frontend']
        model = Mock()
        model.predict.return_value = ('geng-qi', .1)
        frontend.extensions['local_face_recognizer'] = model
        self.client = self.app.test_client()
        raw = cv2.imencode('.jpg',np.zeros((100,100,3),dtype=np.uint8))[1].tobytes()
        self.assertEqual(self.client.post('/api/local/auth/face/image', data={'image':(io.BytesIO(raw),'face.jpg')}).status_code,200)

    def test_logout_clears_local_identity_in_combined_mode(self):
        response = self.client.post('/api/auth/logout')
        self.assertEqual(response.location, '/login')
        cookies = response.headers.getlist('Set-Cookie')
        self.assertTrue(any(c.startswith('sorting_local_session=;') for c in cookies))
        self.assertTrue(any(c.startswith('sorting_session=;') for c in cookies))
        page = self.client.get('/login')
        self.assertEqual(page.status_code,200)
        self.assertNotIn('id="password-form"',page.text)
        self.assertEqual(self.client.get('/gesture-test').status_code,302)

    def test_local_manager_users_page_stays_on_page_when_api_unavailable(self):
        page = self.client.get('/users')
        self.assertEqual(page.status_code,200)
        self.assertIn('data-page="users"',page.text)
        response = self.client.get('/api/users')
        self.assertEqual(response.status_code,409)
        self.assertTrue(response.json['local_only'])
        self.assertIsNone(response.location)


class ProductionStartupTests(unittest.TestCase):
    def test_cli_config_enables_auth_even_with_old_environment(self):
        from app import create_app as combined_app, production_auth_config
        from unittest.mock import patch
        with patch.dict('os.environ', {'WEB_AUTH_REQUIRED':'0','FACE_IMAGE_LOGIN_ENABLED':'0','ROBOT_AUTH_POSE_REQUIRED':'0'}):
            app = combined_app(production_auth_config(), connection_factory=lambda:None)
        response = app.test_client().get('/api/web/context')
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json['auth_required'])
        self.assertTrue(response.json['face_image_login_enabled'])
        self.assertEqual(response.json['face_camera_source'],'browser')
        self.assertTrue(app.config['ROBOT_AUTH_POSE_REQUIRED'])
        self.assertEqual(app.test_client().get('/tasks').status_code,302)


class CombinedOriginTests(unittest.TestCase):
    def test_browser_origins_preserved_and_foreign_origin_rejected(self):
        from app import create_app as combined_app, production_auth_config
        app = combined_app({**production_auth_config(), 'TESTING':True}, connection_factory=lambda:None)
        client = app.test_client()
        for origin in ('http://127.0.0.1:5000','http://192.168.137.101:5000','http://localhost:5000'):
            response = client.post('/api/auth/face/image',base_url=origin,headers={'Origin':origin})
            self.assertEqual(response.status_code,409)  # pose guard, not origin rejection
        response = client.post('/api/auth/face/image',base_url='http://127.0.0.1:5000',headers={'Origin':'http://foreign.example'})
        self.assertEqual(response.status_code,403)
