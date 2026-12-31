"""原3572/3573心力领奖，原钱物与领取记录同档提交。"""
from copy import deepcopy
from hashlib import sha256

from cultivation_state import MAX_HISTORY, prune_history
from native_purchase_store import Offer, PurchaseError, transaction_lock
import rare_collection_protocol as wire
import rare_rewards


def handle(service, mid, inner):
    mall = service.c.active[2]
    store = mall.store
    try:
        exp, index = wire.decode(mid, inner, mall.actor)
    except ValueError as error:
        service.emit('rare_rewards_rejected', actor=mall.actor, reason=str(error))
        return []
    try:
        with transaction_lock(store):
            store.assert_current_save()
            command = dict(operation='rare_xinli_reward', exp=exp, index=index)
            token = 'cv_' + sha256(mall.nonce.encode()+bytes(1)+b'equipment'+bytes(1)+bytes(inner)).hexdigest()
            previous = store.state.cultivation_history.get(token)
            if previous is not None:
                if previous['system'] != 'equipment' or previous['command'] != command:
                    raise PurchaseError('收藏心力领奖回执冲突')
                return [*mall.snapshot_packets(), wire.state_info(store.state),
                        *map(bytes.fromhex, previous['response'])]
            tiers = rare_rewards.catalog()
            if exp not in tiers or not 0 <= index < len(tiers[exp]):
                raise PurchaseError('原收藏心力档位或奖励索引不存在')
            if rare_rewards.points(store.state) < exp:
                raise PurchaseError('收藏心力未达到原奖励要求')
            if [exp,index] in store.state.rare_rewards:
                raise PurchaseError('此档位奖励已经领取')
            draft = deepcopy(store.state)
            row = tiers[exp][index]
            for tid, amount, flags in zip(row['m_nItemIdArray'],row['m_nItemNumArray'],row['m_nItemBindArray'],strict=True):
                offer = Offer(f'rare_reward.{exp}.{index}.{tid}', tid, amount, 'points', 0, flags)
                store._offer(offer)
                store._deliver(draft, offer, 1)
            draft.rare_rewards.append([exp,index])
            reply = wire.reward_result(0, exp, index)
            packets = [*mall.snapshot_packets(draft), wire.state_info(draft), reply]
            prune_history(draft.cultivation_history)
            draft.cultivation_history[token] = dict(system='equipment',command=command,response=[reply.hex()])
            store._commit(draft)
            mall._restore()
        service.emit('rare_rewards_saved', actor=mall.actor, exp=exp, index=index)
        return packets
    except (PurchaseError, OSError) as error:
        service.emit('rare_rewards_rejected', actor=mall.actor, reason=str(error))
        return [wire.reward_result(-120008, exp, index)]
