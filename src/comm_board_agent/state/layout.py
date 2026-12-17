"""Place functional groups, then shorten local networks without changing their endpoints."""

from collections import defaultdict
from itertools import combinations

from comm_board_agent.state import advisor


def place(sheet):
    """Layout uses EDA coordinates (Y up). Never infer connectivity from physical proximity."""
    for page in sheet["pages"]:
        _place_page(sheet, page)


def _place_page(sheet, page):
    parts = [p for p in sheet["parts"] if p["ref"] in page["refs"]]
    if not parts:
        return
    by = {d["ref"]: d for d in parts}
    codes = {d["code"]: d["ref"] for d in parts}
    frames = []
    notes = []
    page.update(frames=frames, captions=notes)

    def at(ref, x, y, rotation=0):
        if ref in by:
            by[ref].update(x=x, y=y, rotation=rotation)

    def note(x, y, text):
        notes.append({"x": x, "y": y, "text": text})

    def frame(x, y, w, h, label):
        frames.append({"x": x, "y": y, "width": w, "height": h})
        note(x + 16, y + h - 22, label)

    group = parts[0]["group"]
    if sheet["mode"] == "led":
        frame(95, 450, 790, 410, "01    指示灯   /   3.3 V 输入  ·  串联限流")
        note(115, 480, "J1   1 地   /   2 正        确认 LED 极性及亮度")
    elif not sheet["template"] and "C84681" in codes and sheet["mode"] != "manual" and len(parts) == 5:
        at(codes["C84681"], 485, 625)
        at("J1", 795, 735, 180)
        at("J2", 190, 610, 180)
        at("J3", 190, 770, 180)
        at("C1", 820, 555)
        frame(90, 422, 550, 465, "01    数据转换   /   CH340C")
        frame(665, 422, 330, 465, "02    外供 3.3 V   /   旁路")
        note(110, 460, "J2   D+   D−   GND      /      J3   TX   RX   GND   NC")
        note(680, 460, "需另核对 VBUS、静电防护和断电回灌")
    elif group == "repair":
        frame(70, 230, 620, 640, "01    缺失上拉    /    3.3 V")
        for i, d in enumerate(parts):
            at(d["ref"], 370, 780 - i * 86)
        note(90, 255, "试配前须确认总线电平及板外上拉。")
    elif not sheet["template"]:
        return
    elif group == "supply":
        at("J1", 135, 600, 180)
        at("D1", 305, 590, 180)
        at(codes["C780769"], 515, 600)
        at("C20", 332, 432)
        at("C21", 667, 735)
        at("L1", 766, 600)
        at("C22", 970, 480)
        at("C23", 970, 375)
        frame(
            65,
            275,
            1060,
            605,
            "01    2S 电池输入    /    防反接                         02    固定 3.3 V 同步降压                           03    输出储能",
        )
        note(
            88,
            310,
            "J1   1 正  /  2 空  /  3 地        板外电池保护及充电   ·   输入熔断和回灌钳位待核对",
        )
        note(880, 310, "22 µF × 2    /    核对偏压降容")
    elif group == "core":
        f4 = "C5269943" in codes
        at(codes.get("C5269943") or codes.get("C8734"), 285, 504 if f4 else 585)
        frame(62, 123 if f4 else 158, 445, 760 if f4 else 725, "01    主控   /   内部时钟   ·   SWD")
        if not f4:
            note(82, 190, "预留调试口     SWDIO  /  SWCLK  /  NRST")
        frame(525, 555, 585, 328, "02    下载与启动   /   复位滤波")
        at("J1", 685, 792)
        at("J2", 953, 782)
        for i, ref in enumerate(["R1", "R2", "C8"]):
            at(ref, 686 + 255 * (i // 2), 680 - 78 * (i % 2))
        note(848, 601, "J2   3V3  /  IO  /  GND  /  CLK  /  RST")
        frame(525, 158, 585, 375, "03    供电去耦   /   " + ("VCAP 独立旁路" if f4 else "数字与模拟电源"))
        for i, n in enumerate([1, 2, 3, 4, 5, 6, 7, 12, 13, 14, 15, 16] if f4 else [1, 2, 3, 4, 5, 6, 7]):
            at("C" + str(n), 647 + 188 * (i // 4), 450 - 78 * (i % 4))
    elif group == "motor":
        frame(70, 480, 655, 400, "01    双路 H 桥    /    双输入控制")
        frame(744, 480, 335, 400, "02    母线与内部旁路")
        frame(70, 162, 1009, 290, "03    使能、故障与观测   /   休眠默认拉低")
        at(codes["C50506"], 477, 700)
        at("J4", 195, 700, 180)
        at("J3", 908, 804)
        for i in range(3):
            at("C" + str(i + 9), 908, 710 - i * 86)
        at("J5", 885, 319)
        at("J94", 235, 319)
        at("R3", 552, 283)
        at("R4", 552, 368)
        note(93, 515, "J4    M1A  /  M1B  /  M2A  /  M2B        采样脚接地   ·   堵转与回灌待复核")
        note(93, 192, "禁止带载   ·   关断时请同时核对两路输入及休眠时序")
    elif group == "indicator":
        frame(80, 390, 790, 345, "01    电源状态指示    /    核对正向压降与亮度")
        at("R80", 298, 575)
        at("D80", 633, 575, 180)
    elif group == "ports":
        filters = sorted(r for r in by if r.startswith("R") and 30 <= int(r[1:]) < 40)
        divider = "R40" in by
        pairs = [(r, ("R" if divider else "C") + str(int(r[1:]) + 10)) for r in filters]
        jack = next(
            (
                d["ref"]
                for d in parts
                if d["ref"].startswith("J") and any(n.startswith("IN_ADC") for n in d["links"].values())
            ),
            None,
        )
        if (
            jack
            and pairs
            and len(pairs) <= 6
            and all(c in by for _, c in pairs)
            and len(by) - 2 * len(pairs) - 1 <= 5
        ):
            frame(65, 130, 325, 754, "01    通信与反馈")
            frame(
                408,
                130,
                705,
                754,
                "02    模拟输入    /    " + ("电阻分压" if divider else "逐路 RC 低通"),
            )
            at(jack, 502, 515, 180)
            for i, (r, c) in enumerate(pairs):
                y = 515 + (i - (len(pairs) - 1) / 2) * 108
                at(r, 772, y)
                at(c, 960, y)
            rest = [k for k in by if k != jack and all(k not in pair for pair in pairs)]
            for i, r in enumerate(rest):
                at(r, 248, 779 - i * 130)
            note(
                430,
                161,
                "输入幅度与 ADC 采样窗口待确认    /    " + ("核对过压保护" if divider else "RC 不能代替限压"),
            )
        elif "C2757850" in codes and len(parts) <= 5:
            frame(60, 390, 535, 465, "01    I²C 扩展   /   两路上拉")
            frame(613, 390, 404, 465, "02    温湿度采集   /   0x38")
            at("J6", 450, 585)
            at("R5", 219, 714)
            at("R6", 219, 526)
            at(codes["C2757850"], 820, 685)
            at("C30", 820, 520)
            note(82, 420, "J6    GND  /  3V3  /  SCL  /  SDA    ·    复核模块内置上拉")
        else:
            cols = min(4, max(2, (len(parts) + 3) // 4))
            for i, d in enumerate(parts):
                x, y = 68 + 270 * (i % cols), 694 - 194 * (i // cols)
                frame(x, y, 253, 174, f"{i + 1:02}    " + d["role"][:23])
                at(d["ref"], x + 153, y + 76)


def spans(w):
    return zip(w["line"], w["line"][1:])


def rect(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def touches(a, b, gap=0):
    return a[0] <= b[2] + gap and b[0] <= a[2] + gap and a[1] <= b[3] + gap and b[1] <= a[3] + gap


def body(d):
    x, y = d["x"], d["y"]
    w = max([10] + [abs(p["x"] - x) - 5 for p in d["pins"]])
    h = max([5] + [abs(p["y"] - y) + (-5 if p.get("side") in ("top", "bottom") else 4) for p in d["pins"]])
    return (x - w, y - h, x + w, y + h)


def measure(sheet, page):
    """Independent geometry pass, including unconnected pins, before native output."""
    parts = [p for p in sheet["parts"] if p["page"] == page]
    wires = [w for w in sheet["lines"] if w.get("page", 1) == page]
    blocks = [(d["ref"], body(d)) for d in parts]
    warnings = set()
    for (a, r), (b, t) in combinations(blocks, 2):
        if touches(r, t):
            warnings.add(f"{a} 与 {b} 器件区重叠")
    segments = []
    for w in wires:
        for a, b in spans(w):
            area = rect(a, b)
            if a == b or (a[0] != b[0] and a[1] != b[1]):
                warnings.add(w["net"] + " 存在非正交或零长线")
            if any(touches(area, r) for _, r in blocks):
                warnings.add(w["net"] + " 穿过器件区")
            for n, r in segments:
                if n != w["net"] and touches(r, area):
                    warnings.add(n + " 与 " + w["net"] + " 交叉")
            segments.append((w["net"], area))
    text = []
    for row in sheet["pages"][page - 1].get("captions", []):
        x, y = row["x"], row["y"]
        r = (x, y - 7, x + sum(10 if ord(c) > 127 else 5 for c in row["text"]), y + 7)
        if any(touches(r, b) for _, b in blocks + segments) or any(touches(r, b) for b in text):
            warnings.add("标注可能被遮挡 " + row["text"][:12])
        text.append(r)
    return {
        "wires": len(wires),
        "direct": sum(bool(w.get("direct")) for w in wires),
        "warnings": sorted(warnings),
    }


def route(sheet):
    """Join only proven same-net terminals. Preserve named tails when a path is obstructed."""
    for i, page in enumerate(sheet["pages"], 1):
        _connect_page(sheet, i, page)
    for i, page in enumerate(sheet["pages"], 1):
        others = defaultdict(list)
        for net, ids in sheet["crossings"].items():
            if i in ids and net not in ("GND", "V3V3"):
                for n in ids:
                    if n != i:
                        others[n].append(net)
        if page.get("frames"):
            for j, (n, nets) in enumerate(sorted(others.items())):
                page["captions"].append(
                    {"x": 78, "y": 99 - j * 22, "text": f"↔  P{n}    /    " + "    ".join(sorted(nets))}
                )
        page["quality"] = measure(sheet, i)
        page["digest"] = advisor.digest(
            [
                page["digest"],
                page.get("captions", []),
                page.get("frames", []),
                [w for w in sheet["lines"] if w.get("page", 1) == i],
            ]
        )


def _connect_page(sheet, i, page):
    if not page.get("frames") or sheet["mode"] == "led":
        return
    parts = [d for d in sheet["parts"] if d["page"] == i]
    pins = {p["key"]: p for d in parts for p in d["pins"]}
    index = {(p["x"], p["y"]): k for k, p in pins.items()}
    tails = {index[tuple(w["line"][0])]: w for w in sheet["lines"] if w.get("page", 1) == i}
    # Symbol libraries can use a different pin orientation. Don't force a route on such symbols.

    for w in tails.values():
        a, b = w["line"]
        if a[0] == b[0]:
            b[1] = a[1] + (1 if b[1] > a[1] else -1) * 38
        else:
            b[0] = a[0] + (1 if b[0] > a[0] else -1) * max(56, min(75, 7 * len(w["net"]) + 12))
    joined = []
    boxes = [body(d) for d in parts]

    def point(k):
        return [pins[k]["x"], pins[k]["y"]]

    def join(keys, path):
        if not all(k in tails for k in keys):
            return False
        net = tails[keys[0]]["net"]
        if any(tails[k]["net"] != net for k in keys):
            return False
        pts = []
        for p in path:
            if not pts or pts[-1] != p:
                pts.append(p)
        if len(pts) < 2:
            return False
        wire = {"net": net, "page": i, "line": pts, "direct": True}
        for a, b in spans(wire):
            if a[0] != b[0] and a[1] != b[1]:
                return False
            area = rect(a, b)
            if any(touches(area, r, 1) for r in boxes):
                return False
            if any(touches(area, (*point(k), *point(k)), 1) for k, p in pins.items() if p["net"] != net):
                return False
            if any(
                touches(area, rect(c, d), 3)
                for w in [*tails.values(), *joined]
                if w["net"] != net
                for c, d in spans(w)
            ):
                return False
        for k in keys:
            del tails[k]
        joined.append(wire)
        return True

    def pair(a, b, *via):
        if a in tails and b in tails:
            return join([a, b], [point(a), *via, point(b)])

    def bus(keys, x):
        keys = [k for k in keys if k in tails]
        if len(keys) < 2:
            return
        lo, hi = sorted(keys, key=lambda k: point(k)[1])[:: len(keys) - 1]
        if pair(lo, hi, [x, point(lo)[1]], [x, point(hi)[1]]):
            for k in keys:
                if k in tails:
                    join([k], [point(k), [x, point(k)[1]]])

    for d in parts:
        ref = d["ref"]
        if d["code"] == "C780769":
            pair("J1.1", "D1.2")
            if pair("D1.1", ref + ".3"):
                k = ref + ".2"
                if k in tails and ref + ".3" in pins and pins[k]["net"] == pins[ref + ".3"]["net"]:
                    join([k], [point(k), [423, 600], [423, 590]])
                if "C20.1" in tails and pins["C20.1"]["net"] == pins["D1.1"]["net"]:
                    join(["C20.1"], [point("C20.1"), [245, 432], [245, 505], [380, 505], [380, 590]])
            pair(ref + ".6", "C21.1", [596, 610], [596, 735])
            if (
                pair(ref + ".5", "L1.1")
                and "C21.2" in tails
                and pins["C21.2"]["net"] == pins[ref + ".5"]["net"]
            ):
                join(["C21.2"], [point("C21.2"), [710, 735], [710, 600]])
            if pair("L1.2", "C23.1", [870, 600], [870, 375]):
                for key, via in [
                    ("C22.1", [[870, 480]]),
                    (ref + ".1", [[412, 610], [412, 806], [870, 806], [870, 600]]),
                ]:
                    if key in tails and pins[key]["net"] == pins["L1.2"]["net"]:
                        join([key], [point(key), *via])
            bus(["C22.2", "C23.2"], 1055)
    for x in (647, 835, 1023):
        bank = [d["ref"] for d in parts if d["group"] == "core" and d["x"] == x and d["ref"].startswith("C")]
        for n, dx, net in (("1", -68, "V3V3"), ("2", 68, "GND")):
            bus([r + "." + n for r in bank if pins.get(r + "." + n, {}).get("net") == net], x + dx)
    # Adjacent terminals in a local signal chain, e.g. an ADC filter, VCP, I²C or reset.
    candidates = defaultdict(list)
    for key, w in tails.items():
        if w["net"] not in ("GND", "VM", "V3V3", "BAT_IN"):
            candidates[w["net"]].append(key)
    for keys in candidates.values():
        for a, b in combinations(sorted(keys, key=lambda k: point(k)[0]), 2):
            if a not in tails or b not in tails:
                continue
            x, y = point(a)
            u, v = point(b)
            if tails[a]["line"][1][0] <= x or tails[b]["line"][1][0] >= u or not 78 <= u - x <= 430:
                continue
            if y == v:
                pair(a, b)
            elif abs(v - y) <= 300:
                mid = (x + u) // 2
                for bend in [mid, mid - 30, mid + 30, mid - 55, mid + 55]:
                    if x + 20 < bend < u - 20 and pair(a, b, [bend, y], [bend, v]):
                        break
    sheet["lines"] = [w for w in sheet["lines"] if w.get("page", 1) != i] + joined + list(tails.values())
