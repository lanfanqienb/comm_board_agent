"""Requirement proposals, explicit confirmation and change impact."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any

from comm_board_agent.requirements.analysis import RequirementAnalysisError
from comm_board_agent.requirements.answers import parse_free_form, question_digest
from comm_board_agent.requirements.assumptions import assumption_digest
from comm_board_agent.requirements.domains import assess_domains, parse_domain_answer
from comm_board_agent.requirements.packages import DOMAIN_PACKAGES
from comm_board_agent.requirements.identity import local_os_identity
from comm_board_agent.requirements.followup import answer_states
from comm_board_agent.requirements.planning import assess_planning
from comm_board_agent.requirements.models import (
    RequirementAnalysisProposal, RequirementEntry, UsbUartPatch, UsbUartRequirements, summarize_requirements,
)
from comm_board_agent.state.store import ProjectStore


class RequirementsService:
    def __init__(self, store: ProjectStore, project_id: str) -> None:
        self.store = store
        self.project_id = project_id

    def ingest_input(self, *, project_id: str, task_id: str,
                     client_message_id: str, raw_text: str) -> dict[str, Any]:
        if project_id != self.project_id:
            raise ValueError("project_mismatch: input belongs to another project")
        return self.store.ingest_requirement_input(
            project_id=project_id, task_id=task_id,
            client_message_id=client_message_id, raw_text=raw_text,
        )

    def read_requirement_state(self, project_id: str) -> dict[str, Any]:
        if project_id != self.project_id:
            raise ValueError("project_mismatch: cannot read another project")
        return self._state_from_view(self.store.read_requirement_view(project_id))

    def _state_from_view(self, view: dict[str, Any]) -> dict[str, Any]:
        project_id = self.project_id
        inputs, revision = view["inputs"], view["current_revision"]
        errors = view["recoverable_errors"]
        input_by_id = {item["input_id"]: item for item in inputs}
        assessment = assess_domains(revision, input_by_id) if revision else None
        runtime_rows = revision.get("precheck_validation_results", []) if revision else []
        if assessment and runtime_rows:
            by_binding = {(row["package_id"], row["version"], tuple(row["scope"])): row for row in runtime_rows}
            for result in assessment["applied_package_results"]:
                runtime = by_binding.get((result["package_id"], result["version"], tuple(result["scope"])))
                if runtime:
                    result.update(validation_status=runtime["validation_status"],
                                  validation_results=runtime["validation_results"])
            statuses = {row["validation_status"] for row in runtime_rows}
            assessment["validation_status"] = "failed" if "failed" in statuses else "cannot_evaluate" if "cannot_evaluate" in statuses else "passed"
            assessment["open_findings"].extend(row for package in runtime_rows for row in package["validation_results"]
                                               if row["status"] in {"failed", "cannot_evaluate"})
        missing_fields = assessment["missing_required_fields"] if assessment else []
        field_errors = assessment["validation_errors"] if assessment else []
        pending = [item["input_id"] for item in inputs if item["processing_status"] == "unprocessed"]
        # Saved criteria must be linked in both directions and program-marked
        # defined. This does not establish domain completeness or feasibility.
        criteria = {c["criterion_id"]: c for c in revision["acceptance_criteria"]} if revision else {}
        unverifiable = [item["item_id"] for item in revision["items"]
                        if item["priority"] == "must" and item["status"] != "withdrawn"
                        and not any(key in criteria and criteria[key]["status"] == "defined"
                                    and item["item_id"] in criteria[key]["item_ids"]
                                    for key in item["acceptance_criterion_ids"])] if revision else []
        must_needs_clarification = [item["item_id"] for item in revision["items"]
                                    if item["priority"] == "must" and item["status"] == "needs_clarification"] if revision else []
        blockers = []
        if revision is None:
            blockers.append("no_current_revision")
        elif not any(item["status"] != "withdrawn" for item in revision["items"]):
            blockers.append("no_requirement_items")
        if revision and not revision["goal_text"].strip():
            blockers.append("no_real_goal")
        if pending:
            blockers.append("unprocessed_inputs")
        if errors:
            blockers.append("recoverable_error")
        unaccepted = [a["assumption_id"] for a in revision["assumptions"]
                      if a["status"] == "active" and a["requires_acknowledgement"] and not a["acknowledgement_answer_id"]] if revision else []
        if unaccepted:
            blockers.append("assumptions_requiring_acknowledgement")
        blocking_questions = [q["question_id"] for q in revision["questions"]
                              if q["blocking"] and q["status"] == "open"] if revision else []
        if blocking_questions:
            blockers.append("blocking_questions")
        if must_needs_clarification:
            blockers.append("must_needs_clarification")
        if missing_fields:
            blockers.append("missing_required_fields")
        if field_errors:
            blockers.append("validation_errors")
        blocking_conflicts = [conflict for conflict in revision["conflicts"]
                              if conflict["status"] == "open" and conflict["blocking"]] if revision else []
        precheck_findings = [row for package in runtime_rows for row in package["validation_results"]
                             if row["status"] in {"failed", "cannot_evaluate"}]
        if blocking_conflicts:
            blockers.append("blocking_conflicts")
        # Missing physical inputs and deterministic hard contradictions already
        # have their own blockers. An unknown efficiency or uncovered package
        # limits design readiness, not consent to the recorded requirements.
        current_reviews = [review for review in view.get("manual_reviews", [])
                           if revision and review["revision_id"] == revision["revision_id"]
                           and review["content_digest"] == revision["content_digest"]]
        latest_review = current_reviews[-1] if current_reviews else None
        review_problem = bool(latest_review and (latest_review["decision"] != "approved" or
                              any(finding["blocking"] for finding in latest_review["unresolved_findings"])))
        incomplete = bool(unverifiable or unaccepted or blocking_questions or must_needs_clarification or missing_fields or field_errors
                          or blocking_conflicts or review_problem)
        rules_pass = bool(revision and assessment and assessment["coverage_status"] == "full"
                          and revision["applied_rule_packages"] and not incomplete and not pending and not errors
                          and runtime_rows and all(result["status"] in {"passed", "not_applicable"}
                              for package in runtime_rows for result in package["validation_results"])
                          and all(package["required_information_status"] == "satisfied"
                                  for package in assessment["applied_package_results"])
                          and not assessment["open_findings"])
        human_pass = bool(latest_review and latest_review["decision"] == "approved"
                          and not incomplete and not pending and not errors
                          and not any(row["status"] == "failed" for package in runtime_rows
                                      for row in package["validation_results"]))
        completeness = ("not_assessed" if revision is None else "incomplete" if incomplete else
                        "verified_by_rules" if rules_pass else "verified_by_human" if human_pass else "unverified")
        domains = revision["domain_context"] if revision else {"resolution": "unknown", "domains": [], "notes": ""}
        matching_confirmations = [confirmation for confirmation in view.get("confirmations", [])
                                  if revision and confirmation["revision_id"] == revision["revision_id"]
                                  and confirmation["content_digest"] == revision["content_digest"]
                                  and confirmation["digest_algorithm"] == revision["digest_algorithm"]
                                  and confirmation["scope"] == "recorded_requirements"]
        record_confirmed = bool(matching_confirmations)
        eligible = revision is not None and not blockers
        generic_design_pass = bool(eligible and not unverifiable)
        design_ready = bool(record_confirmed and generic_design_pass and (rules_pass or human_pass))
        design_blockers = [*blockers, *([] if record_confirmed else ["no_user_confirmation"])]
        if not (rules_pass or human_pass):
            design_blockers.append("no_completeness_review")
        if review_problem:
            design_blockers.append("manual_review_findings")
        if precheck_findings and not human_pass:
            design_blockers.append("precheck_findings")
        if unverifiable:
            design_blockers.append("unverifiable_must_requirements")
        if assessment:
            assessment["completeness_status"] = completeness
            assessment["assessment_method"] = ("local_rules" if rules_pass else "trusted_manual_review"
                                               if latest_review else "local_package_information_only")
            if human_pass:
                assessment["package_coverage_status"] = assessment["coverage_status"]
                assessment["coverage_status"] = "full"
                assessment["uncovered_domains"] = []
                assessment["open_findings"] = latest_review["unresolved_findings"]
            elif review_problem:
                assessment["open_findings"].extend(latest_review["unresolved_findings"] or [
                    {"reason": "latest_manual_review_" + latest_review["decision"]}])
            assessment["assessment_refs"] = ([{"kind": "rule_package", "package_id": package["package_id"],
                                                "version": package["version"]} for package in runtime_rows]
                                             if rules_pass else []) + ([{"kind": "manual_review", "review_id": latest_review["review_id"]}]
                                                                    if latest_review else [])
        result = {
            "ok": True, "project_id": project_id,
            "stage_status": "ERROR_RECOVERABLE" if errors else "ANALYZING" if pending else "NEEDS_CLARIFICATION" if unaccepted or blocking_questions or must_needs_clarification or missing_fields or field_errors or blocking_conflicts else "CONFIRMED" if record_confirmed else "READY_FOR_CONFIRMATION" if eligible else "DRAFT" if revision else "EMPTY",
            "recoverable_error_id": errors[0]["error_id"] if errors else None,
            "recoverable_errors": errors, "analysis_failures": view["analysis_failures"],
            "analysis_recoveries": view["analysis_recoveries"],
            "current_revision_id": revision["revision_id"] if revision else None,
            "last_confirmed_revision_id": view["confirmations"][-1]["revision_id"] if view.get("confirmations") else None,
            "current_revision": revision,
            "candidate_assumptions": [{**candidate,
                "current_revision": bool(revision and candidate["accepted_revision_id"] == revision["revision_id"])}
                for candidate in view.get("candidate_assumptions", [])],
            "question_digests": {q["question_id"]: question_digest(revision, q["question_id"],
                                  {item["input_id"]: item for item in inputs}) for q in revision["questions"]} if revision else {},
            "assumption_digests": {a["assumption_id"]: assumption_digest(a, {item["input_id"]: item for item in inputs})
                                   for a in revision["assumptions"]} if revision else {},
            "inputs": inputs, "unprocessed_input_ids": pending,
            "answer_states": answer_states(revision, field_errors, inputs),
            "open_question_ids": [q["question_id"] for q in revision["questions"] if q["status"] == "open"] if revision else [],
            "applied_rule_packages": revision["applied_rule_packages"] if revision else [],
            "available_rule_packages": [package.content() | {"package_digest": package.package_digest} for package in DOMAIN_PACKAGES.values()],
            "completeness_assessment": assessment,
            "domain_context": domains,
            "allowed_actions": ["ingest_input", "read_requirement_state", "propose_requirement_analysis"],
            "readiness": {
                "record_confirmation_eligible": bool(eligible), "record_confirmed": record_confirmed,
                "design_ready": design_ready,
                "completeness_status": completeness,
                "coverage_status": assessment["coverage_status"] if assessment else "none", "confirmation_blockers": blockers,
                "design_blockers": design_blockers, "blocking_conflicts": blocking_conflicts,
                "blocking_questions": blocking_questions,
                "must_needs_clarification": must_needs_clarification,
                "unprocessed_inputs": pending, "unverifiable_must_requirements": unverifiable,
                "assumptions_requiring_acknowledgement": unaccepted, "missing_required_fields": missing_fields,
                "nonblocking_unknowns": revision["noncritical_unknowns"] if revision else [], "validation_errors": field_errors,
                "uncovered_domains": assessment["uncovered_domains"] if assessment else [],
                "assessment_refs": assessment["assessment_refs"] if assessment else [],
                "reasons": (["Current record and completeness evidence satisfy the independent design admission gates; no design work is performed here."]
                            if design_ready else ["Record confirmation and completeness evidence are separate; design admission requires both and all generic checks."]),
            },
            "question_decisions": {q["question_id"]: pref["action"] for q in revision["questions"]
                if q["status"] == "open" and (pref := view.get("question_preferences", {}).get(q["question_id"]))
                and pref["action"] != "resume" and pref["revision_no"] <= revision["revision_no"]
                and pref["digest"] == question_digest(revision, q["question_id"], {i["input_id"]: i for i in inputs})
            } if revision else {},
            "computed_at": datetime.now(timezone.utc).isoformat(),
        }
        # Compute only after formal admission. This advice must never feed it.
        if revision:
            from comm_board_agent.requirements.reconciliation import classify_notes
            result["notes"] = classify_notes(result)
        result["planning"] = assess_planning(result)
        return result

    def precheck_requirements(self, revision_id: str) -> dict[str, Any]:
        """Pure read of the latest saved deterministic assessment."""
        view = self.store.read_requirement_view(self.project_id)
        revision = view["current_revision"]
        if revision is None:
            return {"ok": False, "error": "revision_not_found"}
        if revision["revision_id"] != revision_id:
            return {"ok": False, "error": "stale_revision" if revision_id in view["revision_ids"] else "revision_not_found"}
        rows = revision.get("precheck_validation_results", [])
        calculations = view["calculation_records"]
        current_ids = set(revision.get("precheck_calculation_ids", []))
        statuses = {row["validation_status"] for row in rows}
        status = "failed" if "failed" in statuses else "cannot_evaluate" if "cannot_evaluate" in statuses else "passed" if rows else "unchecked"
        return {"ok": True, "revision_id": revision_id,
                "validation_status": status,
                "validation_results": [rule for package in rows for rule in package["validation_results"]],
                "calculation_records": [record for record in calculations if record["calculation_id"] in current_ids],
                "blocking_conflicts": [conflict for conflict in revision["conflicts"]
                                       if conflict["status"] == "open" and conflict["blocking"]],
                "stale_calculation_ids": sorted(record["calculation_id"] for record in calculations
                                                if record["calculation_id"] not in current_ids)}

    def preview_revision(self, *, channel: str = "cli") -> dict[str, Any]:
        """Trusted local action; ordinary model reads never create a receipt."""
        try:
            return self.store.create_requirement_preview(self.project_id, local_os_identity(), self._state_from_view,
                                                         channel=channel)
        except RequirementAnalysisError as exc:
            return {"ok": False, "error": exc.code, "message": str(exc)}
        except (OSError, RuntimeError) as exc:
            return {"ok": False, "error": "unauthenticated", "message": str(exc)}
        except sqlite3.Error as exc:
            return {"ok": False, "error": "storage_error", "message": str(exc)}

    def confirm_revision(self, *, action_id: str, preview_id: str, revision_id: str,
                         revision_no: int, digest_algorithm: str, content_digest: str,
                         channel: str = "cli", major: bool = False) -> dict[str, Any]:
        """Confirm exactly what the same OS actor previewed at the current revision."""
        try:
            return self.store.commit_revision_confirmation(self.project_id, local_os_identity(),
                action_id=action_id, preview_id=preview_id, revision_id=revision_id,
                revision_no=revision_no, digest_algorithm=digest_algorithm,
                content_digest=content_digest, state_builder=self._state_from_view, channel=channel, major=major)
        except RequirementAnalysisError as exc:
            response = {"ok": False, "error": exc.code, "message": str(exc)}
            if exc.code == "stale_revision":
                latest = self.read_requirement_state(self.project_id)["current_revision"]
                if latest:
                    response["latest_revision"] = {"revision_id": latest["revision_id"],
                        "revision_no": latest["revision_no"], "content_digest": latest["content_digest"],
                        "parent_revision_id": latest["parent_revision_id"],
                        "changed_item_ids": latest["changed_item_ids"]}
                    response["changes_since_requested"] = self.store.requirement_changes_since(
                        self.project_id, revision_id)
                    response["omitted_change_revisions"] = max(
                        0, latest["revision_no"] - revision_no - len(response["changes_since_requested"]))
            return response
        except (OSError, RuntimeError) as exc:
            return {"ok": False, "error": "unauthenticated", "message": str(exc)}
        except sqlite3.Error as exc:
            return {"ok": False, "error": "storage_error", "message": str(exc)}

    def submit_manual_completeness_review(self, *, action_id: str, revision_id: str,
                                           content_digest: str, reviewed_domains: list[str],
                                           checklist: list[dict[str, Any]], unresolved_findings: list[dict[str, Any]],
                                           decision: str, scope_limits: list[str], rationale: str) -> dict[str, Any]:
        """Separate trusted OS-user audit; never mutates the requirement revision."""
        request = {"reviewed_domains": reviewed_domains, "checklist": checklist,
                   "unresolved_findings": unresolved_findings, "decision": decision,
                   "scope_limits": scope_limits, "rationale": rationale}
        try:
            return self.store.commit_manual_completeness_review(self.project_id, local_os_identity(),
                action_id=action_id, revision_id=revision_id, content_digest=content_digest,
                request=request, state_builder=self._state_from_view)
        except RequirementAnalysisError as exc:
            return {"ok": False, "error": exc.code, "message": str(exc)}
        except (OSError, RuntimeError) as exc:
            return {"ok": False, "error": "unauthenticated", "message": str(exc)}
        except sqlite3.Error as exc:
            return {"ok": False, "error": "storage_error", "message": str(exc)}

    def propose_analysis(self, proposal: RequirementAnalysisProposal) -> dict[str, Any]:
        try:
            result = self.store.commit_requirement_analysis(self.project_id, proposal)
        except RequirementAnalysisError as exc:
            response = {"ok": False, "error": exc.code, "message": str(exc)}
            if exc.rejected_proposal is not None:
                failure = self.store.record_analysis_failure(self.project_id, proposal, exc)
                if failure is not None:
                    response["recoverable_error_id"] = failure["error_id"]
            return response
        # Fresh read after commit: the model receives actual saved state, not
        # a locally generated candidate masquerading as a persisted result.
        return {**self.read_requirement_state(self.project_id),
                "accepted_revision_id": result["revision"]["revision_id"] if result["revision"] else None,
                "processing_type": result["processing_type"],
                "created_revision": result["created_revision"], "replayed": result["replayed"]}

    def record_invalid_analysis_arguments(self, parsed: dict[str, Any]) -> dict[str, Any] | None:
        failure = self.store.record_analysis_schema_failure(self.project_id, parsed)
        return {"recoverable_error_id": failure["error_id"]} if failure else None

    def show(self) -> dict[str, Any]:
        return summarize_requirements(self.store.load_requirements(self.project_id))

    def record_clarification_answer(self, *, question_id: str, client_message_id: str, raw_text: str,
                                    expected_revision: str, expected_question_digest: str,
                                    answer_kind: str = "free_text", expected_assumption_digest: str | None = None) -> dict[str, Any]:
        # Persist the original before checking question existence, type, units
        # or version. The entry point accepts no caller-supplied source/identity.
        try:
            original = self.ingest_input(project_id=self.project_id, task_id="clarification-answer",
                                         client_message_id=client_message_id, raw_text=raw_text)
        except ValueError as exc:
            return {"ok": False, "error": "idempotency_conflict" if "idempotency_conflict" in str(exc) else "invalid_input",
                    "message": str(exc)}
        try:
            result = self.store.commit_clarification_answer(self.project_id, original["input_id"], question_id,
                                                          expected_revision, expected_question_digest,
                                                          answer_kind, expected_assumption_digest)
            saved_answer = next(a for a in result["revision"]["answers"] if a["answer_id"] == result["answer_id"])
            saved_question = next(q for q in result["revision"]["questions"] if q["question_id"] == question_id)
            if saved_answer["answer_kind"] == "adopt_recommendation":
                value, unit = None, None
            elif saved_question.get("requirement_key"):
                value, unit = parse_domain_answer(saved_question, saved_answer["source"]["quote"],
                                                 {item["input_id"]: item for item in self.store.read_requirement_view(self.project_id)["inputs"]})
            else:
                value, unit, _display = parse_free_form(saved_question, saved_answer["source"]["quote"])
            return {**self.read_requirement_state(self.project_id), "input_id": original["input_id"],
                    "answer_id": result["answer_id"], "accepted_revision_id": result["revision"]["revision_id"],
                    "created_revision": result["created_revision"], "replayed": result["replayed"],
                    "processing_type": result["processing_type"],
                    "answer_validation": {"value": value, "unit": unit, "merged_into_items": bool(saved_question.get("requirement_key"))}}
        except RequirementAnalysisError as exc:
            return {"ok": False, "error": exc.code, "message": str(exc), "input_id": original["input_id"]}
        except sqlite3.Error as exc:
            return {"ok": False, "error": "storage_error", "message": str(exc), "input_id": original["input_id"]}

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
