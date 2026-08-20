from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class RepairLoopConfig:
    max_rounds: int
    actor_candidates_enabled: bool
    num_actor_candidates: int
    planner_fallback_enabled: bool
    planner_fallback_priority: List[str]
    planner_fallback_unknown_as_other: bool
    planner_fallback_emit_stub: bool
    planner_fallback_scope: str

    @classmethod
    def from_mapping(cls, config: Optional[Dict[str, Any]]) -> "RepairLoopConfig":
        cfg = config if isinstance(config, dict) else {}

        max_rounds = int(cfg.get("max_rounds", 3))

        actor_cfg = cfg.get("actor", {}) if isinstance(cfg, dict) else {}
        actor_candidates_enabled = bool(actor_cfg.get("enabled", False))
        num_actor_candidates = int(actor_cfg.get("num_candidates", 1))
        if num_actor_candidates < 1:
            num_actor_candidates = 1

        planner_fallback_cfg = cfg.get("planner_fallback", {}) if isinstance(cfg, dict) else {}
        planner_fallback_enabled = bool(planner_fallback_cfg.get("enabled", False))
        planner_fallback_priority = planner_fallback_cfg.get("priority", []) or []
        planner_fallback_unknown_as_other = bool(planner_fallback_cfg.get("unknown_as_other", True))
        planner_fallback_emit_stub = bool(planner_fallback_cfg.get("emit_stub_planner", True))
        planner_fallback_scope = str(planner_fallback_cfg.get("scope", "function"))

        return cls(
            max_rounds=max_rounds,
            actor_candidates_enabled=actor_candidates_enabled,
            num_actor_candidates=num_actor_candidates,
            planner_fallback_enabled=planner_fallback_enabled,
            planner_fallback_priority=planner_fallback_priority,
            planner_fallback_unknown_as_other=planner_fallback_unknown_as_other,
            planner_fallback_emit_stub=planner_fallback_emit_stub,
            planner_fallback_scope=planner_fallback_scope,
        )
