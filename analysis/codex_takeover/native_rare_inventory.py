"""22种奇珍的原生53号背包操作，与角色同档原子保存。"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

from cultivation_state import MAX_HISTORY, prune_history
from equipment_protocol import decode_sort
from native_inventory_transfer import MoveRejected, compatible_stacks, move_stack
from native_items import build_result, decode_batch_transfer, decode_transfer
from native_purchase_store import PurchaseError, transaction_lock
from native_rare_bag import CAPACITY, CONTAINER, snapshot


def _slot(position):
    if not 0 <= position < CAPACITY:
        raise PurchaseError('奇珍背包槽位超出已开放范围')


def _sort(items, request):
    for row in request['merges']:
        a, b = row['source_slot'], row['destination_slot']
        _slot(a)
        _slot(b)
        if a == b:
            raise PurchaseError('奇珍合堆源位置与目标位置相同')
        source, target = items.get((CONTAINER, a)), items.get((CONTAINER, b))
        if source is None or target is None:
            raise PurchaseError('奇珍合堆需要两个已有物品堆')
        if not compatible_stacks(source, target):
            raise PurchaseError('奇珍合堆物品或绑定不一致')
        amount = row['count']
        if not 1 <= amount <= source.count or target.count + amount > 9999:
            raise PurchaseError('奇珍合堆数量不足或超出原堆叠上限')
        items[CONTAINER, b] = replace(target, count=target.count + amount)
        if amount == source.count:
            del items[CONTAINER, a]
        else:
            items[CONTAINER, a] = replace(source, count=source.count - amount)
    for row in request['swaps']:
        a, b = row['source_slot'], row['destination_slot']
        _slot(a)
        _slot(b)
        if a == b:
            continue
        source, target = items.pop((CONTAINER, a), None), items.pop((CONTAINER, b), None)
        if source is not None:
            items[CONTAINER, b] = replace(source, position=b)
        if target is not None:
            items[CONTAINER, a] = replace(target, position=a)
    return items


def handle(service, mid, inner):
    if mid != 0x3e80 or len(inner) < 30 or inner[28] not in (1, 5, 6):
        return None
    action = inner[28]
    if action == 5 and inner[29] != CONTAINER:
        return None
    if action == 1 and CONTAINER not in (inner[29], inner[32] if len(inner) > 32 else -1):
        return None
    store = service.mall.store
    try:
        request = (decode_sort(inner, store.actor) if action == 5 else
                   decode_transfer(inner) if action == 1 else decode_batch_transfer(inner))
    except ValueError as error:
        if action == 6:
            return None
        service.emit('rare_inventory_rejected', actor=store.actor, reason=str(error))
        return []
    if action == 6 and not any(CONTAINER in (row['source'], row['destination']) for row in request['rows']):
        return None
    if int.from_bytes(inner[16:24], 'big') != store.actor:
        return []
    source_id = 0
    try:
        with transaction_lock(store):
            store.assert_current_save()
            command = dict(request, operation='rare_inventory')
            token = 'cv_' + sha256(service.nonce.encode() + bytes(1) + b'equipment'
                                   + bytes(1) + bytes(inner)).hexdigest()
            previous = store.state.cultivation_history.get(token)
            if previous is not None:
                if previous['system'] != 'equipment' or previous['command'] != command:
                    raise PurchaseError('奇珍背包操作回执冲突')
                return [*snapshot(store.state), *map(bytes.fromhex, previous['response'])]
            proposed = deepcopy(store.state)
            inventory = {(CONTAINER, item.position): item for item in proposed.rare_items}
            if action == 5:
                inventory = _sort(inventory, request)
            else:
                limits = {item.template_id: store.policies[item.template_id].stack_limit
                          for item in proposed.rare_items}
                def allocate(items):
                    return store.allocate_guid(proposed, store.inventory_guids(proposed)
                                               | {item.guid for item in items.values()})
                for row in request['rows'] if action == 6 else [request]:
                    if row['source'] != CONTAINER or row['destination'] != CONTAINER:
                        raise PurchaseError('本批奇珍物品只在53号专用背包内移动')
                    _slot(row['source_slot'])
                    _slot(row['destination_slot'])
                    source_key = CONTAINER, row['source_slot']
                    target_key = CONTAINER, row['destination_slot']
                    source = inventory.get(source_key)
                    if source is None:
                        raise PurchaseError('奇珍背包源位置为空')
                    if action == 1:
                        source_id = source.template_id
                    amount = row['count']
                    if not 1 <= amount <= source.count:
                        raise PurchaseError('奇珍移动数量为零或超出持有')
                    if source_key != target_key:
                        inventory, _ = move_stack(inventory, source_key, target_key,
                                                  amount, limits, allocate)
            proposed.rare_items = [inventory[key] for key in sorted(inventory)]
            reply = build_result(action, 0, source_id, request['callback'])
            prune_history(proposed.cultivation_history)
            proposed.cultivation_history[token] = dict(system='equipment', command=command,
                                                       response=[reply.hex()])
            packets = [*snapshot(proposed), reply]
            store._commit(proposed)
            service.mall._restore()
    except (PurchaseError, MoveRejected, OSError) as error:
        service.emit('rare_inventory_rejected', actor=store.actor, reason=str(error))
        return [build_result(action, -117003 if action == 5 else -120008,
                             source_id, request['callback'])]
    service.emit('rare_inventory_saved', actor=store.actor, action=action)
    return packets
