import unittest
import io
from threading import Thread
from unittest.mock import patch

from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

from app import create_app
from backend.app import create_app as create_backend
from frontend.app import create_app as create_frontend
from test_events_api import FakeConnection, FakeCursor, FakeDatabase, make_event


class WebCursor(FakeCursor):
    def execute(self, query, params=()):
        sql = " ".join(query.split())
        database = self.database
        if "FROM `session` s JOIN `user`" in sql:
            session = database.sessions.get(params[0])
            self.result = {**session, **database.users[session['operator_id']]} if session and session["expires_at_ms"] > params[1] else None
        elif sql.startswith("SELECT * FROM `user`"):
            self.result = database.users.get(params[0])
        elif sql.startswith("INSERT INTO `session`"):
            fields = ("session_id", "operator_id", "role", "expires_at_ms", "created_at")
            database.sessions[params[0]] = dict(zip(fields, params))
        elif sql.startswith("DELETE FROM `session` WHERE `session_id`"):
            database.sessions.pop(params[0], None)
        elif sql.startswith("INSERT INTO `auth_log`"):
            pass
        elif sql.startswith("SELECT * FROM `expression_config`"):
            self.result = database.expression_config.get(params[0])
        elif sql.startswith("INSERT INTO `expression_config`"):
            fields = ("operator_id", "enabled", "authorized", "action_id", "updated_at")
            database.expression_config[params[0]] = dict(zip(fields, params))
        elif sql.startswith("INSERT INTO `expression_log`"):
            database.expression_results.append(params[-1])
        else:
            super().execute(query, params)


class WebConnection(FakeConnection):
    def cursor(self):
        return WebCursor(self.database)


class WebAccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = generate_password_hash("test-password")

    def setUp(self):
        self.database = FakeDatabase()
        self.database.users = {
            role: {"operator_id": role, "name": {'operator': '费翔鸿', 'manager': '耿绮', 'maintainer': '左逸伟'}[role], "role": role, "status": "active",
                   "password_hash": self.password_hash, "badge_code": None}
            for role in ("operator", "manager", "maintainer")
        }
        self.database.sessions = {}
        self.database.expression_config = {}
        self.database.expression_results = []
        self.app = create_app({
            "TESTING": True,
            "WEB_AUTH_REQUIRED": True,
            "ROBOT_BRIDGE_TOKEN": "test-board-token",
            "FACE_TERMINAL_TOKEN": "test-terminal-token",
            "FACE_IMAGE_LOGIN_ENABLED": False,
        }, lambda: WebConnection(self.database))
        self.client = self.app.test_client()

    def login(self, role="operator"):
        response = self.client.post("/api/auth/password", json={"operator_id": role, "password": "test-password"})
        self.assertEqual(response.status_code, 200)
        return response

    def test_cookie_navigation_and_server_logout(self):
        self.assertEqual(self.client.get("/tasks").status_code, 302)
        self.assertEqual(self.client.post("/api/tasks/control", json={}).status_code, 401)
        response = self.login()
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertEqual(self.client.get("/login").location, "/tasks")
        page = self.client.get("/tasks")
        self.assertEqual(page.status_code, 200)
        self.assertIn("表情互动", page.get_data(as_text=True))
        self.assertEqual(self.client.get("/monitor").location, "/tasks")
        self.assertNotIn(response.json["session_id"], page.get_data(as_text=True))
        self.assertNotIn("export-csv", self.client.get("/records").get_data(as_text=True))
        self.assertEqual(self.client.get("/api/events/export").status_code, 403)
        self.assertEqual(self.client.post("/api/auth/logout", json={}).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/session").status_code, 401)
        self.assertFalse(self.database.sessions)

    def test_role_specific_routes_and_expiry(self):
        self.login("manager")
        self.assertEqual(self.client.get("/users").status_code, 200)
        monitor = self.client.get("/monitor")
        self.assertEqual(monitor.location, "/tasks")
        self.assertEqual(self.client.get("/tasks").status_code, 200)
        self.assertIn("export-csv", self.client.get("/records").get_data(as_text=True))
        response = self.login("maintainer")
        self.assertEqual(self.client.get("/maintain").status_code, 200)
        self.assertEqual(self.client.get("/monitor").location, "/tasks")
        self.assertEqual(self.client.get("/api/users").status_code, 403)
        self.database.sessions[response.json["session_id"]]["expires_at_ms"] = 0
        self.assertEqual(self.client.get("/maintain").status_code, 302)

    def test_board_token_and_authenticated_operator_keep_existing_task_contract(self):
        board = self.app.test_client()
        headers = {"Authorization": "Bearer test-board-token"}
        self.assertEqual(board.post("/api/robot/connect", headers=headers).status_code, 200)
        self.assertEqual(board.post("/api/events", json=make_event("case-1")).status_code, 401)
        self.assertEqual(board.post("/api/events", headers=headers, json=make_event("case-1")).status_code, 201)
        self.login()
        control = self.client.post("/api/tasks/control", json={
            "command": "start", "task_mode": "single", "request_id": "browser-1",
        })
        self.assertEqual(control.status_code, 200)
        self.assertEqual(board.get("/api/robot/poll", headers=headers).json["commands"][0]["command"], "start")

    def test_gesture_finish_blocks_new_tasks_until_matching_home_confirmation(self):
        headers = {"Authorization": "Bearer test-board-token"}
        board = self.app.test_client()
        boot = board.post("/api/robot/connect", headers=headers).json["boot_id"]
        self.login()

        def control(command, **extra):
            return self.client.post("/api/tasks/control", json={
                "command": command, "task_mode": "single", "request_id": command, **extra,
            })

        self.assertEqual(control("start").status_code, 200)
        stop = control("finish", return_to_initial=True)
        self.assertTrue(stop.json["reset_pending"])
        seq = stop.json["command_seq"]
        self.assertEqual(control("finish", return_to_initial=True).json["command_seq"], seq)
        commands = board.get("/api/robot/poll", headers=headers).json["commands"]
        self.assertEqual([(item["seq"], item["command"]) for item in commands], [(seq, "finish")])
        self.assertTrue(commands[0]["return_to_initial"])
        telemetry = {"task_state": "finished", "robot_state": "idle", "boot_id": boot}
        self.assertEqual(board.post("/api/robot/status", headers=headers, json=telemetry).status_code, 200)
        self.assertEqual(control("start").json["reason_code"], "RESET_PENDING")
        self.assertEqual(self.client.post("/api/tasks/action", json={"action": "stack"}).json["reason_code"],
                         "RESET_PENDING")
        telemetry["reset_seq"] = seq
        self.assertEqual(board.post("/api/robot/status", headers=headers, json=telemetry).status_code, 200)
        self.assertFalse(self.client.get("/api/tasks/state").json["reset_pending"])
        self.assertEqual(control("start").status_code, 200)

    def test_separate_frontend_preserves_cookie_and_download_headers(self):
        backend = create_backend(
            {"TESTING": True, "WEB_AUTH_REQUIRED": True},
            lambda: WebConnection(self.database),
        )
        self.assertEqual(backend.test_client().get("/stats").status_code, 404)
        server = make_server("127.0.0.1", 0, backend)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            frontend = create_frontend(backend_url=f"http://127.0.0.1:{server.server_port}")
            client = frontend.test_client()
            self.assertEqual(client.get("/stats").location, "/login")
            login = client.post(
                "/api/auth/password", headers={"Origin": "http://localhost"},
                json={"operator_id": "manager", "password": "test-password"},
            )
            self.assertEqual(login.status_code, 200)
            self.assertIn("HttpOnly", login.headers["Set-Cookie"])
            self.assertEqual(client.get("/stats").status_code, 200)
            download = client.get("/api/events/export?class_id=recyclable")
            self.assertEqual(download.status_code, 200)
            self.assertEqual(download.headers["Content-Disposition"], "attachment; filename=events.csv")
            self.assertEqual(client.post("/api/auth/logout").location, "/login")
            self.assertEqual(client.get("/api/auth/session").status_code, 401)
        finally:
            server.shutdown()
            worker.join()
            server.server_close()

    def test_face_result_requires_trusted_terminal_and_uses_server_clock(self):
        payload = {"operator_id": "operator", "auth_result": "success", "confidence": 0.95,
                   "terminal_id": "test-terminal", "timestamp_ms": 1}
        self.assertEqual(self.client.post("/api/auth/face", json=payload).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/face/image").status_code, 503)
        with patch("backend.web_access.now_ms", return_value=15000):
            response = self.client.post("/api/auth/face", json=payload,
                                        headers={"Authorization": "Bearer test-terminal-token"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["expires_at_ms"], 15000 + 8 * 60 * 60 * 1000)

    def test_expression_checks_bridge_state_and_records_simulated_result(self):
        headers = {"Authorization": "Bearer test-board-token"}
        self.login()
        payload = {"detected": True, "confidence": 0.95, "task_state": "idle"}
        self.assertEqual(self.client.post("/api/expression/trigger", json=payload).json["result"], "已关闭")
        response = self.client.post("/api/expression/config", json={
            "enabled": True, "authorized": True, "action_id": "smile_nod",
        })
        self.assertEqual(response.status_code, 200)
        idle_result = self.client.post("/api/expression/trigger", json=payload).json
        self.assertTrue(idle_result["triggered"])
        self.assertTrue(idle_result["simulated"])
        self.assertEqual(self.client.post("/api/robot/status", headers=headers, json={
            "task_state": "running", "robot_state": "running",
        }).status_code, 200)
        blocked = self.client.post("/api/expression/trigger", json=payload).json
        self.assertFalse(blocked["triggered"])
        self.assertEqual(blocked["result"], "分拣中禁止互动")
        self.assertEqual(self.app.extensions["robot_bridge"]["commands"], [])
        self.assertEqual(self.database.expression_results, ["已关闭", "success", "分拣中禁止互动"])

    def test_expression_recognition_queues_configured_action_for_device(self):
        headers = {"Authorization": "Bearer test-board-token"}
        self.login()

        def recognize():
            return self.client.post("/api/expression/recognize", data=b"jpeg",
                                    content_type="image/jpeg")

        self.assertEqual(recognize().status_code, 403)
        config = self.client.post("/api/expression/config", json={
            "enabled": True, "authorized": True, "action_id": "smile_nod",
        })
        self.assertEqual(config.status_code, 200)
        landmarks = [[.4, .3], [.6, .3], [.5, .4], [.45, .5], [.55, .5]]
        with patch("backend.expression_recognition.detect_smile", return_value=landmarks):
            offline = recognize()
            self.assertEqual(offline.status_code, 409)
            self.assertEqual(offline.json["landmarks"], landmarks)
            self.assertEqual(self.client.post("/api/robot/connect", headers=headers).status_code, 200)
            result = recognize()
            self.assertEqual(result.status_code, 200)
            self.assertTrue(result.json["triggered"])
            self.assertEqual(result.json["landmarks"], landmarks)
            self.assertEqual(recognize().status_code, 409)
        commands = self.client.get("/api/robot/poll", headers=headers).json["commands"]
        self.assertEqual([(cmd["command"], cmd["action"]) for cmd in commands], [("action", "smile_nod")])
        self.assertTrue(commands[0]["session_id"])
        self.assertEqual(self.database.expression_results, ["queued"])

    def test_face_image_proxy_session_and_rejections(self):
        import cv2
        import numpy as np
        from backend.train_face_model import NoFaceError
        from werkzeug.test import Client

        backend = create_backend({'TESTING': True, 'WEB_AUTH_REQUIRED': True,
                                  'FACE_IMAGE_LOGIN_ENABLED': True, 'FACE_CAMERA_SOURCE': 'browser',
                                  'FACE_THRESHOLD': '0.45'},
                                 lambda: WebConnection(self.database))
        def forward(method, path, headers, body=b'', query=b''):
            return Client(backend, use_cookies=False).open(path, method=method, headers=headers,
                                                         data=body, query_string=query.decode('ascii'))
        client = create_frontend(forward).test_client()
        photo = cv2.imencode('.jpg', np.zeros((64, 64, 3), dtype=np.uint8))[1].tobytes()
        def submit(origin='http://localhost'):
            return client.post('/api/auth/face/image', headers={'Origin': origin},
                               data={'image': (io.BytesIO(photo), 'face.jpg')})

        with patch('backend.train_face_model.FaceRecognizer') as recognizer:
            recognizer.return_value.predict.return_value = ('operator', 0.1)
            response = submit()
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json['authorized'])
            self.assertEqual(response.json['name'], '费翔鸿')
            self.assertEqual(response.json['role_name'], '操作员')
            self.assertIn('HttpOnly', response.headers['Set-Cookie'])
            self.assertEqual(client.get('/tasks').status_code, 200)
            self.assertEqual(client.get('/gesture-test').status_code, 200)
            self.assertIn('费翔鸿', client.get('/tasks').get_data(as_text=True))
            self.assertEqual(client.get('/api/web/context').json['user']['name'], '费翔鸿')
            self.assertEqual(client.get('/api/video/config', base_url='http://localhost').status_code, 200)
            self.assertEqual(submit('http://other.example').status_code, 403)
            client.post('/api/auth/logout', json={})
            recognizer.return_value.predict.return_value = ('operator', 0.8)
            self.assertEqual(submit().status_code, 401)
            self.assertFalse(self.database.sessions)
            recognizer.return_value.predict.side_effect = NoFaceError('no face')
            self.assertEqual(submit().status_code, 422)
            self.assertFalse(self.database.sessions)
        self.assertEqual(client.post('/api/auth/face/image', data={'image': (io.BytesIO(b'bad'), 'bad.jpg')}).status_code, 400)

    def test_robot_startup_pose_login_and_restart_gate(self):
        import cv2
        import numpy as np
        self.app.config.update(ROBOT_AUTH_POSE_REQUIRED=True, FACE_CAMERA_SOURCE='robot',
                               FACE_IMAGE_LOGIN_ENABLED=True, FACE_THRESHOLD='0.45')
        old = self.login()
        board = self.app.test_client()
        headers = {'Authorization': 'Bearer test-board-token'}
        with patch('backend.app.monotonic_time.time', return_value=4102444800):
            boot = board.post('/api/robot/connect', headers=headers).json
        # A session from the previous boot cannot control this process.
        self.assertEqual(self.client.get('/api/auth/session').status_code, 401)
        self.assertEqual(self.client.post('/api/auth/face/device').status_code, 409)
        self.assertEqual(board.post('/api/robot/auth-ready', headers=headers,
                                   json={'boot_id': 'wrong', 'ready': True}).status_code, 409)
        self.assertEqual(board.post('/api/robot/auth-ready', headers=headers,
                                   json={'boot_id': boot['boot_id'], 'ready': True}).status_code, 200)
        self.assertEqual(self.client.post('/api/auth/face/device').status_code, 409)  # no fresh image
        image = cv2.imencode('.jpg', np.zeros((64,64,3), dtype=np.uint8))[1].tobytes()
        with patch('backend.app.monotonic_time.time', return_value=4102444801):
            self.assertEqual(board.post('/api/robot/frame', headers={**headers, 'Content-Type':'image/jpeg',
                                        'X-Frame-Id':'auth_test'}, data=image).status_code, 200)
        with patch('backend.web_access.now_ms', return_value=4102444801000), patch('backend.train_face_model.FaceRecognizer') as model:
            model.return_value.predict.return_value = ('operator', 0.1)
            response = self.client.post('/api/auth/face/device')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json['name'], '费翔鸿')
        with patch('backend.web_access.now_ms', return_value=4102444801000):
            result = self.client.post('/api/tasks/control', json={'command':'start', 'task_mode':'continuous', 'request_id':'after-auth'})
            self.assertEqual(result.status_code, 200)
            commands = board.get('/api/robot/poll', headers=headers).json['commands']
            self.assertEqual(commands[0]['session_id'], response.json['session_id'])
            self.assertEqual(commands[0]['boot_id'], boot['boot_id'])
        new_boot = board.post('/api/robot/connect', headers=headers).json
        self.assertNotEqual(new_boot['boot_id'], boot['boot_id'])
        self.assertFalse(self.app.extensions['robot_bridge']['auth_pose_ready'])
        self.assertEqual(board.get('/api/robot/poll', headers=headers).json['commands'], [])

    def test_static_gesture_maps_are_report_only_and_login_required(self):
        import cv2
        import numpy as np
        photo = cv2.imencode('.jpg', np.zeros((120, 160, 3), dtype=np.uint8))[1].tobytes()
        guest = self.app.test_client()
        self.assertEqual(guest.post('/api/gesture/recognize', data=photo,
                                    content_type='image/jpeg').status_code, 401)
        self.login('operator')
        samples = [
            ('thumb_up', 'previous_feature'), ('thumb_down', 'next_feature'),
            ('palm', 'stop'), ('fist', 'start'), ('ok', None),
        ]
        with patch('frontend.gesture_recognition.StaticGestureRecognizer') as cls:
            cls.return_value.recognize.side_effect = [
                {'gesture': label, 'gesture_name': label, 'confidence': 0.93,
                 'reason': 'RECOGNIZED', 'hands': 1, 'inference_ms': 8.0}
                for label, _ in samples
            ]
            for label, expected in samples:
                response = self.client.post('/api/gesture/recognize', data=photo,
                                            content_type='image/jpeg',
                                            headers={'Origin': 'http://localhost'})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json['gesture'], label)
                self.assertEqual(response.json['intent'], expected)
                self.assertFalse(response.json['actions_bound'])
                self.assertTrue(response.json['test_mode'])
            cls.return_value.recognize.assert_called()
        self.assertEqual(self.app.extensions['robot_bridge']['commands'], [])
        self.assertEqual(self.database.rows, {})
        self.assertEqual(self.database.expression_results, [])
        self.assertEqual(self.client.post('/api/gesture/recognize', data=photo,
                         content_type='image/jpeg', headers={'Origin': 'http://other.example'}).status_code, 403)
        self.assertEqual(self.client.post('/api/gesture/recognize', json={}).status_code, 415)
        self.assertEqual(self.client.post('/api/gesture/recognize', data=b'bad',
                         content_type='image/jpeg').status_code, 400)
        self.assertEqual(self.client.post('/api/gesture/recognize', data=b'x'*(1024*1024+1),
                         content_type='image/jpeg').status_code, 413)

    def test_robot_camera_default_disables_browser_face_upload(self):
        self.app.config.update(FACE_CAMERA_SOURCE='robot', FACE_IMAGE_LOGIN_ENABLED=True)
        self.assertEqual(self.client.get('/api/web/context').json['face_camera_source'], 'robot')
        self.assertEqual(self.client.post('/api/auth/face/image').status_code, 409)
        self.assertIn('data-camera-source="browser"', self.client.get('/login').get_data(as_text=True))


class EnrolledAccountsTests(unittest.TestCase):
    def test_missing_accounts_inserted_once_and_existing_credentials_preserved(self):
        from backend.web_access import ensure_project_accounts
        from frontend.local_auth import ACCOUNTS
        from unittest.mock import MagicMock
        rows = {'geng-qi': {'status':'disabled','password_hash':'existing'}}
        cursor = MagicMock()
        selected = [None]
        def execute(sql, params=()):
            if sql.startswith('SELECT'):
                selected[0] = rows.get(params[0])
            else:
                self.assertNotIn(params[1],rows)
                rows[params[1]] = {'name':params[2],'role':params[3]}
        cursor.execute.side_effect = execute
        cursor.fetchone.side_effect = lambda:selected[0]
        cursor.__enter__.return_value = cursor
        connection = MagicMock()
        connection.cursor.return_value = cursor
        ensure_project_accounts(lambda:connection)
        ensure_project_accounts(lambda:connection)
        self.assertEqual(set(rows),set(ACCOUNTS))
        self.assertEqual(rows['geng-qi']['password_hash'],'existing')
        self.assertEqual(rows['geng-qi']['status'],'disabled')
