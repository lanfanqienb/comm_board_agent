"""Trusted human completeness review contract and deterministic admission gates."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from comm_board_agent.requirements.models import SourceRef


REVIEW_TOPICS = (
    "goal_and_usage", "interfaces_and_external_objects", "power_and_load",
    "core_performance", "environment_and_safety", "acceptance_methods", "unknowns",
)


class ChecklistEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    topic: Literal[
        "goal_and_usage", "interfaces_and_external_objects", "power_and_load",
        "core_performance", "environment_and_safety", "acceptance_methods", "unknowns",
    ]
    applicability: Literal["applicable", "not_applicable"]
    findings: list[str] = Field(min_length=1)
    evidence: list[SourceRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def meaningful(self) -> "ChecklistEntry":
        if any(not text.strip() for text in self.findings):
            raise ValueError("Review findings and inapplicability reasons must be nonblank")
        if self.applicability == "applicable" and not self.evidence:
            raise ValueError("Applicable review topics need real evidence")
        return self


class ReviewFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    topic: Literal[
        "goal_and_usage", "interfaces_and_external_objects", "power_and_load",
        "core_performance", "environment_and_safety", "acceptance_methods", "unknowns",
    ]
    description: str = Field(min_length=1)
    blocking: bool


class ManualReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    reviewed_domains: list[str] = Field(min_length=1)
    checklist: list[ChecklistEntry] = Field(min_length=7, max_length=7)
    unresolved_findings: list[ReviewFinding]
    decision: Literal["approved", "needs_clarification", "rejected"]
    scope_limits: list[str]
    rationale: str = Field(min_length=1)

    @model_validator(mode="after")
    def complete(self) -> "ManualReviewRequest":
        if set(entry.topic for entry in self.checklist) != set(REVIEW_TOPICS):
            raise ValueError("Review must address each of the seven distinct topics exactly once")
        if any(not value.strip() for value in self.reviewed_domains + self.scope_limits):
            raise ValueError("Reviewed domains and scope limits must be nonblank")
        if len(set(self.reviewed_domains)) != len(self.reviewed_domains):
            raise ValueError("Reviewed domain keys must be unique")
        if not self.rationale.strip() or any(not finding.description.strip() for finding in self.unresolved_findings):
            raise ValueError("Review rationale and findings must be meaningful")
        return self
