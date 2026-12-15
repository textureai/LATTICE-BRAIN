"""Configuration models and loader for LATTICE (`braind`)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


DEFAULT_HOME = Path.home() / ".lattice"
LEGACY_HOME = Path.home() / ".lattice-brain"
DEFAULT_CONFIG_PATH = DEFAULT_HOME / "config.yaml"


def resolve_default_home() -> Path:
    """Prefer `~/.lattice`, seamlessly falling back to existing `~/.lattice-brain` data if present."""
    if (DEFAULT_HOME / "config.yaml").exists() or (DEFAULT_HOME / "brain.db").exists():
        return DEFAULT_HOME
    if (LEGACY_HOME / "config.yaml").exists() or (LEGACY_HOME / "brain.db").exists():
        return LEGACY_HOME
    return DEFAULT_HOME


class StorageConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    db_path: str = Field(default=str(DEFAULT_HOME / "brain.db"))
    working_set_root: str = Field(default=str(DEFAULT_HOME / "working-set"))

    def resolved_db_path(self) -> Path:
        return Path(self.db_path).expanduser().resolve()

    def resolved_working_set_root(self) -> Path:
        return Path(self.working_set_root).expanduser().resolve()


class EmbeddingsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["local_hash", "local_onnx", "ollama", "openai", "auto"] = "local_hash"
    model: str = "nomic-embed-text"
    onnx_model: str = "BAAI/bge-small-en-v1.5"
    base_url: str = "http://localhost:11434/v1"
    api_key_env: str = ""
    dim: int = Field(default=128, ge=16, le=4096)


class ProviderProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    family: str = "openai"
    api_format: Literal["openai", "anthropic"] = "openai"
    base_url: str
    api_key_env: str = ""
    default_model: str
    timeout_s: float = Field(default=60.0, gt=0.0)

    def resolve_api_key(self) -> str:
        if not self.api_key_env:
            return ""
        return os.environ.get(self.api_key_env, "")


class BossRoleBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str


class BossConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    require_cross_family_critic: bool = True
    max_repairs_per_obligation: int = Field(default=2, ge=0, le=10)
    roles: dict[str, BossRoleBinding] = Field(default_factory=dict)


class BrainConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    storage: StorageConfig = Field(default_factory=StorageConfig)
    embeddings: EmbeddingsConfig = Field(default_factory=EmbeddingsConfig)
    providers: dict[str, ProviderProfile] = Field(default_factory=dict)
    boss: BossConfig = Field(default_factory=BossConfig)


def load_config(path: str | Path | None = None) -> BrainConfig:
    """Load `BrainConfig` from YAML, falling back to safe local defaults if missing."""
    env_override = os.environ.get("LATTICE_CONFIG") or os.environ.get("LATTICE_BRAIN_CONFIG")
    active_home = resolve_default_home()
    target = Path(path or env_override or (active_home / "config.yaml")).expanduser()
    if not target.exists():
        cfg = BrainConfig(
            storage=StorageConfig(
                db_path=str(active_home / "brain.db"),
                working_set_root=str(active_home / "working-set"),
            )
        )
    else:
        raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"Config at {target} must be a YAML mapping")
        cfg = BrainConfig.model_validate(raw)

    db_env = os.environ.get("LATTICE_DB") or os.environ.get("LATTICE_BRAIN_DB")
    if db_env:
        cfg.storage.db_path = db_env
    ws_env = os.environ.get("LATTICE_WORKING_SET") or os.environ.get("LATTICE_BRAIN_WORKING_SET")
    if ws_env:
        cfg.storage.working_set_root = ws_env
    return cfg
