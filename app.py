"""PC frontend and business API; robot runs ROS, camera and motion only."""
import os
from pathlib import Path
import sys

# Keep the historical create_app factory for integration tests and diagnostics.
# By default app.py serves both frontend and business API on port 5000.
api_root = Path(os.environ.get('ROBOT_WEB_API_ROOT',
    str(Path(__file__).resolve().parent.parent / 'robotic-arm/RobotArm-a/web_api')))
if api_root.is_dir() and not Path(__file__).with_name('backend').is_dir():
    sys.path.insert(0, str(api_root))

from flask import request
from werkzeug.test import Client

from frontend.__main__ import run
from frontend.app import create_app as create_frontend


def create_app(test_config=None, connection_factory=None):
    from backend.app import create_app as create_backend
    backend = create_backend(test_config, connection_factory)
    backend_api = backend.wsgi_app

    def local_request(method, path, headers, body=b"", query=b""):
        return Client(backend_api, use_cookies=False).open(
            path, method=method, base_url=request.host_url,
            headers=headers, data=body, query_string=query.decode("ascii")
        )

    frontend = create_frontend(local_request)
    backend.config.setdefault('GESTURE_CONFIDENCE_THRESHOLD', frontend.config['GESTURE_CONFIDENCE_THRESHOLD'])
    frontend.config = backend.config

    def dispatch(environ, start_response):
        # All browser APIs pass the same local-session guard before backend dispatch.
        return frontend.wsgi_app(environ, start_response)

    backend.extensions['gesture_frontend'] = frontend
    backend.wsgi_app = dispatch
    return backend


def production_auth_config():
    # CLI startup always requires authentication, regardless of old .env defaults.
    return dict(WEB_AUTH_REQUIRED=True, FACE_IMAGE_LOGIN_ENABLED=True,
                ROBOT_AUTH_POSE_REQUIRED=True, FACE_CAMERA_SOURCE='browser', FACE_THRESHOLD='0.45')


def __getattr__(name):
    if name == 'EVENT_FIELDS':
        from backend.app import EVENT_FIELDS
        return EVENT_FIELDS
    raise AttributeError(name)


if __name__ == "__main__":
    import argparse
    import socket
    import threading
    from tools.start_video import DEFAULT_VIDEO_FPS
    parser = argparse.ArgumentParser(description='电脑前端；--video 同时启动实时视频服务')
    parser.add_argument('--video', action='store_true')
    parser.add_argument('--fps', type=int, default=DEFAULT_VIDEO_FPS, choices=range(1, 31),
                        metavar='1-30', help='视频转码目标帧率（默认 %(default)s）')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--with-backend', dest='with_backend', action='store_true', help='电脑运行业务 API（默认），由电脑访问 MySQL')
    mode.add_argument('--frontend-only', dest='with_backend', action='store_false', help='仅页面代理模式，需要另外启动业务 API')
    parser.set_defaults(with_backend=True)
    parser.add_argument('--pc-ip', help='留空时按到机械臂的路由自动选择电脑 IP')
    parser.add_argument('--robot-ip', default='192.168.137.100')
    args = parser.parse_args()
    frontend = create_app(production_auth_config()) if args.with_backend else create_frontend()
    stopped = threading.Event()
    worker = None
    if args.video:
        from tools.start_video import main as start_video
        pc_ip = args.pc_ip
        if not pc_ip:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
                route.connect((args.robot_ip, 5001))
                pc_ip = route.getsockname()[0]
        def video_worker():
            try:
                start_video(['--pc-ip', pc_ip, '--robot-ip', args.robot_ip, '--fps', str(args.fps)],
                            stop_event=stopped)
            except Exception as error:
                print('[视频启动失败] %s；网页继续运行。' % error, flush=True)
        worker = threading.Thread(target=video_worker, name='video-services')
        worker.start()
    try:
        run(frontend)
    finally:
        stopped.set()
        if worker is not None:
            worker.join(timeout=18)
