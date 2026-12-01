"""
Controls:
    Left stick X    steer
    Right trigger   forward
    Left trigger    reverse
    A               start stream
    B               stop stream
    X               neutral, hold to keep the car stopped
"""

import ctypes
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config import CAR_API_URL, VIDEO_API_URL

log = logging.getLogger("controller")

MAX_STEER_DEG = 45  # the car clamps steering to +/-45 degrees
STEER_INVERT = os.getenv("STEER_INVERT", "1") != "0"  # set to 0 if the wheels turn the wrong way
MAX_THROTTLE_US = int(os.getenv("MAX_THROTTLE_US", "350"))  # lower this to limit top speed
THROTTLE_STEP_US = 10  # throttle is rounded to this so tiny trigger jitter doesn't spam the API
POLL_HZ = 30
# The car stops the motor if it hears nothing for 0.5 s, so throttle is resent
# this often while the car is moving, even if the trigger hasn't changed.
KEEPALIVE_S = 0.2

CAR_TIMEOUT_S = 0.5
VIDEO_TIMEOUT_S = 5  # the stream takes ~1 s to start

BUTTON_A = 0x1000
BUTTON_B = 0x2000
BUTTON_X = 0x4000

STICK_DEADZONE = 7849 / 32767
TRIGGER_THRESHOLD = 30 / 255


@dataclass(frozen=True)
class Pad:
    """Controller state, normalized."""

    steer: float = 0.0  # -1 full left .. 1 full right
    throttle: float = 0.0  # -1 full reverse .. 1 full forward
    buttons: int = 0
    connected: bool = True


@dataclass(frozen=True)
class Command:
    service: str  # "car" or "video"
    path: str
    params: dict = field(default_factory=dict)


NEUTRAL = Command("car", "/neutral")
STREAM_START = Command("video", "/stream/start")
STREAM_STOP = Command("video", "/stream/stop")


def pad_from_xinput(buttons: int, left_trigger: int, right_trigger: int, thumb_lx: int) -> Pad:
    """Converts raw XInput values into a Pad, applying dead zones."""

    def scaled(value: float, deadzone: float) -> float:
        value = max(-1.0, min(1.0, value))
        if abs(value) < deadzone:
            return 0.0
        return (abs(value) - deadzone) / (1 - deadzone) * (1 if value > 0 else -1)

    steer = scaled(thumb_lx / 32767, STICK_DEADZONE)
    throttle = scaled(right_trigger / 255, TRIGGER_THRESHOLD) - scaled(left_trigger / 255, TRIGGER_THRESHOLD)
    return Pad(steer=steer, throttle=throttle, buttons=buttons)


class Relay:
    """Turns controller states into API commands, only sending what changed."""

    def __init__(self, max_throttle_us: int = MAX_THROTTLE_US, steer_invert: bool = STEER_INVERT):
        self.max_throttle_us = max_throttle_us
        self.steer_invert = steer_invert
        self._buttons = 0
        self.last_logged = None  # repeats (keepalives) are logged at debug level
        self.reset()

    def reset(self) -> None:
        """Forget what was sent, so the next update resends the current steering and throttle."""
        self._steer = None
        self._motor = None
        self._motor_sent_at = 0.0

    def update(self, pad: Pad, now: float | None = None) -> list[Command]:
        now = time.monotonic() if now is None else now
        if not pad.connected:
            self._buttons = 0
            # None means unknown (startup or a failed send), so neutral is sent then too.
            if self._steer != 0 or self._motor != 0:
                self._steer = self._motor = 0
                return [NEUTRAL]
            return []

        pressed = pad.buttons & ~self._buttons
        self._buttons = pad.buttons
        commands = []

        if pressed & BUTTON_A:
            commands.append(STREAM_START)
        if pressed & BUTTON_B:
            commands.append(STREAM_STOP)

        if pad.buttons & BUTTON_X:
            if pressed & BUTTON_X:
                commands.append(NEUTRAL)
                self._steer = self._motor = 0
            return commands  # ignore sticks while e-stop is held

        direction = -1 if self.steer_invert else 1
        steer = round(direction * pad.steer * MAX_STEER_DEG)
        if steer != self._steer:
            commands.append(Command("car", "/steer", {"deg": steer}))
            self._steer = steer

        motor = round(pad.throttle * self.max_throttle_us / THROTTLE_STEP_US) * THROTTLE_STEP_US
        keepalive_due = motor != 0 and now - self._motor_sent_at >= KEEPALIVE_S
        if motor != self._motor or keepalive_due:
            # forward with delta 0 is motor neutral without re-centering the steering
            path = "/backward" if motor < 0 else "/forward"
            commands.append(Command("car", path, {"delta": abs(motor)}))
            self._motor = motor
            self._motor_sent_at = now

        return commands


class ApiClient:
    def __init__(self, car_url: str = CAR_API_URL, video_url: str = VIDEO_API_URL):
        self._urls = {"car": car_url, "video": video_url}

    def send(self, command: Command) -> None:
        url = self._urls[command.service] + command.path
        if command.params:
            url += "?" + urlencode(command.params)
        timeout = VIDEO_TIMEOUT_S if command.service == "video" else CAR_TIMEOUT_S
        with urlopen(Request(url, method="POST"), timeout=timeout):
            pass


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


def read_xinput(index: int = 0) -> Pad:
    """Reads controller index through the Windows XInput API."""
    state = _XInputState()
    if _xinput().XInputGetState(index, ctypes.byref(state)) != 0:  # 0 = success
        return Pad(connected=False)
    g = state.pad
    return pad_from_xinput(g.buttons, g.left_trigger, g.right_trigger, g.thumb_lx)


_dll = None


def _xinput():
    global _dll
    if _dll is None:
        for name in ("xinput1_4", "xinput9_1_0"):
            try:
                _dll = getattr(ctypes.windll, name)
                break
            except (OSError, AttributeError):  # AttributeError: not on Windows
                continue
        else:
            raise OSError("XInput not found. The controller relay only runs on Windows.")
    return _dll


def send_video(client: ApiClient, command: Command) -> None:
    """Sends a video command, logging instead of raising on failure."""
    try:
        client.send(command)
        log.info("%s %s", command.service, command.path)
    except OSError as exc:
        log.warning("%s %s failed: %s", command.service, command.path, exc)


def step(relay: Relay, client: ApiClient, pad: Pad) -> None:
    """Sends the commands for one controller reading."""
    for command in relay.update(pad):
        if command.service == "video":
            # Video calls can take seconds, so they run off the control loop.
            threading.Thread(target=send_video, args=(client, command), daemon=True).start()
            continue
        try:
            client.send(command)
            level = logging.DEBUG if command == relay.last_logged else logging.INFO
            log.log(level, "%s %s %s", command.service, command.path, command.params or "")
            relay.last_logged = command
        except OSError as exc:
            log.warning("%s %s failed: %s", command.service, command.path, exc)
            relay.reset()  # retry steering/throttle on the next tick
            break


def run(client: ApiClient | None = None, read_pad=read_xinput, start_stream: bool = True) -> None:
    client = client or ApiClient()
    relay = Relay()
    connected = None
    log.info("Controller relay running. Car: %s  Video: %s", CAR_API_URL, VIDEO_API_URL)
    if start_stream:
        send_video(client, STREAM_START)
    try:
        while True:
            pad = read_pad()
            if pad.connected != connected:
                connected = pad.connected
                log.info("Controller %s", "connected" if connected else "disconnected")
            step(relay, client, pad)
            time.sleep(1 / POLL_HZ)
    finally:
        try:
            client.send(NEUTRAL)  # never leave the car moving
        except OSError:
            log.warning("Could not send neutral on exit")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        run()
    except KeyboardInterrupt:
        pass
