"""Unified in-process `BrainRuntime` wiring all `braind` engines over one `BrainStore`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from braind.config import BrainConfig, load_config
from braind.db.store import BrainStore
from braind.db.vectors import Embedder
from braind.memory.dreaming import IdleDreamingEngine
from braind.memory.kg import BiTemporalKG
from braind.memory.rules import MasterRulesStore
from braind.memory.store import MemoryStore
from braind.memory.todos import TodoStore
from braind.memory.working_set import WorkingSetManager, memory_application_instruction
from braind.plr.coherence_anchor import compact_context_layers
from braind.plr.engine import PLREngine
from braind.plr.mcl import MCLEngine
from braind.portals.engine import PortalEngine


class BrainRuntime:
    """Single composition root shared by MCP server, BOSS-Lite, CLI, and HTTP telemetry."""

    def __init__(self, config: BrainConfig | None = None) -> None:
        self.config = config or load_config()
        self.store = BrainStore(self.config.storage.resolved_db_path())
        self.embedder = Embedder(self.config.embeddings)
        self.plr = PLREngine(self.store)
        self.mcl = MCLEngine(self.store)
        self.portals = PortalEngine(self.store)
        self.working_set = WorkingSetManager(self.config.storage.resolved_working_set_root())
        self.memory = MemoryStore(self.store, embedder=self.embedder)
        self.kg = BiTemporalKG(self.store)
        self.dreaming = IdleDreamingEngine(self.store, self.memory)
        self.todos = TodoStore(self.store)
        self.rules = MasterRulesStore(self.store)

    @classmethod
    def for_paths(cls, db_path: str | Path, working_set_root: str | Path) -> "BrainRuntime":
        cfg = BrainConfig()
        cfg.storage.db_path = str(db_path)
        cfg.storage.working_set_root = str(working_set_root)
        return cls(cfg)

    def build_context_pack(
        self,
        *,
        project_id: str,
        thread_id: str,
        query: str = "",
        user_id: str | None = None,
        max_chars: int = 8000,
        formalism_active: bool = False,
    ) -> dict[str, Any]:
        """Assemble bounded, formalism-safe pre-turn context pack for any commercial or local agent.

        Hard floor (indestructible): active goal statement + open obligations + hard NML walls.
        Compaction drop order: Form -> Diag -> Inv -> Inf.
        """
        with self.store.readonly() as conn:
            active_goals = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT goal_id, thread_id, title, goal_text, binding_constraint, minimal_floor, cheapest_kill_test, status, closure_json
                    FROM goals
                    WHERE project_id = ? AND thread_id = ? AND status IN ('active', 'paused')
                    ORDER BY CASE WHEN status = 'active' THEN 0 ELSE 1 END, updated_at DESC LIMIT 3
                    """,
                    (project_id, thread_id),
                ).fetchall()
            ]
            # Cross-thread takeover fallback: if a new thread/provider takes over a project,
            # automatically surface the project's active or checkpoint-paused goals without requiring manual IDs.
            if not active_goals:
                active_goals = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT goal_id, thread_id, title, goal_text, binding_constraint, minimal_floor, cheapest_kill_test, status, closure_json
                        FROM goals
                        WHERE project_id = ? AND status IN ('active', 'paused')
                        ORDER BY CASE WHEN status = 'active' THEN 0 ELSE 1 END, updated_at DESC LIMIT 3
                        """,
                        (project_id,),
                    ).fetchall()
                ]
            hard_walls = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT wall_id, statement, severity FROM nml_walls
                    WHERE active = 1 AND project_id = ? AND severity = 'hard'
                    ORDER BY created_at ASC
                    """,
                    (project_id,),
                ).fetchall()
            ]
        # Auto-check code-change staleness across active goals BEFORE reading open obligations
        stale_downgrades: list[dict[str, Any]] = []
        for g in active_goals:
            s_rep = self.plr.check_code_staleness(g["goal_id"])
            if s_rep["downgraded_obligations"]:
                stale_downgrades.extend(s_rep["downgraded_obligations"])

        with self.store.readonly() as conn:
            open_obligations: list[dict[str, Any]] = []
            lfl_dead_ends: list[dict[str, Any]] = []
            for g in active_goals:
                open_obligations.extend(
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT obligation_id, title, status, proof_status, falsification_condition
                        FROM obligations
                        WHERE goal_id = ? AND status NOT IN ('discharged', 'superseded', 'waived')
                        """,
                        (g["goal_id"],),
                    ).fetchall()
                )
                lfl_dead_ends.extend(
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT branch_id, hypothesis, dead_end_reason
                        FROM branches
                        WHERE goal_id = ? AND manifold = 'lfl'
                        ORDER BY updated_at DESC LIMIT 10
                        """,
                        (g["goal_id"],),
                    ).fetchall()
                )

        active_rules = self.rules.list_rules(project_id=project_id, include_inactive=False)["rules"]

        # Build indestructible hard floor (Master Rules + Goal + Hard NML Walls)
        floor_lines = [f"# LATTICE-BRAIN Active Context (project={project_id}, thread={thread_id})"]
        if active_rules:
            floor_lines.append("## MASTER RULES (FOLLOW FOR EVERY GOAL)")
            for r in active_rules:
                floor_lines.append(
                    f"- [#{r['number']} {r['rule_id']}] ({r['enforcement'].upper()} / {r['scope']}) {r['statement']}"
                )
        if active_goals:
            floor_lines.append("## Active Goals")
            for g in active_goals:
                floor_lines.append(
                    f"- [{g['goal_id']}] (thread={g['thread_id']}, status={g['status']}) {g['title']} (constraint={g['binding_constraint']}, kill_test={g['cheapest_kill_test']})"
                )
                if g.get("closure_json"):
                    try:
                        cmeta = json.loads(g["closure_json"])
                        ni = cmeta.get("next_intervention") or {}
                        if isinstance(ni, dict) and ni.get("intervention"):
                            floor_lines.append(
                                f"  next_intervention: {ni['intervention']} | observable: {ni.get('observable_result', '')}"
                            )
                    except (ValueError, TypeError):
                        pass
        if hard_walls:
            floor_lines.append("## HARD NML WALLS (MUST NOT VIOLATE)")
            for w in hard_walls:
                floor_lines.append(f"- [{w['wall_id']}] {w['statement']}")
        if open_obligations:
            floor_lines.append("## Open Obligations")
            for o in open_obligations:
                floor_lines.append(
                    f"- [{o['obligation_id']}] ({o['status']}/{o['proof_status']}) {o['title']} | kill: {o['falsification_condition']}"
                )
        if stale_downgrades:
            floor_lines.append("## STALE OBLIGATIONS (CODE CHANGED — MUST RE-VERIFY)")
            for sd in stale_downgrades:
                floor_lines.append(
                    f"- [{sd['obligation_id']}] {sd['title']} -> {', '.join(sd['reasons'])}"
                )
        floor_text = "\n".join(floor_lines)

        # Inf layer: Working Set + Recalled Scoped Memories + §7 natural-use rules
        inf_lines: list[str] = []
        ws_project = self.working_set.read_scope_bundle("project", project_id)
        ws_global = self.working_set.read_scope_bundle("global")
        if ws_project or ws_global:
            inf_lines.append("### Working Set")
            for fn, body in ws_project.items():
                inf_lines.append(f"#### project/{fn}\n{body}")
            for fn, body in ws_global.items():
                inf_lines.append(f"#### global/{fn}\n{body}")

        open_todos = self.todos.list_todos(project_id=project_id, include_done=False, limit=15)["items"]
        if open_todos:
            inf_lines.append("### Project To-Do List (Shared User & Agent Backlog)")
            for td in open_todos:
                inf_lines.append(
                    f"- [{td['todo_id']}] ({td['status']}/{td['priority']}, by={td['added_by']}) {td['title']}"
                    + (f" — {td['notes']}" if td.get("notes") else "")
                )

        recalled = self.memory.recall(
            query=query,
            user_id=user_id,
            project_id=project_id,
            thread_id=thread_id,
            limit=8,
        )
        if recalled["items"]:
            inf_lines.append("### Recalled Memory")
            inf_lines.append(memory_application_instruction())
            for item in recalled["items"]:
                tag = "[BOOKMARK] " if item["is_bookmark"] else ""
                inf_lines.append(f"- {tag}({item['scope']}/{item['item_type']}) {item['title']}: {item['content_text']}")

        # Inv layer: LFL Dead Ends (negative-space memory) + MCL Reflection Steering
        inv_lines: list[str] = []
        if lfl_dead_ends:
            inv_lines.append("### LFL Dead Ends (Do Not Repeat)")
            for d in lfl_dead_ends:
                inv_lines.append(f"- [{d['branch_id']}] {d['hypothesis']} -> {d['dead_end_reason']}")

        mcl_guidance = ""
        if active_goals:
            primary_goal_id = active_goals[0]["goal_id"]
            steer = self.mcl.reflect_and_steer(primary_goal_id, record_event=False)
            mcl_guidance = steer["next_hypothesis_guidance"]
            inv_lines.append("### MCL Meta-Control Steering")
            inv_lines.append(f"- {mcl_guidance}")
            if steer["observed_patterns"]:
                for pat in steer["observed_patterns"][:3]:
                    inv_lines.append(f"- Observed: {pat}")

        # Diag layer: Active Portals (with [PROVISIONAL] prefix where required)
        active_portals = self.portals.list_active_portals(project_id)
        diag_lines: list[str] = []
        if active_portals:
            diag_lines.append("### Active Portals")
            for p in active_portals:
                diag_lines.append(
                    f"- [{p['portal_id']}] {p['label']} ({p['relation_kind']}, status={p['portal_status']}, n_ind={p['n_independent']}, H={p['hardness']})"
                )

        compacted = compact_context_layers(
            floor_text,
            {
                "inf": "\n".join(inf_lines),
                "inv": "\n".join(inv_lines),
                "diag": "\n".join(diag_lines),
                "form": "",
            },
            max_chars=max_chars,
            formalism_active=formalism_active,
        )

        return {
            "project_id": project_id,
            "thread_id": thread_id,
            "active_goal_ids": [g["goal_id"] for g in active_goals],
            "hard_nml_count": len(hard_walls),
            "open_obligation_count": len(open_obligations),
            "lfl_dead_end_count": len(lfl_dead_ends),
            "recalled_memory_count": len(recalled["items"]),
            "open_todo_count": len(open_todos),
            "master_rule_count": len(active_rules),
            "active_portal_count": len(active_portals),
            "stale_obligations_downgraded": stale_downgrades,
            "mcl_guidance": mcl_guidance,
            "scope_mix": recalled["scope_mix"],
            **compacted,
        }
