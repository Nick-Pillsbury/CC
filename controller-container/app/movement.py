import logging
import threading
import time
from typing import Protocol
from models import DriveState, MotorResponse, NeutralResponse, SteeringResponse, StatusResponse

log = logging.getLogger(__name__)

# PWM channels on the PCA9685
STEERING_CHANNEL = 0
MOTOR_CHANNEL = 15

PWM_FREQUENCY_HZ = 50
PWM_PERIOD_US = 1_000_000 / PWM_FREQUENCY_HZ  # 20000 us

# Pulse widths in microseconds
MOTOR_NEUTRAL_US = 1550.0
MOTOR_MAX_FORWARD_US = 1200.0  # forward is a shorter pulse
MOTOR_MAX_BACKWARD_US = 1900.0
STEER_CENTER_US = 1600.0
STEER_RANGE_US = 400.0  # pulse change at full lock
MAX_STEER_DEG = 45.0

# Motor goes to neutral if no drive command arrives within this time.
WATCHDOG_TIMEOUT_S = 0.5
WATCHDOG_CHECK_S = 0.05


class PWMDriver(Protocol):
    """Hardware interface for PWM output."""
    frequency: float
    def send(self, channel: int, pulse_us: float) -> None: ...
    def is_online(self) -> bool: ...


class PCA9685Driver:
    """PCA9685 board driver over I2C."""

    def __init__(self):
        import board
        import busio
        from adafruit_pca9685 import PCA9685
        self._i2c = busio.I2C(board.SCL, board.SDA)
        self._pca = PCA9685(self._i2c)
        self._pca.frequency = PWM_FREQUENCY_HZ

    @property
    def frequency(self) -> float:
        return self._pca.frequency

    def send(self, channel: int, pulse_us: float) -> None:
        self._pca.channels[channel].duty_cycle = int(pulse_us / PWM_PERIOD_US * 0xFFFF)

    def is_online(self) -> bool:
        """Checks if the PCA9685 responds by reading one register.

        A single register read is far quicker than scanning the whole bus,
        so status checks don't hold up drive commands.
        """
        try:
            self._pca.mode1_reg
            return True
        except Exception:
            return False


class CarController:
    def __init__(self, pwm: PWMDriver):
        self._pwm = pwm
        self._lock = threading.Lock()
        self._state = DriveState(motor_us=MOTOR_NEUTRAL_US, steering_us=STEER_CENTER_US, angle_deg=0.0)
        self._last_command = time.monotonic()
        self._watchdog_stop = threading.Event()
        self._watchdog_thread: threading.Thread | None = None
        self.neutral()

    def set_angle(self, deg: float = 0.0) -> SteeringResponse:
        """Sets steering angle between -45 and +45 degrees."""
        angle = _clamp(float(deg), -MAX_STEER_DEG, MAX_STEER_DEG)
        pulse = STEER_CENTER_US + angle / MAX_STEER_DEG * STEER_RANGE_US
        with self._lock:
            self._pwm.send(STEERING_CHANNEL, pulse)
            self._state.angle_deg = angle
            self._state.steering_us = pulse
            self._last_command = time.monotonic()
        return SteeringResponse(angle_deg=angle, steering_us=pulse)

    def left(self, deg: float = 25.0) -> SteeringResponse:
        return self.set_angle(-abs(deg))

    def right(self, deg: float = 25.0) -> SteeringResponse:
        return self.set_angle(abs(deg))

    def forward(self, delta_us: float = 100.0) -> MotorResponse:
        pulse = max(MOTOR_MAX_FORWARD_US, MOTOR_NEUTRAL_US - abs(float(delta_us)))
        self._set_motor(pulse)
        return MotorResponse(status="forward", motor_us=pulse)

    def backward(self, delta_us: float = 100.0) -> MotorResponse:
        pulse = min(MOTOR_MAX_BACKWARD_US, MOTOR_NEUTRAL_US + abs(float(delta_us)))
        self._set_motor(pulse)
        return MotorResponse(status="backwards", motor_us=pulse)

    def neutral(self) -> NeutralResponse:
        self._set_motor(MOTOR_NEUTRAL_US)
        self.set_angle(0.0)
        return NeutralResponse()

    def status(self) -> StatusResponse:
        with self._lock:
            online = self._pwm.is_online()
            # Reading the frequency talks to the board, which fails when it's offline.
            frequency = self._pwm.frequency if online else 0.0
            state = self._state.model_copy()
        return StatusResponse(hardware_online=online, frequency_hz=frequency, state=state)

    def start_watchdog(self, timeout_s: float = WATCHDOG_TIMEOUT_S) -> None:
        """Stops the motor if no drive command arrives within timeout_s. Clients
        must keep sending commands while the motor is running."""
        if timeout_s <= 0 or self._watchdog_thread is not None:
            return
        self._watchdog_stop.clear()
        self._watchdog_thread = threading.Thread(
            target=self._watchdog_loop, args=(timeout_s,), name="watchdog", daemon=True)
        self._watchdog_thread.start()

    def stop_watchdog(self) -> None:
        if self._watchdog_thread is None:
            return
        self._watchdog_stop.set()
        self._watchdog_thread.join()
        self._watchdog_thread = None

    def check_watchdog(self, timeout_s: float = WATCHDOG_TIMEOUT_S) -> bool:
        """Sends the motor to neutral if commands stopped. Returns True if it did."""
        with self._lock:
            if self._state.motor_us == MOTOR_NEUTRAL_US:
                return False
            idle = time.monotonic() - self._last_command
            if idle <= timeout_s:
                return False
            self._pwm.send(MOTOR_CHANNEL, MOTOR_NEUTRAL_US)
            self._state.motor_us = MOTOR_NEUTRAL_US
        log.warning("No drive command for %.2fs, motor set to neutral", idle)
        return True

    def _watchdog_loop(self, timeout_s: float) -> None:
        while not self._watchdog_stop.wait(WATCHDOG_CHECK_S):
            try:
                self.check_watchdog(timeout_s)
            except Exception:  # keep watching even if one I2C write fails
                log.exception("Watchdog check failed")

    def _set_motor(self, pulse: float) -> None:
        with self._lock:
            self._pwm.send(MOTOR_CHANNEL, pulse)
            self._state.motor_us = pulse
            self._last_command = time.monotonic()


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))