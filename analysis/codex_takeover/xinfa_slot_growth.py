"""Native 心法槽位参悟 (XINFA2_SLOT_MSGID_*, 0x4580..0x4583) runtime & codecs.

Binary-verified against WeGame 2026-12-28 DX12 (stAcupoint_pkg @ 0x1472de1):
- 0x4582 XINFA2_SLOT_MSGID_INFO_REQ    (C->S): >i (iReserve)
- 0x4583 XINFA2_SLOT_MSGID_INFO_RSP    (S->C): stXinfa2_slot_info_rsp (64B: 5x >iIi + >i iPage_id)
- 0x4580 XINFA2_SLOT_MSGID_UPGRADE_REQ (C->S): >iii (iSlot, iMode, iExpected_growth)
- 0x4581 XINFA2_SLOT_MSGID_UPGRADE_RSP (S->C): >iiiB + stData(64B) + >i (iCrit_multiplier) = 81B

Table source: 2026-12-28 Data/Table/Acupoint/AcupointXinfaSlotTierTable.xml & AcupointGlobalTable.xml.
"""
import copy
from decimal import Decimal
from pathlib import Path
import secrets
import struct

from skill_protocol import response

INFO_REQ, INFO_RSP = 0x4582, 0x4583
UPGRADE_REQ, UPGRADE_RSP = 0x4580, 0x4581
REQUESTS = frozenset((INFO_REQ, UPGRADE_REQ))

# 心法槽位参悟正确上限（一号位固定100%不开放，二/三/四/五号位分别为90%/70%/50%/30%）。
# 与 AcupointXinfaSlotTierTable 原生档位区间 id=1..20 的上界完全对应：
# 二号位70->90，三号位40->70，四号位20->50，五号位10->30；id=21..40 是混入的扩展档，不应参与普通参悟。
MAX_EFFICIENCY = (100, 90, 70, 50, 30)
BASE_EFFICIENCY_FALLBACK = (100, 70, 40, 20, 10)
COST_ITEM_ID = 151401  # 衍心注解

# AcupointXinfaSlotTierTable.xml: (id, slot_id, lower_percent, upper_percent, probability, item_id, single_cost, concentrated_cost)
_ALL_TIERS = (
    (1, 1, 70, 75, 500, 151401, 18, 225),
    (2, 1, 75, 80, 500, 151401, 18, 250),
    (3, 1, 80, 85, 300, 151401, 20, 360),
    (4, 1, 85, 90, 300, 151401, 20, 360),
    (5, 2, 40, 45, 500, 151401, 5, 50),
    (6, 2, 45, 50, 500, 151401, 7, 70),
    (7, 2, 50, 55, 500, 151401, 9, 90),
    (8, 2, 55, 60, 500, 151401, 12, 120),
    (9, 2, 60, 65, 500, 151401, 15, 150),
    (10, 2, 65, 70, 500, 151401, 18, 180),
    (11, 3, 20, 25, 1500, 151401, 3, 15),
    (12, 3, 25, 30, 1000, 151401, 3, 20),
    (13, 3, 30, 35, 1000, 151401, 5, 30),
    (14, 3, 35, 40, 1000, 151401, 5, 40),
    (15, 3, 40, 45, 500, 151401, 5, 50),
    (16, 3, 45, 50, 500, 151401, 7, 70),
    (17, 4, 10, 15, 2500, 151401, 2, 8),
    (18, 4, 15, 20, 2000, 151401, 2, 10),
    (19, 4, 20, 25, 1500, 151401, 3, 15),
    (20, 4, 25, 30, 1000, 151401, 3, 20),
    (21, 1, 90, 95, 300, 151401, 35, 630),
    (22, 1, 95, 100, 300, 151401, 35, 630),
    (23, 2, 70, 75, 500, 151401, 18, 225),
    (24, 2, 75, 80, 500, 151401, 18, 250),
    (25, 2, 80, 85, 300, 151401, 20, 360),
    (26, 2, 85, 90, 300, 151401, 20, 360),
    (27, 3, 50, 55, 500, 151401, 9, 90),
    (28, 3, 55, 60, 500, 151401, 12, 120),
    (29, 3, 60, 65, 500, 151401, 15, 150),
    (30, 3, 65, 70, 500, 151401, 18, 180),
    (31, 3, 70, 75, 500, 151401, 18, 225),
    (32, 3, 75, 80, 500, 151401, 18, 250),
    (33, 4, 30, 35, 1000, 151401, 5, 30),
    (34, 4, 35, 40, 1000, 151401, 5, 40),
    (35, 4, 40, 45, 500, 151401, 5, 50),
    (36, 4, 45, 50, 500, 151401, 7, 70),
    (37, 4, 50, 55, 500, 151401, 9, 90),
    (38, 4, 55, 60, 500, 151401, 12, 120),
    (39, 4, 60, 65, 500, 151401, 15, 150),
    (40, 4, 65, 70, 500, 151401, 18, 180),
)

# 仅保留不超过各槽正确上限的原生档位（id 1..20，区间上界 90/70/50/30）。
TIERS = tuple(row for row in _ALL_TIERS if row[0] <= 20)


def slot_growths(progress) -> list[int]:
    raw = (progress or {}).get('slot_growth')
    if not isinstance(raw, list):
        return [0, 0, 0, 0, 0]
    out = [max(0, min(100, int(v))) for v in raw[:5]]
    while len(out) < 5:
        out.append(0)
    return out


def slot_fail_counts(progress) -> list[int]:
    raw = (progress or {}).get('slot_fail_counts')
    if not isinstance(raw, list):
        return [0, 0, 0, 0, 0]
    out = [max(0, int(v)) for v in raw[:5]]
    while len(out) < 5:
        out.append(0)
    return out


_BASE_OVERRIDES_PATH = Path(__file__).resolve().parent / 'static' / 'xinfa' / 'slot_base_overrides.json'


def _runtime_base_overrides() -> list[int] | None:
    """Optional exact slot bases reported from the live client formula."""
    try:
        if not _BASE_OVERRIDES_PATH.is_file():
            return None
        import json
        data = json.loads(_BASE_OVERRIDES_PATH.read_text(encoding='utf-8'))
        bases = data.get('bases')
        if isinstance(bases, list) and len(bases) == 5:
            out = [int(round(float(v))) for v in bases]
            if out[0] == 100 and all(0 <= b <= 100 for b in out):
                return out
    except Exception:
        pass
    return None


def _base_percents(jingmai_progress, xinfa_progress=None) -> list[int]:
    ov = _runtime_base_overrides()
    if ov is not None:
        return ov
    if jingmai_progress is not None:
        try:
            from xinfa_attributes import slot_weights
            weights = slot_weights(jingmai_progress, None)
            return [int(round(Decimal(w) * 100)) for w in weights[:5]]
        except Exception:
            pass
    return list(BASE_EFFICIENCY_FALLBACK)


def normalize_slot_growth(progress, jingmai_progress=None):
    """Clamp per-slot growth so base + growth never exceeds MAX_EFFICIENCY.

    Returns (new_progress, changed_bool). Slot 0 (一号位) stays 0.
    """
    new = copy.deepcopy(progress) if isinstance(progress, dict) else {'slot_growth': [0] * 5}
    growths = slot_growths(new)
    bases = _base_percents(jingmai_progress, new)
    before = list(growths)
    for s in range(5):
        cap_g = max(0, MAX_EFFICIENCY[s] - bases[s]) if s > 0 else 0
        growths[s] = max(0, min(growths[s], cap_g))
    new['slot_growth'] = growths
    if new['slot_growth'] != before:
        return new, True
    return new, False


def find_tier(slot: int, cur_efficiency: int):
    for row in TIERS:
        if row[1] == slot and row[2] <= cur_efficiency < row[3]:
            return {
                'id': row[0],
                'slot_id': row[1],
                'lower_percent': row[2],
                'upper_percent': row[3],
                'probability': row[4],
                'item_id': row[5],
                'single_cost': row[6],
                'concentrated_cost': row[7],
            }
    return None


def effective_probability(tier: dict | None, fail_count: int) -> int:
    if tier is None:
        return 0
    base = int(tier['probability'])
    return min(10000, base * (1 + max(0, int(fail_count))))


def encode_slot_info(progress, jingmai_progress=None) -> bytes:
    """Encode stXinfa2_slot_info_rsp (64 bytes, binary-verified @ 0x1471340)."""
    progress, _ = normalize_slot_growth(progress or {}, jingmai_progress)
    growths = slot_growths(progress)
    fails = slot_fail_counts(progress)
    bases = _base_percents(jingmai_progress, progress)
    parts = []
    for slot in range(5):
        g = growths[slot]
        cur_eff = bases[slot] + g
        tier = find_tier(slot, cur_eff) if cur_eff < MAX_EFFICIENCY[slot] else None
        prob = effective_probability(tier, fails[slot])
        parts.append(struct.pack('>iIi', g, prob, 0))
    page_id = int((progress or {}).get('page', 0))
    parts.append(struct.pack('>i', page_id))
    body = b''.join(parts)
    assert len(body) == 64
    return body


def info_response(progress, jingmai_progress=None) -> bytes:
    return response(INFO_RSP, encode_slot_info(progress, jingmai_progress))


def upgrade_response(slot: int, mode: int, succeeded: bool, progress, jingmai_progress=None, *, error: int = 0, crit_multiplier: int = 1) -> bytes:
    body = (
        struct.pack('>iiiB', int(error), int(slot), int(mode), 1 if succeeded else 0)
        + encode_slot_info(progress, jingmai_progress)
        + struct.pack('>i', int(crit_multiplier))
    )
    assert len(body) == 81
    return response(UPGRADE_RSP, body)


def quote(role, progress, request, wall_now, *, randbelow=None):
    """Quote 0x4582 (info) or 0x4580 (upgrade) for the native Xinfa cultivation adapter."""
    import xinfa_catalog as catalog
    rb = secrets.randbelow if randbelow is None else randbelow

    mid = request['mid']
    jingmai = role.get('jingmai_progress')
    new, _ = normalize_slot_growth(progress, jingmai)
    if mid == INFO_REQ:
        return dict(
            progress=new,
            costs={},
            materials=[],
            grants=[],
            skills=[],
            response=info_response(new, jingmai),
            notifications=[],
            effects=catalog.effect_ids(new),
        )

    slot = int(request['slot'])
    mode = int(request['mode'])
    expected = int(request['expected_growth'])
    if slot not in (1, 2, 3, 4):
        raise ValueError('心法参悟槽位无效')
    if mode not in (0, 1):
        raise ValueError('心法参悟方式无效')

    growths = slot_growths(new)
    fails = slot_fail_counts(new)

    bases = _base_percents(jingmai, new)
    cur_eff = bases[slot] + growths[slot]
    if cur_eff >= MAX_EFFICIENCY[slot] or growths[slot] >= max(0, MAX_EFFICIENCY[slot] - bases[slot]):
        raise ValueError(f'第{slot + 1}号心法槽参悟效率已达上限（{MAX_EFFICIENCY[slot]}%），无法继续参悟')
    # 连续快速点击“直接参悟/递进参悟”时，前一次请求的存档写入尚未回包，
    # 客户端会携带旧的 expected_growth（0 <= expected < growths[slot]）。
    # 在未达上限且材料充足时沿用当前真实进度继续参悟；仅在 expected 越界时拒绝并回传真实进度纠偏。
    if expected < 0 or expected > growths[slot]:
        raise ValueError('心法槽位参悟进度已变化')

    tier = find_tier(slot, cur_eff)
    if tier is None:
        raise ValueError(f'第{slot + 1}号心法槽已达参悟上限，无法继续参悟')

    cost_num = tier['concentrated_cost'] if mode == 1 else tier['single_cost']
    materials = [dict(template_id=tier['item_id'], count=cost_num)]

    if mode == 1:
        succeeded = True
    else:
        prob = effective_probability(tier, fails[slot])
        succeeded = rb(10000) < prob

    if succeeded:
        growths[slot] += 1
        fails[slot] = 0
    else:
        fails[slot] += 1

    new['slot_growth'] = growths
    new['slot_fail_counts'] = fails
    return dict(
        progress=new,
        costs={},
        materials=materials,
        grants=[],
        skills=[],
        response=upgrade_response(slot, mode, succeeded, new, jingmai, error=0, crit_multiplier=1),
        notifications=[],
        effects=catalog.effect_ids(new),
    )
