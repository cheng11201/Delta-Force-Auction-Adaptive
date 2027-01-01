from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from auction_sniper.adaptive import aspect_mode
from auction_sniper.commands import _common
from auction_sniper.commands.calibrate import Calibrator, _build_items
from auction_sniper.geometry import Rect
from auction_sniper.layout import load_layout
from auction_sniper.win import window
from auction_sniper.win.capture import FrameSource, CaptureError
from auction_sniper.config import CaptureCfg


@pytest.mark.parametrize("size,mode", [
    ((1280, 720), "16x9"), ((1365,768), "16x9"), ((1366,768), "16x9"),
    ((1920,1080), "16x9"), ((2560,1440), "16x9"), ((3840,2160), "16x9"),
    ((1280,800), "16x10"), ((1920,1200), "16x10"), ((2304,1440),"16x10"),
    ((2560,1600), "16x10"), ((1680,1000),"blend"), ((1600,960),"blend"),
    ((1024,768),"tall"), ((1280,1024),"tall"), ((2560,1080),"center"),
    ((3440,1440),"center"), ((5120,1440),"center")
])
def test_profiles(settings, size, mode):
    layout = settings.load_layout_for(size)
    assert aspect_mode(*size) == mode
    assert not layout.bounds_warnings(*size)
    cards = layout.cards(*size)
    assert len(cards) == 6
    for c in cards:
        for rect in (c.card, c.name, c.quality, c.price, c.lock):
            assert rect.clip(*size) == rect
    buy = layout.resolve("dialog_buy_btn", *size)
    panel = layout.resolve("dialog_panel", *size)
    assert panel.x <= buy.x < buy.right <= panel.right
    assert panel.y <= buy.y < buy.bottom <= panel.bottom


def test_ultrawide_preserves_geometry(settings):
    one = settings.load_layout_for((3440,1440))
    two = settings.load_layout_for((5120,1440))
    for key in one.rois:
        assert one.roi_ref(key).translate(840, 0) == two.roi_ref(key)


def test_tall_anchor(settings):
    one = settings.load_layout_for((1920,1200))
    two = settings.load_layout_for((1920,1440))
    assert one.roi_ref("btn_filter") == two.roi_ref("btn_filter")
    assert one.roi_ref("btn_action").translate(0,240) == two.roi_ref("btn_action")
    assert one.roi_ref("dialog_buy_btn").translate(0,120) == two.roi_ref("dialog_buy_btn")


def test_override_only_one_field_keeps_layout(settings, tmp_path):
    size = (1680,1000)
    layout = settings.load_layout_for(size)
    path = tmp_path / "1680x1000.yaml"
    items = [it for it in _build_items(layout,*size) if it.name == "btn_action"]
    items[0].rect = items[0].rect.translate(2, 1)
    c = Calibrator(np.zeros((1000,1680,3),dtype=np.uint8), items, path, layout)
    c.save()
    edited = load_layout(path)
    assert edited.roi_ref("btn_action") == items[0].rect
    assert edited.rois.keys() == layout.rois.keys()
    assert edited.cards(*size) == layout.cards(*size)


def test_preview_on_negative_origin_monitor(monkeypatch):
    monkeypatch.setattr(_common, "work_area", lambda hwnd: (-1920,30,0,1040))
    f = _common.fit_factor(3840,2160,hwnd=35)
    assert round(3840*f)+_common.SIDEBAR_W < 1920 and round(2160*f) < 1010
    calls = []
    monkeypatch.setattr(cv2,"moveWindow",lambda *args: calls.append(args))
    _common.position_view("preview", np.empty((800,1800,3)),35)
    assert -1920 <= calls[0][1] < 0 and 30 <= calls[0][2] < 1040


def test_mss_negative_origin(monkeypatch):
    import auction_sniper.win.capture as capture
    monkeypatch.setattr(capture, "virtual_desktop", lambda: (-1920, -64, 4224, 1504))
    monkeypatch.setattr(FrameSource, "_open", lambda self: setattr(self, "backend", "mss"))
    monkeypatch.setattr(FrameSource, "_grab_raw", lambda self,r: np.zeros((r.h,r.w,3),np.uint8))
    src = FrameSource(CaptureCfg())
    assert src.grab(Rect(-1900,-50,200,100)).client_rect == Rect(-1900,-50,200,100)
    with pytest.raises(CaptureError):
        src.grab(Rect(-2000,0,200,100))


def test_change_geometry_or_pid_stops(monkeypatch, settings):
    info = window.WindowInfo(80,"三角洲行动","UnrealWindow",42,0,0,1920,1080,1,False,True)
    for change in [{"client_x": 5}, {"client_h": 1200}, {"scale": 1.5}, {"pid": 99}, {"minimized": True}]:
        monkeypatch.setattr(window, "_describe", lambda hwnd: replace(info,**change))
        assert not window.same_geometry(info)
    locator = window.WindowLocator(settings.window)
    assert not locator._match(replace(info,class_name="Chrome_WidgetWin_1"))
    assert locator._match(info)


@pytest.mark.parametrize("flags, expected", [
    ([], (False, False, False)),
    (["--live"], (False, False, False)),
    (["--live", "--allow-buy"], (True, False, False)),
    (["--live", "--burst"], (True, True, False)),
    (["--live", "--burst", "--clock-warp"], (True, True, True)),
    (["--live", "--loop"], (True, True, False)),
    (["--live", "--loop", "--clock-warp"], (True, True, True)),
])
def test_launcher_selection_overrides_saved_actions(settings, flags, expected):
    from copy import deepcopy
    from auction_sniper.cli import build_parser
    from auction_sniper.commands.snipe_flow import _apply_mode

    cfg = deepcopy(settings)
    cfg.buy.allow_buy = cfg.buy.burst_enabled = cfg.buy.clock_warp_enabled = True
    cfg.safety.stop_hotkey = "f8"
    cfg.window.require_foreground = False
    args = build_parser().parse_args(["snipe-flow", "--launcher-mode", *flags])
    _apply_mode(args, cfg)
    assert (cfg.buy.allow_buy, cfg.buy.burst_enabled, cfg.buy.clock_warp_enabled) == expected
    assert cfg.safety.stop_hotkey == "f12"
    assert cfg.window.require_foreground
