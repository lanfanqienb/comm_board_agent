"""Validated, provenance-aware inputs for the first USB-UART board."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from comm_board_agent.requirements.rules import normalize_measurement, reject_invalid_unicode, UNIT_RULE_SOURCE


class RequirementInput(BaseModel):
    """Immutable intake envelope, independent of analysis and run logs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_id: str = Field(min_length=1)
    project_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    task_id: str = Field(min_length=1)
    client_message_id: str = Field(min_length=1)
    raw_text: str = Field(min_length=1)
    received_at: str
    actor: Literal["user"] = "user"
    content_hash: str


class UserTextSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["user_text"]
    input_id: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(ge=1)
    quote: str = Field(min_length=1)


class RuleSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["rule"]
    rule_id: str = Field(min_length=1)
    rule_version: str = Field(min_length=1)
    clause: str = Field(min_length=1)


class CalculationSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["calculation"]
    calculation_id: str = Field(min_length=1)


SourceRef = Annotated[UserTextSource | RuleSource | CalculationSource, Field(discriminator="kind")]


class GoalProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    goal_text: str = Field(min_length=1)
    goal_source: list[SourceRef] = Field(min_length=1)


class DomainSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    domain_key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    sources: list[SourceRef] = Field(min_length=1)
    operation: Literal["add", "update", "remove"] = "add"
    scope_item_ids: list[str] = Field(default_factory=list)
    package_id: str | None = None
    package_version: str | None = None

    @model_validator(mode="after")
    def package_pair(self) -> "DomainSuggestion":
        if (self.package_id is None) != (self.package_version is None):
            raise ValueError("Package id and version must be supplied together")
        if self.operation == "remove" and (self.package_id is not None or self.scope_item_ids):
            raise ValueError("A removed domain cannot request a package or scope")
        return self


class RequirementItemProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operation: Literal["add"]
    content: str = Field(min_length=1)
    category: Literal["interface", "power", "performance", "environment", "mechanical", "verification", "other"]
    priority: Literal["must", "should", "optional"]
    status: Literal["user_stated", "proposed", "needs_clarification", "conflicted"]
    sources: list[SourceRef] = Field(min_length=1)
    verification_method: str = Field(min_length=1)
    value: str | int | bool | None | list[str | int | bool | None] = None
    unit: str | None = None
    package_id: str | None = None
    requirement_key: str | None = None
    impact_scope: list[str] = Field(default_factory=list)
    # An advisory link to a single prior optional question, never a trusted answer.
    addresses_question: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def exact_measurement(self) -> "RequirementItemProposal":
        if bool(self.package_id) != bool(self.requirement_key):
            raise ValueError("Package id and requirement key must be supplied together")
        value, unit, converted = normalize_measurement(self.value, self.unit)
        if self.package_id:
            from comm_board_agent.requirements.packages import DOMAIN_PACKAGES
            from comm_board_agent.requirements.domains import normalized_field_value
            packages = [p for p in DOMAIN_PACKAGES.values() if p.package_id == self.package_id]
            if len(packages) == 1 and self.requirement_key in packages[0].configuration["required_information_rules"]:
                value = normalized_field_value(packages[0].configuration["required_information_rules"][self.requirement_key], value)
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "unit", unit)
        if converted:
            rule = RuleSource.model_validate(dict(UNIT_RULE_SOURCE))
            if rule not in self.sources:
                self.sources.append(rule)
        return self


class RequirementItemUpdateProposal(RequirementItemProposal):
    """Replace supported business fields of an existing logical item."""

    operation: Literal["update"]
    item_id: str = Field(min_length=1)


class RequirementItemWithdrawProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operation: Literal["withdraw"]
    item_id: str = Field(min_length=1)
    sources: list[SourceRef] = Field(min_length=1)


RequirementItemPatch = Annotated[
    RequirementItemProposal | RequirementItemUpdateProposal | RequirementItemWithdrawProposal, Field(discriminator="operation")
]


class CandidateQuestionProposal(BaseModel):
    """Model suggestions carry evidence, never authority over workflow state."""

    model_config = ConfigDict(extra="forbid", strict=True)

    prompt: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    affected_item_ids: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(min_length=1)
    expected_value_type: str | None = Field(default=None, min_length=1)
    expected_unit: str | None = Field(default=None, min_length=1)
    impact: list[str] = Field(default_factory=list)


class DecisionHint(BaseModel):
    """Presentation only. A fact has no default a user could accidentally adopt."""
    model_config = ConfigDict(extra="forbid", strict=True)
    topic: str = Field(min_length=1, max_length=80)
    rank: int = Field(ge=1, le=99)
    role: Literal["choice", "fact", "engineering"]
    recommendation: str | None = Field(default=None, min_length=1, max_length=180)
    alternatives: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def check_labels(self):
        labels = [self.topic, *self.alternatives]
        if self.recommendation:
            labels.append(self.recommendation)
        if any(not v.strip() or len(v) > 180 or "\n" in v or "\r" in v for v in labels):
            raise ValueError("Use short, nonblank decision labels")
        if self.role != "choice" and self.recommendation:
            raise ValueError("Only a choice can carry a recommended answer")
        return self


class InterviewSuggestion(CandidateQuestionProposal):
    decision: DecisionHint | None = None


class CandidateQuestionSnapshot(CandidateQuestionProposal):
    """Program-owned persisted free-form question subset, with all C.3 fields."""

    question_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    requirement_key: None
    blocking: Literal[False]
    answer_mode: Literal["free_form"]
    options: list[Any] = Field(max_length=0)
    recommended_option_id: None
    status: Literal["open", "answered", "cancelled"]
    other_answer_allowed: Literal[True]
    allow_recommendation_adoption: Literal[False]
    recommendation_assumption_id: None


class GuidedQuestionSnapshot(CandidateQuestionSnapshot):
    decision: DecisionHint


class AssumptionQuestionSnapshot(CandidateQuestionProposal):
    """Only the program may grant adoption permission for a concrete assumption."""

    question_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    requirement_key: None
    blocking: Literal[True]
    answer_mode: Literal["free_form"]
    options: list[Any] = Field(max_length=0)
    recommended_option_id: None
    status: Literal["open", "answered", "cancelled"]
    other_answer_allowed: Literal[True]
    allow_recommendation_adoption: Literal[True]
    recommendation_assumption_id: str = Field(min_length=1)
    expected_value_type: Literal["assumption_acknowledgement"]
    expected_unit: None


class DomainQuestionSnapshot(CandidateQuestionProposal):
    """Program-owned missing-information question, tied to a package field."""

    question_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    requirement_key: str = Field(min_length=1)
    blocking: Literal[True]
    answer_mode: Literal["free_form"]
    options: list[Any] = Field(max_length=0)
    recommended_option_id: None
    status: Literal["open", "answered", "cancelled"]
    other_answer_allowed: Literal[True]
    allow_recommendation_adoption: Literal[False]
    recommendation_assumption_id: None


class PrecheckQuestionSnapshot(CandidateQuestionProposal):
    """Program question for a deterministic finding that needs a user choice."""

    question_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    requirement_key: None
    blocking: Literal[True]
    answer_mode: Literal["free_form"]
    options: list[Any] = Field(max_length=0)
    recommended_option_id: None
    status: Literal["open", "answered", "cancelled"]
    other_answer_allowed: Literal[True]
    allow_recommendation_adoption: Literal[False]
    recommendation_assumption_id: None
    expected_value_type: Literal["text"]
    expected_unit: None


class ClarificationAnswerSnapshot(BaseModel):
    """Only the trusted local answer operation creates these immutable facts."""

    model_config = ConfigDict(extra="forbid", strict=True)

    answer_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    question_id: str = Field(min_length=1)
    input_id: str = Field(min_length=1)
    source: UserTextSource
    answer_kind: Literal["free_text", "adopt_recommendation"]
    answered_at: str = Field(min_length=1)
    actor: Literal["user"]
    selected_option_id: None
    free_text: str | None
    adopted_assumption_id: str | None

    @model_validator(mode="after")
    def answer_fields(self) -> "ClarificationAnswerSnapshot":
        if self.answer_kind == "free_text":
            if not self.free_text or self.adopted_assumption_id is not None:
                raise ValueError("Free text answers require text and cannot adopt assumptions")
        elif self.free_text is not None or not self.adopted_assumption_id:
            raise ValueError("Adoption requires one concrete assumption, without a free-text answer value")
        return self


class AssumptionFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    statement: str = Field(min_length=1)
    sources: list[SourceRef] = Field(min_length=1)
    impact: list[str] = Field(min_length=1)
    risk: str = Field(min_length=1)


class AssumptionAddProposal(AssumptionFields):
    operation: Literal["add"]


class AssumptionUpdateProposal(AssumptionFields):
    operation: Literal["update", "supersede"]
    assumption_id: str = Field(min_length=1)


class AssumptionRejectProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operation: Literal["reject"]
    assumption_id: str = Field(min_length=1)
    sources: list[SourceRef] = Field(min_length=1)


AssumptionPatch = Annotated[AssumptionAddProposal | AssumptionUpdateProposal | AssumptionRejectProposal,
                            Field(discriminator="operation")]


class AssumptionSnapshot(AssumptionFields):
    assumption_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    requires_acknowledgement: Literal[True]
    status: Literal["active", "superseded", "rejected"]
    acknowledgement_answer_id: str | None
    acknowledgement_source: UserTextSource | None
    acknowledged_statement_digest: str | None


class CriterionFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    item_ids: list[str] = Field(min_length=1)
    method: str = Field(min_length=1)
    pass_condition: str = Field(description="Exactly one metric, comparator and target, e.g. 输入标称电压 = 5 V, 总输入电流 <= 500 mA, Type-C 接口检查 = true. Defining it does not assert a measured pass.")
    evidence_expected: str = Field(min_length=1)
    risk_note: str | None = None


class CriterionAddProposal(CriterionFields):
    operation: Literal["add"]
    sources: list[SourceRef] = Field(min_length=1)


class CriterionUpdateProposal(CriterionAddProposal):
    operation: Literal["update"]
    criterion_id: str = Field(min_length=1)


CriterionPatch = Annotated[CriterionAddProposal | CriterionUpdateProposal, Field(discriminator="operation")]


class AcceptanceCriterionSnapshot(CriterionFields):
    criterion_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    status: Literal["defined", "unverifiable"]


class NoncriticalUnknownFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: str = Field(min_length=1)
    impact: str = Field(min_length=1)
    risk: str = Field(min_length=1)
    follow_up_condition: str = Field(min_length=1)


class NoncriticalUnknownProposal(NoncriticalUnknownFields):
    operation: Literal["add", "update"]
    sources: list[SourceRef] = Field(min_length=1)


class NoncriticalUnknownRemove(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["remove"]
    key: str = Field(min_length=1)
    sources: list[SourceRef] = Field(min_length=1)


UnknownPatch = Annotated[NoncriticalUnknownProposal | NoncriticalUnknownRemove, Field(discriminator="operation")]


class RiskNotePatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["add", "remove"]
    text: str = Field(min_length=1)
    sources: list[SourceRef] = Field(min_length=1)


class CandidateAssumptionProposal(BaseModel):
    """Unadopted model suggestion; a quoted user span is context only."""

    model_config = ConfigDict(extra="forbid", strict=True)

    statement: str = Field(min_length=1, max_length=500)
    value: str = Field(min_length=1, max_length=64, description="Exact finite decimal string; never a float")
    unit: str = Field(min_length=1, max_length=32, description="Explicit short physical unit, such as mA")
    impact: list[str] = Field(min_length=1, max_length=12)
    risk: str = Field(min_length=1, max_length=500)
    context_sources: list[UserTextSource] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def numeric_candidate(self) -> "CandidateAssumptionProposal":
        if (not self.statement.strip() or not self.risk.strip() or not self.unit.strip()
                or any(not text.strip() or len(text) > 200 for text in self.impact)):
            raise ValueError("Candidate statement, unit, impact and risk must be substantive and bounded")
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9/%°_-]{0,31}", self.unit) is None:
            raise ValueError("Candidate unit must be a short explicit unit token")
        if re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", self.value) is None:
            raise ValueError("Candidate numeric value must be an exact decimal string")
        normalize_measurement(self.value, self.unit)
        return self


class RequirementAnalysisProposal(BaseModel):
    """Separate content changes from explicitly evidenced no-change decisions."""

    model_config = ConfigDict(extra="forbid", strict=True)

    processing_type: Literal["content_change", "no_change"] = "content_change"
    input_id: str = Field(min_length=1)
    expected_revision: str | None = Field(..., min_length=1)
    goal: GoalProposal | None = None
    domain_suggestions: list[DomainSuggestion] = Field(default_factory=list)
    item_patches: list[RequirementItemPatch] = Field(default_factory=list)
    question_suggestions: list[InterviewSuggestion] = Field(default_factory=list)
    criterion_patches: list[CriterionPatch] = Field(default_factory=list)
    assumption_suggestions: list[AssumptionPatch] = Field(default_factory=list)
    noncritical_unknown_patches: list[UnknownPatch] = Field(
        default_factory=list,
        description="For explicitly unconstrained noncritical dimensions such as size or cost; cite the user's original text and state impact, risk and follow-up condition. Do not turn an unknown into an active unscoped requirement. Input current budget is not a cost budget.")
    risk_note_patches: list[RiskNotePatch] = Field(default_factory=list)
    candidate_assumptions: list[CandidateAssumptionProposal] = Field(
        default_factory=list, max_length=12,
        description="Optional unadopted model suggestions, saved outside the requirement revision. Each exact decimal value and unit must appear consistently in statement. context_sources must quote the current user's original text as discussion context only, never evidence that the user asserted the suggested value. Supply a concrete impact and risk. A candidate cannot satisfy a required field, confirmation, or design admission and cannot be adopted by this tool.")
    no_change_category: Literal["continuation", "ordinary_chat", "duplicate_input"] | None = None
    no_change_reason: str | None = Field(default=None, min_length=1)
    no_change_sources: list[UserTextSource] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def valid_unicode(cls, value: Any) -> Any:
        return reject_invalid_unicode(value)

    @model_validator(mode="after")
    def separate_processing_types(self) -> "RequirementAnalysisProposal":
        if self.processing_type == "no_change":
            if self.goal is not None or any((self.domain_suggestions, self.item_patches,
                                             self.question_suggestions, self.assumption_suggestions, self.criterion_patches,
                                             self.noncritical_unknown_patches, self.risk_note_patches,
                                             self.candidate_assumptions)):
                raise ValueError("no_change cannot contain content changes or other suggestions")
            if self.no_change_category is None or not self.no_change_reason or not self.no_change_reason.strip():
                raise ValueError("no_change requires a category and a specific, nonblank reason")
            if not self.no_change_sources:
                raise ValueError("no_change requires the current input source")
        elif self.no_change_category is not None or self.no_change_reason is not None or self.no_change_sources:
            raise ValueError("No-change evidence is only allowed with processing_type=no_change")
        return self


class UsbUartPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    usb_connector: Literal["type_c", "micro_b"] | None = None
    board_power_source: Literal["usb"] | None = None
    uart_logic_voltage_v: Literal[3.3, 5.0] | None = None
    target_device_voltage_v: Literal[3.3, 5.0] | None = None
    target_power_from_usb: bool | None = None
    target_power_voltage_v: Literal[3.3, 5.0] | None = None
    target_power_current_ma: int | None = Field(default=None, ge=1, le=1000)
    target_device_description: str | None = Field(default=None, min_length=2, max_length=120)
    default_baud_rate: int | None = Field(default=None, ge=300, le=12_000_000)
    max_baud_rate: int | None = Field(default=None, ge=300, le=12_000_000)
    channel_count: int | None = Field(default=None, ge=1, le=8)
    uart_connector: str | None = Field(default=None, min_length=2, max_length=80)
    board_width_mm: float | None = Field(default=None, gt=0, le=300)
    board_height_mm: float | None = Field(default=None, gt=0, le=300)
    operating_system: str | None = Field(default=None, min_length=2, max_length=80)
    budget_cny: float | None = Field(default=None, gt=0, le=10000)

    @model_validator(mode="after")
    def require_a_value(self) -> "UsbUartPatch":
        if not self.model_dump(exclude_none=True):
            raise ValueError("At least one known requirement is required")
        return self


class RequirementEntry(BaseModel):
    value: Any
    status: Literal["proposed", "confirmed"]
    source: Literal["model", "user", "engineering"]


class UsbUartRequirements(BaseModel):
    project_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    revision: int = 0
    fields: dict[str, RequirementEntry] = Field(default_factory=dict)
    stale_artifacts: list[str] = Field(default_factory=list)


CORE_FIELDS = (
    "usb_connector", "board_power_source", "uart_logic_voltage_v", "target_power_from_usb",
    "default_baud_rate", "max_baud_rate", "channel_count",
)


def summarize_requirements(snapshot: UsbUartRequirements) -> dict[str, Any]:
    confirmed = {key: item.value for key, item in snapshot.fields.items() if item.status == "confirmed"}
    unanswered = [key for key in CORE_FIELDS if key not in confirmed]
    if confirmed.get("target_power_from_usb") is True:
        unanswered.extend(key for key in ("target_power_voltage_v", "target_power_current_ma") if key not in confirmed)
    conflicts: list[str] = []
    logic = confirmed.get("uart_logic_voltage_v")
    target = confirmed.get("target_device_voltage_v")
    if logic is not None and target is not None and logic != target:
        conflicts.append("UART logic voltage differs from target device voltage; confirm level shifting or revise the requirement")
    if confirmed.get("target_power_from_usb") is True and confirmed.get("target_power_current_ma", 0) > 500:
        conflicts.append("Requested target current exceeds 500 mA; USB power budget and negotiation need separate review")
    if (confirmed.get("default_baud_rate") is not None and confirmed.get("max_baud_rate") is not None
            and confirmed["default_baud_rate"] > confirmed["max_baud_rate"]):
        conflicts.append("Default baud rate exceeds requested maximum baud rate")
    return {
        "project_id": snapshot.project_id,
        "revision": snapshot.revision,
        "fields": {key: item.model_dump() for key, item in snapshot.fields.items()},
        "unanswered": unanswered,
        "conflicts": conflicts,
        "stale_artifacts": snapshot.stale_artifacts,
        "ready_for_design": not unanswered and not conflicts,
    }
