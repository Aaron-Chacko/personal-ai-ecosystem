from types import SimpleNamespace

import pytest

from ecosystem.core import config, db


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Every test gets its own empty database and no API credentials."""
    monkeypatch.setenv("ECOSYSTEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "")
    monkeypatch.setenv("ECOSYSTEM_LLM_BACKEND", "api")  # tests never launch the real Claude Code CLI
    config.get_settings.cache_clear()
    db.init_db()
    yield
    config.get_settings.cache_clear()


class FakeClient:
    """Stands in for anthropic.Anthropic: records the request and returns a canned message."""

    def __init__(self, text="ok", model="claude-fable-5-2", stop_reason="end_turn",
                 input_tokens=1000, output_tokens=500, raises=None):
        self.requests = []
        self._message = SimpleNamespace(
            model=model, stop_reason=stop_reason, _request_id="req_test",
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                                  cache_read_input_tokens=0, cache_creation_input_tokens=0),
        )
        self._raises = raises
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.requests.append(kwargs)
        if self._raises:
            raise self._raises
        message = self._message

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def get_final_message(self):
                return message

        return Stream()


@pytest.fixture
def fake_client():
    return FakeClient
