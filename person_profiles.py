"""按用户隔离的九维影子档案：纯函数，不读写文件、不依赖 AstrBot。

鱼心原本的 `state["drives"]` 是「每份人格一份」的当前心情，给聊天语气和欲解锁用。
本模块维护另一份「每人一份」的影子档案：把每条消息对九维**实际生效的增量**也
记到说话人名下，用于「此刻」雷达按最近私聊对象自动切换，以及 selfie 衣库按人判断。
它不回写全局 drives，因此不会把一个人的亲密 100 污染到所有人和欲解锁阈值。
"""
from copy import deepcopy
import math
import re

DRIVES = (
    "attachment", "curiosity", "reflection", "duty", "social",
    "fatigue", "intimacy", "stress", "joy",
)
BASELINE = {
    "attachment": 45.0, "curiosity": 55.0, "reflection": 50.0,
    "duty": 50.0, "social": 45.0, "fatigue": 20.0,
    "intimacy": 40.0, "stress": 15.0, "joy": 50.0,
}
DECAY_RATE = {
    "attachment": 0.01, "curiosity": 0.04, "reflection": 0.03,
    "duty": 0.05, "social": 0.05, "fatigue": 0.06,
    "intimacy": 0.01, "stress": 0.10, "joy": 0.08,
}
KEY_MAX = 120
DEFAULT_TICK_MINUTES = 45.0


def clamp(v, lo=0.0, hi=100.0):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return lo
    if not math.isfinite(x):
        return lo
    return min(hi, max(lo, x))


def clean_key(value, label=""):
    """稳定档案键：优先 user_id，缺失时回落短标签，均清理控制字符。"""
    raw = str(value or "").strip()
    raw = re.sub(r"[\x00-\x1f\x7f]", "", raw)
    if raw:
        return raw[:KEY_MAX]
    raw = re.sub(r"\s+", " ", str(label or "").strip())
    return ("label:" + raw[:40]) if raw else ""


def new_profile(now, drives=None, label=""):
    base = dict(BASELINE)
    if isinstance(drives, dict):
        for k in DRIVES:
            base[k] = clamp(drives.get(k, base[k]))
    return {
        "drives": base,
        "label": str(label or "")[:40],
        "updated_at": float(now or 0.0),
        "last_private_at": 0.0,
        "last_any_at": 0.0,
    }


def decay_profile(profile, now, tick_minutes=DEFAULT_TICK_MINUTES):
    """按经过的心跳次数向基线回落；闭式解，和鱼心心跳的回落方式一致。"""
    if not isinstance(profile, dict):
        return profile
    now = float(now or 0.0)
    last = float(profile.get("updated_at") or now)
    minutes = max(0.0, (now - last) / 60.0)
    steps = minutes / max(1.0, float(tick_minutes or DEFAULT_TICK_MINUTES))
    if steps <= 0:
        return profile
    drives = profile.setdefault("drives", {})
    for k in DRIVES:
        cur = clamp(drives.get(k, BASELINE[k]))
        base = BASELINE[k]
        rate = DECAY_RATE.get(k, 0.05)
        drives[k] = base + (cur - base) * (1.0 - rate) ** steps
    profile["updated_at"] = now
    return profile


def apply_deltas(profile, applied, *, now=0.0, name="", is_private=False,
                 tick_minutes=DEFAULT_TICK_MINUTES, label=""):
    """把 `_apply_event` 实际生效的增量记到该用户档案；只动九维键。"""
    if not isinstance(profile, dict):
        return profile
    decay_profile(profile, now, tick_minutes)
    drives = profile.setdefault("drives", {})
    for k in DRIVES:
        delta = (applied or {}).get(k, 0.0)
        if delta:
            drives[k] = clamp(float(drives.get(k, BASELINE[k])) + float(delta))
    if label:
        profile["label"] = str(label)[:40]
    profile["updated_at"] = float(now or 0.0)
    profile["last_any_at"] = float(now or 0.0)
    if is_private:
        profile["last_private_at"] = float(now or 0.0)
    if name:
        profile["last_event"] = str(name)[:40]
    return profile


def effective_drives(profile, locked_intimacy=None):
    """锁定亲密只覆盖该用户档案的 intimacy，不回写全局、也不动其他八维。"""
    out = dict(BASELINE)
    if isinstance(profile, dict):
        drives = profile.get("drives") or {}
        for k in DRIVES:
            out[k] = clamp(drives.get(k, BASELINE[k]))
    if locked_intimacy is not None:
        try:
            value = float(locked_intimacy)
            if math.isfinite(value):
                out["intimacy"] = clamp(value)
        except (TypeError, ValueError):
            pass
    return out


def latest_private(profiles, now=0.0, max_age_minutes=180.0):
    """取最近私聊且未过期的档案键；群聊/无记录返回空串。"""
    best_key, best_ts = "", 0.0
    cutoff = float(now or 0.0) - max(0.0, float(max_age_minutes)) * 60.0
    for key, row in (profiles or {}).items():
        if not isinstance(row, dict):
            continue
        ts = float(row.get("last_private_at") or 0.0)
        if ts >= cutoff and ts > best_ts:
            best_key, best_ts = str(key), ts
    return best_key


def prune(profiles, cap=50, ttl_days=30, now=0.0, protected=()):
    """保留最近活跃的 N 份档案；受保护键（配置里有关系）不淘汰。"""
    if not isinstance(profiles, dict):
        return {}
    cutoff = float(now or 0.0) - max(0.0, float(ttl_days)) * 86400.0
    keep = {str(k) for k in (protected or ())}
    rows = [(k, v) for k, v in profiles.items() if isinstance(v, dict)
            and (str(k) in keep or float(v.get("last_any_at") or 0.0) >= cutoff)]
    protected_rows = [row for row in rows if str(row[0]) in keep]
    ordinary_rows = [row for row in rows if str(row[0]) not in keep]
    protected_rows.sort(key=lambda kv: float(kv[1].get("last_any_at") or 0.0), reverse=True)
    ordinary_rows.sort(key=lambda kv: float(kv[1].get("last_any_at") or 0.0), reverse=True)
    limit = max(1, int(cap or 50))
    # Protected relationship users are retained even when their count alone exceeds cap.
    ordinary_slots = max(0, limit - len(protected_rows))
    rows = protected_rows + ordinary_rows[:ordinary_slots]
    return {str(k): deepcopy(v) for k, v in rows}
