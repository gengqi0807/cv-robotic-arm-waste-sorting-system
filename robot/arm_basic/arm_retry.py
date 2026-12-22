"""Retry all vendor servo write interfaces once on transient I2C failure."""
import io
import threading
import time
from contextlib import redirect_stdout
from functools import wraps

_WRITE_LOCK = threading.RLock()

class ArmWriteError(RuntimeError):
    """Command delivery failed; callers must not continue the motion sequence."""

def install_arm_write_retry(arm, retries=1, delay=0.05):
    if not isinstance(retries, int) or retries < 0 or delay < 0:
        raise ValueError("retries must be nonnegative integer; delay must be nonnegative")
    for name in ("Arm_serial_servo_write", "Arm_serial_servo_write6", "Arm_serial_servo_write6_array"):
        original = getattr(arm, name, None)
        if original is None or getattr(original, "_arm_retry_wrapped", False):
            continue
        def wrap(method, label):
            @wraps(method)
            def write(*args, **kwargs):
                attempts = kwargs.pop("retries", retries)
                pause = kwargs.pop("delay", delay)
                if not isinstance(attempts, int) or attempts < 0 or pause < 0:
                    raise ValueError("invalid retry settings")
                with _WRITE_LOCK:
                    for attempt in range(attempts + 1):
                        captured = io.StringIO()
                        error = None
                        try:
                            with redirect_stdout(captured):
                                result = method(*args, **kwargs)
                        except OSError as exc:
                            error = exc
                        message = captured.getvalue().strip()
                        if message:
                            print(message, flush=True)
                        if "参数传入范围" in message:
                            raise ArmWriteError(label + ": " + message)
                        failed = error is not None or any(s in message.lower() for s in ("i2c", "iic", "error"))
                        if not failed:
                            if attempt:
                                print("[重试成功] %s，第%d次下发" % (label, attempt + 1), flush=True)
                            return result
                        reason = str(error) if error is not None else message
                        if attempt == attempts:
                            raise ArmWriteError("[最终失败] %s：%s" % (label, reason)) from error
                        print("[自动重试] %s：%s" % (label, reason), flush=True)
                        time.sleep(pause)
            write._arm_retry_wrapped = True
            return write
        setattr(arm, name, wrap(original, name))
    arm._safe_retry_write_installed = True
    return arm
