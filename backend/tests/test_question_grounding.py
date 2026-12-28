from unittest.mock import patch

import pytest

from app.services import question_service


def test_prompt_requires_observable_supported_points():
    prompt = question_service.SYSTEM_PROMPT
    for rule in (
        "GROUNDING RULES FOR expected_points",
        "explicit condition, return value",
        "cited lines alone must directly prove",
        "Do not include design intent",
        "distinct and each answerable",
        'INVALID: "This prevents an infinite loop',
    ):
        assert rule in prompt
    assert prompt.index("GROUNDING RULES") < prompt.index("Return only a valid JSON")


def test_grounding_rules_are_sent_on_first_attempt_and_retry():
    function = {"name": "f", "source": "def f():\n    return 1", "line": 1, "end_line": 2}
    with patch.object(question_service, "SarvamService") as service:
        call = service.return_value.generate_structured_response
        call.return_value = "not json"
        with pytest.raises(question_service.InconclusiveQuestionError):
            question_service.generate_question("a.py", function)
    assert call.call_count == 2
    for sent in call.call_args_list:
        assert "GROUNDING RULES" in sent.kwargs["system_prompt"]