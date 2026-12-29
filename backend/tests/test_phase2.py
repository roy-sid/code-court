"""Phase 2: commit SHA, context, selection and the question bank."""

import asyncio
import json
import re

import pytest

from app.api import routes
from app.schemas.trial import CreateTrialRequest
from app.services import llm, question_bank
from app.services.analysis_service import analyse_repository
from app.services.answer_evaluation_service import evaluate_answer
from app.services.code_context import MAX_CONTEXT_CHARS, attach_context
from app.services.function_selector import select_candidate_functions
from app.services.llm import CALL_OPTIONS
from app.services.question_bank import build_question_bank, is_duplicate, rank
from app.services.repository_service import RepositoryFiles
from app.services.trial_service import TrialManager

BODY = """def {name}(value):
    if value is None:
        raise ValueError('missing')
    if value > 3:
        return 1
    return 0
"""

SHOP = '''import math
from dataclasses import dataclass

LIMIT = 10

@dataclass
class Cart:
    tax: float = 0.1

    def __init__(self, owner):
        self.owner = owner
        self.items = []

    @staticmethod
    def check(value):
        if value > LIMIT:
            raise ValueError("big")
        return math.floor(value)

    def total(self, value):
        if value:
            return self.check(value) + self.tax + len(self.items)
        def helper(x):
            if x:
                return 1
            return 2
        return 0

def use(cart):
    if cart:
        return cart.total(1)
    return Cart.check(2)
'''


@pytest.fixture(autouse=True)
def clean_schema_state():
    llm.reset_schema_support()
    yield
    llm.reset_schema_support()


def prepared(files, limit=10):
    candidates = select_candidate_functions(analyse_repository(files), limit)
    return attach_context(candidates, files)


def functions(count):
    return prepared({f"m{i}.py": BODY.format(name=f"f{i}") for i in range(count)}, count)


class Model:
    """Answers generation and review calls from the prompt it is given."""

    def __init__(self, *, reject_first=0, same_question=False, error=None):
        self.reject_first, self.same_question, self.error = reject_first, same_question, error
        self.generated, self.reviewed, self.prompts = 0, 0, []

    def generate_structured_response(self, system_prompt, user_prompt):
        self.prompts.append(user_prompt)
        if self.error:
            raise self.error
        if "EXPECTED POINTS:" in user_prompt:
            self.reviewed += 1
            ok = self.reviewed > self.reject_first
            return json.dumps({"answerable": True, "points": [
                {"id": "p0", "supported": ok, "reason": "visible" if ok else "NOT-SHOWN"},
                {"id": "p1", "supported": True, "reason": "visible"}]})
        self.generated += 1
        start = int(re.search(r"START_LINE: (\d+)", user_prompt).group(1))
        category = re.search(r"REQUIRED CATEGORY: (\w+)", user_prompt).group(1)
        # A new wording and new evidence each time, unless told to repeat.
        n = 0 if self.same_question else self.generated
        lines = [start + 1, start + 2, start + 3, start + 4, start + 5]
        return json.dumps({
            "question": f"Explain outcome {'alpha ' * 1}number{n} here?",
            "category": category, "difficulty": "easy", "evidence_line": lines[0],
            "expected_points": [
                {"id": "p0", "text": "raises", "lines": [lines[n % 5]]},
                {"id": "p1", "text": "returns.", "lines": [lines[(n // 5 + n + 1) % 5]]}]})


def bank(candidates, model, requested=3, **options):
    return build_question_bank(candidates, commit_sha="c" * 40, requested=requested,
                               service=model, **options)


# --- analysis, selection, context --------------------------------------------

def test_methods_and_nested_functions_are_told_apart():
    found = {f["qualified_name"]: f for f in
             analyse_repository({"shop.py": SHOP})["files"][0]["functions"]}
    assert found["Cart.total"]["class_name"] == "Cart"
    assert found["use"]["class_name"] is None
    assert found["helper"]["is_nested"]
    assert found["Cart.total"]["source"].startswith("def total(self, value):\n    if value:")


def test_irrelevant_files_and_nested_functions_are_not_selected():
    skipped = ["docs/a.py", "examples/a.py", "setup.py", "conftest.py", "a_test.py",
               "x/migrations/a.py", "a_pb2.py", "tests/a.py"]
    files = {path: BODY.format(name="f") for path in [*skipped, "app/core.py"]}
    files["shop.py"] = SHOP
    chosen = {(c["file_path"], c["name"]) for c in prepared(files, 20)}
    assert {path for path, _ in chosen} == {"app/core.py", "shop.py"}
    assert ("shop.py", "helper") not in chosen


def test_one_file_does_not_fill_the_selection():
    big = "\n".join(BODY.format(name=f"a{i}") for i in range(8))
    chosen = prepared({"a.py": big, "b.py": BODY.format(name="b")}, 4)
    assert [c["file_path"] for c in chosen] == ["a.py", "a.py", "a.py", "b.py"]


def test_context_has_class_fields_decorators_imports_and_callers():
    found = {c["qualified_name"]: c for c in prepared({"shop.py": SHOP}, 20)}
    check, total = found["Cart.check"], found["Cart.total"]
    for part in ("@staticmethod", "Class: @dataclass Cart()", "import math", "LIMIT = 10",
                 "return Cart.check(2)", "self.check(value)"):
        assert part in check["context"]
    assert check["caller_count"] == 2
    assert "self.items = []" in total["context"] and "self.owner" not in total["context"]
    # cart.total(1) cannot be attributed to a class, so it is not claimed.
    assert total["caller_count"] == 0
    assert len(check["context"]) < MAX_CONTEXT_CHARS + 100


def test_context_reaches_generation_and_review_prompts():
    target = [c for c in prepared({"shop.py": SHOP}, 20) if c["name"] == "check"]
    model = Model()
    bank(target, model)
    assert "Cart.check(2)" in model.prompts[0] and "Cart.check(2)" in model.prompts[1]


def test_context_reaches_the_grader():
    class Judge:
        def generate_structured_response(self, system_prompt, user_prompt):
            self.prompt = user_prompt
            return json.dumps({"point_reviews": [
                {"point_id": "p0", "status": "covered", "reason": "r"}],
                "false_claims": [], "strengths": [], "improvements": [],
                "overall_feedback": "ok"})

    judge = Judge()
    evaluate_answer(question="q", file_path="a.py", function_name="f", start_line=1,
                    end_line=2, function_source="def f():\n    return 1",
                    expected_points=[{"id": "p0", "text": "one", "lines": [2]}],
                    candidate_answer="one", service=judge, context="CONTEXT-MARKER")
    assert judge.prompt.startswith("CONTEXT-MARKER")


def test_wrapped_statements_are_quoted_whole_and_only_used_names():
    source = ("from typing import (\n    Any,\n    Union,\n)\nSIZES = [\n    1,\n    2,\n]\n"
              "def f(a: Any):\n    if a:\n        return SIZES\n    return 0\n")
    context = prepared({"a.py": source})[0]["context"]
    assert "from typing import Any\n" in context and "Union" not in context
    assert "SIZES = [1, 2]" in context


def test_source_slicing_matches_the_standard_library():
    import ast
    import textwrap

    for source in (SHOP, SHOP.replace("\n", "\r\n"),
                   "class A:\n    def f(self, é='ü'):\n        if é:\n            return 'λ' + é\n"):
        functions_ = analyse_repository({"a.py": source})["files"][0]["functions"]
        nodes = {n.lineno: n for n in ast.walk(ast.parse(source))
                 if isinstance(n, ast.FunctionDef)}
        for found in functions_:
            expected = ast.get_source_segment(source, nodes[found["line"]], padded=True)
            assert found["source"] == textwrap.dedent(expected)


# --- commit SHA ---------------------------------------------------------------

def test_commit_sha_is_kept_on_the_trial(monkeypatch):
    files = RepositoryFiles({f"m{i}.py": BODY.format(name=f"f{i}") for i in range(3)})
    files.commit_sha = "b" * 40

    async def fetch(url):
        return files

    manager = TrialManager()
    monkeypatch.setattr(routes, "fetch_github_repository", fetch)
    monkeypatch.setattr(routes, "trial_manager", manager)
    response = asyncio.run(routes.create_trial(
        CreateTrialRequest(repo_url="https://github.com/o/r")))
    assert response.commit_sha == manager.get_trial(response.trial_id).commit_sha == "b" * 40


# --- bank ---------------------------------------------------------------------

def test_bank_is_complete_ranked_and_carries_its_evidence():
    result = bank(functions(4), Model(), requested=6)
    assert (result["status"], result["produced"], result["shortfall"]) == ("ready", 6, 0)
    assert {q["type"] for q in result["questions"]} == {
        "code_implementation", "engineering_decision"}
    assert [q["rank"] for q in result["questions"]] == list(range(1, 7))
    assert len({q["id"] for q in result["questions"]}) == 6
    first = result["questions"][0]
    assert first["reference_answer"] == "raises. returns."
    assert all(p["evidence"][0]["quote"] for p in first["expected_points"])
    assert rank(list(reversed(result["questions"]))) == result["questions"]


def test_rejection_reasons_are_fed_back_to_the_next_attempt():
    model = Model(reject_first=1)
    result = bank(functions(1), model)
    assert result["status"] == "ready" and result["stats"]["rejected"] == 1
    later = [p for p in model.prompts if "A reviewer rejected" in p]
    assert later and "NOT-SHOWN" in later[0]


@pytest.mark.parametrize("model,functions_count,requested,reason", [
    (Model(reject_first=10**6), 2, 5, "candidates_exhausted"),
    (Model(), 1, 5, "candidates_exhausted"),
    (Model(same_question=True), 1, 3, "candidates_exhausted"),
])
def test_a_shortfall_is_always_reported(model, functions_count, requested, reason):
    result = bank(functions(functions_count), model, requested=requested)
    assert result["status"] == "incomplete" and result["stop_reason"] == reason
    assert result["shortfall"] == requested - result["produced"] > 0


def test_call_limit_and_deadline_are_hard_limits():
    result = bank(functions(5), Model(), requested=5, max_calls=5)
    assert result["stop_reason"] == "call_limit" and result["stats"]["calls"] <= 5
    result = bank(functions(5), Model(), deadline_seconds=0)
    assert result["stop_reason"] == "deadline" and result["stats"]["calls"] == 0


@pytest.mark.parametrize("error,reason,calls", [
    (llm.ProviderConfigError("auth", status=401), "provider_misconfigured", 1),
    (llm.ProviderUnavailableError("server"), "provider_unavailable", 3),
])
def test_provider_failures_stop_the_build(error, reason, calls):
    result = bank(functions(5), Model(error=error))
    assert (result["stop_reason"], result["stats"]["calls"], result["produced"]) == (
        reason, calls, 0)
    assert result["stats"]["rejected"] == 0


def test_resume_keeps_earlier_questions():
    candidates = functions(3)
    model = Model()
    first = bank(candidates, model, requested=3)
    second = bank(candidates, model, requested=5, existing=first["questions"])
    assert second["produced"] == 5 and second["stats"]["accepted"] == 2
    assert {q["id"] for q in first["questions"]} <= {q["id"] for q in second["questions"]}


def test_requested_type_and_difficulty_are_enforced():
    class Recorder(Model):
        def generate_structured_response(self, system_prompt, user_prompt):
            options = CALL_OPTIONS.get()
            if options.response_schema.name == "exam_question":
                self.schema = options.response_schema.schema["properties"]
            return super().generate_structured_response(system_prompt, user_prompt)

    model = Recorder()
    result = bank(functions(3), model, question_type="engineering_decision", difficulty="easy")
    assert {q["category"] for q in result["questions"]} == {"tradeoff"}
    assert model.schema["category"]["enum"] == ["tradeoff"]
    assert model.schema["difficulty"]["enum"] == ["easy"]
    # A reply that ignores the difficulty is not accepted.
    result = bank(functions(3), Model(), difficulty="hard")
    assert result["produced"] == 0 and result["status"] == "incomplete"


@pytest.mark.parametrize("requested", [2, 51])
def test_requested_count_is_bounded(requested):
    with pytest.raises(ValueError):
        bank(functions(3), Model(), requested=requested)


def test_duplicates_are_judged_within_one_function():
    def item(file, question, lines):
        return {"file": file, "start_line": 1, "question": question,
                "expected_points": [{"lines": lines}]}

    held = [item("a.py", "What happens when value is None?", [2])]
    assert is_duplicate(item("a.py", "What happens if the value is None?", [9]), held)
    assert is_duplicate(item("a.py", "Which exception comes out?", [2]), held)
    assert not is_duplicate(item("b.py", "What happens when value is None?", [2]), held)
    assert not is_duplicate(item("a.py", "Which number is returned above three?", [4]), held)
    assert question_bank.MAX_QUESTIONS == 50
