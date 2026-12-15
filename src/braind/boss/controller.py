"""BOSS-Lite Controller: role-separated orchestration, Task Envelopes, cross-provider critic & local repair.

Preserves AI-LAB's core BOSS authority invariants inside a single local process:
1. Workers NEVER self-certify obligations; only BOSS-Lite advances proof status via validated witnesses.
2. Every Worker receives a strict Task Envelope with target obligation, active hard NML walls,
   prior LFL dead ends ("Already tried without progress" is never dropped), and scoped memory.
3. Verification runs deterministic checks FIRST, then cross-provider-family CRITIC.
4. Failed obligations trigger obligation-local repair (preserving discharged siblings).
5. `S-Head` crisis veto triggers Coherence Anchor recovery when rejection rate spikes.
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, runtime_checkable

from braind.boss.providers import ModelMessage, ModelProvider
from braind.constants import OVERLINKING_REJECTION_THRESHOLD
from braind.plr.coherence_anchor import AnchorClaim, AnchorEdge, run_coherence_anchor
from braind.plr.models import BranchScoreComponents, BranchStepInput, WitnessSubmitInput
from braind.runtime import BrainRuntime
from braind.verifiers.claim_truth import SignedVerdict, verify_python_code


class BossError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class TaskEnvelope:
    goal_id: str
    obligation_id: str
    obligation_title: str
    falsification_condition: str
    hard_nml_walls: list[str]
    lfl_dead_ends: list[str]
    context_pack_text: str
    attempt: int
    mcl_recommended_action: str = "continue_expand"
    mcl_preferred_operators: list[str] = field(default_factory=lambda: ["FORWARD"])
    mcl_guidance: str = ""


@dataclass(frozen=True)
class BossRoleResult:
    role: str
    provider_name: str
    family: str
    output_text: str
    code_artifact: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class WorkerRunner(Protocol):
    """Extension seam for Phase-2 OpenHarness `QueryEngine` or direct ModelProvider workers."""

    family: str
    name: str

    def execute(self, envelope: TaskEnvelope) -> BossRoleResult: ...


class DirectProviderWorker:
    """Default in-process worker backed by any `ModelProvider`."""

    def __init__(self, provider: ModelProvider, model: str | None = None) -> None:
        self.provider = provider
        self.model = model or provider.default_model
        self.family = provider.family
        self.name = provider.name

    def execute(self, envelope: TaskEnvelope) -> BossRoleResult:
        sys_msg = (
            "You are a BOSS-Lite WORKER executing one scoped obligation. "
            "Respect every HARD NML WALL absolutely and never repeat any LFL DEAD END."
        )
        user_msg = (
            f"Obligation: {envelope.obligation_title}\n"
            f"Falsification condition: {envelope.falsification_condition}\n"
            f"Attempt: {envelope.attempt}\n"
            f"MCL Reflection Steering: {envelope.mcl_guidance or 'none'}\n"
            f"Preferred Operators: {', '.join(envelope.mcl_preferred_operators)}\n"
            f"Hard NML Walls:\n" + "\n".join(f"- {w}" for w in envelope.hard_nml_walls) + "\n"
            f"Prior LFL Dead Ends (DO NOT REPEAT):\n" + "\n".join(f"- {d}" for d in envelope.lfl_dead_ends) + "\n\n"
            f"Context:\n{envelope.context_pack_text}"
        )
        resp = self.provider.complete(
            [ModelMessage("system", sys_msg), ModelMessage("user", user_msg)],
            model=self.model,
        )
        return BossRoleResult(
            role="worker",
            provider_name=self.provider.name,
            family=self.provider.family,
            output_text=resp.content,
            metadata={"model": resp.model, "usage": resp.usage},
        )


def _parse_critic_json(text: str) -> dict[str, Any]:
    """Extract structured verdict JSON from critic response; fail closed to unverifiable."""
    stripped = text.strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return {"verdict": "unverifiable", "confidence": 0.0, "reason": "non_json_critic_output"}
    try:
        parsed = json.loads(stripped[start : end + 1])
    except json.JSONDecodeError:
        return {"verdict": "unverifiable", "confidence": 0.0, "reason": "malformed_critic_json"}
    verdict = parsed.get("verdict")
    if verdict not in ("verified", "falsified", "unverifiable"):
        return {"verdict": "unverifiable", "confidence": 0.0, "reason": f"invalid_critic_verdict:{verdict}"}
    conf = float(parsed.get("confidence", 0.0))
    return {
        "verdict": verdict,
        "confidence": min(0.95, max(0.0, conf)),
        "reason": str(parsed.get("reason", "critic_evaluated")),
    }


class BossController:
    """In-process BOSS-Lite orchestrator coordinating WORKER -> VERIFIER -> CRITIC over `BrainRuntime`."""

    def __init__(
        self,
        runtime: BrainRuntime,
        *,
        worker: WorkerRunner,
        critic: ModelProvider,
        deterministic_verifier: Callable[[TaskEnvelope, BossRoleResult], SignedVerdict] | None = None,
        require_cross_family_critic: bool = True,
        max_repairs_per_obligation: int = 2,
    ) -> None:
        if require_cross_family_critic and worker.family == critic.family:
            raise BossError(
                "SAME_FAMILY_CRITIC_FORBIDDEN",
                f"Cross-family critic required: worker family={worker.family!r} equals critic family={critic.family!r}",
            )
        self.runtime = runtime
        self.worker = worker
        self.critic = critic
        self.deterministic_verifier = deterministic_verifier
        self.require_cross_family_critic = require_cross_family_critic
        self.max_repairs_per_obligation = max_repairs_per_obligation

    def build_task_envelope(self, goal_id: str, obligation_id: str, *, attempt: int = 1) -> TaskEnvelope:
        state = self.runtime.plr.get_goal_state(goal_id)
        goal = state["goal"]
        obl = next((o for o in state["obligations"] if o["obligation_id"] == obligation_id), None)
        if obl is None:
            raise BossError("OBLIGATION_NOT_FOUND", f"Obligation {obligation_id} not in goal {goal_id}")

        hard_walls = [w["statement"] for w in state["nml_walls"] if w["severity"] == "hard"]
        lfl_dead_ends = [
            f"{b['hypothesis']} ({b['dead_end_reason']})"
            for b in state["branches"]
            if b["manifold"] == "lfl" and (b["obligation_id"] in (None, obligation_id))
        ]
        ctx = self.runtime.build_context_pack(
            project_id=goal["project_id"],
            thread_id=goal["thread_id"],
            query=obl["title"],
            max_chars=4000,
        )
        mcl_steer = self.runtime.mcl.reflect_and_steer(
            goal_id,
            record_event=(attempt > 1),
            actor="boss_mcl",
        )
        return TaskEnvelope(
            goal_id=goal_id,
            obligation_id=obligation_id,
            obligation_title=obl["title"],
            falsification_condition=obl["falsification_condition"],
            hard_nml_walls=hard_walls,
            lfl_dead_ends=lfl_dead_ends,
            context_pack_text=ctx["text"],
            attempt=attempt,
            mcl_recommended_action=mcl_steer["recommended_action"],
            mcl_preferred_operators=list(mcl_steer["preferred_operators"]),
            mcl_guidance=mcl_steer["next_hypothesis_guidance"],
        )

    def execute_obligation(self, goal_id: str, obligation_id: str) -> dict[str, Any]:
        """Run WORKER -> HARD NML CHECK -> DETERMINISTIC VERIFIER -> CROSS-FAMILY CRITIC with local repair & MCL telemetry."""
        state = self.runtime.plr.get_goal_state(goal_id)
        goal = state["goal"]
        mcl_before = self.runtime.mcl.build_state_from_goal(goal_id)
        attempts_log: list[dict[str, Any]] = []
        rejections = 0
        last_action = "continue_expand"
        last_branch_id: str | None = None

        for attempt in range(1, self.max_repairs_per_obligation + 2):
            envelope = self.build_task_envelope(goal_id, obligation_id, attempt=attempt)
            last_action = envelope.mcl_recommended_action

            # 1. Dispatch WORKER
            with self.runtime.store.transaction() as conn:
                self.runtime.store.append_event(
                    conn,
                    project_id=goal["project_id"],
                    thread_id=goal["thread_id"],
                    goal_id=goal_id,
                    event_type="boss_role_dispatched",
                    actor="boss",
                    payload={
                        "role": "worker",
                        "provider": self.worker.name,
                        "family": self.worker.family,
                        "obligation_id": obligation_id,
                        "attempt": attempt,
                        "mcl_action": envelope.mcl_recommended_action,
                    },
                )
            worker_res = self.worker.execute(envelope)

            # 2. Record candidate branch through PLR Hard NML Filter (wall, not penalty)
            chosen_operator = (
                envelope.mcl_preferred_operators[0]
                if attempt > 1 and envelope.mcl_preferred_operators
                else "FORWARD"
            )
            br_res = self.runtime.plr.step_branch(
                BranchStepInput(
                    goal_id=goal_id,
                    obligation_id=obligation_id,
                    operator=chosen_operator,
                    hypothesis=worker_res.output_text[:500] or f"attempt_{attempt}",
                    rationale=envelope.mcl_guidance[:240] if attempt > 1 else "",
                    scores=BranchScoreComponents(coherence=0.8, invariant_support=0.7, explanatory_gain=0.7),
                    actor=f"worker:{self.worker.name}",
                )
            )
            if not br_res.get("accepted"):
                rejections += 1
                attempts_log.append({"attempt": attempt, "stage": "nml_filter", "result": br_res})
                if br_res.get("code") == "HARD_NML_VIOLATED":
                    # Trigger S-Head crisis check if rejections cross threshold
                    if attempt >= 2 and (rejections / attempt) > OVERLINKING_REJECTION_THRESHOLD:
                        self._trigger_crisis_anchor(goal, obligation_id, worker_res.output_text)
                    continue
                continue

            branch_id = br_res["branch_id"]
            last_branch_id = branch_id

            # 3. Deterministic Verification FIRST (claim_truth_lint + custom verifier if supplied)
            det_verdict: SignedVerdict | None = None
            if worker_res.code_artifact.strip():
                lint_verdict = verify_python_code(worker_res.code_artifact)
                if lint_verdict.verdict != "verified":
                    det_verdict = lint_verdict
            if det_verdict is None and self.deterministic_verifier is not None:
                det_verdict = self.deterministic_verifier(envelope, worker_res)

            if det_verdict is not None:
                with self.runtime.store.transaction() as conn:
                    self.runtime.store.append_event(
                        conn,
                        project_id=goal["project_id"],
                        thread_id=goal["thread_id"],
                        goal_id=goal_id,
                        event_type="verifier_verdict",
                        actor=det_verdict.verifier_id,
                        payload=det_verdict.to_dict(),
                    )
                w_det = self.runtime.plr.submit_witness(
                    WitnessSubmitInput(
                        goal_id=goal_id,
                        obligation_id=obligation_id,
                        branch_id=branch_id,
                        witness_kind="deterministic_test",
                        verdict=det_verdict.verdict,
                        confidence=det_verdict.confidence,
                        confidence_basis="deterministic_compute",
                        independence_group=f"deterministic:{det_verdict.verifier_id}",
                        source_artifact_id=det_verdict.input_sha256[:16],
                        payload=det_verdict.to_dict(),
                        actor=det_verdict.verifier_id,
                    )
                )
                if det_verdict.verdict != "verified":
                    rejections += 1
                    attempts_log.append({"attempt": attempt, "stage": "deterministic_verifier", "result": w_det})
                    if attempt <= self.max_repairs_per_obligation:
                        self.runtime.plr.repair_obligation(
                            goal_id=goal_id,
                            obligation_id=obligation_id,
                            reason=f"deterministic_verifier_{det_verdict.verdict}",
                            actor="boss",
                        )
                    continue

            # 4. Cross-Provider-Family CRITIC Review
            with self.runtime.store.transaction() as conn:
                self.runtime.store.append_event(
                    conn,
                    project_id=goal["project_id"],
                    thread_id=goal["thread_id"],
                    goal_id=goal_id,
                    event_type="boss_role_dispatched",
                    actor="boss",
                    payload={
                        "role": "critic",
                        "provider": self.critic.name,
                        "family": self.critic.family,
                        "obligation_id": obligation_id,
                        "attempt": attempt,
                    },
                )
            critic_prompt = (
                "Return strict JSON {\"verdict\": \"verified\"|\"falsified\"|\"unverifiable\", "
                "\"confidence\": 0.0..0.95, \"reason\": \"...\"}.\n"
                f"Obligation: {envelope.obligation_title}\n"
                f"Falsification condition: {envelope.falsification_condition}\n"
                f"Hard NML Walls: {envelope.hard_nml_walls}\n"
                f"Worker Output:\n{worker_res.output_text}"
            )
            critic_resp = self.critic.complete(
                [
                    ModelMessage("system", "You are an independent cross-family BOSS CRITIC. Never rubber-stamp."),
                    ModelMessage("user", critic_prompt),
                ]
            )
            critic_parsed = _parse_critic_json(critic_resp.content)

            # Cross-family critic paired with worker output counts as self_consistency only when verified
            basis = "self_consistency" if critic_parsed["verdict"] == "verified" else "single_sample"
            w_crit = self.runtime.plr.submit_witness(
                WitnessSubmitInput(
                    goal_id=goal_id,
                    obligation_id=obligation_id,
                    branch_id=branch_id,
                    witness_kind="critic_review",
                    verdict=critic_parsed["verdict"],
                    confidence=critic_parsed["confidence"],
                    confidence_basis=basis,
                    independence_group=f"critic:{self.critic.family}",
                    source_artifact_id=f"{self.critic.name}:{attempt}",
                    payload=critic_parsed,
                    actor=f"critic:{self.critic.name}",
                )
            )
            attempts_log.append(
                {
                    "attempt": attempt,
                    "stage": "critic",
                    "branch_id": branch_id,
                    "critic": critic_parsed,
                    "witness": w_crit,
                }
            )

            if w_crit["obligation_status"] == "discharged":
                mcl_after = self.runtime.mcl.build_state_from_goal(goal_id)
                self.runtime.mcl.record_decision(
                    goal_id=goal_id,
                    branch_id=last_branch_id,
                    chosen_action=last_action,
                    completeness_before=mcl_before.completeness_score,
                    completeness_after=mcl_after.completeness_score,
                    contradiction_before=mcl_before.contradiction_count,
                    contradiction_after=mcl_after.contradiction_count,
                    promotion_succeeded=True,
                    outcome_label="success",
                    metadata={"obligation_id": obligation_id, "attempts": attempt},
                    actor="boss_mcl",
                )
                return {
                    "obligation_id": obligation_id,
                    "status": "discharged",
                    "attempts": attempts_log,
                }

            rejections += 1
            if attempt <= self.max_repairs_per_obligation:
                self.runtime.plr.repair_obligation(
                    goal_id=goal_id,
                    obligation_id=obligation_id,
                    reason=f"critic_{critic_parsed['verdict']}:{critic_parsed['reason']}",
                    actor="boss",
                )
            if attempt >= 2 and (rejections / attempt) > OVERLINKING_REJECTION_THRESHOLD:
                self._trigger_crisis_anchor(goal, obligation_id, worker_res.output_text)

        mcl_after = self.runtime.mcl.build_state_from_goal(goal_id)
        self.runtime.mcl.record_decision(
            goal_id=goal_id,
            branch_id=last_branch_id,
            chosen_action=last_action,
            completeness_before=mcl_before.completeness_score,
            completeness_after=mcl_after.completeness_score,
            contradiction_before=mcl_before.contradiction_count,
            contradiction_after=mcl_after.contradiction_count,
            branch_stopped_after=True,
            outcome_label="failure",
            metadata={"obligation_id": obligation_id, "attempts": len(attempts_log)},
            actor="boss_mcl",
        )
        return {
            "obligation_id": obligation_id,
            "status": "unresolved",
            "attempts": attempts_log,
        }

    @staticmethod
    def _topological_obligation_order(
        obligations: list[dict[str, Any]],
        edges: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Order obligations respecting `requires` (to_id before from_id) and `precedes` (from_id before to_id)."""
        by_id = {o["obligation_id"]: o for o in obligations}
        order_idx = {o["obligation_id"]: idx for idx, o in enumerate(obligations)}
        adj: dict[str, list[str]] = {oid: [] for oid in by_id}
        indeg: dict[str, int] = {oid: 0 for oid in by_id}

        for e in edges:
            u, v, kind = e["from_id"], e["to_id"], e["edge_kind"]
            if u not in by_id or v not in by_id:
                continue
            if kind == "requires":
                # u requires v -> v must run before u
                adj[v].append(u)
                indeg[u] += 1
            elif kind == "precedes":
                # u precedes v -> u must run before v
                adj[u].append(v)
                indeg[v] += 1

        ready = sorted([oid for oid, d in indeg.items() if d == 0], key=lambda oid: order_idx[oid])
        q = deque(ready)
        ordered: list[dict[str, Any]] = []
        while q:
            cur = q.popleft()
            ordered.append(by_id[cur])
            newly_ready = []
            for nxt in adj[cur]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    newly_ready.append(nxt)
            for nxt in sorted(newly_ready, key=lambda oid: order_idx[oid]):
                q.append(nxt)
        # Safety fallback if any node remained (compile_goal already rejects cycles)
        seen = {o["obligation_id"] for o in ordered}
        for o in obligations:
            if o["obligation_id"] not in seen:
                ordered.append(o)
        return ordered

    def run_goal(self, goal_id: str) -> dict[str, Any]:
        """Execute all open mandatory obligations in topological DAG order, then evaluate the Publish Gate."""
        state = self.runtime.plr.get_goal_state(goal_id)
        ordered = self._topological_obligation_order(state["obligations"], state["edges"])
        results = []
        for obl in ordered:
            if obl["kind"] == "negative" or obl["status"] == "discharged":
                continue
            results.append(self.execute_obligation(goal_id, obl["obligation_id"]))
        closure = self.runtime.plr.close_goal(goal_id, actor="boss")
        return {
            "goal_id": goal_id,
            "obligation_results": results,
            "closure": closure,
        }

    def _trigger_crisis_anchor(self, goal: dict[str, Any], obligation_id: str, latest_output: str) -> None:
        claims = [
            AnchorClaim(
                id="user_goal",
                text=goal["goal_text"],
                grounding_tier="explicit_user",
            ),
            AnchorClaim(
                id="latest_worker_output",
                text=latest_output or "empty",
                grounding_tier="inference",
            ),
        ]
        res = run_coherence_anchor(claims, [AnchorEdge("user_goal", "latest_worker_output")], force=True)
        with self.runtime.store.transaction() as conn:
            self.runtime.store.append_event(
                conn,
                project_id=goal["project_id"],
                thread_id=goal["thread_id"],
                goal_id=goal["goal_id"],
                event_type="boss_crisis_veto",
                actor="s_head",
                payload={
                    "obligation_id": obligation_id,
                    "seed_id": res.seed_id,
                    "grounded_ids": res.grounded_ids,
                    "demoted_ids": res.demoted_ids,
                },
            )
