from importlib.resources import files

import pytest

from spoolsense_chroma.nix_transport import NixCaptureError, load_initialization

SYNTHETIC = bytes([0xF0]) + bytes(20)


def test_fresh_install_uses_bundled_initialization(tmp_path, monkeypatch):
    monkeypatch.delenv("CHROMA_NIX_SESSION_FILE", raising=False)
    packet = load_initialization(data_dir=tmp_path)
    assert len(packet) == 21 and packet[0] == 0xF0
    assert packet == files("spoolsense_chroma").joinpath("nix-session.bin").read_bytes()
    assert not list(tmp_path.iterdir())


def test_legacy_and_explicit_overrides(tmp_path, monkeypatch):
    monkeypatch.delenv("CHROMA_NIX_SESSION_FILE", raising=False)
    (tmp_path / "nix-session.bin").write_bytes(SYNTHETIC)
    assert load_initialization(data_dir=tmp_path) == SYNTHETIC
    override = tmp_path / "override.bin"
    changed = bytes([0xF0]) + bytes([1]) * 20
    override.write_bytes(changed)
    monkeypatch.setenv("CHROMA_NIX_SESSION_FILE", str(override))
    assert load_initialization(data_dir=tmp_path) == changed
    assert load_initialization(override=tmp_path / "nix-session.bin") == SYNTHETIC


def test_missing_explicit_override_does_not_fall_back(tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMA_NIX_SESSION_FILE", str(tmp_path / "missing.bin"))
    with pytest.raises(NixCaptureError, match="Could not read"):
        load_initialization()


@pytest.mark.parametrize("packet", [b"", b"bad", bytes(21), SYNTHETIC + b"extra"])
def test_invalid_override_does_not_fall_back(tmp_path, monkeypatch, packet):
    source = tmp_path / "invalid.bin"
    source.write_bytes(packet)
    monkeypatch.setenv("CHROMA_NIX_SESSION_FILE", str(source))
    with pytest.raises(NixCaptureError, match="Invalid"):
        load_initialization()


def test_dangling_legacy_override_reports_error(tmp_path, monkeypatch):
    monkeypatch.delenv("CHROMA_NIX_SESSION_FILE", raising=False)
    (tmp_path / "nix-session.bin").symlink_to(tmp_path / "missing.bin")
    with pytest.raises(NixCaptureError, match="Could not read"):
        load_initialization(data_dir=tmp_path)
