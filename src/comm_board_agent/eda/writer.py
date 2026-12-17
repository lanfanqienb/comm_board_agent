"""Create a fresh local folder project, then verify it in a second disposable editor."""

import base64
import io
import json
import re
import shutil
import tempfile
import time
import zipfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4


def initialize(root: Path, pages=None):
    # Only ever create new names. No import, replacement or selection of an existing project.
    name = "Workbench-" + uuid4().hex[:12]
    folder = root / name
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / (name + ".eprj3")
    base = folder / "sch" / "Schematic1"
    base.mkdir(parents=True)
    owner = uuid4().hex
    board, sch, page, client = [uuid4().hex[:16] for _ in range(4)]
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ts = int(time.time() * 1000)
    version = {"updateTime": ts, "version": str(ts)}
    profile = {
        "boards": {board: {"uuid": board, "title": "Board1", "zIndex": 1}},
        "schematics": {sch: dict(uuid=sch, name="Schematic1", board=board, source="", **version)},
        "sheets": {page: dict(uuid=page, title="P1", schematic_uuid=sch, zIndex=1, source="", **version)},
        "owner": {"uuid": owner},
        "pcbs": {},
        "panels": {},
        "blockSymbols": {},
        "simSchematics": {},
        "simulations": {},
    }
    documents = []
    for i, info in enumerate(pages or [{"title": "P1"}], 1):
        uid = page if i == 1 else uuid4().hex[:16]
        name_on_disk = f"P{i}"
        profile["sheets"][uid] = dict(
            uuid=uid, title=name_on_disk, schematic_uuid=sch, zIndex=i, source="", **version
        )
        documents.append((base / (name_on_disk + ".esch2"), uid, info["title"]))
    manifest = {
        "name": name,
        "owner_uuid": owner,
        "creator_uuid": owner,
        "modifier_uuid": owner,
        "created_at": now,
        "updated_at": now,
        "content": "",
        "archive": False,
        "cbb_project": 0,
        "thumb": "",
        "ticket": 1,
        "g_ticket": 1,
        "boards": [],
        "block_symbol_attrs_groups": {},
        "default_sheet": "",
        "branch_uuid": "",
        "pcb_count": 0,
        "format": "folder",
        "profile": profile,
        "config": {"defaultSheet": "", "settings": {}},
    }
    path.write_text(json.dumps(manifest, indent=2), "utf8")

    def doc(kind, uid, meta):
        body = dict(docType=kind, client=client, uuid=uid, editVersion="2.3.0", user={}, **version)
        rows = [
            ({"type": "DOCHEAD", "ticket": 1}, body),
            ({"type": "META", "ticket": 1, "id": "META"}, dict(source="", **meta)),
        ]
        if kind == "SCH_PAGE":
            rows.append(
                (
                    {"type": "CANVAS", "ticket": 2, "id": "CANVAS"},
                    {
                        "originX": 0,
                        "originY": 0,
                        "yAxisDirection": "up",
                        "unit": "mm",
                        "gridXSize": 10,
                        "gridYSize": 10,
                        "snapXSize": 0.5,
                        "snapYSize": 0.5,
                    },
                )
            )
        return "".join(
            json.dumps(h, separators=(",", ":")) + "||" + json.dumps(b, separators=(",", ":")) + "|\n"
            for h, b in rows
        )

    (base / "Schematic1.ecfg").write_text(
        doc("SCH", sch, {"title": "Schematic1", "board": board, "zIndex": None}), "utf8", newline="\n"
    )
    (base / "Schematic1.evar").touch()
    for i, (sheet, uid, _) in enumerate(documents, 1):
        sheet.write_text(
            doc("SCH_PAGE", uid, {"title": sheet.stem, "schematic": sch, "zIndex": i}), "utf8", newline="\n"
        )
    if pages is None:
        return path, sheet, page
    return path, documents


# Only these fixed programs run. Project names, paths and session IDs are server-generated.
IDENTITY = """
const a=__CLI__.args;const pid=(await eda.dmt_Project.getCurrentProjectInfo()).uuid;
if(!pid||!await eda.dmt_Project.waitForReady(pid,15000))throw Error('PROJECT');
const [sc]=await eda.dmt_Schematic.getAllSchematicsInfo();const target=sc?.page.find(p=>p.uuid===a.page);if(!target)throw Error('IDENTITY');
const doc={projectId:pid,schematicName:sc.name,pageName:target.name};
function must(r){if (!r?.ok) throw Error(r?.error?.code||'SOURCE');return r.value;}
"""
OPEN = (
    """
if(!await eda.dmt_Project.waitForReady(undefined,20000)) throw Error('NOT_READY');
"""
    + IDENTITY
    + """
const tab=await eda.dmt_EditorControl.openDocument(a.page);
if(!tab || !await eda.dmt_EditorControl.activateDocument(tab) || !await eda.dmt_EditorControl.waitForDocumentReady(a.page,20000))throw Error('PAGE');
return {version:eda.sys_Environment.getEditorCurrentVersion(),page:a.page};
"""
)
ACTIVE = (
    IDENTITY
    + """
const focused=await eda.dmt_SelectControl.getCurrentDocumentInfo();
if(focused?.uuid!==a.page||!focused.tabId)throw Error("PAGE_CHANGED");
async function showBatch(){
 if(!a.show)return;
 must(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000}));
 if(!await eda.dmt_EditorControl.zoomToAllPrimitives(focused.tabId))throw Error("VIEWPORT");
}
"""
)
PLACE = (
    ACTIVE
    + """
const parts=[];
for(const item of a.items){
 const {name,libraryUuid,x,y,rotation,designator}=item;
 const c=must(await eda.sch_SourcePrimitiveComponent.add({...doc,name,libraryUuid,x,y,rotation,designator}));
 const g=must(await eda.sch_SourcePin.getGeometry({...doc,primitiveId:c.primitiveId}));
 for (const pin of g) if(item.nc.includes(String(pin.pinNumber))){
   must(await eda.sch_SourcePin.setNoConnect({...doc,primitiveId:c.primitiveId,pinId:pin.pinId,noConnect:true}));
 }
 parts.push({ref:c.designator,pins:g.map(p=>[String(p.pinNumber),p.x,p.y])});
}
await showBatch();
return parts;
"""
)
CONNECT = (
    ACTIVE
    + """
for(const w of a.items){
 const actual=must(await eda.sch_SourcePrimitiveWire.add({...doc,line:w.line,net:w.net}));
 if(actual.net!==w.net)throw Error("NET");
}
await showBatch();
return a.items.length;
"""
)
SAVE = (
    ACTIVE
    + """
for(const f of a.frames)must(await eda.sch_SourcePrimitiveRectangle.add({...doc,...f}));
for(const t of a.captions)must(await eda.sch_SourcePrimitiveText.add({...doc,...t,rotation:0}));
must(await eda.sch_SourcePrimitiveText.add({...doc,text:a.title,x:78,y:925,rotation:0}));
must(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000}));
if(!await eda.sch_Document.save())throw Error("SAVE");
const disk=must(await eda.sch_SourceDocument.waitForPersistReady({projectId:pid,timeoutMs:30000}));
await showBatch();
return {persisted:!disk.notApplicable && !disk.pendingDocs?.length};
"""
)
READ = (
    IDENTITY
    + """
must(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000}));
const layout=await eda.sch_Document.checkComponentOverlaps();
const drc=await eda.sch_Drc.check(false,false,false);
for(const designator of a.refs){
  const c=must(await eda.sch_SourcePrimitiveComponent.get({...doc,designator}));
  if(!c)throw Error('REF');
}
return {layout,drc,net:JSON.parse(await eda.sch_Netlist.getNetlist())};
"""
)


@contextmanager
def session(cli, path, page, *, visible=False):
    res = cli._read("open", "--headless", "false" if visible else "true", "--path", str(path))
    info = res.get("value") or {}
    sid = info.get("sessionId")
    if (
        not res.get("ok")
        or not sid
        or info.get("headless") is not (not visible)
        or Path(info.get("path") or "") != path
    ):
        raise ValueError("独立工程未能打开，请检查嘉立创 EDA 专业版。")

    def invoke(program, **data):
        result = cli._read(
            "invoke",
            "--session",
            sid,
            "--timeout",
            "85000",
            "--args",
            json.dumps({"page": page, **data}, separators=(",", ":")),
            "--code",
            program,
        )
        if not result.get("ok") or result.get("value") is None:
            if "VIEWPORT" in str(result.get("envelope", "")):
                raise ValueError("无法确认图页的显示范围。")
            if "PAGE_CHANGED" in str(result.get("envelope", "")):
                raise ValueError("绘制中的图页已切换，已停止操作。")
            raise ValueError("嘉立创客户端未返回有效结果，已停止本次操作。")
        return result["value"]

    try:

        def ready(program, **data):
            if program == OPEN:
                for delay in (1, 2, 3, 4):
                    try:
                        return invoke(program, **data)
                    except ValueError:
                        time.sleep(delay)
            return invoke(program, **data)

        yield ready
    finally:
        # Leave visible windows editable. Only destroy our own temporary hidden renderer.
        flags = () if visible else ("--destroy",)
        if not cli._read("session", "close", "--session", sid, *flags).get("ok"):
            raise ValueError("未确认结束绘图会话，请检查嘉立创客户端。")


def compare(parts, net):
    """Reject missing, duplicate and extra references or pins, even on otherwise matching nets."""
    expected = Counter()
    observed = Counter()
    for part in parts:
        ref = part["ref"]
        expected[(ref, part["code"], part["model"], part["package"])] += 1
        for pin in part["pins"]:
            expected[(ref, "#" + pin["number"], pin["name"], pin["net"])] += 1
    records = net.get("components", {})
    for entry in records.values() if isinstance(records, dict) else records:
        props = entry["props"]
        ref = props.get("Designator", "?")
        observed[
            (
                ref,
                props.get("Supplier Part", "?"),
                props.get("Manufacturer Part", "?"),
                props.get("Supplier Footprint", "?"),
            )
        ] += 1
        pins = entry.get("pinInfoMap", entry.get("pins", {}))
        for pin in pins.values() if isinstance(pins, dict) else pins:
            observed[
                (
                    ref,
                    "#" + str(pin.get("number", "?")),
                    pin.get("name", "?"),
                    "NC" if pin.get("net") == "" else pin.get("net") or "?",
                )
            ] += 1
    return [
        kind + " " + " · ".join(map(str, key))
        for kind, delta in [("缺少", expected - observed), ("多出", observed - expected)]
        for key in delta.elements()
    ]


def fingerprint(path):
    sheet = Path(path).parent / "sch" / "Schematic1" / "P1.esch2"
    if not Path(path).is_file() or not sheet.is_file():
        return ""
    try:
        h = sha256()
        for file in [Path(path), *sorted((Path(path).parent / "sch").rglob("*"))]:
            if file.is_file():
                h.update(str(file.relative_to(Path(path).parent)).encode())
                with file.open("rb") as fh:
                    while chunk := fh.read(1024 * 1024):
                        h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


PREVIEW = (
    IDENTITY
    + """
const file=await eda.sch_ManufactureData.getPngFile("sheet",{width:3200});
const bytes=new Uint8Array(await file.arrayBuffer());
const table='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
let s='';
for(let i=0;i<bytes.length;i+=3){let v=(bytes[i]<<16)|(bytes[i+1]<<8)|bytes[i+2];s+=table[(v>>18)&63]+table[(v>>12)&63]+(i+1<bytes.length?table[(v>>6)&63]:"=")+(i+2<bytes.length?table[v&63]:"=");}
return s;"""
)


def validate(cli, sheet):
    result = cli._read("format", "validate", "--file", str(sheet))
    value = result.get("value") or {}
    if not result.get("ok") or not value.get("ok"):
        raise ValueError("原理图文件格式检查未通过。")
    return value["summary"].get("warning", 0)


@contextmanager
def verification_session(cli, path, page, visible, digest):
    if not visible:
        with session(cli, path, page) as invoke:
            yield invoke
        return
    # Never open the user's editable directory in a second editor. Verify the exact saved bytes.
    with tempfile.TemporaryDirectory(prefix="sch-check-") as folder:
        copy = Path(folder) / path.name
        shutil.copyfile(path, copy)
        shutil.copytree(path.parent / "sch", copy.parent / "sch")
        if not digest or fingerprint(copy) != digest:
            raise ValueError("保存内容已变动，无法核对同一版本。")
        with session(cli, copy, page) as invoke:
            yield invoke


def pause_for_demo(mode, *, final=False):
    if mode == "demo":
        time.sleep(2.5 if final else 1.8)


def batch_size(count, limit, mode):
    if mode == "background":
        return limit
    groups = 6 if mode == "demo" else 3
    return min(limit, max(1, (count + groups - 1) // groups))


def write(root, circuit, progress, cli=None, *, draw_mode="background"):
    if draw_mode not in ("background", "live", "demo"):
        raise ValueError("请选择有效的绘图方式。")
    visible = draw_mode != "background"
    if circuit["errors"] or not circuit["parts"] or not circuit["lines"]:
        raise ValueError("请先处理原理图连线或查库问题。")
    if cli is None:
        from comm_board_agent.cli import _eda

        cli = _eda()
    cli.timeout_seconds = 100
    progress("初始化本地独立工程")
    pages = circuit.get("pages") or [{"title": circuit["title"]}]
    path, docs = initialize(root.resolve(), pages)
    first = docs[0][1]
    stage = "检查空白图页"
    try:
        for file, _, _ in docs:
            validate(cli, file)
        stage = "首次打开独立工程"
        with session(cli, path, first, visible=visible) as invoke:
            for number, (file, page, title) in enumerate(docs, 1):
                stage = f"打开 P{number} {title}"
                progress(stage)
                version = invoke(OPEN, page=page)["version"]
                parts = [d for d in circuit["parts"] if d.get("page", 1) == number]
                wires = [w for w in circuit["lines"] if w.get("page", 1) == number]
                if not parts:
                    raise ValueError("缺少本页器件")
                info = pages[number - 1]
                prefix = f"P{number}/{len(docs)} · "
                size = batch_size(len(parts), 6, draw_mode)
                for i in range(0, len(parts), size):
                    batch = parts[i : i + size]
                    stage = prefix + "放置并核对引脚 " + ", ".join(x["ref"] for x in batch)
                    progress(stage)
                    items = [
                        {
                            "name": x["name"],
                            "libraryUuid": x["library"],
                            "designator": x["ref"],
                            "x": x["x"],
                            "y": x["y"],
                            "rotation": x["rotation"],
                            "nc": [p["number"] for p in x["pins"] if p["net"] == "NC"],
                        }
                        for x in batch
                    ]
                    placed = invoke(PLACE, page=page, items=items, show=visible)
                    for d, actual in zip(batch, placed, strict=True):
                        pins = sorted([p["number"], p["x"], p["y"]] for p in d["pins"])
                        if actual["ref"] != d["ref"] or sorted(actual["pins"]) != pins:
                            raise ValueError("放置后的引脚位置与预览不一致。")
                    pause_for_demo(draw_mode)
                size = batch_size(len(wires), 32, draw_mode)
                for i in range(0, len(wires), size):
                    lines = wires[i : i + size]
                    stage = prefix + f"绘制导线 {i + len(lines)}/{len(wires)}"
                    progress(stage)
                    if invoke(CONNECT, page=page, items=lines, show=visible) != len(lines):
                        raise ValueError("导线数量不符。")
                    pause_for_demo(draw_mode)
                stage = prefix + "保存并等待文件同步"
                progress(stage)
                label = f"P{number}/{len(docs)}   {title}   /   {circuit.get('digest', '')[:8]}   /   评审草案 · 禁止直接投产"
                if not invoke(
                    SAVE,
                    page=page,
                    title=label,
                    show=visible,
                    frames=info.get("frames", []),
                    captions=info.get("captions", []),
                )["persisted"]:
                    raise ValueError("未确认写入磁盘。")
                pause_for_demo(draw_mode, final=True)
        stage = "校验保存后的文件"
        digest = fingerprint(path)
        if not digest:
            raise ValueError("无法读取本次保存的工程。")
        warnings = sum(validate(cli, file) for file, _, _ in docs)
        stage = "新会话重开并核对位号、料号和逐脚网络"
        progress(stage)
        checked = []
        errors = []
        parts = circuit["parts"]
        with verification_session(cli, path, first, visible, digest) as invoke:
            for number, (file, page, title) in enumerate(docs, 1):
                invoke(OPEN, page=page)
                refs = [d["ref"] for d in parts if d.get("page", 1) == number]
                actual = invoke(READ, page=page, refs=refs)
                layout = actual["layout"]
                if (
                    layout.get("pageUuid", page) != page
                    or layout["overlaps"]
                    or layout["uncheckedComponents"]
                    or layout["checkedCount"] != len(refs)
                ):
                    errors.append(f"P{number} 重叠、图页不一致或有器件未经检查。")
                if actual["drc"] is not True:
                    errors.append(f"P{number} 客户端常规 DRC 未通过。")
                checked.append(
                    {
                        "page": number,
                        "title": title,
                        "refs": refs,
                        "layout": layout,
                        "drc": actual["drc"],
                        "preview": False,
                    }
                )
            try:
                image = base64.b64decode(invoke(PREVIEW, page=page), validate=True)
                previews(path.parent, image, checked)
            except (OSError, TypeError, ValueError, zipfile.BadZipFile, RuntimeError):
                pass
        # The JLCEDA netlist spans the full schematic. Match complete endpoint multisets, including NC.
        errors.extend(compare(parts, actual["net"]))
        if visible and fingerprint(path) != digest:
            raise ValueError("回读期间工程有变动，已保留当前文件，请复核。")
        actual["pages"] = checked
        (path.parent / "readback.json").write_text(json.dumps(actual, ensure_ascii=False, indent=2), "utf8")
        return {
            "path": str(path),
            "preview": all(x["preview"] for x in checked),
            "pages": checked,
            "drawMode": draw_mode,
            "fileDigest": digest if visible else fingerprint(path),
            "client": version,
            "errors": errors,
            "warnings": warnings,
            "drc": all(x["drc"] is True for x in checked),
            "overlaps": sum(len(x["layout"]["overlaps"]) for x in checked),
            "count": sum(x["layout"]["checkedCount"] for x in checked),
            "pins": sum(len(x["pins"]) for x in parts),
            "nets": len(circuit["nets"]),
        }
    except (KeyError, TypeError, ValueError, OSError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "客户端数据或文件不可用。"
        raise ValueError(f"{stage}失败。{reason} 本次独立目录 {path.parent}，未标记为通过。") from None


def previews(folder, data, pages):
    """Read only the bounded PNG members. Never use ZIP names as paths."""

    def save(i, image):
        if image.startswith(b"\x89PNG\r\n\x1a\n"):
            (folder / ("schematic.png" if i == 1 else f"P{i}.png")).write_bytes(image)
            pages[i - 1]["preview"] = True

    if len(pages) == 1:
        save(1, data)
    else:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for entry in z.infolist():
                m = re.search(r"_(\d+)-P\1_.*\.png$", entry.filename)
                if m and 1 <= int(m[1]) <= len(pages) and entry.file_size < 30_000_000:
                    save(int(m[1]), z.read(entry))
