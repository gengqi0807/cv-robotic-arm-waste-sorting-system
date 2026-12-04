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
