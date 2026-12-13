"""First safe tools: deterministic UART math and read-only EDA status."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from comm_board_agent.eda.cli_adapter import EdaCliAdapter
from comm_board_agent.integrations.lcsc_mcp import LcscMcpClient
from comm_board_agent.requirements.models import RequirementAnalysisProposal, UsbUartPatch
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.tools.registry import ToolDefinition, ToolRegistry


class UartFrameInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baud_rate: int = Field(ge=1, le=10_000_000, description="UART baud rate in bits per second")
    data_bits: int = Field(ge=5, le=9)
    parity: str = Field(pattern="^(none|even|odd)$")
    stop_bits: float = Field(description="1, 1.5 or 2 stop bits")
    frames: int = Field(ge=1, le=1_000_000)


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequirementStateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class RequirementPrecheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision_id: str = Field(min_length=1)


class ComponentReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    designator: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,31}$", description="Schematic reference designator, e.g. U23")


class ProductSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keyword: str = Field(min_length=2, max_length=52, description="Exact part model or LCSC C-code to search")
    spot_only: bool = Field(default=False, description="Show only in-stock self-operated products")


class ProductCodeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_code: str = Field(pattern=r"^C[0-9]{1,12}$", description="LCSC product code from a real search result")


def calculate_uart_frame(data: UartFrameInput) -> dict[str, Any]:
    if data.stop_bits not in (1, 1.5, 2):
        return {"ok": False, "error": "invalid_stop_bits", "message": "stop_bits must be 1, 1.5 or 2"}
    bits = Decimal(1 + data.data_bits + (data.parity != "none")) + Decimal(str(data.stop_bits))
    seconds = bits * data.frames / data.baud_rate
    return {
        "ok": True,
        "baud_rate": data.baud_rate,
        "bits_per_frame": float(bits),
        "frames": data.frames,
        "duration_seconds": float(seconds),
        "duration_milliseconds": float(seconds * 1000),
        "assumptions": "Ideal continuous UART frames; excludes USB latency, gaps and protocol overhead",
    }


def make_registry(eda: EdaCliAdapter, requirements: RequirementsService | None = None,
                  *, include_eda: bool = True,
                  lcsc_client: LcscMcpClient | None = None,
                  include_legacy_requirements: bool = False,
                  include_uart_math: bool = True) -> ToolRegistry:
    registry = ToolRegistry()
    if include_uart_math:
        registry.register(ToolDefinition(
            name="calculate_uart_frame",
            description="Calculate ideal UART frame transmission time from baud rate and framing",
            parameters=UartFrameInput,
            handler=calculate_uart_frame,
        ))
    if include_eda:
        registry.register(ToolDefinition(
            name="read_eda_environment",
            description="Read JLCEDA desktop CLI bridge, run mode and open session metadata; makes no edits",
            parameters=NoArguments,
            handler=lambda _args: eda.read_environment(),
        ))
        registry.register(ToolDefinition(
            name="read_eda_project_component",
            description="Read one real component by designator from the sole open JLCEDA schematic project; makes no edits",
            parameters=ComponentReadInput,
            handler=lambda args: eda.read_open_project_component(args.designator),
        ))
        registry.register(ToolDefinition(
            name="read_eda_connectivity",
            description="Read a compact schematic netlist and PCB component/net counts from the sole open JLCEDA project; makes no edits",
            parameters=NoArguments,
            handler=lambda _args: eda.read_open_project_connectivity(),
        ))
    if requirements is not None:
        registry.register(ToolDefinition(
            name="propose_requirement_analysis",
            description="Read state first and supply input_id/expected_revision. To revise an existing requirement, use operation=update with its current item_id and all supported item fields; preserve logical identity instead of adding both old and new requirements. Use add only for a new requirement. Explicit value/unit accepts JSON scalars or ordered one-dimensional scalar arrays; decimal measurements must be strings, never floats. Integer counts and booleans without a unit retain their types. mV/V normalize exactly to V, A/mA to mA, with program-added generic-unit-normalization version 1 clause explicit-electrical-units. Unknown units are retained without guessing. Decimal input and expanded output are limited to 10000 characters. Updating an item with an existing value or unit requires both value and unit explicitly; use null/null to clear them intentionally. Sources are mutually exclusive user_text or registered rule references; generic-clarification version 1 clause candidate-question is available for unverified question templates. Rules cannot replace current-input evidence. Model-proposed calculation references are rejected; deterministic prechecks create immutable calculation records when supported. criterion_patches may add/update sourced acceptance method, pass_condition and expected evidence linked to existing items. The program owns criterion status and bidirectional links; changing an item invalidates its old criteria until explicit revalidation. Only a conservative single metric/comparison/target syntax is recognized, not domain validity or hardware feasibility. question_suggestions may add sourced free-form candidate questions; their necessity is unverified and the program owns IDs, status and blocking. Only trusted local users can answer via answer-question; models cannot submit answers or close questions. assumption_suggestions supports add/update/reject/supersede for user-proposed design assumptions. An add/update/supersede statement must match a quoted span of the current user input after normal content normalization, with nonblank impact and risk; only affirmative design-boundary forms marked assume/assumption/design limit/design boundary or 假设/设计边界/设计上限/暂按/暂定/先按 are recognized. The surrounding raw clause must not be negated or a question, and cropped spans cannot omit that context. Other phrasing remains pending; model-engineered defaults or guesses are rejected. Existing assumptions keep stable IDs for update; supersede retires the old assumption and creates a new one. Reject requires a complete explicit user rejection phrase, such as 拒绝该假设 or reject this assumption; negated instructions and cropped sources cannot authorize rejection. The program owns requires_acknowledgement, status and acknowledgement fields and generates specific risk-disclosing questions. Models cannot accept assumptions. Only a trusted local answer-question action with answer_kind=adopt_recommendation, expected_revision, expected_question_digest and expected_assumption_digest can accept the exact displayed assumption. Plain free_text, ordinary confirmation and negative text cannot accept it; accepted assumptions remain assumptions, never measured facts. Changing content, sources, risk or impact requires fresh acceptance. domain_suggestions supports add/update/remove, scope_item_ids, and optional package_id/package_version together. The program binds a uniquely applicable installed package automatically. usb_uart with actual affirmative USB-to-TTL-UART function evidence can use usb-uart-minimum version 1; incidental UART/computer references, negated targets, other devices or model labels cannot authorize it. Explicit unavailable package/version requests fail rather than falling back. Existing-domain add merges scope but source-only add cannot consume a new parameter; update replaces domain evidence/scope and rechecks applicability. item_patches supports withdraw with item_id and current sources; removal/withdraw/downgrade requires an exact affirmative command naming its target, such as remove domain usb_uart or withdraw item <item_id>. Packaged add/update items carry package_id, requirement_key and impact_scope domain keys; active package/key must be unique. Updating an existing packaged item requires these fields explicitly. Available packages expose field types, units, required/conditional rules, evidence patterns and coverage limits in read_requirement_state. A user_stated label alone cannot satisfy a package field: its explicit value and role need actual user evidence; unsupported candidates are listed as unsubstantiated_field validation errors. Proposed/null/unknown values do not satisfy required information. Program-generated blocking key questions use real rule provenance; trusted free_text answers to those exact questions update only that key, with saved answer/question context, while ordinary candidate answers only record answers. Replaced or cancelled questions cannot restore missing values using an old answer. Package coverage includes only its declared function and boundaries; mixed/unclassified functions or unsupported environments remain uncovered. Deterministic package prechecks report failures or unknown inputs; local precheck results do not establish whole-project completeness or design approval. noncritical_unknown_patches add/update/remove key,impact,risk,follow_up_condition with sources; risk_note_patches add/remove text with sources. Annotation sources are audited. Critical/must fields cannot be moved into noncritical unknowns; a formerly noncritical key becoming critical must be removed from the unknown list in the same sourced proposal. Current-version record confirmation is a separate trusted local CLI preview/confirm operation, never a model tool. Manual completeness review is a separate trusted local CLI operation, never a model tool. Design readiness is computed from current record confirmation, generic checks, and full rules or trusted human completeness evidence; design work is not performed here. Ordinary content_change must cite the current input in every proposed object and change actual content; empty/redundant proposals are rejected. Use explicit no_change only with a specific reason, category and exact full current-input source. No-change is limited to verified continuation, simple greetings/thanks, or an exact duplicate processed at the current version. Other inputs remain pending.",
            parameters=RequirementAnalysisProposal,
            handler=requirements.propose_analysis,
            on_invalid_arguments=requirements.record_invalid_analysis_arguments,
        ))
        registry.register(ToolDefinition(
            name="read_requirement_state",
            description="Read immutable requirement inputs and generic intake state; no domain defaults or design approval",
            parameters=RequirementStateInput,
            handler=lambda args: requirements.read_requirement_state(args.project_id),
        ))
        registry.register(ToolDefinition(
            name="precheck_requirements",
            description="Read saved deterministic checks and calculations for the named current revision; no design approval",
            parameters=RequirementPrecheckInput,
            handler=lambda args: requirements.precheck_requirements(args.revision_id),
        ))
    if requirements is not None and include_legacy_requirements:
        registry.register(ToolDefinition(
            name="propose_usb_uart_requirements",
            description="Extract only explicitly stated USB-UART board requirements from the user's words. Values are proposals until the user confirms them. Omit unknown fields.",
            parameters=UsbUartPatch,
            handler=requirements.propose,
        ))
        registry.register(ToolDefinition(
            name="read_usb_uart_requirements",
            description="Read saved USB-UART requirements, unanswered questions and voltage conflicts",
            parameters=NoArguments,
            handler=lambda _args: {"ok": True, **requirements.show()},
        ))
    if lcsc_client is not None:
        registry.register(ToolDefinition(
            name="search_lcsc_components",
            description="Search official LCSC Agent MCP self-operated products. Match the exact model before selecting a result. Return only actual price tiers and stock fields; do not infer an unreturned quantity or 1-piece price.",
            parameters=ProductSearchInput,
            handler=lambda args: lcsc_client.search(args.keyword, spot_only=args.spot_only),
        ))
        registry.register(ToolDefinition(
            name="read_lcsc_component_detail",
            description="Read official LCSC Agent MCP details by a C-code returned from search. Check electrical values against the original datasheet before design.",
            parameters=ProductCodeInput,
            handler=lambda args: lcsc_client.detail(args.product_code),
        ))
        registry.register(ToolDefinition(
            name="read_lcsc_datasheet_info",
            description="Read official LCSC Agent MCP datasheet file metadata for a real C-code. File metadata alone does not verify electrical specifications.",
            parameters=ProductCodeInput,
            handler=lambda args: lcsc_client.datasheet_info(args.product_code),
        ))
    return registry
