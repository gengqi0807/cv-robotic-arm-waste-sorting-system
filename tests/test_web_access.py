import unittest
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
            self.result = session if session and session["expires_at_ms"] > params[1] else None
        elif sql.startswith("SELECT * FROM `user`"):
            self.result = database.users.get(params[0])
        elif sql.startswith("INSERT INTO `session`"):
            fields = ("session_id", "operator_id", "role", "expires_at_ms", "created_at")
            database.sessions[params[0]] = dict(zip(fields, params))
        elif sql.startswith("DELETE FROM `session` WHERE `session_id`"):
            database.sessions.pop(params[0], None)
        elif sql.startswith("INSERT INTO `auth_log`"):
            pass
        elif "FROM `expression_config` WHERE `operator_id`" in sql:
            self.result = database.expression_config.get(params[0])
        elif sql.startswith("INSERT INTO `expression_config`"):
            fields = ("operator_id", "enabled", "action_id", "updated_at")
            database.expression_config[params[0]] = dict(zip(fields, params))
        elif sql.startswith("INSERT INTO `expression_log`"):
            fields = ("log_id", "operator_id", "action_id", "triggered_at_ms", "result")
            database.expression_log[params[0]] = dict(zip(fields, params))
        elif sql.startswith("SELECT * FROM `expression_log`"):
            self.result = [row for row in reversed(database.expression_log.values()) if row["operator_id"] == params[0]]
        elif sql.startswith("UPDATE expression_log"):
            database.expression_log[params[1]]["result"] = params[0]
        elif sql.startswith("SELECT 1 FROM `expression_config`"):
            operator, action, session_id, now = params
            config = database.expression_config[operator]
            session = database.sessions.get(session_id)
            user = database.users[operator]
            self.result = (config["enabled"] and config["action_id"] == action
                           and session and session["operator_id"] == operator and session["expires_at_ms"] > now
                           and user["status"] == "active" and user["role"] == "operator")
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
            role: {"operator_id": role, "role": role, "status": "active",
                   "password_hash": self.password_hash, "badge_code": None}
            for role in ("operator", "manager", "maintainer")
        }
        self.database.sessions = {}
        self.database.expression_config = {}
        self.database.expression_log = {}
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
        self.assertEqual(monitor.status_code, 200)
        self.assertIn('id="camera-image"', monitor.get_data(as_text=True))
        self.assertNotIn('id="start-task"', monitor.get_data(as_text=True))
        self.assertNotIn('data-action="rgb"', monitor.get_data(as_text=True))
        self.assertEqual(self.client.get("/tasks").status_code, 403)
        self.assertIn("export-csv", self.client.get("/records").get_data(as_text=True))
        response = self.login("maintainer")
        self.assertEqual(self.client.get("/maintain").status_code, 200)
        self.assertEqual(self.client.get("/monitor").status_code, 200)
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

    @patch("backend.web_access.SmileDetector")
    def test_separate_frontend_preserves_cookie_download_and_camera_requests(self, detector):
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
            self.assertEqual(client.post("/api/auth/password", json={
                "operator_id": "operator", "password": "test-password",
            }).status_code, 200)
            self.assertEqual(client.post("/api/expression/config", json={
                "enabled": True,
            }).status_code, 200)
            detector.return_value.detect.return_value = False
            jpeg = b"\xff\xd8test"
            request = {"data": jpeg, "content_type": "image/jpeg", "headers": {"Origin": "http://localhost"}}
            frame = client.post("/api/expression/frame", **request)
            self.assertEqual(frame.json, {"detection": "neutral", "attempted": False})
            detector.return_value.detect.assert_called_once_with(jpeg)
            self.assertEqual(client.post("/api/expression/frame?mode=simulation", **request).status_code, 400)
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

    def expression_config(self, **overrides):
        config = {"enabled": True, "action_id": "smile_nod", **overrides}
        response = self.client.post("/api/expression/config", json=config)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("authorized", response.json)

    def expression_frame(self, **options):
        return self.client.post("/api/expression/frame", data=b"\xff\xd8test",
                                content_type="image/jpeg", **options)

    def test_expression_camera_requires_operator_and_enabled_switch(self):
        self.assertEqual(self.expression_frame().status_code, 401)
        self.login("manager")
        self.assertEqual(self.expression_frame().status_code, 403)
        self.login()
        self.assertEqual(self.expression_frame().status_code, 403)
        self.expression_config(enabled=False)
        self.assertEqual(self.expression_frame().status_code, 403)
        self.expression_config()
        self.assertEqual(self.expression_frame(headers={"Origin": "http://other.test"}).status_code, 403)
        self.assertEqual(self.client.post("/api/expression/trigger", json={"detected": True}).status_code, 404)

    @patch("backend.web_access.SmileDetector")
    def test_camera_smile_logs_once_until_neutral_and_blocks_running_task(self, detector):
        self.login()
        self.expression_config()
        page = self.client.get("/expression").get_data(as_text=True)
        self.assertIn('id="expression-preview"', page)
        self.assertIn('role="switch"', page)
        for removed in ("员工授权", "保存配置", "模拟笑脸", "运行模式"):
            self.assertNotIn(removed, page)
        script = self.client.get("/static/js/expression.js")
        try:
            self.assertEqual(script.status_code, 200)
        finally:
            script.close()
        detector.return_value.detect.side_effect = [True, True, True, False, False, False, True, True]
        self.assertFalse(self.expression_frame().json["attempted"])
        recognized = self.expression_frame().json
        self.assertEqual(recognized["result"], "已识别微笑，实机动作未启用")
        self.assertFalse(recognized["triggered"])
        self.assertFalse(self.expression_frame().json["attempted"])
        for _ in range(3):
            self.assertEqual(self.expression_frame().json["detection"], "neutral")
        self.client.post("/api/robot/status", headers={"Authorization": "Bearer test-board-token"},
                         json={"task_state": "running", "robot_state": "running"})
        self.assertFalse(self.expression_frame().json["attempted"])
        result = self.expression_frame().json
        self.assertEqual(result["result"], "分拣中禁止互动")
        self.assertFalse(result["triggered"])
        self.assertEqual(self.app.extensions["robot_bridge"]["commands"], [])
        self.assertEqual(self.client.get("/api/expression/log").json["items"][0]["log_id"], result["log_id"])

    @patch("backend.web_access.SmileDetector")
    def test_live_smile_checks_availability_expiry_and_board_receipts(self, detector):
        self.app.config["EXPRESSION_LIVE_ENABLED"] = True
        self.login()
        self.expression_config()
        board = self.app.test_client()
        headers = {"Authorization": "Bearer test-board-token"}
        detect = detector.return_value.detect

        def trigger():
            detect.side_effect = [False, False, False, True, True]
            for _ in range(4):
                self.assertFalse(self.expression_frame().json["attempted"])
            return self.expression_frame().json

        def report(phase):
            return board.post("/api/robot/expression", headers=headers,
                              json={"trigger_id": result["log_id"], "phase": phase})

        self.assertEqual(trigger()["result"], "需要在线且空闲的机械臂")
        self.assertEqual(board.post("/api/robot/connect", headers=headers).status_code, 200)
        self.assertEqual(board.post("/api/robot/status", headers=headers, json={
            "task_state": "idle", "robot_state": "idle", "expression_actions": ["smile_nod"],
        }).status_code, 200)

        result = trigger()
        self.assertEqual(result["result"], "已排队")
        poll_url = "/api/robot/poll?after_seq="
        command = board.get(poll_url + "0", headers=headers).json["commands"][0]
        self.assertGreater(command["remaining_ms"], 0)
        self.assertLessEqual(command["remaining_ms"], 1000)
        self.assertEqual(command["trigger_id"], result["log_id"])
        self.expression_config(enabled=False)
        self.assertEqual(report("ready").status_code, 409)
        self.assertIn("动作未执行", self.database.expression_log[result["log_id"]]["result"])

        self.expression_config()
        poll_url = f"{poll_url}{command['seq']}"
        board.get(poll_url, headers=headers)
        result = trigger()
        self.assertEqual(result["result"], "已排队")
        for phase in ("ready", "started", "done"):
            self.assertEqual(report(phase).status_code, 200)
        self.assertIn("已完成动作", self.database.expression_log[result["log_id"]]["result"])

        poll_url = f"/api/robot/poll?after_seq={command['seq'] + 1}"
        board.get(poll_url, headers=headers)
        result = trigger()
        self.assertEqual(result["result"], "已排队")
        self.app.extensions["robot_bridge"]["expression_motion"]["expires"] = 0
        self.assertEqual(board.get(poll_url, headers=headers).json["commands"], [])
        self.assertEqual(self.database.expression_log[result["log_id"]]["result"], "动作启动超时")
