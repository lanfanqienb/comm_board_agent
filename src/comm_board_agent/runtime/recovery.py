"""Safe diagnostics. Never persist raw exception bodies, request headers or keys."""
from __future__ import annotations

import httpx
from comm_board_agent.providers.codex_session import CodexError


_CODEX_HINTS = {
    "selection": "当前账号不支持所选模型或推理强度，请在工作台设置中重新选择。",
    "missing": "本机未找到 Codex CLI，请安装后重启工作台。",
    "login": "请先通过 Codex 登录 ChatGPT 账号，再刷新登录状态。",
    "limit": "Codex 额度已耗尽或暂时受限，请在工作台设置查看重置时间。",
    "limits_unknown": "未能核实 Codex 剩余额度，已暂停。请刷新额度后重试。",
    "timeout": "等待 Codex 响应超时，请检查网络后继续。",
    "config": "请检查 Codex 的官方服务配置和只读权限。",
    "permission": "Codex 请求了需求分析以外的操作，已停止。",
    "format": "Codex 回复不符合需求分析格式，未执行本次操作。",
    "service": "未能连接 Codex 或读取用量，请检查网络、登录状态和 CLI 版本。",
}


def issue(code, message, hint):
    return {"code": code, "message": message, "hint": hint}


def model_issue(error):
    if isinstance(error, CodexError):
        key = str(error)
        if key == "paused":
            return issue("paused", "已按要求暂停。", "可从最近保存的进度继续。")
        if key not in _CODEX_HINTS:
            key = "service"
        return issue("codex_" + key, _CODEX_HINTS[key], "未切换到 API，进度已保存。")
    status = getattr(error, "status_code", None)
    code = getattr(error, "code", None)
    if isinstance(error, PermissionError):
        return issue("configuration", "无法访问模型服务。", "检查项目 .env 中的 API 密钥和访问权限，修改后重启程序。")
    body = getattr(error, "body", None)
    detail = str(body.get("message", "")).lower() if isinstance(body, dict) else ""
    if (code in ("insufficient_quota", "billing_hard_limit_reached", "insufficient_balance", "insufficient_user_quota")
            or status == 402 or (status == 403 and any(s in detail for s in (
                "额度不足", "余额不足", "insufficient balance", "insufficient quota")))):
        return issue("quota", "模型服务报告额度或计费限制。", "请先核对中转站余额和令牌额度。")
    if status in (401, 403):
        return issue("authorization", "模型服务拒绝了身份或权限验证。", "请检查 API 密钥和模型权限，修改配置后重启程序。")
    if status == 429:
        return issue("rate_limit", "模型服务限制了请求次数。", "请稍后重试。若持续发生，请检查速率限制和剩余额度。")
    if isinstance(error, (TimeoutError, httpx.TimeoutException)) or type(error).__name__ == "APITimeoutError" or status in (408, 504):
        return issue("timeout", "等待模型响应超时。", "请检查网络或稍后重试，服务端可能已处理上次请求。")
    if isinstance(error, (ConnectionError, httpx.NetworkError)) or type(error).__name__ == "APIConnectionError":
        return issue("connection", "未能连接模型服务。", "请检查网络、代理和中转站地址。")
    if status == 404:
        return issue("endpoint", "找不到模型或接口。", "请核对模型名称和 API 地址。")
    if status in (400, 413, 422):
        return issue("request", f"模型服务拒绝请求（HTTP {status}）。",
                     "请检查模型是否支持 Responses 和工具调用，以及上下文长度。")
    if isinstance(status, int) and 500 <= status < 600:
        return issue("server", f"模型服务暂时异常（HTTP {status}）。", "请稍后重试。")
    return issue("model_error", "未能取得可用的模型回复。", "请核对服务配置和运行历史。")


def recovery_text(state):
    problem = state.last_issue or issue("interrupted", "上轮未正常结束。", "可以从最近保存的位置继续。")
    provider = " --provider codex" if state.last_provider == "codex" else ""
    return (f"{problem['message']}{problem['hint']}\n"
            f"项目 {state.project_id} 的进度已保存。聊天输入 /retry，或在终端运行\n"
            f"python -m comm_board_agent run --project {state.project_id}{provider}\n"
            "不用重发原话。" + ("恢复时会使用 Codex 额度。" if provider else "恢复时可能产生模型费用。"))
