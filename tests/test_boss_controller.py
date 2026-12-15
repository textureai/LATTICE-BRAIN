"""BOSS-Lite Controller tests: cross-family critic, Task Envelope, local repair, crisis anchor."""

from __future__ import annotations

import json
from typing import Any

import pytest

from braind.boss.controller import BossController, BossError, BossRoleResult, TaskEnvelope
from braind.boss.providers import ModelMessage, ModelResponse
from braind.plr.models import (
    EvidenceRequirement,
    GoalCompileInput,
    NMLWallInput,
    ObligationInput,
    SatisfactionSpec,
)
from braind.runtime import BrainRuntime
from braind.verifiers.claim_truth import SignedVerdict


class FakeWorker:
    def __init__(self, family: str, outputs: list[tuple[str, str]]) -> None:
        self.family = family
        self.name = f"worker_{family}"
        self.outputs = list(outputs)
        self.envelopes_seen: list[TaskEnvelope] = []

    def execute(self, envelope: TaskEnvelope) -> BossRoleResult:
        self.envelopes_seen.append(envelope)
        text, code = self.outputs.pop(0)
        return BossRoleResult(role="worker", provider_name=self.name, family=self.family, output_text=text, code_artifact=code)


class FakeCritic:
    def __init__(self, family: str, verdicts: list[dict[str, Any]]) -> None:
        self.family = family
        self.name = f"critic_{family}"
        self.default_model = "critic-v1"
        self.verdicts = list(verdicts)

    def complete(self, messages: list[ModelMessage], **kwargs: Any) -> ModelResponse:
        v = self.verdicts.pop(0)
        return ModelResponse(
            provider_name=self.name,
            family=self.family,
            model=self.default_model,
            content=json.dumps(v),
        )


def _compile_boss_goal(rt: BrainRuntime) -> str:
    res = rt.plr.compile_goal(
        GoalCompileInput(
            project_id="boss_proj",
            thread_id="boss_th",
            title="Implement safe key revocation",
            goal_text="Revoke API key and verify rowcount",
            binding_constraint="engineering_representation",
            minimal_floor="Single SQL update with rowcount check",
            cheapest_kill_test="Revoke unknown key returns ok=False",
            obligations=[
                ObligationInput(
                    ref="revoke",
                    title="Key revocation checks rowcount",
                    satisfaction=SatisfactionSpec(
                        mode="evidence",
                        evidence=EvidenceRequirement(witness_kind="critic_review", min_confidence=0.80),
                        description="Passes claim_truth_lint and cross-family critic",
                    ),
                    falsification_condition="Returns ok=True when 0 rows updated",
                )
            ],
            nml_walls=[
                NMLWallInput(severity="hard", statement="Never use raw eval()", match_tokens=["eval("])
            ],
        )
    )
    return res["goal_id"]


def test_cross_family_critic_enforced(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    with pytest.raises(BossError) as exc:
        BossController(
            rt,
            worker=FakeWorker("anthropic", []),
            critic=FakeCritic("anthropic", []),
            require_cross_family_critic=True,
        )
    assert exc.value.code == "SAME_FAMILY_CRITIC_FORBIDDEN"


def test_boss_pipeline_catches_claim_truth_defect_repairs_and_passes_cross_critic(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid = _compile_boss_goal(rt)

    bad_code = """
def revoke(conn, kid):
    conn.execute("UPDATE keys SET revoked_at='now' WHERE id=? AND status='active'", (kid,))
    return {"ok": True}
"""
    good_code = """
def revoke(conn, kid):
    cur = conn.execute("UPDATE keys SET revoked_at='now' WHERE id=? AND status='active'", (kid,))
    return {"ok": cur.rowcount == 1}
"""
    worker = FakeWorker(
        "anthropic",
        [
            ("Attempt 1: unchecked update", bad_code),
            ("Attempt 2: checked rowcount update", good_code),
        ],
    )
    critic = FakeCritic(
        "openai",
        [
            {"verdict": "verified", "confidence": 0.92, "reason": "Checks rowcount and handles zero matches"},
        ],
    )
    ctrl = BossController(rt, worker=worker, critic=critic, max_repairs_per_obligation=2)
    run = ctrl.run_goal(gid)

    assert run["closure"]["outcome"] == "verified_conclusion"
    assert run["closure"]["publishable"] is True
    # Attempt 2 Task Envelope MUST have received the LFL dead end from Attempt 1!
    assert len(worker.envelopes_seen) == 2
    assert any("Attempt 1" in d for d in worker.envelopes_seen[1].lfl_dead_ends)
    assert any("eval(" in w for w in worker.envelopes_seen[1].hard_nml_walls)


def test_boss_s_head_crisis_veto_on_repeated_hard_nml_violations(tmp_path):
    rt = BrainRuntime.for_paths(tmp_path / "b.db", tmp_path / "ws")
    gid = _compile_boss_goal(rt)

    worker = FakeWorker(
        "anthropic",
        [
            ("Use eval(user_input) directly", ""),
            ("Still trying eval(payload) wrapper", ""),
            ("Third try eval(data)", ""),
        ],
    )
    critic = FakeCritic("openai", [])
    ctrl = BossController(rt, worker=worker, critic=critic, max_repairs_per_obligation=2)
    run = ctrl.run_goal(gid)

    assert run["closure"]["outcome"] == "no_path"
    events = rt.store.list_events(goal_id=gid)
    assert any(e["event_type"] == "boss_crisis_veto" for e in events)


def test_openai_and_anthropic_provider_adapters_mock_http(monkeypatch):
    import httpx
    from braind.boss.providers import AnthropicCompatProvider, OpenAICompatProvider
    from braind.config import ProviderProfile

    monkeypatch.setenv("TEST_OAI_KEY", "sk-oai-test")
    monkeypatch.setenv("TEST_ANTH_KEY", "sk-ant-test")

    oai_captured: dict[str, Any] = {}

    def oai_handler(request: httpx.Request) -> httpx.Response:
        oai_captured["url"] = str(request.url)
        oai_captured["auth"] = request.headers.get("authorization")
        oai_captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "verified-oai"}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            },
        )

    oai = OpenAICompatProvider(
        "grok",
        ProviderProfile(
            api_format="openai",
            family="xai",
            base_url="https://api.example.test/v1",
            api_key_env="TEST_OAI_KEY",
            default_model="grok-test",
        ),
        transport=httpx.MockTransport(oai_handler),
    )
    oai_resp = oai.complete([ModelMessage("system", "sys"), ModelMessage("user", "hi")])
    assert oai_resp.content == "verified-oai"
    assert oai_resp.usage == {"prompt_tokens": 11, "completion_tokens": 7}
    assert oai_captured["url"] == "https://api.example.test/v1/chat/completions"
    assert oai_captured["auth"] == "Bearer sk-oai-test"
    assert oai_captured["body"]["model"] == "grok-test"

    anth_captured: dict[str, Any] = {}

    def anth_handler(request: httpx.Request) -> httpx.Response:
        anth_captured["url"] = str(request.url)
        anth_captured["key"] = request.headers.get("x-api-key")
        anth_captured["ver"] = request.headers.get("anthropic-version")
        anth_captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "verified-claude"}],
                "usage": {"input_tokens": 13, "output_tokens": 5},
            },
        )

    anth = AnthropicCompatProvider(
        "claude",
        ProviderProfile(
            api_format="anthropic",
            family="anthropic",
            base_url="https://anth.example.test",
            api_key_env="TEST_ANTH_KEY",
            default_model="claude-test",
        ),
        transport=httpx.MockTransport(anth_handler),
    )
    anth_resp = anth.complete([ModelMessage("system", "rules"), ModelMessage("user", "hello")])
    assert anth_resp.content == "verified-claude"
    assert anth_resp.usage == {"prompt_tokens": 13, "completion_tokens": 5}
    assert anth_captured["url"] == "https://anth.example.test/v1/messages"
    assert anth_captured["key"] == "sk-ant-test"
    assert anth_captured["ver"] == "2023-06-01"
    assert anth_captured["body"]["system"] == "rules"
    assert anth_captured["body"]["messages"] == [{"role": "user", "content": "hello"}]

