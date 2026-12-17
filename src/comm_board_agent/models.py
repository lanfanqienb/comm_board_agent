"""跨模块共享的数据模型骨架。"""

from enum import StrEnum

from typing import Any, Literal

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
    mode: Literal["general", "requirements"] | None = None
    phase: str = "environment_verification"
    status: RunStatus = RunStatus.NEW
    pending_questions: list[str] = Field(default_factory=list)
    requirement_stage_status: str | None = None
    current_requirement_revision_id: str | None = None
    record_confirmed: bool = False
    completeness_status: str | None = None
    design_ready: bool = False
    conversation: list[dict[str, Any]] = Field(default_factory=list)
    response_id: str | None = None
    last_response_status: str | None = None
    model: str | None = None
    last_provider: Literal["codex", "api"] | None = None
    steps: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    final_text: str | None = None
    last_issue: dict[str, str] | None = None
    shown_question_ids: list[str] = Field(default_factory=list)

