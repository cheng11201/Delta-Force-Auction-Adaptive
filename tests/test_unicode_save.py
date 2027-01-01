import cv2
import numpy as np

from auction_sniper.commands._common import frame_from_image


def test_save_unicode_path(tmp_path):
    pixels = np.arange(180, dtype=np.uint8).reshape(6, 10, 3)
    path = tmp_path / "砖皮工具-原版副本" / "截图" / "round_stage2_0.png"
    assert frame_from_image(pixels).save(path) == path
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    np.testing.assert_array_equal(image, pixels)
