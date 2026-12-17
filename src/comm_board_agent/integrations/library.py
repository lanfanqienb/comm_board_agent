"""Read geometry from a disposable, empty JLCEDA Pro session. No project access."""

import json
import re
from collections import Counter

from comm_board_agent.integrations.catalog import CODE

# Fixed program. User and model text never becomes code or a session identifier.
READ_GEOMETRY = """
const list = await eda.lib_Device.getByLcscIds(__CLI__.args.codes,undefined,true);
const rows = [];
for (const d of list) {
 const p=d.otherProperty || {};
 const code=p["Supplier Part"];
 if(!__CLI__.args.codes.includes(code)) continue;
 const s=d.symbolUuid, f=d.footprintUuid, lib=d.libraryUuid;
 const item={code,device:d.uuid,library:lib,name:d.name,model:p["Manufacturer Part"]||"",package:p["Supplier Footprint"]||"",
   symbol:s||"",footprint:f||"",pins:[],pads:[]};
 try {
  const sym = s && await eda.lib_Symbol.getGeometry(s,d.symbol?.libraryUuid || lib);
  const fp = f && await eda.lib_Footprint.getGeometry(f,d.footprint?.libraryUuid || lib);
  if(sym?.uuid===s) item.pins=(sym?.pins||[]).map(p=>({number:String(p.pinNumber||""),name:p.pinName||"",x:p.x,y:p.y,side:p.side}));
  if(fp?.uuid===f) item.pads=(fp?.pads||[]).map(p=>({number:String(p.padNumber||""),x:p.x,y:p.y}));
 } catch {}
 rows.push(item);
}
return rows;
"""


def lookup(codes, progress, cli=None):
    if not codes or any(not re.fullmatch(CODE, code) for code in codes):
        raise ValueError("请先取得有效的立创器件编号。")
    if cli is None:
        from comm_board_agent.cli import _eda

        cli = _eda()
    cli.timeout_seconds = 85
    progress("启动独立的无界面查库会话")
    result = cli._read("open", "--headless", "true")
    session = result.get("value") or {}
    sid = session.get("sessionId")
    if not result.get("ok") or not sid or session.get("headless") is not True or session.get("path"):
        raise ValueError("未能启动独立查库会话，请检查嘉立创 EDA 专业版及 CLI。")
    found = []
    try:
        for i in range(0, len(codes), 5):
            progress(f"正在读取符号与焊盘 {i + 1}–{min(i + 5, len(codes))} / {len(codes)}")
            res = cli._read(
                "invoke",
                "--session",
                sid,
                "--args",
                json.dumps({"codes": codes[i : i + 5]}),
                "--code",
                READ_GEOMETRY,
            )
            if not res.get("ok") or not isinstance(res.get("value"), list):
                raise ValueError("未能读取 EDA 库，请检查客户端版本与联网状态。已保留上次记录。")
            found.extend(res["value"])
    finally:
        if not cli._read("session", "close", "--session", sid, "--destroy").get("ok"):
            raise ValueError("临时查库会话未确认关闭，请在嘉立创 EDA 中检查。")
    return found


def verify(item, found, expected=()):
    entries = [d for d in found if d["code"] == item["code"]]
    key = lambda s: re.sub(r"\s+", "", s.upper())
    matches = [d for d in entries if key(d["model"]) == key(item["model"]) and d["model"]]
    if len(matches) != 1:
        return {
            "state": "pending",
            "issues": ["同编号下有多个匹配项" if matches else "未找到编号与完整型号均一致的库器件"],
            "pins": [],
            "pads": [],
        }
    d = matches[0]
    errors = []
    pending = []
    a = Counter(x["number"] for x in d["pins"])
    b = Counter(x["number"] for x in d["pads"])
    if not a or not b or not all(d.get(k) for k in ("device", "symbol", "footprint", "library")):
        pending.append("缺少符号、封装或完整几何数据")
    else:
        for diff, label in [(a.keys() - b.keys(), "缺焊盘"), (b.keys() - a.keys(), "缺符号脚")]:
            if diff:
                errors.append(label + " " + ", ".join(sorted(diff)[:16]))
        if "" in a or any(n > 1 for n in [*a.values(), *b.values()]):
            pending.append("存在空号或重复编号，请检查共用焊盘及机械孔")
        if expected:
            names = {pin["number"]: pin["name"] for pin in d["pins"]}
            if len(expected) != len(names):
                errors.append("引脚数量与试排封装不一致")
            for pad in expected:
                name = names.get(str(pad["number"]), "")
                if pad["pin"] not in re.split(r"[-/ ]", name.replace("_", "").upper()):
                    errors.append(f"{pad['number']} 脚需 {pad['pin']}，库中为 {name or '空'}")
    if not d.get("package") or not item.get("package"):
        pending.append("封装描述不完整")
    elif key(d["package"]) != key(item["package"]):
        pending.append("商城与库的封装描述不同，请复核尺寸及间距")
    return dict(d, state="fail" if errors else "pending" if pending else "pass", issues=errors + pending)
