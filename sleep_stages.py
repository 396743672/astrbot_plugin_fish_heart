"""睡眠阶段：由入睡/起床时间现算的四阶段派生量（不落库、不靠 tick）。

复用已有作息的 (bed_ts, wake_ts) 窗口，按真实睡眠结构排布：
一个周期 90 分钟，N1 刚入睡 → N2 浅层 → N3 深度 → N2 → REM；
前半夜深睡多、后半夜 REM 多。阶段只作派生，重启、休眠、时钟跳变都不漂。

四处会用到：只在 REM 段做梦、深睡恢复系数、深睡难叫醒、醒后语气分档。
本模块只提供纯函数，不依赖 AstrBot、不读写文件、不掷随机数。
"""

from __future__ import annotations

from typing import Any

STAGE_KEYS = ("n1", "n2", "n3", "rem")
STAGE_CN = {"n1": "刚入睡", "n2": "浅层睡眠", "n3": "深度睡眠", "rem": "快速眼动"}

# 精力恢复系数：深睡那段补得最多，对上「前半夜睡扎实、后半夜容易醒」
ENERGY_BOOST = {"n1": 1.0, "n2": 1.2, "n3": 2.2, "rem": 1.3}
# 叫醒难度系数：深睡喊不动，刚躺下和 REM 一叫就应
WAKE_FACTOR = {"n1": 1.3, "n2": 0.8, "n3": 0.45, "rem": 1.1}

CYCLE_MINUTES = 90
N1_MINUTES = 8
DEEP_MAX_MINUTES = 36
DEEP_DECAY = 0.28
REM_BASE_MINUTES = 10
REM_GROW_MINUTES = 6
REM_MAX_MINUTES = 28
MAX_CYCLES = 24
NOON_REM_MINUTES = 8


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _cycle(c: int) -> list[tuple[str, float]]:
    """第 c 个周期的分段：N1 → N2 → N3 → N2 → REM。"""
    head_n1 = N1_MINUTES if c == 0 else 0
    deep = max(0, min(DEEP_MAX_MINUTES,
                      round(DEEP_MAX_MINUTES * (1 - DEEP_DECAY * c)))) if DEEP_MAX_MINUTES else 0
    rem = max(REM_BASE_MINUTES,
              min(REM_MAX_MINUTES, REM_BASE_MINUTES + REM_GROW_MINUTES * c)) if REM_MAX_MINUTES else 0
    rest = CYCLE_MINUTES - head_n1 - deep - rem
    if rest < 6:
        # 深睡/REM 配置过长时先压 REM 再压深睡，别让浅睡消失
        over = 6 - rest
        take = min(over, rem)
        rem -= take
        over -= take
        take = min(over, deep)
        deep -= take
        rest = max(2, CYCLE_MINUTES - head_n1 - deep - rem)
    before = round(rest * 0.6)
    after = rest - before
    out: list[tuple[str, float]] = []
    if head_n1:
        out.append(("n1", float(head_n1)))
    out.append(("n2", float(before)))
    if deep:
        out.append(("n3", float(deep)))
    if after:
        out.append(("n2", float(after)))
    if rem:
        out.append(("rem", float(rem)))
    return out


def _noon(total_min: float) -> list[tuple[str, float]]:
    """午睡只走浅睡，尾巴上给一小段轻 REM（梦短、醒来只记得一句）。"""
    n1 = min(float(N1_MINUTES), max(0.0, total_min * 0.2))
    rem = min(NOON_REM_MINUTES, max(0.0, total_min - n1)) if total_min >= 30 else 0.0
    n2 = max(0.0, total_min - n1 - rem)
    out: list[tuple[str, float]] = []
    if n1 > 0:
        out.append(("n1", n1))
    if n2 > 0:
        out.append(("n2", n2))
    if rem > 0:
        out.append(("rem", rem))
    return out


def build_plan(bed_ts: float, wake_ts: float, *, kind: str = "night") -> list[dict]:
    """整段睡眠计划 → [{key,label,start,end,cycle}]，覆盖 bed_ts → wake_ts。"""
    try:
        bed = int(bed_ts or 0)
        wake = int(wake_ts or 0)
    except (TypeError, ValueError):
        return []
    if bed <= 0 or wake <= bed:
        return []
    total_min = (wake - bed) / 60.0
    minutes: list[tuple[str, float, int]] = []
    if kind == "nap":
        minutes = [(key, length, 0) for key, length in _noon(total_min)]
    else:
        covered = 0.0
        c = 0
        while covered < total_min - 0.01 and c < MAX_CYCLES:
            chunk = _cycle(c)
            minutes.extend((key, length, c) for key, length in chunk)
            covered += sum(length for _, length in chunk)
            c += 1

    plan: list[dict] = []
    cursor = bed
    for key, length, c in minutes:
        if cursor >= wake:
            break
        end = min(wake, cursor + int(round(length * 60)))
        if end <= cursor:
            continue
        plan.append({"key": key, "label": STAGE_CN.get(key, key),
                     "start": cursor, "end": end, "cycle": c})
        cursor = end
    if plan and plan[-1]["end"] < wake:
        plan[-1]["end"] = wake
    return plan


def at(bed_ts: float, wake_ts: float, *, kind: str = "night",
       now: float | None = None) -> dict | None:
    """某一刻处在哪个阶段；睡醒/没睡时返回 None。"""
    plan = build_plan(bed_ts, wake_ts, kind=kind)
    if not plan:
        return None
    now_ts = int(now if now is not None else __import__("time").time())
    if now_ts >= plan[-1]["end"]:
        return None  # 已睡醒
    index = 0
    if now_ts < plan[0]["start"]:
        # 时钟回拨 / 提前查询：按刚躺下算，别报成最后一段
        now_ts = plan[0]["start"]
    for i, seg in enumerate(plan):
        if seg["start"] <= now_ts < seg["end"]:
            index = i
            break
    seg = plan[index]
    span = max(1, seg["end"] - seg["start"])
    return {
        **seg,
        "progress": round(_clamp((now_ts - seg["start"]) / span, 0.0, 1.0), 3),
        "index": index,
        "count": len(plan),
        "remaining": max(0, seg["end"] - now_ts),
    }


def stats(plan: list[dict]) -> dict[str, int]:
    """各阶段总分钟数。"""
    out: dict[str, int] = {key: 0 for key in STAGE_KEYS}
    for seg in plan or []:
        key = seg.get("key")
        if key in out:
            out[key] += int(round((int(seg.get("end") or 0) - int(seg.get("start") or 0)) / 60))
    return out


def energy_factor(stage: dict | None) -> float:
    if not stage:
        return 1.0
    return ENERGY_BOOST.get(str(stage.get("key") or ""), 1.0)


def wake_factor(stage: dict | None) -> float:
    if not stage:
        return 1.0
    return WAKE_FACTOR.get(str(stage.get("key") or ""), 1.0)


def can_dream(stage: dict | None) -> bool:
    """只在 REM 段做梦——这是「长夜如梦」的核心红线。"""
    return bool(stage) and str(stage.get("key") or "") == "rem"


def had_rem(plan: list[dict]) -> bool:
    """整段睡眠里是否真的出现过 REM 段。"""
    return any(str((seg or {}).get("key") or "") == "rem" for seg in plan or [])


def last_rem(plan: list[dict]) -> dict | None:
    """最后一段 REM；提示词据此标注「接近清晨的梦」。"""
    for seg in reversed(plan or []):
        if str((seg or {}).get("key") or "") == "rem":
            return seg
    return None


def dream_allowed(bed_ts: float, wake_ts: float, *, kind: str = "night") -> tuple[bool, dict | None]:
    """本次睡眠是否允许做梦。

    保留「醒后织一次梦」的既有形态：不逐 REM 段落库，而是用整夜计划判定
    这一觉是否经历过 REM。有 REM 才回到原概率掷梦，没有（极短睡眠、
    通宵、短午睡）直接不做梦。返回 (是否放行, 最后一段 REM)。
    """
    plan = build_plan(bed_ts, wake_ts, kind=kind)
    if not plan or not had_rem(plan):
        return False, None
    return True, last_rem(plan)


def describe(stage: dict | None) -> str:
    if not stage:
        return ""
    return f"{stage.get('label') or ''} · 第 {int(stage.get('cycle') or 0) + 1} 个周期"


def seq(plan: list[dict], *, now: float | None = None, horizon: int = 0) -> list[dict]:
    """给甘特条用：当前段往后的一段序列。"""
    if not plan:
        return []
    now_ts = int(now if now is not None else __import__("time").time())
    limit = now_ts + int(horizon) if horizon else plan[-1]["end"]
    picked = [seg for seg in plan if seg["end"] > now_ts and seg["start"] < limit]
    return picked or [plan[-1]]


def normalize(raw: Any) -> dict[str, Any]:
    """阶段是派生量，不落库；这里只保留一个开关状态供配置读取兜底。"""
    return {"enabled": bool(raw.get("enabled", True))} if isinstance(raw, dict) else {"enabled": True}
