"""Security guarantees: the local server's guard, headers, key handling and path checks."""
import pytest

from earful import connections, server
from earful.config import load_settings, save_settings, SETTINGS_FILE
from earful.keys import redact


@pytest.fixture()
def client():
    server.app.config["TESTING"] = True
    return server.app.test_client()


def test_api_needs_the_token(client):
    assert client.get("/api/bootstrap", base_url="http://127.0.0.1").status_code == 403
    assert client.get("/api/bootstrap", base_url="http://127.0.0.1", headers={"X-Earful-Token": "wrong"}).status_code == 403
    ok = client.get("/api/bootstrap", base_url="http://127.0.0.1", headers={"X-Earful-Token": server.TOKEN})
    assert ok.status_code == 200


def test_other_hosts_are_refused(client):  # DNS rebinding: evil.example pointing at 127.0.0.1
    r = client.get("/api/bootstrap", base_url="http://evil.example", headers={"X-Earful-Token": server.TOKEN})
    assert r.status_code == 403


def test_media_needs_the_token(client):
    for path in ("/studio/x/video.mp4", "/audio/x/a.m4a", "/video/x/v.mp4", "/preview/x.wav"):
        assert client.get(path, base_url="http://127.0.0.1").status_code == 403


def test_security_headers(client):
    r = client.get("/", base_url="http://127.0.0.1")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Referrer-Policy"] == "no-referrer"


def test_path_traversal_is_refused(client):
    t = server.TOKEN
    for path in (f"/studio/../video.json?t={t}", f"/studio/..%2F..%2Fsettings.json/x?t={t}", f"/audio/..%2F..%2Fsecret/x?t={t}"):
        assert client.get(path, base_url="http://127.0.0.1").status_code in (403, 404)
    h = {"X-Earful-Token": t}
    assert client.get("/api/episodes/..", base_url="http://127.0.0.1", headers=h).status_code == 404
    assert client.get("/api/studio/..", base_url="http://127.0.0.1", headers=h).status_code == 404
    assert client.delete("/api/voice-clips/..", base_url="http://127.0.0.1", headers=h).status_code == 400


def test_keys_never_reach_the_page(client):
    s = load_settings()
    connections.save(s, "writers", [{"id": "w1", "provider": "openai", "key": "sk-test-1234567890abcdefXYZ9"}])
    save_settings(s)
    body = client.get("/api/bootstrap", base_url="http://127.0.0.1", headers={"X-Earful-Token": server.TOKEN}).get_data(as_text=True)
    assert "sk-test-1234567890abcdef" not in body
    assert "XYZ9" in body  # only the last 4 characters, as a hint


def test_settings_file_is_private():
    save_settings(load_settings())
    assert (SETTINGS_FILE.stat().st_mode & 0o077) == 0


def test_blank_key_keeps_the_saved_one():
    s = load_settings()
    connections.save(s, "writers", [{"id": "w1", "provider": "openai", "key": "sk-keep-me-123456789012"}])
    connections.save(s, "writers", [{"id": "w1", "provider": "openai", "key": ""}])
    assert connections.writers(s)[0]["key"] == "sk-keep-me-123456789012"


@pytest.mark.parametrize("text", ["Incorrect API key provided: sk-proj-abcdefghijklmnop1234", "url?key=AIzaSyA1234567890abcdefghijk",
                                  "Authorization: Key kid-123456789:secret-abcdefghijklmnop", 'api_key="abcdefghijklmnopqrstu"'])
def test_redact_masks_keys(text):
    out = redact(text)
    assert "•••" in out and "abcdefghijklmnop" not in out and "1234567890abcdef" not in out


def test_redact_leaves_normal_text():
    assert redact("model not found (404)") == "model not found (404)"


def test_web_links_must_be_http():
    from earful.sources import text_from_url

    for bad in ("file:///etc/passwd", "ftp://example.com/x"):
        with pytest.raises(ValueError):
            text_from_url(bad)
