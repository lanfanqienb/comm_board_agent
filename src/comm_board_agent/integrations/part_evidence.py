"""Evidence from allowlisted manufacturer PDFs. Never follow a supplied product link."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import re

import httpx

from comm_board_agent.reporting.extract import MAX_BYTES, read_pages

ST = "https://www.st.com/resource/en/datasheet/"
TI = "https://www.ti.com/lit/ds/symlink/"


def document(item):
    model = item["model"].upper()
    brand = item["brand"].upper().split("(")[0].strip()
    if brand in {"ST", "STMICROELECTRONICS"}:
        if re.fullmatch(r"STM32F103[CTRV][8B][TU][67](?:TR)?", model):
            return ST + "stm32f103c8.pdf", 10
        if re.fullmatch(r"STM32F103[RVZ][CDE]T[67](?:TR)?", model):
            return ST + "stm32f103re.pdf", 11
    if brand in {"TI", "TEXAS INSTRUMENTS"}:
        for pattern, name in [(r"TPS62130A?RGT[RT]?", "tps62130"),
                              (r"TPS62160(?:DSG|DGK)[RT]?", "tps62160"),
                              (r"SN74LVC541A(?:PW|DW|DB|NS)R?", "sn74lvc541a"),
                              (r"TMP117(?:AI|MAI|NAI)?(?:DRV|YBG)[RT]?", "tmp117")]:
            if re.fullmatch(pattern,model):
                return TI + name + ".pdf", 1
        if re.fullmatch(r"DRV8833(?:PW|PWP|RTY)R?", model):
            return TI + "drv8833.pdf", 5
        if re.fullmatch(r"DRV8848PWPR?", model):
            return TI + "drv8848.pdf", 1
    return None


APPLICATIONS={
    ST+"stm32f103c8.pdf":(36,"Figure 14. Power supply scheme","电源去耦与供电脚"),
    TI+"drv8833.pdf":(12,"Figure 7. Parallel Mode","并联接法示例，双路独立控制需另核对"),
    TI+"tps62130.pdf":(13,"Figure 9-1. 3-A Step-Down Converter","降压外围与工作条件"),
}

def application(url,data):
    if url not in APPLICATIONS:return []
    page,title,note=APPLICATIONS[url]
    try:
        text=read_pages(data,page,page)["pages"][0]["text"]
    except ValueError:
        return []
    for line in text.splitlines():
        if line.strip().startswith(title):
            return [dict(page=page,heading=note,quote=line.strip()[:190],application=True)]
    return []


def read_manufacturer(url, table):
    data = bytearray()
    with httpx.stream("GET", url, timeout=10, follow_redirects=False) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes(65536):
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ValueError("文件过大")
    first = read_pages(bytes(data), 1, 1)["pages"][0]["text"]
    other = ""
    if table > 1:
        try:
            other = read_pages(bytes(data), table, table)["pages"][0]["text"]
        except ValueError:
            pass
    ordering = ""
    order_page = {10: 104, 11: 135}.get(table)
    if order_page:
        try:
            ordering = read_pages(bytes(data), order_page, order_page)["pages"][0]["text"]
        except ValueError:
            pass
    return dict(time=datetime.now(timezone.utc).isoformat(), digest=sha256(data).hexdigest(),
                first=first, other=other, ordering=ordering, order_page=order_page,applications=application(url,bytes(data)))


def extract(item, doc, pdf):
    """Check variant and headings before parsing. An unrecognised table yields no fact."""
    url, table = doc
    model = item["model"].upper()
    stem = model[:11] if url.startswith(ST) else url.split("/")[-1].split(".")[0].upper()
    if stem=="TPS62130" and model.startswith("TPS62130A"):
        stem="TPS62130A"
    first = pdf["first"]
    if not re.search(r"\b" + re.escape(stem) + r"\b", first, re.I):
        return None
    facts = {}

    def fact(name, value, match, page=1):
        facts[name] = dict(value=value, page=page, quote=match.group().strip())

    if url.startswith(ST):
        supply = re.search(r"([\d.]+)\s+to\s+([\d.]+)\s*V application supply and I/Os", first)
        if supply:
            fact("voltage", list(map(float, supply.groups())), supply)
        freq = re.search(r"(\d+)\s*MHz maximum frequency", first)
        if freq:
            fact("frequency", int(freq[1]), freq)
        # Parse only a complete, unambiguous line for the documented column order.
        columns = "TCRV" if table == 10 else "RVZ"
        other = pdf["other"]
        heading = " ".join("STM32F103" + x + "x" for x in columns)
        gpio = re.search(r"^GPIOs( +\d+(?: +\d+)+) *$", other, re.M)
        if heading in other and gpio and len(gpio[1].split()) == len(columns):
            fact("pins", int(gpio[1].split()[columns.index(model[9])]), gpio, table)
            facts["pins"]["columns"] = heading
            # Channel counts are table-level capacity, never proof of a routable pin map.
            # The R column has a package-dependent exception in the medium-density table.
            channel_table = (r"Number of channels\s+2\s+(\d+) channels\s+2\s+(\d+) channels"
                             if table == 10 else
                             r"Number of channels\s+3\s+(\d+)\s+3\s+(\d+)\s+3\s+(\d+)")
            channels = re.search(channel_table, other)
            if channels and "12-bit" in other and "ADC" in other and model[9] in ("TC" if table == 10 else "RVZ"):
                fact("adc", int(channels[columns.index(model[9]) + 1]), channels, table)
                facts["adc"]["columns"] = " ".join("STM32F103" + c + "x" for c in columns[:len(channels.groups())])
        ordering = pdf.get("ordering", "")
        if "Ordering information" in ordering and "Flash memory size" in ordering:
            memory = re.search(r"^" + model[10] + r" = (\d+) Kbytes of Flash memory *$", ordering, re.M)
            if memory:
                fact("flash", int(memory[1]), memory, pdf["order_page"])
        rev = re.search(r"DS\d+ Rev \d+", first)
    else:
        bridges = re.search(r"Dual H-Bridge Motor Driver", first, re.I)
        if bridges:
            fact("bridges", 2, bridges)
        supply = re.search(r"([\d.]+)\s+to\s+([\d.]+)\s*V Operating Supply Voltage Range", first)
        if supply:
            fact("motorVoltage", list(map(float, supply.groups())), supply)
        elif table == 5:
            supply = re.search(r"VM Motor power supply voltage range\(1\) ([\d.]+) ([\d.]+) V", pdf["other"])
            if supply:
                fact("motorVoltage", list(map(float, supply.groups())), supply, table)
        if stem.startswith("TPS621"):
            vin = re.search(r"Input voltage range(?::| from) ([\d.]+) V to ([\d.]+) V",first,re.I)
            amps = re.search(r"Up to ([\d.]+)-A Output Current", first, re.I)
            if vin:
                fact("vin",list(map(float,vin.groups())),vin)
            if amps:
                fact("amps",float(amps[1])*1000,amps)
        if stem=="SN74LVC541A":
            vcc=re.search(r"Operates from ([\d.]+)V to ([\d.]+)V",first)
            if vcc:
                fact("voltage",list(map(float,vcc.groups())),vcc)
        rev = re.search(r"SLV[A-Z0-9]{4,10}", first)
    return dict(source="原厂手册", url=url, file=rev.group() if rev else url.split("/")[-1],
                time=pdf["time"], digest=pdf["digest"], identity=stem, facts=facts,
                passages=pdf.get("applications",[])+passages([dict(page=1,text=first)]))


def passages(pages):
    """Keep table context for human review. Do not mint ratings from unscoped text."""
    clues=[]
    seen=set()
    for page in pages:
        lines=page["text"].splitlines()
        for i,line in enumerate(lines):
            match=re.search(r"recommended operating conditions|absolute maximum ratings|supply (?:voltage|range)|"
                            r"input voltage|output current|operating temperature|electrical characteristics|"
                            r"工作电压|输出电流|极限参数|电气特性|推荐工作条件|供电电压|工作温度",line,re.I)
            if match and match[0].lower() not in seen:
                seen.add(match[0].lower())
                clues.append(dict(page=page["page"],heading=match[0],quote="\n".join(lines[i:i+2])[:220]))
            if len(clues)>=6:
                return clues
    return clues


def evidence(item, query, documents):
    doc = document(item)
    if doc:
        if doc not in documents:
            try:
                documents[doc] = read_manufacturer(*doc)
            except (ValueError, httpx.HTTPError, OSError):
                documents[doc] = None
        if documents[doc]:
            ref = extract(item, doc, documents[doc])
            if ref:
                return ref
    # A distributor attachment is a lead, not independent manufacturer verification.
    try:
        result = query("sheet", item["code"])
        text = "\n".join(page["text"] for page in result["pages"])
        if not result.get("stale") and re.search(
                r"(?<![a-z0-9])" + re.escape(item["model"]) + r"(?![a-z0-9])", text, re.I):
            return dict(source="商城规格书", file=result["file"], identity=item["model"],
                        time=result["time"], digest=result["digest"], facts={}, url="",passages=passages(result["pages"]))
    except ValueError:
        pass
    return None
