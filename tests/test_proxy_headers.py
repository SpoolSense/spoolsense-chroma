import pytest
from fastapi.testclient import TestClient
from uvicorn import Config

from spoolsense_chroma.app import create_app


@pytest.mark.parametrize(
    ("trusted_proxies", "peer", "origin", "expected_status"),
    [
        (None, "192.0.2.1", "https://chroma.example.com", 403),
        ("192.0.2.1", "192.0.2.1", "https://chroma.example.com", 200),
        ("192.0.2.1", "192.0.2.2", "https://chroma.example.com", 403),
        ("192.0.2.1", "192.0.2.1", "https://other.example.com", 403),
    ],
)
def test_https_preview_requires_a_trusted_proxy_and_same_origin(
    tmp_path, monkeypatch, trusted_proxies, peer, origin, expected_status
):
    monkeypatch.setenv("CHROMA_ALLOWED_HOSTS", "chroma.example.com")
    if trusted_proxies is None:
        monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    else:
        monkeypatch.setenv("FORWARDED_ALLOW_IPS", trusted_proxies)

    config = Config(create_app(tmp_path / "catalogue.sqlite3", public=True))
    config.load()
    with TestClient(
        config.loaded_app, base_url="http://chroma.example.com", client=(peer, 12345)
    ) as http:
        archive = http.get("/api/demo.3mf")
        assert archive.status_code == 200
        response = http.post(
            "/api/preview",
            headers={"Origin": origin, "X-Forwarded-Proto": "https"},
            content=archive.content,
        )
        assert response.status_code == expected_status
