"""Safe diagnostics. Never persist raw exception bodies, request headers or keys."""
from __future__ import annotations

import httpx


def issue(code, message, hint):
    return {"code": code, "message": message, "hint": hint}


def model_issue(error):
    status = getattr(error, "status_code", None)
    code = getattr(error, "code", None)
    if isinstance(error, PermissionError):
        return issue("configuration", "无法访问模型服务。", "检查项目 .env 中的 API 密钥和访问权限，修改后重启程序。")
    if code in ("insufficient_quota", "billing_hard_limit_reached", "insufficient_balance") or status == 402:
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
    return (f"{problem['message']}{problem['hint']}\n"
            f"项目 {state.project_id} 的进度已保存。聊天输入 /retry，或在终端运行\n"
            f"python -m comm_board_agent run --project {state.project_id}\n"
            "不用重发原话。恢复时可能产生模型费用。")
