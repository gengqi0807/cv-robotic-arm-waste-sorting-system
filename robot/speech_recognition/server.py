"""Token-protected WAV recognition service for the PC API."""
import hmac
import json
import os
from pathlib import Path
import queue
import re
import tempfile
import threading
import wave
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
MODEL = None
RECORD_LOCK = threading.Lock()
PROCESS = None
PROCESS_LOCK = threading.Lock()

# 语音命令 -> 机械臂动作名
#   动作名要和 main.py 的 handle_action / 前端 backend 的 TASK_ACTIONS 一致
#   start / finish 走 /api/tasks/control（任务状态机），其余走 /api/tasks/action
COMMAND_MAP = [
    (("叠罗汉", "跌罗汉", "叠积木", "罗汉", "叠罗", "叠"), "stack", "叠罗汉"),
    (("搬运工", "搬运", "搬回去", "搬回", "搬"), "carry", "积木搬运工"),
    (("跳舞", "跳个舞", "跳一段", "舞蹈", "舞"), "dance", "跳舞"),
    (("摆动", "摆一摆", "摇一摇", "摇摆", "挥手", "摇手"), "wave", "摆动"),
    (("蜂鸣器", "响一声", "叫一声", "蜂鸣", "发出声响", "声响", "声音", "响一下", "响"), "buzzer", "蜂鸣器"),
    (("rgb", "RGB", "rgb灯", "RGB灯", "彩灯", "三色灯", "指示灯", "亮灯", "灯光", "灯"), "rgb", "RGB 灯"),
    (("读舵机", "舵机位置", "读角度", "舵机", "位置", "角度"), "read_servo", "读舵机"),
    (("停止", "结束", "停下", "别动", "停"), "finish", "停止"),
    (("分拣", "开始分拣", "捡垃圾", "检垃圾", "开始"), "start", "开始分拣"),
]


def match_command(text):
    """把识别出的文字匹配成动作名。返回 (action, label)，匹配不到返回 (None, None)。"""
    if not text:
        return None, None
    clean = re.sub(r"[\s，。、！？,.!?]", "", text)
    for keywords, action, label in COMMAND_MAP:
        for kw in keywords:
            if kw in clean:
                return action, label
    return None, None


# ==================== 常驻 ASR 工作线程 ====================
# aclruntime 的 InferSession 只能在**创建它的那个线程**里使用。
# ThreadingHTTPServer 每个请求都新开线程：第 1 个请求在线程 A 里建了模型，
# 第 2 个请求在线程 B 里再用这个模型 -> EH9999 ctx is NULL / 107002。
# 所以改成常驻工作线程持有模型，所有识别请求排队交给它。
_JOB_Q = queue.Queue()
_WORKER = None
_WORKER_LOCK = threading.Lock()
_WAIT_SECONDS = 60


def _transcribe_once(raw):
    global MODEL
    with tempfile.TemporaryDirectory(prefix='robot-speech-') as folder:
        path = Path(folder) / 'audio.wav'
        path.write_bytes(raw)
        with wave.open(str(path), 'rb') as audio:
            if audio.getcomptype() != 'NONE' or audio.getsampwidth() != 2 or audio.getnchannels() != 1 or audio.getframerate() != 16000:
                raise ValueError('Need mono 16 kHz PCM16 WAV')
            if not 0.1 <= audio.getnframes() / audio.getframerate() <= 12:
                raise ValueError('Audio duration must be 0.1 to 12 seconds')
        if MODEL is None:
            from speech_recognition import WeNetASR
            MODEL = WeNetASR(str(ROOT/'offline_encoder.om'), str(ROOT/'vocab.txt'))
        return MODEL.transcribe(str(path))


def _worker_main():
    while True:
        job = _JOB_Q.get()
        if job is None:
            break
        raw, reply = job
        try:
            reply['text'] = _transcribe_once(raw)
        except Exception as error:
            reply['error'] = error
        finally:
            reply['done'].set()


def _ensure_worker():
    global _WORKER
    with _WORKER_LOCK:
        if _WORKER is None or not _WORKER.is_alive():
            _WORKER = threading.Thread(target=_worker_main, daemon=True,
                                       name='speech-asr-worker')
            _WORKER.start()


def transcribe(raw):
    """把 WAV 字节交给工作线程识别，等结果。"""
    _ensure_worker()
    reply = {'done': threading.Event(), 'text': None, 'error': None}
    _JOB_Q.put((raw, reply))
    if not reply['done'].wait(_WAIT_SECONDS):
        raise RuntimeError('speech worker timeout')
    if reply['error'] is not None:
        raise reply['error']
    return reply['text']


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        token = os.environ.get('ROBOT_BRIDGE_TOKEN', '')
        if not token or not hmac.compare_digest(self.headers.get('Authorization',''), 'Bearer '+token):
            self.send_error(401); return
        if self.path not in ('/recognize', '/stop'):
            self.send_error(404); return
        try:
            global PROCESS
            if self.path == '/stop':
                with PROCESS_LOCK:
                    if PROCESS is not None:
                        PROCESS.terminate()
                text = ''
            else:
                if not RECORD_LOCK.acquire(blocking=False):
                    self.send_error(409); return
                try:
                    with tempfile.TemporaryDirectory(prefix='robot-record-') as folder:
                        wav = Path(folder) / 'capture.wav'
                        command = ['arecord','-q','-D',os.environ.get('ROBOT_AUDIO_DEVICE','default'),'-t','wav','-f','S16_LE','-r','16000','-c','1','-d','5',str(wav)]
                        with PROCESS_LOCK:
                            PROCESS = subprocess.Popen(command,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
                        try:
                            _, errors = PROCESS.communicate(timeout=8)
                            if PROCESS.returncode != 0:
                                raise RuntimeError('Recording stopped or sound card unavailable: '+errors.decode(errors='replace')[:200])
                        finally:
                            with PROCESS_LOCK:
                                if PROCESS.poll() is None:
                                    PROCESS.kill(); PROCESS.wait()
                                PROCESS = None
                        text = transcribe(wav.read_bytes())
                finally:
                    RECORD_LOCK.release()
            action, label = match_command(text) if text else (None, None)
            body = json.dumps({'text': text, 'action': action, 'label': label},
                              ensure_ascii=False).encode()
            self.send_response(200)
        except (ValueError, wave.Error, EOFError) as error:
            body = json.dumps({'error':str(error)}).encode(); self.send_response(400)
        except Exception as error:
            print('[Speech failure]', type(error).__name__, str(error), flush=True)
            body = json.dumps({'error':'Robot speech model unavailable; inspect speech.log'}).encode(); self.send_response(503)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers(); self.wfile.write(body)

if __name__ == '__main__':
    if not os.environ.get('ROBOT_BRIDGE_TOKEN'):
        raise SystemExit('Missing ROBOT_BRIDGE_TOKEN')
    print('[Speech] listening on 5003', flush=True)
    ThreadingHTTPServer(('0.0.0.0',5003),Handler).serve_forever()
