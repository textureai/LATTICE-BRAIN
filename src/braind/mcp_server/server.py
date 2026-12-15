"""Official MCP server (`FastMCP`) exposing all 19 LATTICE-BRAIN tools and 3 `brain://` resources."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from braind.config import DEFAULT_HOME
from braind.host_setup import inspect_host_configs, probe_mcp_stdio, resolve_braind_binary
from braind.observability.panel_viz import (
    export_audit_panel,
    export_diagnostics_panel,
    export_diff_guard_panel,
    export_dream_panel,
)
from braind.observability.snapshot_viz import export_current_snapshot, export_master_rules, export_todo_board
from braind.observability.tree_viz import export_reasoning_tree
from braind.plr.coherence_anchor import AnchorClaim, AnchorEdge, run_coherence_anchor
from braind.plr.models import (
    BranchScoreComponents,
    BranchStepInput,
    EvidenceRequirement,
    GoalCompileInput,
    GoalReviseInput,
    NMLWallInput,
    ObligationEdgeInput,
    ObligationInput,
    ObligationRefineInput,
    ObligationUpdateInput,
    SatisfactionSpec,
    WitnessSubmitInput,
)
from braind.portability import export_project_bundle, render_pr_audit_markdown
from braind.portals.engine import (
    EndpointSpec,
    PortalCheckInput,
    PortalSupportInput,
    PortalTransportInput,
    StructuredRelation,
)
from braind.runtime import BrainRuntime
from braind.verifiers.claim_truth import verify_code
from braind.verifiers.diff_guard import check_diff_against_project


def create_mcp_server(runtime: BrainRuntime) -> FastMCP:
    """Create a configured `FastMCP` server bound to `runtime`."""
    mcp = FastMCP("lattice-brain")

    # ------------------------------------------------------------------
    # 3 MCP Resources (`brain://...`)
    # ------------------------------------------------------------------

    @mcp.resource("brain://context/active/{project_id}/{thread_id}")
    def resource_active_context(project_id: str, thread_id: str) -> str:
        pack = runtime.build_context_pack(project_id=project_id, thread_id=thread_id)
        return pack["text"]

    @mcp.resource("brain://goal/{goal_id}/state")
    def resource_goal_state(goal_id: str) -> str:
        return json.dumps(runtime.plr.get_goal_state(goal_id), indent=2, sort_keys=True)

    @mcp.resource("brain://working-set/{scope}/{scope_id}")
    def resource_working_set(scope: str, scope_id: str) -> str:
        sid = None if scope == "global" else scope_id
        bundle = runtime.working_set.read_scope_bundle(scope, sid)
        return json.dumps(bundle, indent=2, sort_keys=True)

    # ------------------------------------------------------------------
    # 17 Focused MCP Tools
    # ------------------------------------------------------------------

    @mcp.tool()
    def brain_context_pack(
        project_id: str,
        thread_id: str,
        query: str = "",
        user_id: str | None = None,
        max_chars: int = 8000,
        formalism_active: bool = False,
    ) -> dict[str, Any]:
        """Assemble bounded pre-turn context: Working Set, Hard NML Walls, Open Obligations, LFL Dead Ends, Portals & Recalled Memory."""
        return runtime.build_context_pack(
            project_id=project_id,
            thread_id=thread_id,
            query=query,
            user_id=user_id,
            max_chars=max_chars,
            formalism_active=formalism_active,
        )

    @mcp.tool()
    def plr_goal_compile(
        project_id: str,
        thread_id: str,
        title: str,
        goal_text: str,
        binding_constraint: str,
        minimal_floor: str,
        cheapest_kill_test: str,
        obligations: list[dict[str, Any]],
        edges: list[dict[str, Any]] | None = None,
        nml_walls: list[dict[str, Any]] | None = None,
        publish_threshold: float = 0.80,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Compile a goal into typed non-empty Obligations + Hard NML Walls before searching."""
        obl_models: list[ObligationInput] = []
        for raw in obligations:
            sat_raw = raw.get("satisfaction") or {}
            ev_raw = sat_raw.get("evidence")
            ev = EvidenceRequirement.model_validate(ev_raw) if ev_raw is not None else None
            sat = SatisfactionSpec(
                mode=sat_raw.get("mode", "evidence"),
                evidence=ev,
                verifier_id=sat_raw.get("verifier_id"),
                predicate=sat_raw.get("predicate") or {},
                description=sat_raw.get("description", raw.get("title", "satisfaction")),
            )
            obl_models.append(
                ObligationInput(
                    ref=raw["ref"],
                    kind=raw.get("kind", "leaf"),
                    title=raw["title"],
                    satisfaction=sat,
                    falsification_condition=raw["falsification_condition"],
                    criticality=raw.get("criticality", "standard"),
                    rationale=raw.get("rationale", ""),
                )
            )
        inp = GoalCompileInput(
            project_id=project_id,
            thread_id=thread_id,
            title=title,
            goal_text=goal_text,
            binding_constraint=binding_constraint,
            minimal_floor=minimal_floor,
            cheapest_kill_test=cheapest_kill_test,
            publish_threshold=publish_threshold,
            obligations=obl_models,
            edges=[ObligationEdgeInput.model_validate(e) for e in (edges or [])],
            nml_walls=[NMLWallInput.model_validate(w) for w in (nml_walls or [])],
            actor=actor,
        )
        return runtime.plr.compile_goal(inp)

    @mcp.tool()
    def plr_obligation_refine(
        goal_id: str,
        parent_obligation_id: str,
        obligations: list[dict[str, Any]],
        edges: list[dict[str, Any]] | None = None,
        supersede_parent: bool = False,
        reason: str = "",
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Decompose an open obligation into concrete child sub-obligations mid-flight (ratcheting DAG refinement)."""
        obl_models: list[ObligationInput] = []
        for raw in obligations:
            sat_raw = raw.get("satisfaction") or {}
            ev_raw = sat_raw.get("evidence")
            ev = EvidenceRequirement.model_validate(ev_raw) if ev_raw is not None else None
            sat = SatisfactionSpec(
                mode=sat_raw.get("mode", "evidence"),
                evidence=ev,
                verifier_id=sat_raw.get("verifier_id"),
                predicate=sat_raw.get("predicate") or {},
                description=sat_raw.get("description", raw.get("title", "satisfaction")),
            )
            obl_models.append(
                ObligationInput(
                    ref=raw["ref"],
                    kind=raw.get("kind", "leaf"),
                    title=raw["title"],
                    satisfaction=sat,
                    falsification_condition=raw["falsification_condition"],
                    criticality=raw.get("criticality", "standard"),
                    rationale=raw.get("rationale", ""),
                )
            )
        inp = ObligationRefineInput(
            goal_id=goal_id,
            parent_obligation_id=parent_obligation_id,
            obligations=obl_models,
            edges=[ObligationEdgeInput.model_validate(e) for e in (edges or [])],
            supersede_parent=supersede_parent,
            reason=reason,
            actor=actor,
        )
        return runtime.plr.refine_obligation(inp)

    @mcp.tool()
    def plr_goal_revise(
        goal_id: str,
        reason: str = "",
        title: str | None = None,
        goal_text: str | None = None,
        binding_constraint: str | None = None,
        minimal_floor: str | None = None,
        cheapest_kill_test: str | None = None,
        publish_threshold: float | None = None,
        add_obligations: list[dict[str, Any]] | None = None,
        update_obligations: list[dict[str, Any]] | None = None,
        supersede_obligation_ids: list[str] | None = None,
        add_edges: list[dict[str, Any]] | None = None,
        add_nml_walls: list[dict[str, Any]] | None = None,
        deactivate_wall_ids: list[str] | None = None,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Structurally revise an active/paused goal (update goal text/floor/kill-test, add/update/supersede obligations, add/relax NML walls) while preserving verified work and recording an exact diff."""
        add_obl_models: list[ObligationInput] = []
        for raw in (add_obligations or []):
            sat_raw = raw.get("satisfaction") or {}
            ev_raw = sat_raw.get("evidence")
            ev = EvidenceRequirement.model_validate(ev_raw) if ev_raw is not None else None
            sat = SatisfactionSpec(
                mode=sat_raw.get("mode", "evidence"),
                evidence=ev,
                verifier_id=sat_raw.get("verifier_id"),
                predicate=sat_raw.get("predicate") or {},
                description=sat_raw.get("description", raw.get("title", "satisfaction")),
            )
            add_obl_models.append(
                ObligationInput(
                    ref=raw["ref"],
                    kind=raw.get("kind", "leaf"),
                    title=raw["title"],
                    satisfaction=sat,
                    falsification_condition=raw["falsification_condition"],
                    criticality=raw.get("criticality", "standard"),
                    rationale=raw.get("rationale", ""),
                )
            )
        inp = GoalReviseInput(
            goal_id=goal_id,
            reason=reason,
            title=title,
            goal_text=goal_text,
            binding_constraint=binding_constraint,
            minimal_floor=minimal_floor,
            cheapest_kill_test=cheapest_kill_test,
            publish_threshold=publish_threshold,
            add_obligations=add_obl_models,
            update_obligations=[ObligationUpdateInput.model_validate(u) for u in (update_obligations or [])],
            supersede_obligation_ids=list(supersede_obligation_ids or []),
            add_edges=[ObligationEdgeInput.model_validate(e) for e in (add_edges or [])],
            add_nml_walls=[NMLWallInput.model_validate(w) for w in (add_nml_walls or [])],
            deactivate_wall_ids=list(deactivate_wall_ids or []),
            actor=actor,
        )
        return runtime.plr.revise_goal(inp)

    @mcp.tool()
    def plr_nml_add(
        project_id: str,
        thread_id: str,
        statement: str,
        severity: str = "hard",
        match_tokens: list[str] | None = None,
        goal_id: str | None = None,
        provenance: str = "agent",
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Add a hard or soft NML exclusion wall. Hard walls immediately demote conflicting active branches to LFL."""
        return runtime.plr.add_nml_wall(
            project_id=project_id,
            thread_id=thread_id,
            goal_id=goal_id,
            wall=NMLWallInput(
                severity=severity,
                statement=statement,
                match_tokens=match_tokens or [],
                provenance=provenance,
            ),
            actor=actor,
        )

    @mcp.tool()
    def plr_branch_step(
        goal_id: str,
        operator: str,
        hypothesis: str,
        rationale: str = "",
        obligation_id: str | None = None,
        parent_branch_id: str | None = None,
        scores: dict[str, float] | None = None,
        explicit_nml_violations: list[str] | None = None,
        mark_dead_end: bool = False,
        dead_end_reason: str | None = None,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Create/fork/score a typed derivation branch with Hard NML pre-filtering, S_b scoring, dominance pruning & LFL dead-end retention. Include `rationale` explaining WHY this hypothesis was chosen."""
        inp = BranchStepInput(
            goal_id=goal_id,
            obligation_id=obligation_id,
            parent_branch_id=parent_branch_id,
            operator=operator,
            hypothesis=hypothesis,
            rationale=rationale,
            scores=BranchScoreComponents.model_validate(scores or {}),
            explicit_nml_violations=explicit_nml_violations or [],
            mark_dead_end=mark_dead_end,
            dead_end_reason=dead_end_reason,
            actor=actor,
        )
        return runtime.plr.step_branch(inp)

    @mcp.tool()
    def plr_witness_submit(
        goal_id: str,
        obligation_id: str,
        witness_kind: str,
        verdict: str,
        confidence: float,
        confidence_basis: str,
        independence_group: str,
        source_artifact_id: str,
        payload: dict[str, Any],
        branch_id: str | None = None,
        actor: str = "verifier",
    ) -> dict[str, Any]:
        """Submit non-vacuous typed witness evidence. Enforces 0.50 single-sample cap, tri-state verdicts & deterministic override."""
        inp = WitnessSubmitInput(
            goal_id=goal_id,
            obligation_id=obligation_id,
            branch_id=branch_id,
            witness_kind=witness_kind,
            verdict=verdict,
            confidence=confidence,
            confidence_basis=confidence_basis,
            independence_group=independence_group,
            source_artifact_id=source_artifact_id,
            payload=payload,
            actor=actor,
        )
        return runtime.plr.submit_witness(inp)

    @mcp.tool()
    def plr_repair_obligation(
        goal_id: str,
        obligation_id: str,
        reason: str,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Obligation-local repair: resets ONLY the failed obligation and its dependents while preserving discharged siblings."""
        return runtime.plr.repair_obligation(
            goal_id=goal_id,
            obligation_id=obligation_id,
            reason=reason,
            actor=actor,
        )

    @mcp.tool()
    def plr_goal_close(
        goal_id: str,
        scope_statement: str = "",
        what_breaks_it: str = "",
        next_intervention: str = "",
        next_observable_result: str = "",
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Evaluate the Publish Gate (theta=0.80, NML=0, positive evidence) into one of 4 honest closure outcomes."""
        return runtime.plr.close_goal(
            goal_id,
            scope_statement=scope_statement,
            what_breaks_it=what_breaks_it,
            next_intervention=next_intervention,
            next_observable_result=next_observable_result,
            actor=actor,
        )

    @mcp.tool()
    def plr_coherence_reset(
        project_id: str,
        thread_id: str,
        claims: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        goal_id: str | None = None,
        similarity_threshold: float = 0.15,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Run Coherence Anchor (Boring Sentence Seed + Geodesic Propagation + 4 Tests) and demote ungrounded claims."""
        claim_objs = [
            AnchorClaim(
                id=c["id"],
                text=c["text"],
                grounding_tier=c["grounding_tier"],
                domain=c.get("domain", "general"),
                constraint_tags=frozenset(c.get("constraint_tags") or []),
                structural_tokens=frozenset(c.get("structural_tokens") or []),
                formal_text=c.get("formal_text", ""),
                trivial=bool(c.get("trivial", False)),
                explanatory_basis=c.get("explanatory_basis", "structural"),
            )
            for c in claims
        ]
        edge_objs = [
            AnchorEdge(from_id=e["from_id"], to_id=e["to_id"], kind=e.get("kind", "semantic"))
            for e in edges
        ]
        res = run_coherence_anchor(claim_objs, edge_objs, similarity_threshold=similarity_threshold, force=True)
        with runtime.store.transaction() as conn:
            runtime.store.append_event(
                conn,
                project_id=project_id,
                thread_id=thread_id,
                goal_id=goal_id,
                event_type="coherence_anchor_reset",
                actor=actor,
                payload={
                    "seed_id": res.seed_id,
                    "grounded_ids": res.grounded_ids,
                    "demoted_ids": res.demoted_ids,
                    "rejection_rate": res.rejection_rate,
                },
            )
        return {
            "anchor_needed": res.anchor_needed,
            "seed_id": res.seed_id,
            "seed_text": res.seed_text,
            "grounded_ids": res.grounded_ids,
            "demoted_ids": res.demoted_ids,
            "rejection_rate": res.rejection_rate,
            "steps": [
                {"iteration": s.iteration, "candidate_id": s.candidate_id, "accepted": s.accepted, "reason": s.reason}
                for s in res.steps
            ],
        }

    @mcp.tool()
    def portal_check(
        project_id: str,
        thread_id: str,
        endpoint_a: dict[str, Any],
        endpoint_b: dict[str, Any],
        relation_kind: str,
        direction: str = "bidirectional",
        shared_middle: dict[str, Any] | None = None,
        element_map: dict[str, str] | None = None,
        relation_map: dict[str, str] | None = None,
        constructed_incidence: dict[str, int] | None = None,
        explanatory_basis: str = "structural",
        novel_prediction: str = "",
        informal_grounding: str = "",
        formal_expression: str = "",
        supports: list[dict[str, Any]] | None = None,
        fiber_embeddings: list[list[float]] | None = None,
        endpoint_rank_max: int | None = None,
        goal_id: str | None = None,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Qualify a cross-domain Portal via 4 Coherence Tests, Parity Gate, incidence check, bipartite n_ind, SVD I_RE & H(n)."""
        def _parse_ep(raw: dict[str, Any]) -> EndpointSpec:
            rels = [StructuredRelation.model_validate(r) for r in (raw.get("relations") or [])]
            return EndpointSpec(
                name=raw["name"],
                domain=raw["domain"],
                elements=raw["elements"],
                relations=rels,
                constraint_tags=raw.get("constraint_tags") or [],
                scope=raw["scope"],
                origin=raw.get("origin", "derived_with_evidence"),
                incidence=raw.get("incidence") or {},
            )

        inp = PortalCheckInput(
            project_id=project_id,
            thread_id=thread_id,
            goal_id=goal_id,
            endpoint_a=_parse_ep(endpoint_a),
            endpoint_b=_parse_ep(endpoint_b),
            shared_middle=shared_middle or {},
            relation_kind=relation_kind,
            direction=direction,
            element_map=element_map or {},
            relation_map=relation_map or {},
            constructed_incidence=constructed_incidence or {},
            explanatory_basis=explanatory_basis,
            novel_prediction=novel_prediction,
            informal_grounding=informal_grounding,
            formal_expression=formal_expression,
            supports=[PortalSupportInput.model_validate(s) for s in (supports or [])],
            fiber_embeddings=fiber_embeddings,
            endpoint_rank_max=endpoint_rank_max,
            actor=actor,
        )
        return runtime.portals.check_and_record(inp)

    @mcp.tool()
    def portal_transport(
        portal_id: str,
        claim_id: str,
        claim_statement: str,
        required_element_ids: list[str] | None = None,
        required_relation_ids: list[str] | None = None,
        requested_direction: str = "a_to_b",
        current_endpoint_a: dict[str, Any] | None = None,
        current_endpoint_b: dict[str, Any] | None = None,
        thread_id: str = "system",
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Transport a scoped claim across a confirmed/strong Portal; checks staleness & dependencies; always requires target revalidation."""
        ep_a = EndpointSpec.model_validate(current_endpoint_a) if current_endpoint_a else None
        ep_b = EndpointSpec.model_validate(current_endpoint_b) if current_endpoint_b else None
        inp = PortalTransportInput(
            portal_id=portal_id,
            claim_id=claim_id,
            claim_statement=claim_statement,
            required_element_ids=required_element_ids or [],
            required_relation_ids=required_relation_ids or [],
            requested_direction=requested_direction,
            current_endpoint_a=ep_a,
            current_endpoint_b=ep_b,
            actor=actor,
        )
        return runtime.portals.transport_claim(inp, thread_id=thread_id)

    @mcp.tool()
    def memory_recall(
        query: str,
        include_scopes: list[str] | None = None,
        user_id: str | None = None,
        project_id: str | None = None,
        thread_id: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Hybrid scoped recall (FTS5 + cosine vectors) strictly excluding tombstoned/purged items."""
        return runtime.memory.recall(
            query=query,
            include_scopes=include_scopes,
            user_id=user_id,
            project_id=project_id,
            thread_id=thread_id,
            limit=limit,
        )

    @mcp.tool()
    def memory_remember(
        scope: str,
        title: str,
        content_text: str,
        item_type: str = "fact",
        user_id: str | None = None,
        project_id: str | None = None,
        thread_id: str | None = None,
        source_ref: str = "agent",
        importance: float = 0.5,
        is_bookmark: bool = False,
        preservation_level: str | None = None,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Persist a strictly scoped memory or verbatim bookmark (never silently downgrades missing scope IDs)."""
        return runtime.memory.remember(
            scope=scope,
            title=title,
            content_text=content_text,
            item_type=item_type,
            user_id=user_id,
            project_id=project_id,
            thread_id=thread_id,
            source_ref=source_ref,
            importance=importance,
            is_bookmark=is_bookmark,
            preservation_level=preservation_level,
            actor=actor,
        )

    @mcp.tool()
    def memory_forget(memory_id: str, reason: str = "user_requested", actor: str = "operator") -> dict[str, Any]:
        """Soft-delete memory with a 30-day restore tombstone and audit record."""
        return runtime.memory.forget(memory_id, reason=reason, actor=actor)

    @mcp.tool()
    def memory_restore(memory_id: str, reason: str = "user_undo", actor: str = "operator") -> dict[str, Any]:
        """Restore a forgotten memory within its 30-day tombstone window and re-index it."""
        return runtime.memory.restore(memory_id, reason=reason, actor=actor)

    @mcp.tool()
    def working_set_write(
        scope: str,
        filename: str,
        entry: str,
        scope_id: str | None = None,
        mode: str = "append",
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Append or replace an inspectable Markdown Working Set file (MEMORY.md, DECISIONS.md, DEAD_ENDS.md, OPEN_LOOPS.md)."""
        res = runtime.working_set.write_entry(
            scope=scope,
            filename=filename,
            entry=entry,
            scope_id=scope_id,
            mode=mode,
        )
        with runtime.store.transaction() as conn:
            runtime.store.append_event(
                conn,
                project_id=scope_id if scope == "project" and scope_id else "global",
                thread_id=scope_id if scope == "thread" and scope_id else "global",
                event_type="working_set_updated",
                actor=actor,
                payload=res,
            )
        return res

    @mcp.tool()
    def kg_manage(
        action: str,
        project_id: str,
        thread_id: str = "system",
        from_entity: str = "",
        from_type: str = "concept",
        predicate: str = "",
        to_entity: str = "",
        to_type: str = "concept",
        source_text: str = "",
        source_excerpt: str = "",
        valid_time_start: str | None = None,
        valid_time_end: str | None = None,
        is_functional: bool = False,
        confidence: float = 0.85,
        entity_name: str = "",
        max_hops: int = 2,
        as_of: str | None = None,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Bi-temporal Knowledge Graph tool: action='upsert' (verbatim sha256 span required) or action='query' (bounded hops + as_of)."""
        if action == "upsert":
            return runtime.kg.upsert_fact(
                project_id=project_id,
                thread_id=thread_id,
                from_entity=from_entity,
                from_type=from_type,
                predicate=predicate,
                to_entity=to_entity,
                to_type=to_type,
                source_text=source_text,
                source_excerpt=source_excerpt,
                valid_time_start=valid_time_start,
                valid_time_end=valid_time_end,
                is_functional=is_functional,
                confidence=confidence,
                actor=actor,
            )
        if action == "query":
            return runtime.kg.query_neighborhood(
                project_id=project_id,
                entity_name=entity_name or from_entity,
                max_hops=max_hops,
                as_of=as_of,
            )
        raise ValueError(f"Unsupported kg_manage action: {action!r}; expected 'upsert' or 'query'")

    @mcp.tool()
    def claim_truth_check(
        source_code: str,
        language: str = "auto",
        filename: str = "",
    ) -> dict[str, Any]:
        """Run Claim-Truth verification across Python (AST), TypeScript/JS, Go, and Rust (catches silent catches, vacuous returns, skipped tests, and unchecked guarded SQL writes)."""
        return verify_code(source_code, language=language, filename=filename).to_dict()

    @mcp.tool()
    def plr_verify_command(
        goal_id: str,
        obligation_id: str,
        command: list[str],
        cwd: str | None = None,
        watch_paths: list[str] | None = None,
        branch_id: str | None = None,
        witness_kind: str = "deterministic_test",
        independence_group: str = "braind_verify_command",
        timeout_s: float = 60.0,
        actor: str = "braind_verifier",
    ) -> dict[str, Any]:
        """Execute a deterministic verification command inside `braind` (`shell=False`), capture git HEAD + file SHA-256 fingerprints, and mint an unforgeable `server_executed` witness."""
        return runtime.plr.verify_command(
            goal_id=goal_id,
            obligation_id=obligation_id,
            argv=command,
            cwd=cwd,
            watch_paths=watch_paths,
            branch_id=branch_id,
            witness_kind=witness_kind,
            independence_group=independence_group,
            timeout_s=timeout_s,
            actor=actor,
        )

    @mcp.tool()
    def plr_check_staleness(
        goal_id: str,
        actor: str = "staleness_guard",
    ) -> dict[str, Any]:
        """Check code fingerprints on verified witnesses and automatically downgrade discharged obligations whose watched files changed on disk."""
        return runtime.plr.check_code_staleness(goal_id, actor=actor)

    @mcp.tool()
    def plr_check_diff(
        project_id: str,
        repo_path: str | None = None,
        diff_text: str | None = None,
        staged: bool = False,
        base_ref: str | None = None,
        goal_id: str | None = None,
        run_claim_truth: bool = True,
        export_panel: bool = True,
        output_path: str | None = None,
        actor: str = "diff_guard",
    ) -> dict[str, Any]:
        """Scan a git diff against active project Hard NML walls + multi-language Claim-Truth checks and export an interactive Diff Guard HTML panel."""
        report = check_diff_against_project(
            runtime.store,
            project_id=project_id,
            repo_path=repo_path,
            diff_text=diff_text,
            staged=staged,
            base_ref=base_ref,
            goal_id=goal_id,
            run_claim_truth=run_claim_truth,
            actor=actor,
        )
        if export_panel:
            target = Path(output_path) if output_path else (DEFAULT_HOME / "visuals" / f"{project_id}_diff_guard.html")
            html_file = export_diff_guard_panel(report, target)
            report["html_path"] = str(html_file)
        return report

    @mcp.tool()
    def memory_dream_review(
        action: str = "list",
        project_id: str | None = None,
        proposal_id: str | None = None,
        status: str | None = None,
        export_panel: bool = True,
        output_path: str | None = None,
        actor: str = "operator",
    ) -> dict[str, Any]:
        """Idle Dreaming review cockpit: `action` in ('list', 'scan', 'approve', 'reject'). Never auto-mutates canonical memory unless explicitly approved; exports an interactive HTML review panel."""
        act = (action or "list").strip().lower()
        last_action: dict[str, Any] | None = None
        if act == "scan":
            if not project_id:
                raise ValueError("action='scan' requires project_id")
            last_action = runtime.dreaming.run_scan(project_id=project_id, actor=actor)
        elif act in ("approve", "reject"):
            if not proposal_id:
                raise ValueError(f"action={act!r} requires proposal_id")
            last_action = runtime.dreaming.review_proposal(
                proposal_id,
                approve=(act == "approve"),
                actor=actor,
            )
        elif act != "list":
            raise ValueError(f"Unknown memory_dream_review action: {action!r}; expected 'list', 'scan', 'approve', or 'reject'")

        board = runtime.dreaming.get_dream_board(project_id=project_id)
        if status and act == "list":
            board["filtered_proposals"] = runtime.dreaming.list_proposals(project_id=project_id, status=status)
        out: dict[str, Any] = {"action": act, "result": last_action, "board": board}
        if export_panel:
            slug = project_id or "all"
            target = Path(output_path) if output_path else (DEFAULT_HOME / "visuals" / f"{slug}_dream_review.html")
            html_file = export_dream_panel(board, target, last_action=last_action)
            out["html_path"] = str(html_file)
        return out

    @mcp.tool()
    def brain_export(
        project_id: str,
        goal_id: str | None = None,
        fmt: str = "markdown",
        output_path: str | None = None,
        export_panel: bool = True,
        actor: str = "operator",
    ) -> dict[str, Any]:
        """Export a portable SHA-256-verified project bundle + PR Audit Markdown summary + interactive PR Audit HTML panel."""
        bundle = export_project_bundle(
            runtime.store,
            project_id=project_id,
            goal_id=goal_id,
            actor=actor,
        )
        markdown = render_pr_audit_markdown(bundle)
        out: dict[str, Any] = {
            "project_id": project_id,
            "goal_id": goal_id,
            "bundle_sha256": bundle["bundle_sha256"],
            "counts": bundle["counts"],
            "markdown": markdown,
        }
        if (fmt or "").strip().lower() == "json":
            out["bundle"] = bundle
        if export_panel:
            target = Path(output_path) if output_path else (DEFAULT_HOME / "visuals" / f"{project_id}_pr_audit.html")
            html_file = export_audit_panel(bundle, target)
            out["html_path"] = str(html_file)
        return out

    @mcp.tool()
    def brain_diagnostics(
        run_mcp_probe: bool = False,
        export_panel: bool = True,
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Inspect MCP host wiring, active offline semantic embedding backend, and SQLite store health, plus export an interactive Diagnostics HTML panel."""
        braind_bin = resolve_braind_binary()
        diag: dict[str, Any] = {
            "braind_bin": braind_bin,
            "hosts": inspect_host_configs(expected_command=braind_bin),
            "embeddings": runtime.memory.embedder.diagnostics(),
            "db": runtime.store.summary_counts(),
            "mcp_probe": probe_mcp_stdio(braind_bin) if run_mcp_probe else None,
        }
        if export_panel:
            target = Path(output_path) if output_path else (DEFAULT_HOME / "visuals" / "diagnostics.html")
            html_file = export_diagnostics_panel(diag, target)
            diag["html_path"] = str(html_file)
        return diag

    @mcp.tool()
    def plr_render_tree(
        project_id: str | None = None,
        goal_id: str | None = None,
        view: str = "tree",
        actor: str = "",
        output_path: str | None = None,
        include_html: bool = False,
    ) -> dict[str, Any]:
        """Render interactive LATTICE-BRAIN visuals from live SQLite + Working Set + MCL state.

        `view`:
        - `'tree'` (default): full 4-column Reasoning Tree-Grid + Timeline Scrubber with hypothesis rationales.
        - `'current'`: focused Live Frontier HUD (open obligations, MCL steering, PML candidates, guarding walls/LFL) + switchable Memory Snapshot tab.
        - `'memory'`: Current Memory Snapshot (Working Set, Scoped Memories, Bookmarks, Bi-Temporal KG facts, Pending Dream Proposals).
        - `'takeover'`: compact Takeover Ingestion Card confirming inherited goal, walls, LFL dead ends, memory, MCL steering, and next step.
        - `'status'` (alias `'update'`): compact State Update Pulse Card showing what changed recently (`run_events`), latest verified wins, current open blocker, and MCL steering.
        - `'help'`: interactive Help & Command Reference box explaining LATTICE-BRAIN's architecture and every `/lattice-brain` command.
        - `'dream'`: interactive Idle Dreaming Review Cockpit panel (pending/approved/rejected proposals + evidence).
        - `'audit'`: interactive Epistemic PR Audit & Portability panel (obligations, unforgeable witnesses, Hard NML, copyable PR Markdown).
        - `'kickoff'` (alias `'goal'`): Goal Kickoff & Execution Plan Card confirming goal understanding, minimal floor, cheapest kill-test, ordered obligation plan, Hard NML walls, and inherited project context.
        - `'revise'`: Goal Revision Diff Card (same layout as `'kickoff'`) explicitly highlighting what is NEW, UPDATED, SUPERSEDED/RELAXED, and UNCHANGED after `plr_goal_revise`.
        - `'todo'`: interactive Project To-Do Board Card (shared user + agent backlog).
        - `'rules'`: interactive Master Rules Card showing standing directives enforced on every goal.
        - `'diagnostics'`: interactive Host MCP Wiring, Embedding Backend & Store Health panel.
        """
        mode = (view or "tree").strip().lower()
        if mode == "dream":
            return memory_dream_review(
                action="list",
                project_id=project_id,
                export_panel=True,
                output_path=output_path,
            )
        if mode == "audit":
            if not project_id:
                raise ValueError("view='audit' requires project_id")
            return brain_export(
                project_id=project_id,
                goal_id=goal_id,
                export_panel=True,
                output_path=output_path,
            )
        if mode == "diagnostics":
            return brain_diagnostics(
                run_mcp_probe=False,
                export_panel=True,
                output_path=output_path,
            )
        if mode in ("current", "frontier", "memory", "takeover", "kickoff", "goal", "revise", "todo", "rules", "status", "update", "help"):
            return export_current_snapshot(
                runtime.store,
                working_set=runtime.working_set,
                mcl=runtime.mcl,
                project_id=project_id,
                goal_id=goal_id,
                initial_tab="frontier" if mode == "current" else mode,
                actor=actor,
                output_path=output_path,
                include_html=include_html,
            )
        if mode != "tree":
            raise ValueError(
                f"Unknown view: {view!r}; expected 'tree', 'current', 'memory', 'takeover', 'kickoff', 'revise', 'todo', 'rules', 'status', 'help', 'dream', 'audit', or 'diagnostics'"
            )
        return export_reasoning_tree(
            runtime.store,
            project_id=project_id,
            goal_id=goal_id,
            output_path=output_path,
            include_html=include_html,
        )

    @mcp.tool()
    def project_todo(
        project_id: str,
        action: str = "list",
        title: str = "",
        todo_id: str = "",
        notes: str = "",
        priority: str = "normal",
        status: str | None = None,
        added_by: str = "user",
        goal_id: str | None = None,
        tags: list[str] | None = None,
        export_panel: bool = True,
        output_path: str | None = None,
        include_html: bool = False,
    ) -> dict[str, Any]:
        """Manage the persistent project To-Do List shared by the user and all agents (`action`: 'list', 'add', 'done', 'start', 'reopen', 'update', 'delete'). Exports an interactive HTML To-Do Board when `export_panel=True`."""
        act = (action or "list").strip().lower()
        last_action: dict[str, Any] | None = None
        if act == "add":
            item = runtime.todos.add_todo(
                project_id=project_id,
                title=title,
                notes=notes,
                priority=priority,
                added_by=added_by,
                goal_id=goal_id,
                tags=tags,
            )
            last_action = {"action": "add", "item": item, "message": f"Added ({item['priority']}, by {item['added_by']}): {item['title']}"}
        elif act == "done":
            item = runtime.todos.update_todo(todo_id or title, project_id=project_id, status="done")
            last_action = {"action": "done", "item": item, "message": f"Completed: {item['title']}"}
        elif act in ("start", "in_progress"):
            item = runtime.todos.update_todo(todo_id or title, project_id=project_id, status="in_progress")
            last_action = {"action": "start", "item": item, "message": f"Started: {item['title']}"}
        elif act == "reopen":
            item = runtime.todos.update_todo(todo_id or title, project_id=project_id, status="open")
            last_action = {"action": "reopen", "item": item, "message": f"Reopened: {item['title']}"}
        elif act == "update":
            item = runtime.todos.update_todo(
                todo_id or title,
                project_id=project_id,
                title=title or None,
                notes=notes if notes else None,
                status=status,
                priority=priority if priority else None,
                tags=tags,
            )
            last_action = {"action": "update", "item": item, "message": f"Updated: {item['title']}"}
        elif act in ("delete", "remove"):
            deleted = runtime.todos.delete_todo(todo_id or title, project_id=project_id)
            last_action = {"action": "delete", "item": deleted, "message": f"Removed: {deleted['title']}"}
        elif act != "list":
            raise ValueError(f"Unsupported project_todo action: {action!r}; expected 'list', 'add', 'done', 'start', 'reopen', 'update', or 'delete'")

        if export_panel:
            return export_todo_board(
                runtime.store,
                project_id=project_id,
                last_action=last_action,
                output_path=output_path,
                include_html=include_html,
            )
        board = runtime.todos.list_todos(project_id=project_id, include_done=True)
        return {**board, "last_action": last_action}

    @mcp.tool()
    def master_rules(
        action: str = "list",
        statement: str = "",
        rule_id: str = "",
        scope: str = "global",
        project_id: str | None = None,
        enforcement: str = "must",
        category: str = "general",
        added_by: str = "user",
        export_panel: bool = True,
        output_path: str | None = None,
        include_html: bool = False,
    ) -> dict[str, Any]:
        """Manage standing Master Rules that every agent must follow on every goal (`action`: 'list', 'add', 'remove', 'restore'). `rule_id` accepts an exact ID, `#number`, or matching phrase so users can remove rules conversationally via chat."""
        act = (action or "list").strip().lower()
        last_action: dict[str, Any] | None = None
        if act == "add":
            rule = runtime.rules.add_rule(
                statement=statement,
                scope=scope,
                project_id=project_id,
                enforcement=enforcement,
                category=category,
                added_by=added_by,
            )
            prefix = "Already active" if rule.get("duplicate") else f"Added {rule['enforcement'].upper()} rule ({rule['scope']})"
            last_action = {"action": "add", "rule": rule, "message": f"{prefix}: {rule['statement']}"}
        elif act in ("remove", "delete", "disable"):
            rem = runtime.rules.remove_rule(rule_id or statement, project_id=project_id)
            last_action = {"action": "remove", "rule": rem, "message": f"Removed rule ({rem['rule_id']}): {rem['statement']}"}
        elif act == "restore":
            rest = runtime.rules.restore_rule(rule_id or statement, project_id=project_id)
            last_action = {"action": "restore", "rule": rest, "message": f"Restored rule ({rest['rule_id']}): {rest['statement']}"}
        elif act != "list":
            raise ValueError(f"Unsupported master_rules action: {action!r}; expected 'list', 'add', 'remove', or 'restore'")

        if export_panel:
            return export_master_rules(
                runtime.store,
                project_id=project_id,
                last_action=last_action,
                output_path=output_path,
                include_html=include_html,
            )
        board = runtime.rules.list_rules(project_id=project_id, include_inactive=False)
        return {**board, "last_action": last_action}

    @mcp.tool()
    def mcl_reflect_and_steer(
        goal_id: str,
        branch_id: str | None = None,
        allowed_actions: list[str] | None = None,
        forbidden_actions: list[str] | None = None,
        require_replay_before_promote: bool = False,
        forbid_fork: bool = False,
        window_days: int = 30,
        record_event: bool = True,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Reflect on a goal's reasoning steps (PML/LFL, operators, NML walls, failure signatures, Policy Lattice) and emit concrete next-hypothesis steering guidance."""
        from braind.plr.mcl import BossControlEnvelope

        env = BossControlEnvelope(
            allowed_actions=allowed_actions or [],
            forbidden_actions=forbidden_actions or [],
            require_replay_before_promote=require_replay_before_promote,
            forbid_fork=forbid_fork,
        )
        return runtime.mcl.reflect_and_steer(
            goal_id,
            branch_id=branch_id,
            envelope=env,
            window_days=window_days,
            record_event=record_event,
            actor=actor,
        )

    @mcp.tool()
    def mcl_recommend_action(
        goal_id: str,
        branch_id: str | None = None,
        allowed_actions: list[str] | None = None,
        forbidden_actions: list[str] | None = None,
        require_replay_before_promote: bool = False,
        forbid_fork: bool = False,
        window_days: int = 30,
    ) -> dict[str, Any]:
        """Apply fail-closed MCL guards over the BOSS control envelope and rank legal meta-control actions using Policy Lattice telemetry."""
        from braind.plr.mcl import BossControlEnvelope

        env = BossControlEnvelope(
            allowed_actions=allowed_actions or [],
            forbidden_actions=forbidden_actions or [],
            require_replay_before_promote=require_replay_before_promote,
            forbid_fork=forbid_fork,
        )
        return runtime.mcl.recommend_action(
            goal_id,
            branch_id=branch_id,
            envelope=env,
            window_days=window_days,
        )

    @mcp.tool()
    def mcl_record_decision(
        goal_id: str,
        chosen_action: str,
        completeness_before: float,
        completeness_after: float,
        contradiction_before: int = 0,
        contradiction_after: int = 0,
        branch_id: str | None = None,
        branch_stopped_after: bool = False,
        promotion_succeeded: bool = False,
        checkpoint_created: bool = False,
        replay_verified_after: bool = False,
        outcome_label: str = "neutral",
        metadata: dict[str, Any] | None = None,
        actor: str = "agent",
    ) -> dict[str, Any]:
        """Record an MCL meta-control decision outcome into `mcl_telemetry` so the Policy Lattice learns over time."""
        return runtime.mcl.record_decision(
            goal_id=goal_id,
            branch_id=branch_id,
            chosen_action=chosen_action,
            completeness_before=completeness_before,
            completeness_after=completeness_after,
            contradiction_before=contradiction_before,
            contradiction_after=contradiction_after,
            branch_stopped_after=branch_stopped_after,
            promotion_succeeded=promotion_succeeded,
            checkpoint_created=checkpoint_created,
            replay_verified_after=replay_verified_after,
            outcome_label=outcome_label,
            metadata=metadata,
            actor=actor,
        )

    @mcp.tool()
    def mcl_failure_observations(goal_id: str, limit: int = 100) -> dict[str, Any]:
        """Read-only, bounded, goal-scoped grouping of recurring failure signatures (LFL dead ends, falsified witnesses, NML/crisis events) without exporting raw rejected text."""
        return runtime.mcl.failure_observations(goal_id, limit=limit)

    return mcp
