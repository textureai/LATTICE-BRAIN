"""BOSS-Lite multi-model controller and transport-blind provider adapters."""

from .controller import BossController, BossError, BossRoleResult, TaskEnvelope, WorkerRunner
from .providers import (
    AnthropicCompatProvider,
    ModelMessage,
    ModelProvider,
    ModelResponse,
    OpenAICompatProvider,
    build_provider_from_profile,
)

__all__ = [
    "AnthropicCompatProvider",
    "BossController",
    "BossError",
    "BossRoleResult",
    "ModelMessage",
    "ModelProvider",
    "ModelResponse",
    "OpenAICompatProvider",
    "TaskEnvelope",
    "WorkerRunner",
    "build_provider_from_profile",
]
