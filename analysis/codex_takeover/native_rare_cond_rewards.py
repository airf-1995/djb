"""原3574/3575套系领奖，钱、心力、标记与回执同档保存。"""
from copy import deepcopy
from hashlib import sha256
import struct

from cultivation_state import MAX_HISTORY, prune_history
from native_purchase_store import MAX_MONEY, PurchaseError, transaction_lock
import rare_collection_protocol as wire
import rare_cond_rewards
from rare_collection_state import collected


def handle(service, mid, inner):
    mall = service.c.active[2]
    store = mall.store
    try:
        kind, group, condition = wire.decode(mid, inner, mall.actor)
    except ValueError as error:
        service.emit('rare_cond_rewards_rejected', actor=mall.actor, reason=str(error))
        return []
    try:
        with transaction_lock(store):
            store.assert_current_save()
            definition = rare_cond_rewards.catalog().get(condition)
            if definition is None or (kind, group) != (definition['type'], definition['group']):
                raise PurchaseError('此原套系类别或奖励条件尚未接通')
            reward = definition['reward']
            command = dict(operation='rare_collection_reward', type=kind, group=group, condition=condition)
            token = 'cv_' + sha256(mall.nonce.encode()+bytes(1)+b'equipment'+bytes(1)+bytes(inner)).hexdigest()
            previous = store.state.cultivation_history.get(token)
            if previous is not None:
                if previous['system'] != 'equipment' or previous['command'] != command:
                    raise PurchaseError('收藏套系领奖回执冲突')
                state = store.state
                return [*mall.snapshot_packets(), *([mall.money()] if reward else []), *wire.sync(collected(state), state.rare_cond_rewards),
                        wire.state_info(state),
                        *map(bytes.fromhex, previous['response'])]
            if condition in store.state.rare_cond_rewards:
                raise PurchaseError('此收藏套系奖励已经领取')
            cards = collected(store.state)
            if not rare_cond_rewards.eligible(cards, condition):
                raise PurchaseError('套系尚未达到原收藏进度')
            draft = deepcopy(store.state)
            packets = []
            if reward is not None:
                balance = draft.wallets.get('bound_points', 0) + reward['m_nMoneyNumArray'][0]
                if balance > MAX_MONEY:
                    raise PurchaseError('绑定点券余额超过本地钱包上限')
                draft.wallets['bound_points'] = balance
                money = bytearray(mall.money())
                struct.pack_into('>Q', money, 20+2*8, balance)
                packets.append(bytes(money))
            draft.rare_cond_rewards.append(condition)
            reply = wire.cond_reward_result(0, kind, group, condition)
            packets = [*mall.snapshot_packets(draft), *packets,
                       *wire.sync(cards, draft.rare_cond_rewards),
                       wire.state_info(draft), reply]
            prune_history(draft.cultivation_history)
            draft.cultivation_history[token] = dict(system='equipment', command=command, response=[reply.hex()])
            store._commit(draft)
            mall._restore()
        service.emit('rare_cond_rewards_saved', actor=mall.actor, condition=condition)
        return packets
    except (PurchaseError, OSError) as error:
        service.emit('rare_cond_rewards_rejected', actor=mall.actor, reason=str(error))
        return [wire.cond_reward_result(-120008, kind, group, condition)]
