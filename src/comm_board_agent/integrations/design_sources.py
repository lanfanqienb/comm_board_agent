"""Read named application tables only from fixed manufacturer documents.
A match identifies a reference, never the suitability of a user's circuit.
"""

import re
from datetime import UTC, datetime
from hashlib import sha256

import httpx

from comm_board_agent.reporting.extract import MAX_BYTES, read_pages

DOCS = {
    "buck": (
        "AP63203 · 固定输出外围",
        13,
        "https://www.diodes.com/datasheet/download/AP63200-AP63201-AP63203-AP63205.pdf",
    ),
    "motor": ("DRV8833 · 双输入真值表", 9, "https://www.ti.com/lit/ds/symlink/drv8833.pdf"),
    "power": ("DRV8833 · VM 工作范围", 5, "https://www.ti.com/lit/ds/symlink/drv8833.pdf"),
    "pull": ("TI SLVA689A · I²C 上拉边界", 3, "https://www.ti.com/lit/an/slva689a/slva689a.pdf"),
    "pin": ("STM32F407 · LQFP100 引脚图", 44, "https://www.st.com/resource/en/datasheet/stm32f407ve.pdf"),
    "cpu": ("STM32F103 · 供电图", 36, "https://www.st.com/resource/en/datasheet/stm32f103c8.pdf"),
}


def applicable(sheet):
    codes = {p["code"] for p in sheet["parts"]}
    keys = []
    for code, items in [
        ("C780769", ["buck"]),
        ("C50506", ["motor", "power"]),
        ("C5269943", ["pin"]),
        ("C8734", ["cpu"]),
    ]:
        if code in codes:
            keys += items
    if any("I2C" in n and n.endswith("_SCL") for n in sheet["nets"]):
        keys.append("pull")
    return [
        {"key": k, "title": DOCS[k][0], "page": DOCS[k][1], "url": DOCS[k][2] + "#page=" + str(DOCS[k][1])}
        for k in keys
    ]


def parse(key, text):
    s = " ".join(text.split())
    if key == "buck":
        m = re.search(
            r"AP63203 Output Voltage \(V\) L \([µμ]H\) C1 \([µμ]F\) C2 \([µμ]F\) C3 \(nF\) 3\.3 3\.9 10 2 [x×] 22 100 Table 2\. Recommended Component Selections for AP63203",
            s,
        )
        if m:
            return "表 2 · 3.3 V，电感 3.9 µH，输入 10 µF，输出 2 × 22 µF，自举 100 nF。"
    if (
        key == "power"
        and "DRV8833" in s
        and re.search(r"VM Motor power supply voltage range.*?2\.7 10\.8 V", s)
    ):
        return "推荐 VM 工作范围 2.7 至 10.8 V。仍需核对瞬态与电机负载。"
    if key == "motor" and all(x in s for x in ["DRV8833", "0 1 L H Reverse", "1 0 H L Forward"]):
        return "IN1/IN2 为 01 时反转、10 时正转。仅拉低一侧不能确保停机。"
    if key == "pull" and all(x in s for x in ("SLVA689", "RP(min)", "0.8473", "IOL", "VOL(max)")):
        return "式 1 与 6 · 最小电阻受灌电流约束，最大电阻受上升时间与总线电容约束。"
    if key == "pin" and all(x in s for x in ("STM32F407xx", "LQFP100 pinout", "VCAP_1", "VCAP_2")):
        return "图 13 · LQFP100 引脚俯视图，含两个独立 VCAP。未据此确认全部复用功能。"
    if key == "cpu" and all(x in s for x in ("STM32F103", "Figure 14. Power supply scheme")):
        return "图 14 · 主控供电参考。需逐项复核 VDD、VDDA 和 VBAT。"
    return ""


def download(url):
    if url not in {d[2] for d in DOCS.values()}:
        raise ValueError("非指定文档")
    data = bytearray()
    with httpx.stream("GET", url, timeout=12, follow_redirects=False) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes(65536):
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ValueError("手册过大")
    return bytes(data)


def fetch(sheet, progress):
    cache = {}
    rows = applicable(sheet)
    for row in rows:
        key = row["key"]
        _, page, url = DOCS[key]
        progress("核对手册 · " + row["title"])
        row.update(checked=False, time=datetime.now(UTC).isoformat(), result="未能核对该页，保留待查状态。")
        try:
            if url not in cache:
                cache[url] = download(url)
            pdf = cache[url]
            row["sha256"] = sha256(pdf).hexdigest()
            fact = parse(key, read_pages(pdf, page, page)["pages"][0]["text"])
            if fact:
                row.update(checked=True, result=fact)
        except (ValueError, OSError, httpx.HTTPError, KeyError, IndexError):
            continue
    return rows
