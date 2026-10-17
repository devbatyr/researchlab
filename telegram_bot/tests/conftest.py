import pytest


@pytest.fixture(autouse=True)
def _no_model_for_aspects(monkeypatch):
    """The runner would ask Ollama for aspects of a short topic (MP-31); tests never reach out to a model server."""
    monkeypatch.setenv("ASPECTS_MODEL_ENABLED", "false")


@pytest.fixture(autouse=True)
def _no_fact_sheet_by_default(monkeypatch):
    """Traces of the older tests have no fact sheet; the tests of MP-30 turn the flag on themselves."""
    monkeypatch.setenv("FACT_SHEET_ENABLED", "false")
