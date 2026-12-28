
import pytest

from app.services import answer_evaluation_service as evaluation
from app.services.llm import ProviderConfigError


def test_sarvam_remains_default(monkeypatch):
    monkeypatch.delenv("ANSWER_EVALUATION_PROVIDER", raising=False)

    expected = object()
    monkeypatch.setattr(evaluation, "SarvamService", lambda: expected)

    assert evaluation._get_evaluation_service() is expected


def test_gemini_can_be_selected(monkeypatch):
    monkeypatch.setenv("ANSWER_EVALUATION_PROVIDER", "gemini")

    expected = object()
    monkeypatch.setattr(evaluation, "GeminiService", lambda: expected)

    assert evaluation._get_evaluation_service() is expected


def test_provider_selection_is_case_insensitive(monkeypatch):
    monkeypatch.setenv("ANSWER_EVALUATION_PROVIDER", "GEMINI")

    expected = object()
    monkeypatch.setattr(evaluation, "GeminiService", lambda: expected)

    assert evaluation._get_evaluation_service() is expected


def test_unsupported_provider_fails_closed(monkeypatch):
    monkeypatch.setenv("ANSWER_EVALUATION_PROVIDER", "unknown")

    with pytest.raises(ProviderConfigError) as exc:
        evaluation._get_evaluation_service()

    assert exc.value.category == "unsupported_evaluation_provider"
