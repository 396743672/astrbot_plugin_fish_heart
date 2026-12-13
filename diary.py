"""她自己的日记：素材只来自真实记忆与梦（纯标准库、无 AstrBot 依赖）。

设计原则（对齐「从绫开始」的日记模块，但独立实现）：
- 一天一篇，写给自己看，不是给用户的报告；
- 素材只来自真实发生在身上的事：当天真实记忆 + 前一晚的梦 + 作息感觉，
  不写「精力 100」这类仪表盘读数，梦明确标注不是现实；
- 输入是纯数据，调用方负责从记忆插件/梦境状态取数并传给 collect_materials；
- 已存在默认不覆盖；重写需 force；钉住后不可被普通重写覆盖；
- 本模块只做数据整理与提示词拼装，不读写文件、不掷随机数、不调用 LLM。
"""

from __future__ import annotations

import json
import re
from typing import Any

MAX_KEEP = 180  # 约半年，按逻辑日裁剪

# 仪表盘读数：数字 + 状态词，或百分比，一律不进日记素材
_GAUGE_RE = re.compile(
    r"\d+\s*(?:%|％|点)?\s*(?:精力|疲惫|心情|好感|亲密|压力|等级|级|分)"
    r"|(?:精力|疲惫|心情|好感|亲密|压力|等级)\s*[:：]?\s*\d+"
    r"|\b(?:hp|mp|exp|lv)\s*[:：]?\s*\d+",
    re.IGNORECASE,
)
_ANY_DIGIT_RE = re.compile(r"\d")
_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*([\s\S]*?)\s*```\s*$", re.IGNORECASE)

_MOOD_WORDS = (
    ("开心", ("开心", "高兴", "愉快", "快乐", "笑", "甜")),
    ("期待", ("期待", "盼望", "想见", "好奇")),
    ("安心", ("安心", "踏实", "平静", "放松", "温暖")),
    ("感动", ("感动", "谢谢", "暖心", "鼻子酸")),
    ("低落", ("难过", "低落", "沮丧", "失落")),
    ("闷", ("闷", "郁", "堵", "不痛快")),
    ("疲惫", ("累", "疲", "困", "乏")),
)


def default_diary() -> dict[str, Any]:
    """空日记本：按 day -> entry 存，避免列表查找与误删。"""
    return {"entries": {}}


def normalize_diary(raw: Any) -> dict[str, Any]:
    """兼容旧数据与坏数据；裁剪到 MAX_KEEP。"""
    out = default_diary()
    if not isinstance(raw, dict):
        return out
    entries = raw.get("entries")
    if not isinstance(entries, dict):
        return out
    kept: dict[str, dict] = {}
    for key, value in entries.items():
        day = str(key or "").strip()
        if not day or not isinstance(value, dict):
            continue
        text = str(value.get("text") or "").strip()
        if not text:
            continue
        entry = {
            "day": day,
            "text": text[:2000],
            "mood": str(value.get("mood") or "平静")[:20],
            "pinned": bool(value.get("pinned", False)),
            "created": _safe_float(value.get("created")),
            "src": str(value.get("src") or "")[:20],
        }
        kept[day] = entry
    for day in sorted(kept, reverse=True)[:MAX_KEEP]:
        out["entries"][day] = kept[day]
    return out


def _safe_float(value: Any) -> float:
    try:
        v = float(value or 0.0)
        return v if v == v and v >= 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _clean_material(text: str, limit: int = 120) -> str:
    """去掉仪表盘读数与结构标记，保留叙述句。"""
    s = str(text or "").strip()
    s = _GAUGE_RE.sub("", s)
    s = re.sub(r"^[-*•·\d.、\s]+", "", s).strip()
    s = re.sub(r"\s{2,}", " ", s)
    return s[:limit].strip()


def collect_materials(
    *,
    memories: list[str] | None = None,
    dream_text: str = "",
    sleep: dict[str, Any] | None = None,
    mood: str = "",
    notes: list[str] | None = None,
) -> dict[str, Any]:
    """把真实记忆/梦/作息感觉分桶；数值读数一律滤掉。"""
    mem_rows = []
    for raw in memories or []:
        line = _clean_material(str(raw or ""))
        if len(line) >= 4 and not _ANY_DIGIT_RE.search(line):
            mem_rows.append(line)
    dream_rows: list[str] = []
    dream = _clean_material(str(dream_text or ""), limit=200)
    if len(dream) >= 4:
        dream_rows.append(dream)

    body: list[str] = []
    if isinstance(sleep, dict):
        label = _clean_material(str(sleep.get("label") or ""))
        if label:
            body.append(label)
        if sleep.get("rested") is True:
            body.append("睡得踏实")
        elif sleep.get("tired") is True:
            body.append("有点乏")

    note_rows = [
        "只写今天真实发生在自己身上的事，不要编造没有发生过的情节。",
        "梦里发生的事不是现实经历，可以写「我做了个梦」，但不要当成真的发生过。",
        *(str(x).strip() for x in (notes or []) if str(x).strip()),
    ]
    return {
        "memory": mem_rows[:8],
        "dream": dream_rows,
        "body": body[:4],
        "notes": note_rows,
        "mood": str(mood or "")[:20],
    }


def build_compose_prompt(bot_name: str, materials: dict[str, Any], *, mood: str = "") -> str:
    """拼装写日记提示词；所有素材都标注了来源与真实性。"""
    name = str(bot_name or "我").strip()
    head = f"你是{name}，在写只给自己看的日记。用第一人称「我」，像写给自己的本子，不是写给别人的报告。\n"
    blocks: list[str] = []
    mem = list(materials.get("memory") or [])
    if mem:
        blocks.append("【今天真实发生的事】\n" + "\n".join(f"- {x}" for x in mem[:8]))
    dream = list(materials.get("dream") or [])
    if dream:
        blocks.append("【昨晚的梦（梦不是现实，不要当成真的发生过）】\n" + "\n".join(f"- {x}" for x in dream[:1]))
    body = list(materials.get("body") or [])
    if body:
        blocks.append("【身体的感觉（只写感觉，不写数字）】\n" + "\n".join(f"- {x}" for x in body[:4]))
    notes = list(materials.get("notes") or [])
    if notes:
        blocks.append("\n".join(f"- {x}" for x in notes[:4]))
    use_mood = str(mood or materials.get("mood") or "").strip()
    if use_mood:
        blocks.append(f"今天的心情基调：{use_mood[:20]}。")
    rules = (
        "写作要求：\n"
        "1. 150–300 字，像真人写给自己的日记，可以只记一两件印象最深的事，不必面面俱到；\n"
        "2. 素材只来自上面列出的真实记忆、梦与身体感觉，不要编造没发生的事；\n"
        "3. 不要写「精力100」「疲惫85」这类仪表盘读数或任何数值状态，只写感觉；\n"
        "4. 梦只能写成「我做了个梦」，不能写成现实里真的发生过；\n"
        "5. 只输出 JSON：{\"text\":\"日记正文\",\"mood\":\"一两个字的的心情\"}，不要加解释。"
    )
    parts = [head]
    if blocks:
        parts.append("\n\n".join(blocks))
    parts.append(rules)
    return "\n\n".join(parts)


def parse_compose_result(raw: str) -> dict[str, str]:
    """模型输出解析：JSON 优先，非 JSON 整段当正文不丢。"""
    s = str(raw or "").strip()
    if not s:
        return {"text": "", "mood": ""}
    candidate = s
    m = _JSON_FENCE_RE.match(s)
    if m:
        candidate = m.group(1).strip()
    data = None
    if candidate.startswith("{"):
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                data = obj
        except (ValueError, TypeError):
            pass
    if data is None:
        # 退回：从整段里挖第一个完整 JSON 对象
        m2 = re.search(r"\{[\s\S]*\}", s)
        if m2:
            try:
                obj = json.loads(m2.group(0))
                if isinstance(obj, dict):
                    data = obj
            except (ValueError, TypeError):
                pass
    if data is not None:
        text = str(data.get("text") or "").strip()
        if text:
            # 模型显式给的心情优先保留；只有缺失时才从正文推断
            mood = str(data.get("mood") or "").strip()
            return {"text": text[:2000], "mood": mood[:20] if mood else _guess_mood(text)}
    cleaned = re.sub(r"^#+\s*", "", s).strip("「」『』\"' ")
    cleaned = re.sub(r"^日记\s*[：:]\s*", "", cleaned)
    return {"text": cleaned[:2000], "mood": _guess_mood(cleaned)}


def _guess_mood(raw_or_text: str) -> str:
    s = str(raw_or_text or "").strip()
    for mood, words in _MOOD_WORDS:
        if any(w in s for w in words):
            return mood
    return "平静" if not s else "平静"


def make_entry(day: str, text: str, mood: str = "", *, pinned: bool = False,
               created: float = 0.0, src: str = "") -> dict[str, Any]:
    """构造一篇日记条目。"""
    return {
        "day": str(day or "").strip(),
        "text": str(text or "").strip()[:2000],
        "mood": _guess_mood(mood)[:20],
        "pinned": bool(pinned),
        "created": _safe_float(created),
        "src": str(src or "")[:20],
    }


def add_entry(state: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """新增一篇；同一天已有则原样返回（不覆盖）。"""
    st = normalize_diary(state)
    day = str((entry or {}).get("day") or "").strip()
    if not day or day in st["entries"] or not str((entry or {}).get("text") or "").strip():
        return st
    st["entries"][day] = normalize_diary({"entries": {day: entry}})["entries"][day]
    return st


def rewrite_entry(state: dict[str, Any], day: str, text: str, mood: str = "",
                  *, force: bool = False) -> dict[str, Any]:
    """重写指定篇；钉住的除非 force 否则拒绝。"""
    st = normalize_diary(state)
    day = str(day or "").strip()
    cur = st["entries"].get(day)
    if cur is None or (cur.get("pinned") and not force):
        return st
    cur["text"] = str(text or "").strip()[:2000]
    if not cur["text"]:
        del st["entries"][day]
        return st
    cur["mood"] = _guess_mood(mood) if mood else _guess_mood(cur["text"])
    return st


def set_pinned(state: dict[str, Any], day: str, pinned: bool) -> dict[str, Any]:
    """钉住/解锁；钉住后不再被普通重写覆盖。"""
    st = normalize_diary(state)
    entry = st["entries"].get(str(day or "").strip())
    if entry is not None:
        entry["pinned"] = bool(pinned)
    return st


def delete_entry(state: dict[str, Any], day: str) -> dict[str, Any]:
    """只删指定篇；不存在则返回原对象（调用方据此判断是否有变更）。"""
    st = state if isinstance(state, dict) else default_diary()
    entries = st.get("entries")
    day = str(day or "").strip()
    if not isinstance(entries, dict) or day not in entries:
        return st
    out = {"entries": dict(entries)}
    out["entries"].pop(day, None)
    return out


def list_entries(state: dict[str, Any], *, limit: int = 20) -> list[dict[str, Any]]:
    """按日期倒序列出，允许 limit<=0 表示不裁剪。"""
    st = normalize_diary(state)
    rows = sorted(st["entries"].values(), key=lambda e: str(e.get("day") or ""), reverse=True)
    return rows[:max(1, int(limit))] if limit and limit > 0 else rows


DEFAULT_WRITE_TIME = "22:30"


def clean_write_time(value: Any) -> str:
    """只接受 HH:MM；非法值回落默认时间，避免配置写坏后不再写日记。"""
    text = str(value or "").strip()
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
        return DEFAULT_WRITE_TIME
    return text


def scheduled_now(now_dt: Any, write_time: str = DEFAULT_WRITE_TIME,
                  enabled: bool = True) -> bool:
    """是否到了今天的自动撰写时刻；关闭时永不自动写。"""
    if not enabled or now_dt is None:
        return False
    hh, mm = (int(part) for part in clean_write_time(write_time).split(":"))
    return (getattr(now_dt, "hour", 0) * 60 + getattr(now_dt, "minute", 0)) >= hh * 60 + mm


def filter_dream(materials: dict[str, Any], include_dream: bool = True) -> dict[str, Any]:
    """梦记开关只影响是否把前一晚的梦写进日记，不删真实记忆。"""
    out = dict(materials) if isinstance(materials, dict) else {}
    if not include_dream:
        out["dream_text"] = ""
    return out


def should_compose(state: dict[str, Any], day: str) -> bool:
    """这天还没写过就写；已有则不重复。"""
    st = state if isinstance(state, dict) else default_diary()
    entries = st.get("entries")
    return not (isinstance(entries, dict) and str(day or "").strip() in entries)


def for_panel(state: dict[str, Any], *, limit: int = 20) -> list[dict[str, Any]]:
    """面板只读视图：不暴露内部字段。"""
    return [
        {
            "day": e.get("day", ""),
            "text": e.get("text", ""),
            "mood": e.get("mood", ""),
            "pinned": bool(e.get("pinned")),
            "src": e.get("src", ""),
        }
        for e in list_entries(state, limit=limit)
    ]
