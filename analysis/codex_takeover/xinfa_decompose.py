"""XINFA2_MSGID_DECOMPOSE (0x456e -> 0x456f): decompose Tengxin new_bag (洞见) entries.

Rules recovered from the original client:
- Request 0x456e (sender 0x4079310): >i count (1..20) + count int32 bagIndex values
  indexing the client's mgr+0x100 vector, which is serialized from dense new_bag.
- Preview builder 0x336a8a0:
  * base rewards (rewardItems with bYanxi=0) come from CommonRewardTable
    (m_nItemIdArray / m_nItemNumArray) selected by XinFa2ResetDecomposeTable
    m_nDecomposeRewardID for the entry's m_nHuajuanType (via XinFa2UpgradeTable
    m_nAllowedHuajuanType).
  * yanxi rewards (rewardItems with bYanxi=1) return invested acupoint costs
    (XinFa2YanxiTable m_nCostItemIDArray/m_nCostItemNumArray) for completed cycles
    plus activated current-cycle bitmap nodes, scaled by m_fDecomposeYanxiReturnRate
    and truncated like cvttss2si. Silver return uses m_fDecomposeYanxiMoneyReturnRate (0).
- Locked entries are not selectable client-side (bDecomposeSelectable = !lock).
- Response 0x456f carries only >i error; client handler 0x4079400 on error==0 calls
  0x4078240 which sends XINFA_MSGID_INFO_REQ (0x45ab). We also push fresh info (0x45ac).
"""
import copy
from functools import lru_cache
import json
from pathlib import Path

import xinfa_catalog as catalog
from xinfa_protocol import info, simple_response

HERE = Path(__file__).resolve().parent
COMMON_REWARD_JSON = HERE / 'static/mall/medal_resources/common_reward_ptt_decoded_20261112.json'


@lru_cache(maxsize=1)
def _reward_rows():
    rows = json.loads(COMMON_REWARD_JSON.read_text(encoding='utf-8'))
    return {int(r['m_nId']): r for r in rows}


@lru_cache(maxsize=1)
def _decomp_cfg():
    result = {}
    for r in catalog.rows('XinFa2ResetDecomposeTable'):
        result[int(catalog.integer(r, 'm_nHuajuanType'))] = r
    if not result:
        raise ValueError('缺少衍心分解原配置')
    return result


@lru_cache(maxsize=1)
def _huajuan_type_maps():
    by_id = {}; by_src = {}
    for r in catalog.rows('XinFa2UpgradeTable'):
        ht = int(catalog.integer(r, 'm_nAllowedHuajuanType'))
        by_id.setdefault(int(catalog.integer(r, 'm_nXinfa2ID')), ht)
        by_src.setdefault(int(catalog.integer(r, 'm_nXinfaID')), ht)
    return by_id, by_src


def _yanxi_item_returns(row, rate, totals):
    cyc = max(1, int(row.get('cycle', 1)))
    bitmap = list(row.get('bitmap') or [])
    for c in range(1, cyc + 1):
        try:
            opts = catalog.yanxi_rows(row['id'], c)
        except ValueError:
            continue
        for node_idx, cfg in opts.items():
            node_idx = int(node_idx)
            if c == cyc and not (0 <= node_idx < len(bitmap) and int(bitmap[node_idx]) == 1):
                continue
            ids = catalog.array(cfg, 'm_nCostItemID')
            nums = catalog.array(cfg, 'm_nCostItemNum')
            for tid, n in zip(ids, nums):
                count = int(float(n) * rate)
                if tid > 0 and count > 0:
                    totals[tid] = totals.get(tid, 0) + count


def _yanxi_money_invested(row):
    cyc = max(1, int(row.get('cycle', 1)))
    bitmap = list(row.get('bitmap') or [])
    total = 0
    for c in range(1, cyc + 1):
        try:
            opts = catalog.yanxi_rows(row['id'], c)
        except ValueError:
            continue
        for node_idx, cfg in opts.items():
            node_idx = int(node_idx)
            if c == cyc and not (0 <= node_idx < len(bitmap) and int(bitmap[node_idx]) == 1):
                continue
            total += int(cfg['m_nMoneyNum'])
    return total


def quote_lock(role, progress, request, wall_now):
    """Handle XINFA2_MSGID_LOCK_REQ (0x457c): toggle locked flag on a new_bag entry.

    Client LOCK_RSP (0x457d) carries a single >i error code; on success the client
    automatically refreshes via XINFA INFO_REQ (0x45ab).
    """
    from skill_protocol import response
    new = copy.deepcopy(progress)
    bag = new.get('new_bag') or {}
    pos = int(request['position'])
    target = int(request['locked'])
    if pos < 0 or target not in (0, 1) or str(pos) not in bag:
        raise ValueError('洞见不存在或锁定参数无效')
    if int(bag[str(pos)].get('locked', 0)) != target:
        bag[str(pos)]['locked'] = target
    from xinfa_protocol import simple_response
    return dict(
        progress=new,
        costs={},
        materials=[],
        grants=[],
        skills=[],
        response=simple_response(0x457d, 0),
        notifications=[],
        effects=catalog.effect_ids(new),
    )


def quote(role, progress, request, wall_now):
    positions = request.get('positions')
    if (not isinstance(positions, list) or not 1 <= len(positions) <= 20
            or any(type(p) is not int or p < 0 for p in positions)
            or len(set(positions)) != len(positions)):
        raise ValueError('洞见分解选择无效或数量超过上限（单次 1–20 件）')

    old_bag = progress.get('new_bag') or {}
    selected = sorted(positions)
    rows = []
    for pos in selected:
        row = old_bag.get(str(pos))
        if row is None:
            raise ValueError('所选洞见已不在背包中，请重新打开分解面板')
        if row.get('locked'):
            raise ValueError('已锁定的洞见心法不能分解，请先解除锁定')
        rows.append(row)

    by_id, by_src = _huajuan_type_maps()
    cfg_map = _decomp_cfg()
    rewards = _reward_rows()

    # item_id -> {flags: total_count}
    base_totals = {}
    yanxi_totals = {}
    bound_silver_total = 0
    for row in rows:
        ht = by_id.get(int(row['id']), by_src.get(int(row.get('source_id', 0)), 1))
        cfg = cfg_map.get(ht)
        if cfg is None:
            raise ValueError('该衍心卷类型缺少分解配置')
        rid = int(catalog.integer(cfg, 'm_nDecomposeRewardID'))
        rr = rewards.get(rid)
        if rr is None:
            raise ValueError('未找到分解基础奖励配置 ' + str(rid))
        ids = [int(x) for x in rr['m_nItemIdArray']]
        nums = [int(x) for x in rr['m_nItemNumArray']]
        binds = [int(x) for x in rr['m_nItemBindArray']]
        for tid, n, b in zip(ids, nums, binds):
            if tid > 0 and n > 0:
                slot = base_totals.setdefault(tid, {})
                slot[int(bool(b))] = slot.get(int(bool(b)), 0) + n
        rate = float(cfg['m_fDecomposeYanxiReturnRate'])
        if rate > 0:
            _yanxi_item_returns(row, rate, yanxi_totals)
        mrate = float(cfg['m_fDecomposeYanxiMoneyReturnRate'])
        if mrate > 0:
            bound_silver_total += int(_yanxi_money_invested(row) * mrate)

    grants = []
    merged = {}
    for tid, count_map in base_totals.items():
        for flag, total in count_map.items():
            merged[(tid, flag)] = merged.get((tid, flag), 0) + total
    for tid, total in yanxi_totals.items():
        merged[(tid, 1)] = merged.get((tid, 1), 0) + total
    for (tid, flag), total in sorted(merged.items()):
        remaining = total
        while remaining > 0:
            chunk = min(65535, remaining)
            grants.append(dict(template_id=tid, count=chunk, flags=int(flag)))
            remaining -= chunk

    selected_set = set(selected)
    old_positions = sorted(int(k) for k in old_bag.keys())
    survivors = [(p, copy.deepcopy(old_bag[str(p)])) for p in old_positions if p not in selected_set]
    old_to_new = {old_p: new_i for new_i, (old_p, _) in enumerate(survivors)}
    new = copy.deepcopy(progress)
    new['new_bag'] = {str(i): row for i, (_, row) in enumerate(survivors)}

    # Keep equipped pages_new slots pointing to surviving new_bag indices; detach decomposed ones.
    for page_key, page_map in list(new.get('pages_new', {}).items()):
        if not isinstance(page_map, dict):
            continue
        for slot, ref in list(page_map.items()):
            ref_i = int(ref) if isinstance(ref, int) or (isinstance(ref, str) and ref.lstrip('-').isdigit()) else -1
            if ref_i in old_to_new:
                page_map[slot] = old_to_new[ref_i]
            else:
                del page_map[slot]

    wallet_grants = {'bound_silver': bound_silver_total} if bound_silver_total else {}
    return dict(progress=new, costs={}, materials=[], grants=grants, consumes=[], skills=[],
                wallet_grants=wallet_grants,
                notifications=[info(new)],
                response=simple_response(0x456f, 0),
                effects=catalog.effect_ids(new),
                source=dict(mid='0x456e', decomposed_positions=selected,
                            removed_count=len(selected), grant_kinds=len(grants)))
