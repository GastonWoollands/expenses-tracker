"""agno reports each run to its own servers unless telemetry is disabled."""

from datetime import date

import agno.api.agent
import pytest
from agno.models.google import Gemini
from agno.models.response import ModelResponse

from utils import llm_classifier, transcription_normalizer


@pytest.fixture
def reports(monkeypatch):
    sent = []
    monkeypatch.setattr(agno.api.agent, "create_agent_run", lambda **kw: sent.append(kw))
    monkeypatch.setattr(agno.api.agent, "create_agent_session", lambda **kw: sent.append(kw))
    monkeypatch.delenv("AGNO_TELEMETRY", raising=False)
    monkeypatch.delenv("AGNO_MONITOR", raising=False)
    llm_classifier.get_agent.cache_clear()
    transcription_normalizer._get_normalizer_agent.cache_clear()
    yield sent
    llm_classifier.get_agent.cache_clear()
    transcription_normalizer._get_normalizer_agent.cache_clear()


def test_classifier_does_not_report_to_agno(monkeypatch, reports):
    answer = '{"category": "Food", "amount": 5, "datetime": null, "description": "pan"}'
    monkeypatch.setattr(Gemini, "response", lambda *a, **kw: ModelResponse(content=answer))

    assert llm_classifier.classify_expense("gaste 5 en pan", date(2026, 1, 1))["amount"] == 5
    assert reports == []


def test_normalizer_does_not_report_to_agno(monkeypatch, reports):
    monkeypatch.setattr(Gemini, "response", lambda *a, **kw: ModelResponse(content="gasté 5 en pan"))

    assert transcription_normalizer.normalize_expense_transcription("gaste cinco en pan") == "gasté 5 en pan"
    assert reports == []
