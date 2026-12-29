"""Phase 1: structured output, targeted recovery and failure classification."""

import json
import logging

import httpx
import pytest
from sarvamai import SarvamAI

from app.services import answer_key_service as answer_key
from app.services import llm, question_service
from app.services.llm import CALL_OPTIONS, CallBudget, ModelOutputError, ResponseSchema
from app.services.output_schemas import (
    answer_key_schema,
    evaluation_schema,
    keyed_to_list,
    question_schema,
)
from app.services.sarvam_service import SarvamService
from app.services.trial_service import TrialError, TrialManager

SOURCE = 'def f(a):\n    """Doc."""\n    if a:\n        return 1\n    return 2'
SCHEMA = ResponseSchema("s", {"type": "object"}, "SHAPE-NOTE")
QUESTION = {
    "question": "What happens when a is zero?", "category": "edge_case",
    "difficulty": "easy", "evidence_line": 3,
    "expected_points": {"p0": {"text": "skips the branch", "lines": [3]},
                        "p1": {"text": "returns two", "lines": [5]}},
}
REVIEW = {"answerable": True, "points": {
    "p0": {"reason": "yes", "supported": True},
    "p1": {"reason": "yes", "supported": True}}}


@pytest.fixture(autouse=True)
def fresh_schema_support():
    llm.reset_schema_support()
    yield
    llm.reset_schema_support()


class Scripted:
    """Returns or raises each item in turn and remembers the options of each call."""

    def __init__(self, *items):
        self.items, self.options, self.prompts = list(items), [], []

    def generate_structured_response(self, system_prompt, user_prompt):
        self.options.append(CALL_OPTIONS.get())
        self.prompts.append(user_prompt)
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item)


def budget():
    return CallBudget(max_calls=6, deadline_seconds=60)


def call(calls, service, stage="s", schema=None):
    return calls.call(service, system_prompt="sys", user_prompt="u", stage=stage,
                      response_schema=schema)


# --- schemas -----------------------------------------------------------------

def walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


@pytest.mark.parametrize("schema", [
    question_schema(SOURCE, 10).schema,
    answer_key_schema(["p0", "p1"]).schema,
    evaluation_schema(["p0", "p1", "p2"], function_source=SOURCE, start_line=10).schema,
])
def test_every_object_is_closed_and_fully_required(schema):
    for node in walk(schema):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert node["required"] == list(node["properties"])


def test_question_schema_only_allows_substantive_lines():
    line = question_schema(SOURCE, 10).schema["properties"]["evidence_line"]
    assert line["enum"] == [10, 12, 13, 14]          # not the docstring on 11


def test_long_functions_drop_the_line_list():
    source = "def f():\n" + "    x = 1\n" * 300
    assert question_schema(source, 1).schema["properties"]["evidence_line"] == {"type": "integer"}


def test_evaluation_schema_requires_every_point():
    reviews = evaluation_schema(["p0", "p1"], function_source=SOURCE, start_line=1)
    assert reviews.schema["properties"]["point_reviews"]["required"] == ["p0", "p1"]


@pytest.mark.parametrize("raw", [
    "not json",
    '{"points": []}',
    '{"points": {}}',
    '{"points": {"q0": {}}}',
    '{"points": {"p0": {"id": "p1"}}}',
    '{"points": {"p0": {"supported": false}, "p0": {"supported": true}}}',
])
def test_unexpected_shapes_are_left_for_the_validator(raw):
    assert keyed_to_list(raw, "points", "id") == raw


def test_keyed_points_become_a_list():
    raw = json.dumps({"points": {"p0": {"a": 1}, "p1": {"a": 2}}})
    assert json.loads(keyed_to_list(raw, "points", "id"))["points"] == [
        {"id": "p0", "a": 1}, {"id": "p1", "a": 2}]


def test_keyed_question_and_review_pass_the_strict_validators(monkeypatch):
    model = Scripted(QUESTION, REVIEW)
    monkeypatch.setattr(question_service, "SarvamService", lambda: model)
    function = {"name": "f", "line": 1, "end_line": 5, "source": SOURCE}
    result = question_service.generate_question("m.py", function)
    assert [p["id"] for p in result["expected_points"]] == ["p0", "p1"]
    assert [o.response_schema.name for o in model.options] == ["exam_question", "answer_key_review"]


def test_duplicate_review_keys_cannot_pass_as_one_supported_point():
    raw = ('{"answerable": true, "points": {"p0": {"reason": "no", "supported": false},'
           ' "p0": {"reason": "yes", "supported": true}}}')
    model = Scripted(raw, raw)
    with pytest.raises(answer_key.AnswerKeyValidationError):
        answer_key.validate_answer_key(
            "1|x", "q", [{"id": "p0", "text": "a", "lines": [1]}], service=model)


def test_review_repair_prompt_has_real_line_breaks():
    model = Scripted("not json", {"answerable": True,
                                  "points": [{"id": "p0", "reason": "r", "supported": True}]})
    answer_key.validate_answer_key(
        "1|x", "q", [{"id": "p0", "text": "a", "lines": [1]}], service=model)
    assert "\\n" not in model.prompts[1] and "VALIDATION ERRORS:\n" in model.prompts[1]


# --- targeted recovery -------------------------------------------------------

@pytest.mark.parametrize("category", ["truncated", "empty"])
def test_reasoning_is_switched_off_only_after_running_out_of_tokens(category):
    calls, model = budget(), Scripted(ModelOutputError(category, "x"), "{}", "{}")
    with pytest.raises(ModelOutputError):
        call(calls, model)
    call(calls, model)
    call(calls, model, stage="another")
    assert [o.reasoning_effort for o in model.options] == ["low", "none", "low"]


def refused():
    return llm.SchemaRejectedError("schema_rejected", status=400)


def test_schema_is_given_up_only_after_repeated_refusals():
    model = Scripted(refused(), "{}", refused(), "{}", "{}")
    for _ in range(3):
        assert call(budget(), model, schema=SCHEMA) == "{}"
    assert [o.response_schema for o in model.options] == [SCHEMA, None, SCHEMA, None, None]


def test_a_success_clears_an_isolated_refusal():
    model = Scripted(refused(), "{}", "{}", refused(), "{}", "{}")
    for _ in range(4):
        call(budget(), model, schema=SCHEMA)
    assert model.options[-1].response_schema == SCHEMA


def test_refusals_of_one_schema_leave_the_others_on():
    other = ResponseSchema("other", {"type": "object"}, "note")
    model = Scripted(refused(), "{}", refused(), "{}", "{}")
    for _ in range(2):
        call(budget(), model, schema=SCHEMA)
    call(budget(), model, schema=other)
    assert model.options[-1].response_schema == other


def test_repair_after_a_refusal_does_not_pay_for_it_again():
    model = Scripted(refused(), ModelOutputError("truncated", "x"), "{}")
    calls = llm.CallBudget(max_calls=3, deadline_seconds=60)
    with pytest.raises(ModelOutputError):
        call(calls, model, schema=SCHEMA)
    assert call(calls, model, schema=SCHEMA) == "{}"
    assert [o.response_schema for o in model.options] == [SCHEMA, None, None]


@pytest.mark.parametrize("error", [
    llm.ProviderConfigError("request_rejected", status=400),
    llm.SchemaRejectedError("schema_rejected", status=422),
])
def test_refused_reasoning_setting_is_dropped_not_reported_as_bad_key(error):
    model = Scripted(ModelOutputError("truncated", "x"), error, "{}")
    calls = llm.CallBudget(max_calls=3, deadline_seconds=60)
    with pytest.raises(ModelOutputError):
        call(calls, model, schema=SCHEMA)
    assert call(calls, model, schema=SCHEMA) == "{}"
    assert [o.reasoning_effort for o in model.options] == ["low", "none", "low"]
    assert model.options[-1].response_schema == SCHEMA and not llm.schema_refused()


def test_no_retry_is_offered_once_every_function_is_struck_out(monkeypatch):
    one_point = {**QUESTION, "expected_points": [{"id": "p0", "text": "a", "lines": [3]}]}
    manager = TrialManager()
    trial = manager.create_trial("o/r", [
        {"file_path": f"m{i}.py", "name": "f", "line": 1, "end_line": 5, "source": SOURCE}
        for i in range(3)])
    monkeypatch.setattr(question_service, "SarvamService",
                        lambda: Scripted(*[one_point] * 6))
    seen = []
    for _ in range(3):
        with pytest.raises(TrialError) as error:
            manager.generate_next_question(trial.trial_id)
        seen.append((error.value.code, error.value.retryable))
        if not error.value.retryable:
            break
    assert seen[-1] == ("NO_VALID_QUESTION", False)
    assert all(item == ("MODEL_OUTPUT_INVALID", True) for item in seen[:-1])
    assert len(trial.rejected) == 3


def test_schema_stays_on_when_plain_mode_also_fails():
    model = Scripted(refused(), llm.ProviderConfigError("request_rejected", status=400))
    with pytest.raises(llm.ProviderConfigError):
        call(budget(), model, schema=SCHEMA)
    assert not llm.schema_refused()


# --- what is actually sent ---------------------------------------------------

def sarvam_over(monkeypatch, handler):
    """The real SDK and SarvamService, with only the network replaced."""
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    service = SarvamService()
    service.client = SarvamAI(
        api_subscription_key="test-key",
        httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))
    return service


def completion(content="{}", finish="stop"):
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "created": 1, "model": "sarvam-105b",
        "choices": [{"index": 0, "finish_reason": finish,
                     "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 7, "total_tokens": 8}})


@pytest.fixture
def sent():
    return []


def test_schema_request_body(monkeypatch, sent, caplog):
    def handler(request):
        sent.append(json.loads(request.content))
        return completion()

    with caplog.at_level(logging.INFO, logger="codecourt"):
        call(budget(), sarvam_over(monkeypatch, handler), schema=SCHEMA)
    body = sent[0]
    assert body["response_format"] == {"type": "json_schema", "json_schema": {
        "name": "s", "strict": True, "schema": {"type": "object"}}}
    assert body["reasoning_effort"] == "low" and body["max_tokens"] == 4000
    assert body["messages"][0]["content"].endswith("SHAPE-NOTE")
    log = next(json.loads(r.getMessage()) for r in caplog.records)
    assert (log["model"], log["finish_reason"], log["completion_tokens"]) == (
        "sarvam-105b", "stop", 7)


def test_switch_turns_schemas_off(monkeypatch, sent):
    monkeypatch.setenv("SARVAM_STRUCTURED_OUTPUT", "off")

    def handler(request):
        sent.append(json.loads(request.content))
        return completion()

    call(budget(), sarvam_over(monkeypatch, handler), schema=SCHEMA)
    assert sent[0]["response_format"] == {"type": "json_object"}
    assert "SHAPE-NOTE" not in sent[0]["messages"][0]["content"]


def test_http_400_on_a_schema_request_recovers_end_to_end(monkeypatch, sent):
    def handler(request):
        body = json.loads(request.content)
        sent.append(body["response_format"]["type"])
        if body["response_format"]["type"] == "json_schema":
            return httpx.Response(400, json={"error": {"message": "bad schema"}})
        return completion()

    assert call(budget(), sarvam_over(monkeypatch, handler), schema=SCHEMA) == "{}"
    assert sent == ["json_schema", "json_object"]


# --- failure classification --------------------------------------------------

def test_malformed_questions_do_not_destroy_a_small_trial(monkeypatch):
    one_point = {**QUESTION, "expected_points": [{"id": "p0", "text": "a", "lines": [3]}]}
    manager = TrialManager()
    trial = manager.create_trial("o/r", [
        {"file_path": f"m{i}.py", "name": "f", "line": 1, "end_line": 5, "source": SOURCE}
        for i in range(4)])
    monkeypatch.setattr(question_service, "SarvamService",
                        lambda: Scripted(*[one_point] * 4))
    for first_tried in ("m0.py", "m2.py"):
        with pytest.raises(TrialError) as error:
            manager.generate_next_question(trial.trial_id)
        assert (error.value.code, error.value.retryable) == ("MODEL_OUTPUT_INVALID", True)
    # Each function was struck once: the second request moved to untried code.
    assert not trial.rejected and sorted(k[0] for k in trial.strikes) == [
        "m0.py", "m1.py", "m2.py", "m3.py"]

    monkeypatch.setattr(question_service, "SarvamService",
                        lambda: Scripted(*[QUESTION, REVIEW] * 3))
    assert manager.generate_next_question(trial.trial_id)["number"] == 1


def test_rejection_reasons_are_logged_without_model_text(monkeypatch, caplog):
    bad = {**QUESTION, "SECRET-KEY-NAME": "SECRET-VALUE"}
    unsupported = {"answerable": False, "points": {
        "p0": {"reason": "SECRET-REASON", "supported": False},
        "p1": {"reason": "ok", "supported": True}}}
    monkeypatch.setattr(question_service, "SarvamService",
                        lambda: Scripted(bad, QUESTION, unsupported))
    with caplog.at_level(logging.INFO, logger="codecourt"), \
            pytest.raises(question_service.NoValidQuestionError):
        question_service.generate_question(
            "m.py", {"name": "f", "line": 1, "end_line": 5, "source": SOURCE})
    events = {r["event"]: r for r in (json.loads(x.getMessage()) for x in caplog.records)}
    assert events["question_output_rejected"]["failure_category"] == "other:extra_forbidden"
    assert events["answer_key_rejected"]["unsupported_points"] == 1
    assert "SECRET" not in caplog.text
