"""
Controls:
    Left stick X    steer
    Right trigger   forward
    Left trigger    reverse
    A               start stream
    B               stop stream
    X               neutral
"""

import ctypes
import logging
import os
import time
from dataclasses import dataclass
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config import CAR_API_URL, VIDEO_API_URL

log = logging.getLogger("controller")

MAX_STEER_DEG = 45
STEER_INVERT = os.getenv("STEER_INVERT", "1") != "0"
MAX_THROTTLE_US = int(os.getenv("MAX_THROTTLE_US", "350"))
THROTTLE_STEP_US = 10
POLL_HZ = 10  # slower poll rate since every tick sends HTTP requests

BUTTON_A = 0x1000
BUTTON_B = 0x2000
BUTTON_X = 0x4000

STICK_DEADZONE = 7849 / 32767
TRIGGER_THRESHOLD = 30 / 255


@dataclass(frozen=True)
class Pad:
    steer: float = 0.0
    throttle: float = 0.0
    buttons: int = 0
    connected: bool = True


class _Gamepad(ctypes.Structure):
    _fields_ = [
        ("buttons", ctypes.c_uint16),
        ("left_trigger", ctypes.c_uint8),
        ("right_trigger", ctypes.c_uint8),
        ("thumb_lx", ctypes.c_int16),
        ("thumb_ly", ctypes.c_int16),
        ("thumb_rx", ctypes.c_int16),
        ("thumb_ry", ctypes.c_int16),
    ]


class _XInputState(ctypes.Structure):
    _fields_ = [("packet", ctypes.c_uint32), ("pad", _Gamepad)]


_dll = None


def _xinput():
    global _dll
    if _dll is None:
        for name in ("xinput1_4", "xinput9_1_0"):
            try:
                _dll = getattr(ctypes.windll, name)
                break
            except (OSError, AttributeError):
                continue
        else:
            raise OSError("XInput not found. The controller relay only runs on Windows.")
    return _dll


def pad_from_xinput(buttons: int, left_trigger: int, right_trigger: int, thumb_lx: int) -> Pad:
    def scaled(value: float, deadzone: float) -> float:
        value = max(-1.0, min(1.0, value))
        if abs(value) < deadzone:
            return 0.0
        return (abs(value) - deadzone) / (1 - deadzone) * (1 if value > 0 else -1)

    steer = scaled(thumb_lx / 32767, STICK_DEADZONE)
    throttle = scaled(right_trigger / 255, TRIGGER_THRESHOLD) - scaled(left_trigger / 255, TRIGGER_THRESHOLD)
    return Pad(steer=steer, throttle=throttle, buttons=buttons)


def read_xinput(index: int = 0) -> Pad:
    state = _XInputState()
    if _xinput().XInputGetState(index, ctypes.byref(state)) != 0:
        return Pad(connected=False)
    g = state.pad
    return pad_from_xinput(g.buttons, g.left_trigger, g.right_trigger, g.thumb_lx)


def post_request(base_url: str, path: str, params: dict | None = None, timeout: float = 0.5) -> bool:
    url = base_url + path
    if params:
        url += "?" + urlencode(params)
    try:
        with urlopen(Request(url, method="POST"), timeout=timeout):
            return True
    except OSError as exc:
        log.warning("POST %s failed: %s", url, exc)
        return False


def run(read_pad=read_xinput, start_stream: bool = True) -> None:
    connected = None
    prev_buttons = 0
    log.info("Controller relay running (stateless mode). Car: %s  Video: %s", CAR_API_URL, VIDEO_API_URL)

    if start_stream:
        post_request(VIDEO_API_URL, "/stream/start", timeout=5.0)

    try:
        while True:
            pad = read_pad()
            if pad.connected != connected:
                connected = pad.connected
                log.info("Controller %s", "connected" if connected else "disconnected")

            if not pad.connected:
                prev_buttons = 0
                post_request(CAR_API_URL, "/neutral")
                time.sleep(1 / POLL_HZ)
                continue

            pressed = pad.buttons & ~prev_buttons
            prev_buttons = pad.buttons

            if pressed & BUTTON_A:
                post_request(VIDEO_API_URL, "/stream/start", timeout=5.0)
            if pressed & BUTTON_B:
                post_request(VIDEO_API_URL, "/stream/stop", timeout=5.0)

            if pad.buttons & BUTTON_X:
                post_request(CAR_API_URL, "/neutral")
                time.sleep(1 / POLL_HZ)
                continue

            direction = -1 if STEER_INVERT else 1
            steer_deg = round(direction * pad.steer * MAX_STEER_DEG)
            motor_us = round(pad.throttle * MAX_THROTTLE_US / THROTTLE_STEP_US) * THROTTLE_STEP_US
            motor_path = "/backward" if motor_us < 0 else "/forward"

            post_request(CAR_API_URL, "/steer", {"deg": steer_deg})
            post_request(CAR_API_URL, motor_path, {"delta": abs(motor_us)})

            time.sleep(1 / POLL_HZ)
    finally:
        post_request(CAR_API_URL, "/neutral")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        run()
    except KeyboardInterrupt:
        pass