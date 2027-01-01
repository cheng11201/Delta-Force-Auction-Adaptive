"""时钟前移（DS 创建版）回归测试：不改真机时钟，时间源全部注入。

覆盖两件事：
1. ClockWarp 自身的算术：前移多少、回正到哪、dry-run 不动系统时间、失败不残留；
2. 流程时序：读到倒计时 <=2.5s 时先前移时钟、同一刻开连点；失败回退到原来的 1s 触发。
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from auction_sniper.config import BuyCfg, SafetyCfg, SnipeCfg
from auction_sniper.flows.buy_flow import BuyFlowConfig, BuyFlowRunner, BuyOutcome
from auction_sniper.geometry import Rect
from auction_sniper.safety import SafetyGuard
from auction_sniper.vision.dialog import dialog_rois
from auction_sniper.vision.frame import Frame
from auction_sniper.win.clock import ClockWarp, ClockWarpError

T0 = datetime(2027, 1, 1, 9, 0, 0, tzinfo=timezone.utc)


class FakeClock:
    """时间源替身：now 会被 setter 改写，mono 只随 tick 前进（模拟真实经过时间）。"""

    def __init__(self, start: datetime = T0) -> None:
        self.now = start
        self.mono = 0.0
        self.set_calls: list[datetime] = []

    def read(self) -> datetime:
        return self.now

    def set(self, moment: datetime) -> None:
        self.set_calls.append(moment)
        self.now = moment

    def tick(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        self.mono += seconds


def _make_warp(seconds: float = 2.0, *, restore_after_s: float = 0.0, dry_run: bool = False, state_path=None):
    fake = FakeClock()
    warp = ClockWarp(
        seconds,
        restore_after_s=restore_after_s,
        state_path=state_path,
        dry_run=dry_run,
        now=fake.read,
        setter=fake.set,
        mono=lambda: fake.mono,
        privilege=lambda: None,  # 测试里不提权
    )
    return warp, fake


# ---------------- ClockWarp 算术 ----------------


def test_warp_moves_clock_forward_by_seconds():
    warp, fake = _make_warp(2.0)
    entry = warp.warp("countdown")
    assert entry["applied"] is True
    assert entry["offset_s"] == 2.0
    assert fake.set_calls == [T0 + timedelta(seconds=2)]
    assert warp.pending_offset_s == 2.0


def test_warp_does_not_accumulate_beyond_seconds():
    """没回正时再次前移，只能把偏移补回 seconds，不能叠到 4s。"""
    warp, fake = _make_warp(2.0)
    warp.warp()
    fake.tick(1.0)
    warp.warp()
    assert fake.set_calls[-1] == T0 + timedelta(seconds=3), fake.set_calls
    assert warp.pending_offset_s == 2.0


def test_restore_returns_to_real_elapsed_time():
    warp, fake = _make_warp(2.0)
    warp.warp()
    fake.tick(3.0)
    entry = warp.restore()
    assert entry is not None and entry["applied"] is True
    assert fake.set_calls[-1] == T0 + timedelta(seconds=3), "回正目标应是「没前移时此刻应有的时间」"
    assert warp.pending_offset_s == 0.0
    assert warp.restore() is None


def test_close_restores_pending_offset():
    warp, fake = _make_warp(2.0)
    warp.warp()
    fake.tick(1.5)
    warp.close()
    assert fake.set_calls[-1] == T0 + timedelta(seconds=1.5)
    assert warp.pending_offset_s == 0.0


def test_dry_run_never_touches_system_time():
    warp, fake = _make_warp(2.0, dry_run=True)
    entry = warp.warp()
    assert entry["applied"] is False
    assert entry["simulated"] is True
    warp.close()
    assert fake.set_calls == [], "dry-run 下绝不能调用 SetSystemTime"


def test_warp_failure_clears_pending_state():
    warp, fake = _make_warp(2.0)

    def boom(_moment):
        raise OSError("SetSystemTime 被拒绝")

    warp._setter = boom
    with pytest.raises(OSError):
        warp.warp()
    assert warp.pending_offset_s == 0.0, "失败后不能残留偏移，否则退出时会往回拨时钟"


def test_rejects_out_of_range_seconds():
    with pytest.raises(ClockWarpError):
        ClockWarp(0)
    with pytest.raises(ClockWarpError):
        ClockWarp(6.0)  # 上限 5s


def test_state_file_records_warp(tmp_path):
    path = tmp_path / "logs" / "clock_warp_state.json"
    warp, _ = _make_warp(2.0, state_path=path)
    warp.warp("countdown")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["seconds"] == 2.0
    assert payload["pending"] is True
    assert payload["warps"][0]["reason"] == "countdown"
    assert payload["warps"][0]["offset_s"] == 2.0


def test_config_exposes_clock_warp_fields(settings):
    cfg = BuyCfg()
    assert cfg.clock_warp_enabled is False
    assert cfg.clock_warp_trigger_s == 2.5
    assert cfg.clock_warp_seconds == 2.0
    assert settings.buy.clock_warp_trigger_s == 2.5, "项目 settings.yaml 应触发于 2.5s"
    flow = BuyFlowConfig.from_settings(BuyCfg(clock_warp_enabled=True), SnipeCfg())
    assert flow.clock_warp_enabled is True
    assert flow.clock_warp_trigger_s == 2.5


# ---------------- 流程时序 ----------------


def _frame(img) -> Frame:
    return Frame(image=img.copy(), client_rect=Rect(0, 0, img.shape[1], img.shape[0]), scale=1.0)


def _rois(layout):
    return dialog_rois(layout, 1365, 768)


def _burst_runner(frames, layout, *, countdowns, warp_fn=None, enabled=True, trigger=2.5, **overrides):
    seq = list(frames)
    cursor = {"i": 0}
    cd = list(countdowns)
    cd_cursor = {"i": 0}
    clicks: list[tuple[float, float, str]] = []

    def provider():
        idx = min(cursor["i"], len(seq) - 1)
        cursor["i"] += 1
        return _frame(seq[idx])

    def reader(_f):
        idx = min(cd_cursor["i"], len(cd) - 1)
        cd_cursor["i"] += 1
        return cd[idx]

    guard = SafetyGuard(SafetyCfg(dry_run=False, click_budget=500, min_click_interval_ms=0))
    cfg = BuyFlowConfig(
        dialog_open_timeout_ms=200,
        settle_ms=60,
        settle_min_ms=0,
        result_wait_ms=100,
        poll_hz=60,
        allow_buy=True,
        burst_enabled=True,
        trigger_remaining_s=1.0,
        countdown_poll_hz=60,
        burst_click_min_ms=10,
        burst_click_max_ms=25,
        burst_press_ms=40,
        max_burst_clicks=overrides.pop("max_burst_clicks", 3),
        max_burst_s=overrides.pop("max_burst_s", 1.0),
        burst_wait_s=overrides.pop("burst_wait_s", 2.0),
        point_jitter_px=0,
        clock_warp_enabled=enabled,
        clock_warp_trigger_s=trigger,
        clock_warp_seconds=2.0,
        **overrides,
    )
    runner = BuyFlowRunner(
        guard=guard,
        cfg=cfg,
        frame_provider=provider,
        clicker=lambda x, y, label: (clicks.append((x, y, label)), True)[1],
        rois=_rois(layout),
        countdown_reader=reader,
        clock_warp_fn=warp_fn,
        rng=random.Random(7),
    )
    return runner, clicks


def test_burst_warp_fires_at_two_point_five_and_clicks_immediately(image_dialog, base_layout):
    calls: list[str] = []

    def warp_fn(reason: str) -> dict:
        calls.append(reason)
        return {"applied": True, "offset_s": 2.0, "seconds": 2.0}

    runner, clicks = _burst_runner(
        [image_dialog], base_layout, countdowns=[5.0, 3.0, 2.4, 0.2, 0.2, 0.2], warp_fn=warp_fn
    )
    result = runner.run()
    assert calls == ["countdown"], f"时钟前移只能触发一次，实际 {calls}"
    assert result.clock_warped is True
    assert result.clock_warp_offset_s == 2.0
    assert result.countdown_s == pytest.approx(2.4)
    assert result.countdown_s > 1.0, "应在 2.5s 附近就开连点，不再等 1.0s"
    assert result.buy_clicks >= 1
    assert clicks


def test_burst_ignores_warp_when_disabled(image_dialog, base_layout):
    calls: list[str] = []

    def warp_fn(reason: str) -> dict:
        calls.append(reason)
        return {"applied": True, "offset_s": 2.0, "seconds": 2.0}

    runner, _ = _burst_runner(
        [image_dialog],
        base_layout,
        countdowns=[5.0, 3.0, 2.4, 1.0, 0.0, 0.0, 0.0],
        warp_fn=warp_fn,
        enabled=False,
    )
    result = runner.run()
    assert calls == []
    assert result.clock_warped is False
    assert result.countdown_s is not None and result.countdown_s <= 1.0


def test_burst_falls_back_to_one_second_when_warp_fails(image_dialog, base_layout):
    def warp_fn(reason: str) -> dict:
        raise OSError("SetSystemTime 被拒绝")

    runner, clicks = _burst_runner(
        [image_dialog], base_layout, countdowns=[5.0, 3.0, 2.4, 1.0, 0.0, 0.0, 0.0], warp_fn=warp_fn
    )
    result = runner.run()
    assert result.clock_warped is False
    assert result.countdown_s is not None and result.countdown_s <= 1.0
    assert result.buy_clicks >= 1, "改时钟失败不能导致放弃抢购"
    assert clicks


def test_burst_warp_simulated_in_dry_run(image_dialog, base_layout):
    calls: list[str] = []

    def warp_fn(reason: str) -> dict:
        calls.append(reason)
        return {"simulated": True, "applied": False, "offset_s": 0.0, "seconds": 2.0}

    runner, _ = _burst_runner(
        [image_dialog], base_layout, countdowns=[5.0, 3.0, 2.4, 0.2, 0.2], warp_fn=warp_fn
    )
    result = runner.run()
    assert calls == ["countdown"]
    assert result.clock_warped is True
    assert result.buy_clicks >= 1


def test_burst_does_not_warp_when_countdown_far(base_layout):
    calls: list[str] = []

    def warp_fn(reason: str) -> dict:
        calls.append(reason)
        return {"applied": True, "offset_s": 2.0}

    img = np.full((768, 1365, 3), 20, dtype=np.uint8)
    runner, clicks = _burst_runner(
        [img], base_layout, countdowns=[120.0], warp_fn=warp_fn, burst_wait_s=0.25, max_burst_clicks=2
    )
    result = runner.run()
    assert calls == [], "倒计时还很远时绝不能前移时钟"
    assert clicks == []
    assert result.outcome in (
        BuyOutcome.BURST_WAIT_TIMEOUT,
        BuyOutcome.OPEN_WAIT,
        BuyOutcome.VANISHED,
        BuyOutcome.BURST_MAX_CLICKS,
    )
