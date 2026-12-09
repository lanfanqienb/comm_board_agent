"""跨模块共享的数据模型骨架。"""

from enum import StrEnum

from typing import Any

from pydantic import BaseModel, Field


class RunStatus(StrEnum):
    NEW = "new"
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    WAITING_HARDWARE = "waiting_hardware"
    SUSPENDED = "suspended"
    FAILED = "failed"
    COMPLETED = "completed"


class ProjectState(BaseModel):
    project_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    phase: str = "environment_verification"
    status: RunStatus = RunStatus.NEW
    pending_questions: list[str] = Field(default_factory=list)
    conversation: list[dict[str, Any]] = Field(default_factory=list)
    response_id: str | None = None
    last_response_status: str | None = None
    model: str | None = None
    steps: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    final_text: str | None = None

