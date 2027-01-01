"""所有时间写入、点击及异常断管测试均使用替身或模拟进程。"""
import json
import subprocess
import sys
import time

import pytest

from auction_sniper.flows.refresh_loop import StopCode
from auction_sniper.safety import StopRequested
from auction_sniper.vision.parse import parse_duration_seconds
from auction_sniper.win.clock import ClockWarpError
from auction_sniper.win.clock_worker import ClockClient
from test_clock_warp import _make_warp, _burst_runner, T0
from test_refresh_loop import _runner


@pytest.mark.parametrize(("text","value"), [
    ("剩余：2.5秒", 2.5), ("10.1秒", 10.1), ("１分２．５秒", 62.5),
    ("00:02", 2), ("倒计时 01:02:03.5", 3723.5), ("00:75", None),
    ("2..5秒", None), ("-1秒", None),
])
def test_duration(text, value):
    assert parse_duration_seconds(text) == value


def test_second_failure_does_not_lose_original_time():
    clock, fake = _make_warp()
    clock.warp()
    fake.tick(0.5)
    def fail(t):
        raise OSError("denied")
    clock._setter = fail
    with pytest.raises(OSError):
        clock.warp()
    assert clock.pending_offset_s == 2
    clock._setter = fake.set
    clock.close()
    assert (fake.now - T0).total_seconds() == 0.5


def test_stop_inside_ocr(image_dialog, base_layout):
    calls = []
    runner, clicks = _burst_runner([image_dialog], base_layout, countdowns=[2], warp_fn=calls.append)
    def read(frame):
        runner.guard.stop.request("F12")
        return 2
    runner.countdown_reader = read
    with pytest.raises(StopRequested):
        runner.run()
    assert not calls and not clicks


def test_loop_stop_does_not_recover():
    def stop(i):
        raise StopRequested("F12")
    runner, counts = _runner(arm_seq=[], buy_seq=[], arm_factory=stop, recover=lambda *a: True)
    assert runner.run().stop_code is StopCode.STOP_REQUESTED
    assert not counts["recover"]


def test_interpolation_and_measurement(image_dialog, base_layout):
    runner, clicks = _burst_runner([image_dialog], base_layout, countdowns=[4,3],
        warp_fn=lambda reason: {"simulated": True, "offset_s": 2})
    result = runner.run()
    assert result.clock_estimated and result.clock_simulated
    assert 2 < result.clock_warp_at_s <= 2.5
    assert len(result.measured_intervals_ms) == len(clicks) - 1 == 2
    assert result.measured_avg_ms > 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows mutex")
def test_worker_duplicate_and_pipe_close(tmp_path):
    path = tmp_path / "模拟.json"
    client = ClockClient(2, 30, path, simulate=True)
    try:
        assert client.warp()["simulated"]
        assert json.loads(path.read_text("utf8"))["pending"]
        with pytest.raises(ClockWarpError, match="重复启动"):
            ClockClient(2, 30, path, simulate=True)
    finally:
        client.close()
    assert not json.loads(path.read_text("utf8"))["pending"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows mutex")
def test_parent_exit_restores_simulation(tmp_path):
    path = tmp_path / "interrupted.json"
    code = ("import os,sys; from auction_sniper.win.clock_worker import ClockClient; "
            "c=ClockClient(2,30,sys.argv[1],simulate=True); "
            "assert c.warp()['simulated']; os._exit(0)")
    subprocess.run([sys.executable, "-B", "-c", code, str(path)], check=True, timeout=15)
    deadline = time.monotonic() + 6
    while json.loads(path.read_text("utf8"))["pending"] and time.monotonic() < deadline:
        time.sleep(.05)
    assert not json.loads(path.read_text("utf8"))["pending"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows mutex")
def test_pending_record_blocks_new_run(tmp_path):
    path = tmp_path / "pending.json"
    path.write_text('{"pending":true,"dry_run":false}', encoding="utf8")
    with pytest.raises(ClockWarpError, match="未确认回正"):
        ClockClient(2, 30, path, simulate=True)

def test_unwritable_state_never_calls_setter(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    clock, fake = _make_warp(state_path=blocker / "state.json")
    with pytest.raises(ClockWarpError):
        clock.warp()
    assert not fake.set_calls and not clock.pending_offset_s


def test_exit_status():
    from types import SimpleNamespace
    from auction_sniper.commands.snipe_flow import _exit_code
    from auction_sniper.flows.buy_flow import BuyOutcome
    from auction_sniper.flows.click_once import ClickOutcome
    for code, status in [(StopCode.ERROR, 1), (StopCode.STOP_REQUESTED, 4),
                         (StopCode.FOREGROUND_LOST, 5), (StopCode.MAX_ROUNDS, 0)]:
        assert _exit_code(None, None, None, SimpleNamespace(stop_code=code)) == status
    sent = SimpleNamespace(outcome=ClickOutcome.SENT, reason="")
    failed = SimpleNamespace(outcome=BuyOutcome.BURST_TIMEOUT, reason="timeout")
    assert _exit_code(sent, failed, None, None) == 3


def test_rehearse_rejects_live_before_boot():
    from auction_sniper.cli import build_parser
    args = build_parser().parse_args(["snipe-flow", "--rehearse", "--live"])
    with pytest.raises(ValueError):
        args.func(args)
