"""Offline test for the bundled interpreter, models and reference layouts."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys


def main():
    import cv2
    import mss
    import win32api, win32gui, win32event, win32process
    from pynput import keyboard
    from .cli import main as cli
    from .commands._common import read_image, frame_from_image
    from .config import Settings
    from .vision.ocr import shared_engine
    from .win.clock_worker import ClockClient
    from .win.dpi import work_area
    from .win.window import enum_windows

    assert Path(sys.executable).resolve().parent == (Path.cwd() / "runtime").resolve()
    settings = Settings.load()
    print("runtime", sys.version, "cv", cv2.__version__, "mss", mss.__version__)
    print("work area", work_area(), "visible window count", len(enum_windows()))
    for size in [(1280,720),(1366,768),(1440,900),(2304,1440),(2560,1440),(3840,2160),
                 (1920,1200),(1680,1000),(1920,1440),(3440,1440),(5120,1440)]:
        layout = settings.load_layout_for(size)
        assert not layout.bounds_warnings(*size)
        assert len(layout.cards(*size)) == 6
        print("layout", size, layout.name, layout.resolve("btn_action", *size))
    assert shared_engine().available
    img = read_image(Path("assets/reference/buy_dialog_1365x768.png"))
    frame = frame_from_image(img)
    countdown = settings.load_layout_for(frame.size).resolve("dialog_countdown", *frame.size)
    text = shared_engine().read_line(frame.crop(countdown))
    assert text and text.ok, "OCR model failed to read reference"
    print("reference OCR", text)
    with TemporaryDirectory() as d:
        out = Path(d)/"校验.png"
        frame.save(out)
        assert read_image(out).shape == img.shape
        with_sim = ClockClient(2,3,Path(d)/"clock.json",simulate=True)
        try:
            assert with_sim.warp()["simulated"]
        finally:
            with_sim.close()
        assert cli(["overlay","--image","assets/reference/list_unlocked_1365x768.png",
                    "--cards","--save",str(out)]) == 0
        assert read_image(out).size > 0
    assert cli(["snipe-flow","--rehearse"]) == 0
    print("OFFLINE_SELF_TEST_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
