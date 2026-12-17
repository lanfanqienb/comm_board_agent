"""Offline input-size benchmark. Run with python scripts/measure_requirement_tokens.py.

Uses a temporary project, scripted model decisions and the real request adapters.
Install tiktoken and pre-cache o200k_base to measure approximate input tokens.
Network calls are disabled. No model output, server-added tools or cache discounts
are included. Small variation is expected from randomly generated record IDs.
"""
from pathlib import Path
import json
import socket
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from test_domain_packages import COMPLETE, FULL_INPUT, PROJECT, bind, execute, field, ingest
from comm_board_agent.providers import codex
from comm_board_agent.providers.openai_responses import OpenAIResponsesProvider, requirements_instructions
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.agent_loop import AgentRuntime, RunLimits
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry

# Same fixtures and adapters, captured before the request projection and
# local-dispatch changes. Tuple order: inference calls, UTF-8 bytes, o200k_base.
BASELINE = {
    "api.new": (3, 29735, 6945), "api.partial": (3, 82644, 20988),
    "api.complete": (3, 62646, 16643), "api.mixed": (3, 62940, 16712),
    "codex.new": (2, 28104, 6640), "codex.partial": (2, 80987, 20758),
    "codex.complete": (2, 60989, 16431), "codex.mixed": (2, 61241, 16409),
}


def packed(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def criterion(item, source, rate=921600):
    key = item["requirement_key"]
    condition = f"最高波特率 = {rate} bps" if key == "max_baud_rate" else f"{key} 功能检查 = true"
    return dict(operation="add", item_ids=[item["item_id"]], method=f"按规格核对 {key}",
                pass_condition=condition, evidence_expected="测试数据与检查记录", sources=[source])


def setup(store, case):
    if case == "new":
        return "我要做一个 UART 转接板"
    facts = [field("max_baud_rate", 921600, "bps") if f["requirement_key"] == "max_baud_rate" else f
             for f in COMPLETE]
    if case == "partial":
        facts = facts[:2] + facts[7:10]
    _, view = bind(store, FULL_INPUT.replace("default and maximum 115200", "default 115200 bps; maximum 921600"), items=facts)
    if case != "partial":
        row, source = ingest(store, "criteria", "补充所有验收条件")
        view = execute(store, {"input_id": row["input_id"], "expected_revision": view["current_revision_id"],
                               "criterion_patches": [criterion(i, source) for i in view["current_revision"]["items"]]})
    assert view["ok"], view
    return "将最高波特率从 921600 bps 调整为 460800 bps。" + ("另外解释一下这样修改的影响。" if case == "mixed" else "")


def proposal(view):
    row = view["inputs"][-1]
    text = row["raw_text"]
    source = dict(kind="user_text", input_id=row["input_id"], start=0, end=len(text), quote=text)
    args = dict(input_id=row["input_id"], expected_revision=view["current_revision_id"])
    rev = view["current_revision"]
    if not rev:
        return dict(args, goal=dict(goal_text=text, goal_source=[source]),
                    item_patches=[dict(operation="add", content="提供 UART 转接功能", category="interface",
                        priority="must", status="user_stated", sources=[source], verification_method="核对接口")],
                    question_suggestions=[dict(prompt=p, reason="需要明确实际用途", sources=[source]) for p in
                                          ["转接板两端分别连接什么设备？", "使用什么电平？", "需要多少路串口？"]])
    item = next(i for i in rev["items"] if i["requirement_key"] == "max_baud_rate")
    args["item_patches"] = [dict(field("max_baud_rate", 460800, "bps"), operation="update",
                                 item_id=item["item_id"], sources=[source])]
    if item["acceptance_criterion_ids"]:
        args["criterion_patches"] = [dict(criterion(item, source, 460800), operation="update",
                                          criterion_id=item["acceptance_criterion_ids"][0])]
    return args


def simulate(root, route, case):
    store = ProjectStore(root)
    prompt = setup(store, case)
    svc = RequirementsService(store, PROJECT)
    requests = []

    def decide(names):
        if names == ["read_requirement_state"]:
            name, args = names[0], {"project_id": PROJECT}
        elif "propose_requirement_analysis" in names:
            name, args = "propose_requirement_analysis", proposal(svc.read_requirement_state(PROJECT))
        else:
            return {"output": [{"role": "assistant", "type": "message", "content": [
                {"type": "output_text", "text": "已处理"}]}], "output_text": "已处理"}
        return {"output": [codex._call(name, packed(args))], "output_text": ""}

    if route == "codex":
        provider = codex.CodexProvider(PROJECT)

        def infer(prompt, actions):
            requests.append("\n".join([provider.instructions, prompt, packed(codex._schema(actions))]))
            return dict(decide(actions), status="completed", usage={}, model="offline")
        provider._infer = infer
    else:
        provider = OpenAIResponsesProvider.__new__(OpenAIResponsesProvider)
        provider.instructions = requirements_instructions(PROJECT)
        provider.model = "offline"

        def create(**kwargs):
            requests.append(packed(kwargs))
            response = decide([t["name"] for t in kwargs["tools"]])
            return SimpleNamespace(output_text=response["output_text"], model_dump=lambda **_: dict(
                response, id="local", status="completed", usage={}, model="offline"))
        provider.client = SimpleNamespace(responses=SimpleNamespace(create=create))

    tools = make_registry(None, svc, include_eda=False, include_uart_math=False)
    runtime = AgentRuntime(provider, tools, store, RunLimits(max_steps=4), requirements_mode=True)
    state = runtime.run(PROJECT, prompt)
    view = svc.read_requirement_state(PROJECT)
    assert not view["unprocessed_input_ids"] and state.final_text, (state.last_issue, case)
    if case != "new":
        rev = view["current_revision"]
        assert not view["readiness"]["validation_errors"]
        assert next(i["value"] for i in rev["items"] if i["requirement_key"] == "max_baud_rate") == 460800
    if case == "mixed":
        assert state.final_text == "已处理"
    return requests


def main():
    try:
        import tiktoken
        enc = tiktoken.get_encoding("o200k_base")
    except Exception:
        enc = None
    result = {}
    with TemporaryDirectory() as folder:
        for route in ("api", "codex"):
            for case in ("new", "partial", "complete", "mixed"):
                reqs = simulate(Path(folder) / route / case, route, case)
                result[route + "." + case] = dict(calls=len(reqs), bytes=sum(len(r.encode()) for r in reqs),
                    o200k_base=sum(len(enc.encode_ordinary(r)) for r in reqs) if enc else None)
    for route in ("api", "codex", "all"):
        keys = [k for k in BASELINE if route == "all" or k.startswith(route + ".")]
        before = sum(BASELINE[k][2] for k in keys)
        after = sum(result[k]["o200k_base"] for k in keys) if enc else None
        result[route + ".total"] = {
            "calls_before": sum(BASELINE[k][0] for k in keys),
            "calls_after": sum(result[k]["calls"] for k in keys),
            "o200k_base_before": before, "o200k_base_after": after,
            "input_reduction_percent": round(100 * (1 - after / before), 1) if enc else None,
            "byte_reduction_percent": round(100 * (1 - sum(result[k]["bytes"] for k in keys)
                                                   / sum(BASELINE[k][1] for k in keys)), 1),
        }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    with patch.object(socket.socket, "connect", side_effect=RuntimeError("Offline benchmark")):
        main()
