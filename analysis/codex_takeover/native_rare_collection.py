"""53号背包18种奇珍整批藏珍，同档原子保存与回放。"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

from cultivation_state import MAX_HISTORY, prune_history
from native_purchase_store import PurchaseError, transaction_lock
from native_rare_bag import snapshot
from rare_collection_state import DEFAULT_THEME, catalog, collected, unlocked_themes
import rare_collection_protocol as wire


def handle(service, mid, inner):
    if mid == wire.COND_REWARD:
        from native_rare_cond_rewards import handle as handle_cond_rewards
        return handle_cond_rewards(service, mid, inner)
    if mid == wire.REWARD:
        from native_rare_rewards import handle as handle_rewards
        return handle_rewards(service, mid, inner)
    mall = service.c.active[2]
    store = mall.store
    try:
        rows = wire.decode(mid, inner, mall.actor)
    except ValueError as error:
        service.emit('rare_collection_rejected', actor=mall.actor, reason=str(error))
        return []
    change_theme = mid == wire.THEME_CHANGE
    try:
        with transaction_lock(store):
            store.assert_current_save()
            if mid == wire.DATA:
                return [wire.state_info(store.state)]
            if mid == wire.BACKGROUNDS:
                return [wire.backgrounds(store.state.rare_backgrounds)]
            command = (dict(operation='rare_collection_theme_select', theme=rows) if change_theme
                       else dict(operation='rare_collection', rows=rows))
            token = 'cv_' + sha256(mall.nonce.encode()+bytes(1)+b'equipment'+bytes(1)+bytes(inner)).hexdigest()
            previous = store.state.cultivation_history.get(token)
            if previous is not None:
                if previous['system'] != 'equipment' or previous['command'] != command:
                    raise PurchaseError('奇珍收藏回执冲突')
                if change_theme:
                    return [wire.theme_result(0, store.state.rare_collection_themes['selected'])]
                return [*snapshot(store.state), *wire.sync(collected(store.state), store.state.rare_cond_rewards),
                        *map(bytes.fromhex, previous['response'])]
            draft = deepcopy(store.state)
            if change_theme:
                if rows != DEFAULT_THEME and rows not in unlocked_themes(draft):
                    raise PurchaseError('琉璃宝盒主题尚未解锁')
                draft.rare_collection_themes.setdefault('from_gift', [])
                draft.rare_collection_themes['selected'] = rows
                reply = wire.theme_result(0, rows)
                prune_history(draft.cultivation_history)
                draft.cultivation_history[token] = dict(system='equipment', command=command, response=[reply.hex()])
                store._commit(draft)
                return [reply]
            positions = {item.position: index for index,item in enumerate(draft.rare_items)}
            item_map = catalog()[1]
            stamp = int(store.wall_clock())
            if not 1 <= stamp <= 2**31-1:
                raise PurchaseError('奇珍收藏获得时间超出原协议范围')
            for position, amount in rows:
                if position not in positions:
                    raise PurchaseError('奇珍藏珍槽位为空')
                index = positions[position]
                item = draft.rare_items[index]
                if item.template_id not in item_map:
                    raise PurchaseError('当前奇珍缺少原收藏卡片与阶段记录')
                cid, stage = item_map[item.template_id]
                times = draft.rare_collection.setdefault(str(cid), [0, 0, 0])
                if times[stage]:
                    raise PurchaseError('此奇珍阶段已经收藏，不再消耗物品或增加心力')
                times[stage] = stamp
                draft.rare_items[index] = replace(item, count=item.count-amount)
            draft.rare_items = [item for item in draft.rare_items if item.count]
            reply = wire.result(0, rows)
            packets = [*snapshot(draft), *wire.sync(collected(draft), draft.rare_cond_rewards), reply]
            prune_history(draft.cultivation_history)
            draft.cultivation_history[token] = dict(system='equipment', command=command, response=[reply.hex()])
            store._commit(draft)
            mall._restore()
        service.emit('rare_collection_saved', actor=mall.actor, rows=len(rows))
        return packets
    except (PurchaseError, OSError) as error:
        service.emit('rare_collection_rejected', actor=mall.actor, reason=str(error))
        if change_theme:
            return [wire.theme_result(-120008, rows)]
        return [wire.result(-120008, [])] if mid == wire.COLLECT else []
