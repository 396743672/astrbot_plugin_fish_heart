"""鱼心人员关系档案：纯校验与只读选择，不读写文件、不依赖 AstrBot。

鱼心是衣库判断所需关系数据的唯一来源；selfie 只通过只读协议消费。
规则沿用原 selfie 人员关系：精确平台优先于平台通用条目，停用条目不参与。
"""
from copy import deepcopy
import math

TYPES = ("朋友", "暧昧", "恋人", "情侣", "伴侣")
_TEXT_FIELDS = {
    "name": ("关系名称", 80),
    "platform": ("平台", 100),
    "user_id": ("用户ID", 200),
    "notes": ("备注", 2000),
}
FIELDS = (*_TEXT_FIELDS, "type", "intimacy", "intimacy_locked", "enabled")
ERROR_MESSAGES = frozenset({
    "人员关系格式无效，请刷新后重试",
    "关系编号无效，请刷新后重试",
    "关系编号重复，请检查人员关系配置",
    "关系不存在或已停用，请刷新人员关系列表",
    "同一平台和用户ID不能有多条启用关系",
    "关系类型只能是朋友、暧昧、恋人、情侣或伴侣",
    "亲密度必须是0到100之间的有限数字",
    "启用状态必须为布尔值",
    "亲密度锁定必须为布尔值",
    *(message for label, limit in _TEXT_FIELDS.values() for message in (
        label + "必须是文本", label + "不能为空",
        f"{label}过长（最多{limit}字）", label + "不能包含控制字符")),
})


class RelationshipError(ValueError):
    """固定文案的公开校验错误，不回显客户端输入。"""


def _text(value, key, *, required=False):
    label, limit = _TEXT_FIELDS[key]
    if not isinstance(value, str):
        raise RelationshipError(label + "必须是文本")
    if any((ord(char) < 32 and not (key == "notes" and char in "\n\t"))
           or ord(char) == 127 for char in value):
        raise RelationshipError(label + "不能包含控制字符")
    value = value.strip()
    if required and not value:
        raise RelationshipError(label + "不能为空")
    if len(value) > limit:
        raise RelationshipError(f"{label}过长（最多{limit}字）")
    return value


def normalize_fields(fields):
    if not isinstance(fields, dict):
        raise RelationshipError("人员关系格式无效，请刷新后重试")
    clean = {key: _text(fields.get(key, ""), key, required=key == "user_id")
             for key in _TEXT_FIELDS}
    relation_type = fields.get("type", "朋友")
    if not isinstance(relation_type, str) or relation_type not in TYPES:
        raise RelationshipError("关系类型只能是朋友、暧昧、恋人、情侣或伴侣")
    intimacy = fields.get("intimacy", 0)
    if (type(intimacy) not in (int, float) or not 0 <= intimacy <= 100
            or not math.isfinite(intimacy)):
        raise RelationshipError("亲密度必须是0到100之间的有限数字")
    locked = fields.get("intimacy_locked", False)
    if type(locked) is not bool:
        raise RelationshipError("亲密度锁定必须为布尔值")
    enabled = fields.get("enabled", True)
    if type(enabled) is not bool:
        raise RelationshipError("启用状态必须为布尔值")
    return dict(clean, type=relation_type, intimacy=intimacy,
                intimacy_locked=locked, enabled=enabled)


def entry_id(value):
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > 100 or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise RelationshipError("关系编号无效，请刷新后重试")
    return value


def normalize_entries(entries):
    if not isinstance(entries, list):
        raise RelationshipError("人员关系格式无效，请刷新后重试")
    clean, ids, active = [], set(), set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise RelationshipError("人员关系格式无效，请刷新后重试")
        ident = entry_id(entry.get("id"))
        if ident in ids:
            raise RelationshipError("关系编号重复，请检查人员关系配置")
        ids.add(ident)
        row = dict(id=ident, **normalize_fields(entry))
        identity = (row["platform"], row["user_id"])
        if row["enabled"]:
            if identity in active:
                raise RelationshipError("同一平台和用户ID不能有多条启用关系")
            active.add(identity)
        clean.append(row)
    return clean


def sync_intimacy(entries, values, default=60.0):
    """未锁定条目按鱼心亲密度自动同步；锁定条目保留手填值。

    values 是「已建档用户 ID → 鱼心亲密度」映射，缺失时回落全局 default；0 是有效值。
    """
    out = []
    for entry in entries:
        row = deepcopy(entry) if isinstance(entry, dict) else entry
        if isinstance(row, dict) and row.get("intimacy_locked") is not True:
            source = values.get(str(row.get("user_id", "")), default) if isinstance(values, dict) else default
            try:
                value = float(source)
            except (TypeError, ValueError):
                value = float(default)
            if not math.isfinite(value):
                value = float(default)
            row["intimacy"] = min(100.0, max(0.0, value))
        out.append(row)
    return out


def for_user(entries, user_id, platform=""):
    """精确平台优先，其次同用户的平台通用条目；停用条目忽略。"""
    if not isinstance(user_id, str) or not user_id.strip() or not isinstance(platform, str):
        return None
    user_id, platform = user_id.strip(), platform.strip()
    generic = None
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("enabled") is False:
            continue
        if entry.get("user_id") != user_id:
            continue
        if entry.get("platform") == platform:
            return deepcopy(entry)
        if entry.get("platform") == "":
            generic = entry
    return deepcopy(generic)


def by_id(entries, ident):
    if not isinstance(ident, str) or not ident:
        return None
    return next((deepcopy(entry) for entry in entries
                 if isinstance(entry, dict) and entry.get("id") == ident
                 and entry.get("enabled") is not False), None)
