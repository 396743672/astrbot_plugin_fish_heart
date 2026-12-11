"""轻量亲密底色：心境块被节流跳过的轮次，给鱼主私聊补一句亲密语气提示。

解决“完整心境块同档 20 分钟只注入一次，其余轮次模型没有任何亲密提示，
把开放式问题回成单字”的问题。本句不含九维数值、不占节流名额，只表达关系底色。
负面档位、非鱼主、关系未达标、高压紧绷时都不出，避免与“冷处理”人设冲突。
"""

# 不出句的档位：这些档位有各自的冷处理/边界表达，硬塞亲密会出戏。
QUIET_MODES = frozenset({"angry", "avoid", "fear", "wronged"})
_STRESS_GATE = 60.0  # 压力到“紧绷”就不出亲密句


def light_bond_line(drives: dict, mode: str, *, bond_tone: str = "",
                    owner_private: bool = True) -> str:
    """返回一句轻量亲密提示；不该出时返回空串。

    drives: 九维字典，只读 stress。
    mode: 行为档字符串（calm/angry/avoid/...）。
    bond_tone: bond_tone() 的结果（黏人/想亲近/空）。
    owner_private: 是否面向鱼主的私聊。
    """
    if not owner_private:
        return ""
    if str(mode or "") in QUIET_MODES:
        return ""
    if not (bond_tone or "").strip():
        return ""
    try:
        stress = float((drives or {}).get("stress", 0.0) or 0.0)
    except (TypeError, ValueError):
        stress = 0.0
    if stress >= _STRESS_GATE:
        return ""

    if bond_tone == "黏人":
        return (
            "关系亲近：此刻你心里黏着他，语气自然亲近一点；"
            "别只用冷淡的单字敷衍，也别把这句说出口。"
        )
    return (
        "关系亲近：此刻你愿意靠近他，语气自然软一点；"
        "别只用冷淡的单字敷衍，也别把这句说出口。"
    )
