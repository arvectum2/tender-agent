import pytest
from PIL import Image

from scripts.research import ocr_degraded_acceptance as degraded
from scripts.research import ocr_deskew_acceptance as m


def test_frozen_grid_corrects_skew_without_mutating_input():
    image=degraded.fixture('skew');before=image.tobytes();fixed,r=m.deskew(image)
    assert r['angle_degrees']==-2 and r['projection_gain']>=1.05
    assert image.tobytes()==before and fixed.size==image.size
    assert r['original_rgb_sha256']!=r['corrected_rgb_sha256']
    assert r['coordinate_space']=='corrected_raster'


@pytest.mark.parametrize('case',['low_resolution','low_contrast','jpeg'])
def test_unchanged_pass_cases(case):
    image=degraded.fixture(case);fixed,r=m.deskew(image)
    assert r['angle_degrees']==0 and fixed.tobytes()==image.tobytes()
    assert r['original_rgb_sha256']==r['corrected_rgb_sha256']


def test_blank_and_bounds():
    im=Image.new('RGB',(10,10),'white');fixed,r=m.deskew(im)
    assert fixed is im and r['angle_degrees']==0
    with pytest.raises(ValueError):m.deskew(im.convert('L'))
    with pytest.raises(ValueError):m.deskew(Image.new('RGB',(2001,2000)))


@pytest.mark.parametrize('case',list(m.HOLDOUTS))
def test_holdout_fixed_geometry(case):
    im=m.holdout(case);assert im.size==(1200,480) and im.mode=='RGB'
    assert im.tobytes()==m.holdout(case).tobytes()
