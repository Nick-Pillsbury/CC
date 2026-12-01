import threading

from controller import (
    BUTTON_A,
    BUTTON_X,
    KEEPALIVE_S,
    MAX_STEER_DEG,
    NEUTRAL,
    STREAM_START,
    Command,
    Pad,
    Relay,
    pad_from_xinput,
    step,
)

DISCONNECTED = Pad(connected=False)


class FakeClient:
    def __init__(self, fail: bool = False):
        self.sent = []
        self.fail = fail
        self.video_done = threading.Event()

    def send(self, command: Command) -> None:
        self.sent.append(command)
        if command.service == "video":
            self.video_done.set()
        if self.fail:
            raise OSError("down")


def test_deadzones_zero_small_inputs():
    pad = pad_from_xinput(0, left_trigger=10, right_trigger=10, thumb_lx=3000)
    assert pad.steer == 0 and pad.throttle == 0


def test_full_inputs_reach_one():
    pad = pad_from_xinput(0, left_trigger=0, right_trigger=255, thumb_lx=32767)
    assert pad.steer == 1 and pad.throttle == 1


def test_full_stick_maps_to_car_limit():
    cmds = Relay(steer_invert=False).update(Pad(steer=1.0))
    assert Command("car", "/steer", {"deg": MAX_STEER_DEG}) in cmds
    assert MAX_STEER_DEG == 45


def test_steer_invert():
    cmds = Relay(steer_invert=True).update(Pad(steer=1.0))
    assert Command("car", "/steer", {"deg": -MAX_STEER_DEG}) in cmds


def test_only_changes_are_sent():
    relay = Relay()
    relay.update(Pad(steer=0.5, throttle=0.5), now=10.0)
    assert relay.update(Pad(steer=0.5, throttle=0.5), now=10.05) == []


def test_throttle_is_resent_while_moving():
    relay = Relay(max_throttle_us=300)
    relay.update(Pad(throttle=1.0), now=10.0)
    assert relay.update(Pad(throttle=1.0), now=10.0 + KEEPALIVE_S + 0.01) == [Command("car", "/forward", {"delta": 300})]


def test_no_keepalive_when_stopped():
    relay = Relay()
    relay.update(Pad(), now=10.0)
    assert relay.update(Pad(), now=20.0) == []


def test_throttle_direction_and_limit():
    relay = Relay(max_throttle_us=300)
    assert Command("car", "/forward", {"delta": 300}) in relay.update(Pad(throttle=1.0))
    assert Command("car", "/backward", {"delta": 300}) in relay.update(Pad(throttle=-1.0))


def test_disconnect_while_moving_sends_neutral_once():
    relay = Relay()
    relay.update(Pad(throttle=1.0))
    assert relay.update(DISCONNECTED) == [NEUTRAL]
    assert relay.update(DISCONNECTED) == []


def test_disconnect_after_failed_send_still_sends_neutral():
    relay = Relay()
    relay.update(Pad(throttle=1.0))
    relay.reset()  # what step() does after a failed send
    assert relay.update(DISCONNECTED) == [NEUTRAL]


def test_holding_x_sends_neutral_once_and_ignores_sticks():
    relay = Relay()
    assert relay.update(Pad(throttle=1.0, buttons=BUTTON_X)) == [NEUTRAL]
    assert relay.update(Pad(throttle=1.0, buttons=BUTTON_X)) == []


def test_failed_send_resends_next_tick():
    relay = Relay()
    step(relay, FakeClient(fail=True), Pad(throttle=1.0))
    client = FakeClient()
    step(relay, client, Pad(throttle=1.0))
    assert Command("car", "/forward", {"delta": 350}) in client.sent


def test_video_command_does_not_block_car_commands():
    client = FakeClient()
    step(Relay(), client, Pad(throttle=1.0, buttons=BUTTON_A))
    assert client.video_done.wait(1)
    assert STREAM_START in client.sent
    assert Command("car", "/forward", {"delta": 350}) in client.sent
