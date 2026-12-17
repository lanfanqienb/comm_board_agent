"""Regression cases for the GUI's local-only draft and assistance actions."""
from comm_board_agent import web
from comm_board_agent.state.drafts import number_releases
from test_web_workspace import PROJECT, PROJECT_URL, browser, propose, store


def post(c, route, **body):
    return c.post(PROJECT_URL + "/" + route, json=body)


def entry(view, field, text):
    question = next(q for q in view["questions"] if q["field"] == field)
    return dict(question=question["id"], digest=question["digest"], text=text)


def test_group_atomic_and_bound(store):
    propose(store, "USB 转 TTL UART", usb=True)
    with browser(store) as c:
        data = c.get(PROJECT_URL).json()
        assert not any(q["choice"] for q in data["questions"] if q["unit"] in ("V", "mA"))
        submit = dict(stamp=data["stamp"], revision=data["revisionId"])
        good = [entry(data, k, v) for k, v in [("board_power_source", "USB 供电"), ("input_voltage_v", "5 V"),
                                               ("input_current_budget_ma", "300 mA"), ("uart_framing", "8E1")]]
        for bad in [good[:2] + [good[0]], good[:2] + [dict(good[2], text="300 V")],
                    good[:2] + [dict(good[2], digest="old")]]:
            assert post(c, "answers", **submit, answers=bad).status_code == 409
            assert store.project_stamp(PROJECT) == data["stamp"]
        r = post(c, "answers", **submit, answers=good)
        assert r.is_success, r.text
        new = c.get(PROJECT_URL).json()
        assert new["revision"] == 2 and not new["confirmed"]
        assert len(new["messages"]) == len(data["messages"]) + 4
        assert any("8E1" in i["content"] for i in new["items"])
        assert post(c, "answers", **submit, answers=good).status_code == 409
        r = post(c, "restore", revision=data["revisionId"], stamp=new["stamp"])
        assert r.is_success, r.text
        restored = c.get(PROJECT_URL).json()
        assert len(restored["questions"]) == len(data["questions"])
        assert post(c, "answer", **good[0], stamp=restored["stamp"], revision=restored["revisionId"]).is_success


def test_history_and_releases(store):
    propose(store, "采样周期 10 秒", [("采样周期", "10", "秒")])
    with browser(store) as c:
        def get():
            return c.get(PROJECT_URL).json()

        def confirm(major=False):
            receipt = post(c, "preview", stamp=get()["stamp"]).json()["receipt"]
            assert post(c, "confirm", **receipt, major=major).is_success

        confirm()
        first = get()
        assert first["versions"][0]["release"] == "V1.0"
        old = first["revisionId"]
        assert post(c, "note", stamp=first["stamp"], revision=old, name="起点", note="调试").is_success
        assert get()["versions"][0]["name"] == "起点"
        propose(store, "采样周期 20 秒", [("采样周期", "20", "秒")], previous=web.RequirementsService(store, PROJECT).read_requirement_state(PROJECT))
        confirm()
        second = get()
        assert second["versions"][0]["release"] == "V1.1"
        for route in ("version", "restore", "note"):
            assert post(c, route, stamp=second["stamp"], revision="foreign", name="", note="").status_code == 409
        info = post(c, "version", stamp=second["stamp"], revision=old, against=second["revisionId"]).json()
        assert info["confirmed"] and info["changes"] and "V1.0" in info["html"]
        assert post(c, "restore", stamp=second["stamp"], revision=old).is_success
        assert not get()["confirmed"] and not get()["designReady"]
        assert get()["revision"] == 3 and get()["items"] == first["items"]
        assert post(c, "restore", stamp=second["stamp"], revision=old).status_code == 409
        confirm(True)
        assert get()["versions"][0]["release"] == "V2.0"
        assert number_releases([dict(revision_id=old), dict(revision_id="other", stage="pcb")], "pcb") == {"other": "V1.0"}


def test_consultation_no_analysis(store, monkeypatch):
    propose(store, "USB 转 TTL UART", usb=True)

    def reply(self, prompt, instructions):
        assert "什么是" in prompt and "只读" in instructions
        return dict(output_text="串行通信接口", usage=dict(input_tokens=10, output_tokens=5))

    monkeypatch.setattr(web.CodexProvider, "consult", reply)
    with browser(store) as c:
        data = c.get(PROJECT_URL).json()
        inputs = store.requirement_inputs(PROJECT)
        r = post(c, "turn", stamp=data["stamp"], prompt="什么是 UART？", consult=True, message_id="q1")
        assert r.is_success, r.text
        result = c.get(PROJECT_URL).json()
        assert data["versions"] == result["versions"] and inputs == store.requirement_inputs(PROJECT)
        latest = result["usage"]["recent"][0]
        assert (latest["input"], latest["output"], latest["kind"]) == (10, 5, "只咨询")
        assert result["tokens"] == data["tokens"] + 15 and result["messages"][-1]["text"] == "串行通信接口"


def test_workspace_guidance_survives_restart(store):
    with browser(store) as c:
        assert c.get("/api/projects").json()["mode"] == "beginner"
        assert c.post("/api/guidance/expert").is_success
        assert not c.post("/api/guidance/unknown").is_success
    with browser(store) as c:
        assert c.get("/api/projects").json()["mode"] == "expert"
        assert not store.list_projects()


def test_generic_choices_and_free_text_in_one_draft(store):
    propose(store, "电池供电的温度记录器", prompts=["对电池类型是否有要求？", "采样间隔是多少？"])
    with browser(store) as c:
        data = c.get(PROJECT_URL).json()
        questions = [q for q in data["questions"] if q["raw"] in ("对电池类型是否有要求？", "采样间隔是多少？")]
        assert len(questions) == 2
        assert all(not q["field"] for q in questions)
        assert not next(q for q in questions if "电池" in q["raw"])["choice"]
        entries = []
        for q in questions:
            if "电池" in q["prompt"]:
                text = "可更换干电池"
                assert [text, text] in q["options"]
            else:
                text = "每 37 秒一次"
            entries.append(dict(question=q["id"], digest=q["digest"], text=text))
        assert post(c, "answers", stamp=data["stamp"], revision=data["revisionId"], answers=entries).is_success
        result = c.get(PROJECT_URL).json()
        assert result["revision"] == 2 and not result["confirmed"]
        assert {q["id"] for q in result["questions"]} == ({q["id"] for q in data["questions"]}
                                                            - {q["id"] for q in questions})
        assert {msg["text"] for msg in result["messages"][-2:]} == {"可更换干电池", "每 37 秒一次"}


def test_consultation_failure_leaves_project_unchanged(store, monkeypatch):
    propose(store, "电池供电的温度记录器")

    def unavailable(*args):
        raise TimeoutError("provider failure")

    monkeypatch.setattr(web.CodexProvider, "consult", unavailable)
    with browser(store) as c:
        before = c.get(PROJECT_URL).json()
        r = post(c, "turn", stamp=before["stamp"], prompt="什么是采样间隔？", consult=True, message_id="q2")
        assert r.status_code == 409 and "provider failure" not in r.text
        after = c.get(PROJECT_URL).json()
        for key in ("stamp", "versions", "messages", "tokens"):
            assert before[key] == after[key]
