"""离线检查局部抓屏、坐标映射与连点周期，不发送系统输入。"""
import time

import pytest

from auction_sniper.flows.buy_flow import burst_region, BuyOutcome
from auction_sniper.vision.frame import Frame
from test_buy_flow import _burst_runner


@pytest.mark.parametrize("stop_image, expected", [
    ("image_balance", BuyOutcome.NO_BALANCE),
    ("image_locked", BuyOutcome.BURST_DIALOG_GONE),
])
def test_partial_capture_stops_and_maps_screen(request, image_dialog, base_layout, stop_image, expected):
    runner, clicks = _burst_runner([image_dialog], base_layout, countdowns=[0], point_jitter_px=0)
    roi = burst_region(runner.rois)
    frames = iter([image_dialog, request.getfixturevalue(stop_image)])
    runner.burst_frame_provider = lambda: Frame(next(frames)[roi.to_slices()], roi.translate(100, 50))
    result = runner.run()
    assert result.outcome is expected
    assert len(clicks) == 1
    x, y, _ = clicks[0]
    target = runner.rois["buy"].translate(100, 50)
    assert target.x <= x < target.right and target.y <= y < target.bottom
    assert result.measured_intervals_ms == []


def test_target_period_includes_hold(image_dialog, base_layout, settings):
    runner, _ = _burst_runner([image_dialog], base_layout, countdowns=[0], max_burst_clicks=6)
    runner.cfg.burst_click_min_ms = runner.cfg.burst_click_max_ms = 10
    runner.burst_clicker = lambda *args: (time.sleep(.004), True)[1]
    result = runner.run()
    assert len(result.measured_intervals_ms) == 5
    assert min(result.measured_intervals_ms) >= 9.9
    assert result.intervals_ms == [10] * 6


def test_burst_release_even_on_interrupt(monkeypatch):
    from auction_sniper.win.input import InputController
    from types import SimpleNamespace
    sent = []
    fake = SimpleNamespace(move_to=lambda *a: None, guard=SimpleNamespace(check=lambda: None),
                           _send=sent.append, _mouse_input=lambda flags: flags)
    def interrupt(s):
        raise KeyboardInterrupt()
    monkeypatch.setattr(time, "sleep", interrupt)
    with pytest.raises(KeyboardInterrupt):
        InputController._click_sendinput(fake, 0, 0, "left", 4, 0)
    assert len(sent) == 2 and sent[0] != sent[1]

def test_local_timer_reads_once_and_still_checks_dialog(image_dialog, base_layout):
    runner, clicks = _burst_runner([image_dialog], base_layout, countdowns=[10], max_burst_clicks=2)
    runner.cfg.local_countdown_s = 10
    calls = []
    def read(frame):
        calls.append(time.perf_counter())
        return 1.12
    runner.countdown_reader = read
    result = runner.run()
    assert len(calls) == 1
    assert result.countdown_s <= 1.0
    assert len(clicks) == 2


def test_closing_dialog_during_local_timer_stops_all_clicks(image_dialog, image_locked, base_layout):
    runner, clicks = _burst_runner([image_dialog], base_layout, countdowns=[5])
    runner.cfg.local_countdown_s = 10
    def read(frame):
        from test_buy_flow import _frame
        runner.frame_provider = lambda: _frame(image_locked)
        return 5.0
    runner.countdown_reader = read
    result = runner.run()
    assert result.outcome is BuyOutcome.VANISHED
    assert clicks == []
