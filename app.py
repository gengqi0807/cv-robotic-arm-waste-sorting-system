"""Frontend entry point; backend and face models live in RobotArm-a."""
import os
from pathlib import Path
import sys

# Keep the historical create_app factory for integration tests and diagnostics.
# Running app.py serves only the frontend; all /api calls go to BACKEND_URL.
api_root = Path(os.environ.get('ROBOT_WEB_API_ROOT',
    str(Path(__file__).resolve().parent.parent / 'robotic-arm/RobotArm-a/web_api')))
if api_root.is_dir() and not Path(__file__).with_name('backend').is_dir():
    sys.path.insert(0, str(api_root))

from werkzeug.test import Client

from frontend.__main__ import run
from frontend.app import create_app as create_frontend


def create_app(test_config=None, connection_factory=None):
    from backend.app import create_app as create_backend
    backend = create_backend(test_config, connection_factory)
    backend_api = backend.wsgi_app

    def local_request(method, path, headers, body=b"", query=b""):
        return Client(backend_api, use_cookies=False).open(
            path, method=method, headers=headers, data=body, query_string=query.decode("ascii")
        )

    frontend = create_frontend(local_request)
    frontend.config = backend.config

    def dispatch(environ, start_response):
        local_api = (environ['PATH_INFO'] in ('/api/video/config', '/api/gesture/recognize')
                     or environ['PATH_INFO'].startswith('/api/local/'))
        service = backend_api if environ["PATH_INFO"].startswith("/api/") and not local_api else frontend.wsgi_app
        return service(environ, start_response)

    backend.wsgi_app = dispatch
    return backend


def __getattr__(name):
    if name == 'EVENT_FIELDS':
        from backend.app import EVENT_FIELDS
        return EVENT_FIELDS
    raise AttributeError(name)


if __name__ == "__main__":
    import argparse
    import socket
    import threading
    parser = argparse.ArgumentParser(description='电脑前端；--video 同时启动实时视频服务')
    parser.add_argument('--video', action='store_true')
    parser.add_argument('--with-backend', action='store_true', help='电脑同时运行业务 API，由电脑访问 MySQL')
    parser.add_argument('--pc-ip', help='留空时按到机械臂的路由自动选择电脑 IP')
    parser.add_argument('--robot-ip', default='192.168.137.100')
    args = parser.parse_args()
    frontend = create_app({'FACE_CAMERA_SOURCE':'browser'}) if args.with_backend else create_frontend()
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
                start_video(['--pc-ip', pc_ip, '--robot-ip', args.robot_ip], stop_event=stopped)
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
