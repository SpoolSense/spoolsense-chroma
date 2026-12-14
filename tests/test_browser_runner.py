import importlib.util
import io
import json
from pathlib import Path
from zipfile import ZipFile

from spoolsense_chroma import writer
from spoolsense_chroma.demo import demo_3mf
from spoolsense_chroma.reader import read_3mf


def test_browser_fixture_profiles_support_bambu_export(tmp_path, monkeypatch):
    runner_path = Path(__file__).parent / "browser/run.py"
    spec = importlib.util.spec_from_file_location("browser_runner", runner_path)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    runner.profiles(tmp_path)
    monkeypatch.setenv("CHROMA_BAMBU_PROFILES", str(tmp_path))
    model = demo_3mf()
    targets = [target["hex"] for target in read_3mf(model)["targets"]]
    exported = writer.convert_3mf(
        model, [{"hex": "#FFFFFF"}],
        [{"indices": [0], "ratios": [1]} for _ in targets], targets, target="bambu",
    )
    with ZipFile(io.BytesIO(exported)) as archive:
        settings = json.loads(archive.read(writer.SETTINGS))
    assert settings["filament_extruder_variant"] == ["standard", "flow"]
    assert read_3mf(exported)["meshes"]
