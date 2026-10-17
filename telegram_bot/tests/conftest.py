import pytest


@pytest.fixture(autouse=True)
def _no_model_for_aspects(monkeypatch):
    """The runner would ask Ollama for aspects of a short topic (MP-31); tests never reach out to a model server."""
    monkeypatch.setenv("ASPECTS_MODEL_ENABLED", "false")
