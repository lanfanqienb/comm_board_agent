"""Constrained read-only subprocess adapter for the installed JLCEDA CLI."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class EdaCliInstallation:
    executable: Path
    distribution: str
    version: str


class EdaCliAdapter:
    def __init__(self, installation: EdaCliInstallation, timeout_seconds: int = 15) -> None:
        self.installation = installation
        self.timeout_seconds = timeout_seconds

    def _read(self, *arguments: str) -> dict[str, Any]:
        executable = self.installation.executable
        if not executable.is_file():
            return {"ok": False, "error": "eda_cli_missing", "message": str(executable)}
        try:
            process = subprocess.run(
                [str(executable), *arguments],
                capture_output=True,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "eda_cli_timeout", "command": list(arguments)}
        except OSError as exc:
            return {"ok": False, "error": "eda_cli_launch_error", "message": str(exc)}
        try:
            envelope = json.loads(process.stdout.strip())
        except json.JSONDecodeError:
            return {
                "ok": False,
                "error": "eda_cli_invalid_json",
                "exit_code": process.returncode,
                "stdout_excerpt": process.stdout[:500],
                "stderr_excerpt": process.stderr[:500],
            }
        if not isinstance(envelope, dict) or envelope.get("ok") is not True or process.returncode != 0:
            return {"ok": False, "error": "eda_cli_failed", "exit_code": process.returncode, "envelope": envelope}
        return {"ok": True, "value": envelope.get("value"), "duration_ms": envelope.get("durationMs")}

    def read_environment(self) -> dict[str, Any]:
        checks = {
            "doctor": self._read("doctor"),
            "mode": self._read("mode", "query"),
            "sessions": self._read("session", "list"),
        }
        doctor = checks["doctor"].get("value") or {}
        return {
            "ok": all(item["ok"] for item in checks.values()),
            "checks": checks,
            "bridge_connected": bool(doctor.get("connected")),
            "note": "Session metadata only. No project content was read or modified.",
        }

    def read_open_project_component(self, designator: str) -> dict[str, Any]:
        """Read one component from the sole live session; never open or modify a project."""
        import re

        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", designator):
            return {"ok": False, "error": "invalid_designator"}
        sessions = self._read("session", "list")
        if not sessions["ok"]:
            return sessions
        live = [item for item in sessions["value"] if item.get("status") == "alive"]
        if len(live) != 1:
            return {"ok": False, "error": "ambiguous_session", "live_session_count": len(live)}
        session = live[0]
        code = (
            "const p=await eda.dmt_Project.getCurrentProjectInfo();"
            "if(!p||!p.uuid) throw new Error('No current project');"
            "const schematics=await eda.dmt_Schematic.getAllSchematicsInfo();"
            "if(!Array.isArray(schematics)||!schematics.length) throw new Error('No schematic');"
            "const s=schematics[0];"
            "if(!s.page||!s.page.length) throw new Error('No schematic page');"
            "const result=await eda.sch_SourcePrimitiveComponent.get({"
            "projectId:p.uuid,schematicName:s.name,pageName:s.page[0].name,"
            "designator:__CLI__.args.designator});"
            "return {project:p,schematicName:s.name,pageName:s.page[0].name,component:result};"
        )
        invocation = self._read(
            "invoke", "--session", session["sessionId"],
            "--args", json.dumps({"designator": designator}), "--code", code,
        )
        if not invocation["ok"]:
            return invocation
        value = invocation.get("value") or {}
        component = value.get("component") if isinstance(value, dict) else None
        if not isinstance(component, dict) or component.get("ok") is not True:
            return {"ok": False, "error": "component_read_failed",
                    "schematic_name": value.get("schematicName"), "page_name": value.get("pageName"),
                    "component_error": component.get("error") if isinstance(component, dict) else None}
        project = value["project"]
        item = component["value"]
        props = item.get("properties") or {}
        pins = item.get("pins") or []
        return {
            "ok": True,
            "project_name": project.get("friendlyName"),
            "schematic_name": value["schematicName"],
            "page_name": value["pageName"],
            "component": {
                "designator": item.get("designator"),
                "manufacturer_part": props.get("Manufacturer Part"),
                "manufacturer": props.get("Manufacturer"),
                "supplier_footprint": props.get("Supplier Footprint"),
                "pin_count": len(pins),
                "sample_pins": [{"number": pin.get("pinNumber"), "name": pin.get("pinName")}
                                for pin in pins[:5]],
            },
            "read_only": True,
        }

    def read_open_project_connectivity(self) -> dict[str, Any]:
        """Read a compact schematic netlist and probe PCB read APIs without edits."""
        sessions = self._read("session", "list")
        if not sessions["ok"]:
            return sessions
        live = [item for item in sessions["value"] if item.get("status") == "alive"]
        if len(live) != 1:
            return {"ok": False, "error": "ambiguous_session", "live_session_count": len(live)}
        code = (
            "const project=await eda.dmt_Project.getCurrentProjectInfo();"
            "if(!project?.uuid) throw new Error('No current project');"
            "let schematic={ok:false};let pcb={ok:false};"
            "try {const raw=await eda.sch_Netlist.getNetlist('JLCEDA');"
            "if(!raw) throw new Error('Empty schematic netlist');"
            "const parsed=JSON.parse(raw);const components=parsed.components||[];"
            "const pins=components.flatMap(c=>c.pins||[]);"
            "schematic={ok:true,componentCount:components.length,pinCount:pins.length,"
            "sampleComponents:components.slice(0,3).map(c=>({designator:c.designator||c.name||null,"
            "pinCount:(c.pins||[]).length})),samplePins:pins.slice(0,3)};"
            "}catch(error){schematic={ok:false,error:String(error)}}"
            "try {const ids=await eda.pcb_PrimitiveComponent.getAllPrimitiveId();"
            "const nets=await eda.pcb_Net.getAllNetsName();"
            "pcb={ok:Array.isArray(ids)&&Array.isArray(nets),componentCount:ids?.length,"
            "netCount:nets?.length,sampleNetNames:nets?.slice(0,5)};"
            "}catch(error){pcb={ok:false,error:String(error)}}"
            "return {projectName:project.friendlyName,schematic,pcb};"
        )
        result = self._read("invoke", "--session", live[0]["sessionId"], "--code", code)
        if not result["ok"]:
            return result
        value = result.get("value") or {}
        return {"ok": bool(value.get("schematic", {}).get("ok") or value.get("pcb", {}).get("ok")),
                "read_only": True, **value}
