"""人生档案：出生年月 + 自定义事件时间线 → 年龄 / 人生阶段 / 日程身份。

纯标准库、纯函数、确定性、零 I/O。鱼心持有档案，selfie 只读派生出的身份。
默认阶段线按年龄推进；自定义事件（入学 / 毕业 / 工作 / 订婚 / 结婚 / 生娃）
以「年龄」或「YYYY-MM-DD 日期」给出，覆盖同类型的默认节点。
"""
from __future__ import annotations

from datetime import date

#: 默认人生阶段线（start 为起始年龄，含端点）。identity 由 identity_for_stage 派生。
DEFAULT_STAGES = (
    {"key": "infant", "label": "婴幼儿", "start": 0},
    {"key": "preschool", "label": "学龄前", "start": 3},
    {"key": "primary", "label": "小学", "start": 6},
    {"key": "middle", "label": "中学", "start": 12},
    {"key": "high", "label": "高中", "start": 15},
    {"key": "university", "label": "大学", "start": 18},
    {"key": "work", "label": "工作", "start": 22},
)

#: 事件类型 → 覆盖后的阶段；里程碑不改变身份主阶段（identity 仍是 work/free）。
EVENT_KINDS = frozenset({"enroll_primary", "enroll_middle", "enroll_high",
                         "enroll_university", "graduate", "work",
                         "engage", "marry", "child"})
_STAGE_BY_KIND = {
    "enroll_primary": "primary", "enroll_middle": "middle",
    "enroll_high": "high", "enroll_university": "university",
    "graduate": "work", "work": "work",
    "engage": "work", "marry": "work", "child": "work",
}
_KIND_LABEL = {
    "enroll_primary": "上小学", "enroll_middle": "上中学", "enroll_high": "上高中",
    "enroll_university": "上大学", "graduate": "毕业工作", "work": "开始工作",
    "engage": "订婚", "marry": "结婚", "child": "生娃",
}
#: 配置页中文标签 → 内部 kind，方便直接写「上大学:18」这类条目。
_KIND_ALIAS = {label: kind for kind, label in _KIND_LABEL.items()}
_KIND_ALIAS.update({
    "小学": "enroll_primary", "中学": "enroll_middle", "初中": "enroll_middle",
    "高中": "enroll_high", "大学": "enroll_university", "毕业": "graduate",
    "工作": "work",
})


def normalize_events(raw):
    """校验并规范化事件列表，非法项直接丢弃。

    支持两种输入：dict（kind + age/date）与字符串（"kind:age" / "kind:date"），
    字符串形式便于直接写进配置页的 list 字段。
    """
    if not isinstance(raw, list):
        return []
    out = []
    for row in raw:
        if isinstance(row, str):
            text = row.strip()
            if ":" not in text:
                continue
            kind, _, value = text.partition(":")
            row = {"kind": kind.strip(), "value": value.strip()}
        if not isinstance(row, dict):
            continue
        kind = row.get("kind")
        kind = _KIND_ALIAS.get(str(kind).strip(), kind)
        if kind not in EVENT_KINDS:
            continue
        item = {"kind": kind}
        age = row.get("age")
        if age is None and "value" in row:
            value = str(row.get("value") or "").strip()
            if value.isdigit():
                age = int(value)
            else:
                item["date"] = value
        if type(age) in (int, float) and age >= 0:
            item["age"] = int(age)
        elif "date" in item:
            dt = item["date"]
            if not (len(dt) == 10 and dt[4] == "-" and dt[7] == "-"):
                item.pop("date", None)
        else:
            dt = str(row.get("date") or "").strip()
            if len(dt) == 10 and dt[4] == "-" and dt[7] == "-":
                item["date"] = dt
        if "age" not in item and "date" not in item:
            continue
        out.append(item)
    return out


def age_on(birth_date, day):
    """按 YYYY-MM-DD 生日算当天周岁；生日仅 MM-DD 或非法时返回 None。"""
    raw = str(birth_date or "").strip()
    if len(raw) != 10 or raw[4] != "-" or raw[7] != "-":
        return None
    try:
        born = date.fromisoformat(raw)
        on = day if isinstance(day, date) else date.fromisoformat(str(day)[:10])
    except (ValueError, TypeError):
        return None
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def stage_for_age(age):
    """默认年龄 → 阶段（无自定义事件时使用）。"""
    stage = DEFAULT_STAGES[0]
    for candidate in DEFAULT_STAGES:
        if age >= candidate["start"]:
            stage = candidate
    return dict(stage)


def identity_for_stage(key):
    """阶段 → 日程身份：在读 student、工作 worker、其余 free。"""
    if key in ("primary", "middle", "high", "university"):
        return "student"
    if key == "work":
        return "worker"
    return "free"


def build_timeline(events, birth_date=""):
    """合并默认阶段线与自定义事件，返回按年龄升序的节点列表。"""
    nodes = [{"age": s["start"], "stage": s["key"], "label": s["label"],
              "identity": identity_for_stage(s["key"]), "source": "default"}
             for s in DEFAULT_STAGES]
    for ev in events:
        age = ev.get("age")
        if age is None and ev.get("date") and birth_date:
            born_age = age_on(birth_date, ev["date"])
            if born_age is not None:
                age = born_age
        if age is None:
            continue
        kind = ev["kind"]
        stage = _STAGE_BY_KIND.get(kind)
        if stage is None:
            continue
        nodes.append({"age": int(age), "stage": stage,
                      "label": _KIND_LABEL.get(kind, kind),
                      "identity": identity_for_stage(stage),
                      "source": "custom", "kind": kind})
    nodes.sort(key=lambda n: n["age"])
    return nodes


def profile(day, birth_date="", events=()):
    """生成人生档案快照；无有效生日时 valid=False、identity=free 供手动回落。"""
    age = age_on(birth_date, day)
    event_list = normalize_events(list(events or []))
    if age is None:
        return {"valid": False, "age": None, "stage": "", "stage_label": "",
                "identity": "free", "timeline": [], "milestones": [],
                "birth_date": str(birth_date or "")}
    timeline = build_timeline(event_list, birth_date)
    current = timeline[0]
    for node in timeline:
        if age >= node["age"]:
            current = node
    milestones = [ev["kind"] for ev in event_list
                  if ev["kind"] in ("engage", "marry", "child")
                  and (("age" in ev and age >= ev["age"])
                       or ("date" in ev and str(day) >= ev["date"]))]
    return {"valid": True, "age": age, "stage": current["stage"],
            "stage_label": current.get("label", ""), "identity": current["identity"],
            "timeline": timeline, "milestones": milestones,
            "birth_date": str(birth_date or "")}
