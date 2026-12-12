"""Exercise model size limits independently of geometry complexity."""

import json
from io import BytesIO
from zipfile import ZIP_STORED, ZipFile

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma import app, reader, writer
from spoolsense_chroma.demo import demo_3mf
from spoolsense_chroma.limits import MAX_MODEL_BYTES


@pytest.mark.parametrize("size_mib", [28, 40])
def test_large_model_reaches_preview_and_conversion(tmp_path, monkeypatch, size_mib):
    buffer = BytesIO(demo_3mf())
    with ZipFile(buffer, "a") as archive:
        archive.writestr("Metadata/padding.bin", b"x" * (size_mib * 1024 * 1024),
                         compress_type=ZIP_STORED)
    data = buffer.getvalue()
    seen = []

    def convert(source, *args, **kwargs):
        seen.append(len(source))
        return b"converted"

    monkeypatch.setattr(writer, "convert_3mf", convert)
    with TestClient(app.create_app(tmp_path / "colors.sqlite3"),
                    base_url="http://localhost") as http:
        assert http.get("/api/config").json()["max_upload_bytes"] == MAX_MODEL_BYTES
        preview = http.post("/api/preview", content=data)
        assert preview.status_code == 200, preview.text
        response = http.post(
            "/api/convert", files={"file": ("large.3mf", data, "model/3mf")},
            data={"settings": json.dumps({
                "targets": [target["hex"] for target in preview.json()["targets"]],
                "filaments": [{"name": "Black", "hex": "#000000"}],
            })},
        )
        assert response.status_code == 200, response.text
        assert response.content == b"converted"
        assert seen == [len(data)]


def test_upload_limit_still_rejects_oversized_files(tmp_path, monkeypatch):
    assert app.MAX_UPLOAD == reader.MAX_UPLOAD == MAX_MODEL_BYTES == 64 * 1024 * 1024
    # Scale the limit down to test the boundary without allocating 64 MiB per case.
    monkeypatch.setattr(app, "MAX_UPLOAD", 1024)
    monkeypatch.setattr(reader, "MAX_UPLOAD", 1024)
    with pytest.raises(ValueError, match="3MF upload exceeds"):
        reader.read_3mf(b"x" * 1025)
    with TestClient(app.create_app(tmp_path / "colors.sqlite3"),
                    base_url="http://localhost") as http:
        assert http.post("/api/preview", content=b"x" * 1025).status_code == 413
        response = http.post(
            "/api/convert", files={"file": ("large.3mf", b"x" * 1025, "model/3mf")},
            data={"settings": json.dumps({
                "targets": ["#000000"],
                "filaments": [{"name": "Black", "hex": "#000000"}],
            })},
        )
        assert response.status_code == 413
        assert "Model exceeds" in response.json()["detail"]


def test_expanded_archive_and_model_part_limits(monkeypatch):
    data = demo_3mf()
    with ZipFile(BytesIO(data)) as archive:
        total = sum(entry.file_size for entry in archive.infolist())
        package = reader._Package(archive)
        root = package.root_model()
        model_size = archive.getinfo(root).file_size
    monkeypatch.setattr(reader, "MAX_EXPANDED_BYTES", total - 1)
    with pytest.raises(ValueError, match="expanded contents exceed"):
        reader.read_3mf(data)
    monkeypatch.setattr(reader, "MAX_EXPANDED_BYTES", total)
    monkeypatch.setattr(reader, "MAX_MODEL_XML_BYTES", model_size - 1)
    with pytest.raises(ValueError, match="package part exceeds"):
        reader.read_3mf(data)
    monkeypatch.setattr(reader, "MAX_MODEL_XML_BYTES", model_size)
    assert reader.read_3mf(data)["meshes"]


def test_paint_pattern_indices_use_entire_unsigned_short_range(monkeypatch):
    from test_reader import model, obj, package

    # Distinct face properties occupy the group table even with one fallback color.
    mesh = obj().replace(
        '<triangle v1="0" v2="1" v3="2" />',
        ''.join(f'<triangle v1="0" v2="1" v3="2" p1="{i}"/>' for i in range(65536)),
    )
    data = package(model(mesh))
    with ZipFile(BytesIO(data)) as archive:
        source = reader._Package(archive)
        parsed = reader._model(source, source.root_model(), set())
        geometry = next(iter(parsed.meshes.values()))
        assert len(geometry.groups) == 65536
        assert geometry.face_groups[-1] == 65535
    monkeypatch.setattr(reader, "MAX_PAINT_PATTERNS", 65535)
    with pytest.raises(ValueError, match="Too many distinct paint patterns"):
        reader.read_3mf(data)
