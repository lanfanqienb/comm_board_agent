import { Check, RefreshCw, LoaderCircle } from "lucide-react";
import { useState } from "react";
import type { Catalog, CodexChoice, CodexStatus, Provider } from "./api";

const effortNames: Record<string, string> = {
  none: "无", minimal: "最低", low: "低", medium: "中", high: "高",
  xhigh: "超高", max: "最大", ultra: "极高", persistent: "持续",
};

function modelFor(account: CodexStatus | null, id: string) {
  return account?.models?.find(m => m.id === (id || account.defaultModel));
}

export function modelText(account: CodexStatus | null, choice: CodexChoice) {
  const current = modelFor(account, choice.model);
  const effort = choice.effort || current?.preferred;
  if (!current || !effort) return "Codex 订阅" + (choice.model ? " · " + choice.model : "");
  return "Codex · " + current.label + " · " + (effortNames[effort] || effort);
}

function ModelPicker({account, saved, disabled, apply}: {
  account: CodexStatus;
  saved: CodexChoice;
  disabled: boolean;
  apply: (choice: CodexChoice) => void;
}) {
  const [draft, setDraft] = useState(saved);
  const current = modelFor(account, draft.model);
  const effort = draft.effort || current?.preferred;
  const valid = current && effort && current.efforts.includes(effort);
  const dirty = draft.model !== saved.model || draft.effort !== saved.effort;
  const defaultModel = modelFor(account, "");
  function select(model: string) {
    const next = modelFor(account, model);
    setDraft({model, effort: next?.efforts.includes(draft.effort) ? draft.effort : ""});
  }
  return (
    <div className="modelPicker">
      <label>
        模型
        <select value={draft.model} disabled={disabled} onChange={e => select(e.target.value)}>
          <option value="" disabled={!defaultModel}>跟随 Codex · {defaultModel?.label || "不可用"}</option>
          {!current && draft.model && <option value={draft.model} disabled>{draft.model}（不可用）</option>}
          {account.models.map(m => <option key={m.id} value={m.id}>{m.label}</option>)}
        </select>
      </label>
      <div className="serviceHead">
        <span>推理强度</span>
        {effort && <span className="effortCode">{effort}</span>}
      </div>
      <div className="efforts" role="group" aria-label="推理强度">
        {current?.efforts.map(level => (
          <button key={level} title={level} disabled={disabled} aria-pressed={level === effort}
            onClick={() => setDraft({...draft, effort: level})}>
            {effortNames[level] || level}
          </button>
        ))}
      </div>
      {!valid && <p className="red">当前设置不可用，请重新选择模型或推理强度。</p>}
      <div className="serviceHead">
        <button className="link" disabled={disabled || !defaultModel}
          onClick={() => setDraft({model: "", effort: ""})}>恢复默认</button>
        <button className="primary" disabled={disabled || !valid || !dirty} onClick={() => apply(draft)}>
          {dirty ? "保存模型设置" : "已保存"}
        </button>
      </div>
    </div>
  );
}

export function accountText(account: CodexStatus | null) {
  if (!account) return "正在检查 Codex";
  if (account.signedIn)
    return "ChatGPT " + (account.plan ? account.plan[0].toUpperCase() + account.plan.slice(1) + " · " : "") + "已登录";
  if (account.issue === "missing") return "未找到 Codex CLI";
  if (account.issue === "login") return "请登录 ChatGPT";
  return "Codex 暂不可用";
}

function duration(minutes: number | null, i: number) {
  if (!minutes) return i ? "长期额度" : "短期额度";
  if (minutes === 10080) return "每周额度";
  return (minutes % 60 ? minutes + " 分钟" : minutes / 60 + " 小时") + "额度";
}

export function Services({catalog, account, checking, signingIn, blocked, choose, refresh, login, applyModel}: {
  catalog: Catalog;
  account: CodexStatus | null;
  checking: boolean;
  signingIn: boolean;
  blocked: boolean;
  choose: (provider: Provider) => void;
  refresh: () => void;
  login: () => void;
  applyModel: (choice: CodexChoice) => void;
}) {
  const codex = catalog.provider === "codex";
  return (
    <section className="services">
      <div className="serviceHead">
        <strong>模型服务</strong>
        <button className="link" onClick={refresh} disabled={checking || signingIn}>
          <RefreshCw className={checking ? "spin" : ""} />刷新模型和额度
        </button>
      </div>
      <div className="serviceSwitch">
        <button aria-pressed={codex} disabled={blocked} onClick={() => choose("codex")}>
          {codex && <Check />} Codex 订阅
        </button>
        <button aria-pressed={!codex} disabled={blocked || !catalog.configured} onClick={() => choose("api")}>
          {!codex && <Check />} API 按量付费
        </button>
      </div>
      {codex ? <>
        <div className="accountName">{accountText(account)}</div>
        {account?.signedIn && (account.models?.length ?
          <ModelPicker account={account} saved={catalog.selection} disabled={blocked}
            key={JSON.stringify(catalog.selection)} apply={applyModel} /> :
          <p>暂未获取到可用模型，请刷新模型和额度。</p>)}
        {account?.signedIn && account.windows.map((w, i) => (
          <div className="limitWindow" key={i}>
            <div className="serviceHead">
              <strong>{duration(w.minutes, i)}</strong>
              <b>剩余 {w.remaining}%</b>
            </div>
            <progress value={w.remaining} max={100} className={w.remaining <= 15 ? "low" : ""} />
            {w.reset && <span>{new Date(w.reset * 1000).toLocaleString("zh-CN", {
              month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"
            })} 重置</span>}
          </div>
        ))}
        {account?.signedIn && !account.windows.length && <p>暂未获取到剩余额度，请稍后刷新。</p>}
        {account?.issue === "login" && <button className="outline" onClick={login} disabled={blocked || signingIn}>
          {signingIn && <LoaderCircle className="spin" />}
          {signingIn ? "请在浏览器中完成登录" : "使用 ChatGPT 登录"}
        </button>}
        {account?.issue === "missing" && <p>请安装官方 Codex CLI，重启工作台后再登录。</p>}
        {account && !account.signedIn && !["missing","login"].includes(account.issue) &&
          <p>请检查网络和本机 Codex 配置，再刷新登录状态。</p>}
        <p>与本机 Codex 共用账号和额度。额度不足时暂停，不会自动切换到付费 API。</p>
      </> : <>
        <div className="accountName">{catalog.model} · {catalog.configured ? "已配置密钥" : "未配置密钥"}</div>
        <p>使用本机 .env 配置的 API 服务。修改配置后请重启工作台。发送或恢复任务可能产生费用。</p>
      </>}
      {!catalog.configured && codex && <p>如需使用 API，请先在 .env 配置密钥。</p>}
      <p>选择对整个工作台生效。下次发送或恢复时，当前需求和相关对话将交给所选服务。</p>
    </section>
  );
}
