"""Requirement proposals, explicit confirmation and change impact."""

from __future__ import annotations

from typing import Any

from comm_board_agent.requirements.models import (
    RequirementEntry, UsbUartPatch, UsbUartRequirements, summarize_requirements,
)
from comm_board_agent.state.store import ProjectStore


class RequirementsService:
    def __init__(self, store: ProjectStore, project_id: str) -> None:
        self.store = store
        self.project_id = project_id

    def show(self) -> dict[str, Any]:
        return summarize_requirements(self.store.load_requirements(self.project_id))

    def propose(self, patch: UsbUartPatch, *, source: str = "model") -> dict[str, Any]:
        if source not in {"model", "engineering"}:
            raise ValueError("Proposal source must be model or engineering")
        snapshot = self.store.load_requirements(self.project_id)
        values = patch.model_dump(exclude_none=True)
        clashes = [key for key, value in values.items()
                   if key in snapshot.fields and snapshot.fields[key].status == "confirmed"
                   and snapshot.fields[key].value != value]
        if clashes:
            return {"ok": False, "error": "confirmed_requirement_conflict", "fields": clashes,
                    "message": "A user-confirmed value cannot be replaced by a model proposal"}
        changed = []
        replaced = []
        for key, value in values.items():
            previous = snapshot.fields.get(key)
            if (previous is None or previous.value != value or
                    (previous.status != "confirmed" and previous.source != source)):
                snapshot.fields[key] = RequirementEntry(value=value, status="proposed", source=source)
                changed.append(key)
                if previous is not None and previous.value != value:
                    replaced.append(key)
        if changed:
            snapshot.revision += 1
            if replaced:
                snapshot.stale_artifacts = sorted(set(snapshot.stale_artifacts) | {"candidate_selection", "schematic", "pcb", "tests"})
            self.store.save_requirements(snapshot, "proposal", {"changed_fields": changed, "replaced_fields": replaced})
        return {"ok": True, **summarize_requirements(snapshot)}

    def confirm(self, field: str, value: Any | None = None) -> dict[str, Any]:
        if field not in UsbUartPatch.model_fields:
            raise ValueError(f"Unknown requirement field: {field}")
        snapshot = self.store.load_requirements(self.project_id)
        if value is None:
            if field not in snapshot.fields:
                raise ValueError(f"No proposed value to confirm: {field}")
            value = snapshot.fields[field].value
        validated = UsbUartPatch.model_validate({field: value}).model_dump(exclude_none=True)[field]
        previous = snapshot.fields.get(field)
        if previous is None or previous.value != validated or previous.status != "confirmed":
            snapshot.fields[field] = RequirementEntry(value=validated, status="confirmed", source="user")
            snapshot.revision += 1
            if previous is not None and previous.value != validated:
                snapshot.stale_artifacts = sorted(set(snapshot.stale_artifacts) | {"candidate_selection", "schematic", "pcb", "tests"})
            self.store.save_requirements(snapshot, "user_confirmation", {"field": field, "value": validated})
        return {"ok": True, **summarize_requirements(snapshot)}
