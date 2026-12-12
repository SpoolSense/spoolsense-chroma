import io
import json
from importlib.resources import files
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma import writer
from spoolsense_chroma.app import create_app
from spoolsense_chroma.reader import CORE, read_3mf


def test_packaged_coupon_matches_the_fitted_hardware():
    fixture = Path(__file__).resolve().parents[1] / 'hardware/nix-fixture/print/coupon.3mf'
    assert files('spoolsense_chroma').joinpath('nix-coupon.3mf').read_bytes() == fixture.read_bytes()


@pytest.mark.parametrize('slicer', ['bambu', 'orca'])
def test_coupon_keeps_upright_geometry_exact_recipe_and_print_settings(tmp_path, monkeypatch, slicer):
    monkeypatch.setattr(writer, '_profile_root', lambda: tmp_path)
    monkeypatch.setattr(writer, '_profiles', lambda path: (
        {'nozzle_diameter': ['0.4']}, {}, {'filament_extruder_variant': ['standard'], 'filament_id': 'TEST'}))
    recipe = {'indices': [0, 1], 'ratios': [0.7, 0.3]}
    body = {'targets': ['#00AA55'], 'slicer': slicer,
            'filaments': [{'name': 'Cyan', 'hex': '#00AAFF'}, {'name': 'Yellow', 'hex': '#FFFF00'}],
            'overrides': {'#00AA55': recipe}}
    with TestClient(create_app(tmp_path / 'colors.sqlite3', public=True)) as http:
        response = http.post('/api/coupon', json=body)
    assert response.status_code == 200, response.text
    assert 'chroma-coupon-00AA55.3mf' in response.headers['content-disposition']
    with ZipFile(io.BytesIO(response.content)) as archive:
        audit = json.loads(archive.read('Metadata/chroma_prediction.json'))
        assert audit['recipes'][0]['indices'] == recipe['indices']
        assert audit['recipes'][0]['ratios'] == recipe['ratios']
        if slicer == 'bambu':
            settings = json.loads(archive.read(writer.SETTINGS))
        else:
            model = ET.fromstring(archive.read(writer.MODEL))
            metadata = {node.get('name'): node.text for node in model.findall(f'{{{CORE}}}metadata')}
            settings = dict(line.split(' = ', 1) for line in metadata['orca_published_config'].splitlines())
            assert 'wall_loops' in json.loads(metadata['orca_published_keys'])
        assert settings['wall_loops'] == '3'
        assert settings['sparse_infill_density'] == '100%'
        # Rectilinear has different serialized names in the two slicers.
        assert settings['sparse_infill_pattern'] == ('zig-zag' if slicer == 'bambu' else 'rectilinear')
        assert settings['brim_width'] == '5'
        assert settings['brim_type'] == 'outer_only'
        assert settings['layer_height'] == '0.2'
        assert settings['enable_mixed_color_sublayer'] == '1'
    scene = read_3mf(response.content, simplify=False)
    assert not scene['warnings']
    assert len(scene['meshes']) == 1
    vertices = scene['meshes'][0]['vertices']
    assert [max(v[i] for v in vertices) - min(v[i] for v in vertices) for i in range(3)] == pytest.approx([40, 4, 24], abs=0.001)
    assert min(v[2] for v in vertices) == pytest.approx(0)
    assert not (tmp_path / 'colors.sqlite3').exists()


def test_coupon_rejects_more_than_one_target(tmp_path):
    with TestClient(create_app(tmp_path / 'colors.sqlite3', public=True)) as http:
        response = http.post('/api/coupon', json={
            'targets': ['#000000', '#FFFFFF'], 'slicer': 'orca',
            'filaments': [{'name': 'Black', 'hex': '#000000'}],
        })
    assert response.status_code == 422
