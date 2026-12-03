"""app.skills.runner: the single Skill execution path used by /v1 and by workflow Skill nodes."""
import pytest

from app.llm import FakeProvider
from app.models import SkillVersion
from app.skills import runner
from tests.fixtures import CODE_RESPONSES, SPEC_INSTR
from tests.test_pipeline import _run, sbx  # noqa: F401  (fixture)


def _fake_entrypoint(monkeypatch):
    from app.skills import sandbox

    def run(files, entry, data, t, m):
        ns = {}
        exec(files[entry], ns)  # test double only; production runs this inside the Docker sandbox
        return sandbox.SandboxResult(True, {"ok": True, "output": ns["run"](data)})
    monkeypatch.setattr(sandbox, "run_entrypoint", run)


def test_code_skill_runs_only_when_verified_and_checks_both_contracts(factory, fake, sbx, monkeypatch):  # noqa: F811
    _fake_entrypoint(monkeypatch)
    fake.responses = list(CODE_RESPONSES)
    _, v = _run(factory, fake)
    assert v.status == "verified"
    with factory() as s:
        v = s.get(SkillVersion, v.id)
        r = runner.execute(v, {"files": {"A.tsx": "<b onClick={() => x()} />"}}, FakeProvider([]))
        assert (r.status, r.output["count"], r.model) == ("completed", 1, None)
        with pytest.raises(runner.SkillInputInvalid) as e:
            runner.execute(v, {"files": "not an object"}, FakeProvider([]))
        assert e.value.errors
        v.status = "validated"  # e.g. a re-validation without a sandbox run
        with pytest.raises(runner.SkillNotRunnable):
            runner.execute(v, {"files": {}}, FakeProvider([]))


def test_instruction_skill_answers_through_the_model_and_names_it(factory, fake, sbx):  # noqa: F811
    fake.responses = [SPEC_INSTR]
    _, v = _run(factory, fake)
    with factory() as s:
        v = s.get(SkillVersion, v.id)
        r = runner.execute(v, {"task": "x"}, FakeProvider(["feat: x"]))
        assert (r.status, r.output, r.model) == ("completed", {"text": "feat: x"}, "fake")
        down = FakeProvider([runner.LLMError("connection refused")])
        r = runner.execute(v, {"task": "x"}, down)
        assert r.status == "failed" and "model unavailable" in r.error


def test_runnable_version_lookup(factory, fake, sbx):  # noqa: F811
    fake.responses = [SPEC_INSTR]
    _run(factory, fake)
    with factory() as s:
        assert runner.runnable_version(s, "commit-message-writer").version == "0.1.0"
        with pytest.raises(runner.SkillNotFound):
            runner.runnable_version(s, "nope")
        with pytest.raises(runner.SkillNotRunnable):
            runner.runnable_version(s, "commit-message-writer", "9.9.9")
