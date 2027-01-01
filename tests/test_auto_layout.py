import pytest
from auction_sniper.commands._common import fit_factor, view_limits
from auction_sniper.geometry import Rect

@pytest.mark.parametrize("size", [(2304,1440), (1920,1200), (2560,1600)])
def test_auto_layout(settings, size):
    layout = settings.load_layout_for(size)
    assert layout.name == "auto-16x10"
    assert layout.rois.keys() == settings.load_base_layout().rois.keys()
    assert not layout.bounds_warnings(*size)
    assert len(layout.cards(*size)) == 6
    assert layout.cards(*size)[0].card == Rect(90,229,649,197).map_to(1920,1200,*size)
    assert layout.resolve("btn_action",*size) == Rect(1481,1023,299,58).map_to(1920,1200,*size)

def test_manual_priority(settings, tmp_path):
    cfg = settings.model_copy(update={"root":tmp_path})
    cfg.layout_dir.mkdir(parents=True)
    for name in ("_16x10.yaml","2304x1440.yaml"):
        (cfg.layout_dir/name).touch()
    assert cfg.layout_source((2304,1440)).name == "2304x1440.yaml"
    assert settings.layout_source((1920,1080)) == settings.base_layout_path()

def test_preview_fits():
    w,h = view_limits()
    factor = fit_factor(2304,1440)
    assert 0 < factor <= 1
    assert round(2304*factor) <= w and round(1440*factor) <= h
