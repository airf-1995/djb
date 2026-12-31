"""18张卡全部54阶段的心愿设置与回执同档保存。"""
from copy import deepcopy
from hashlib import sha256

from cultivation_state import MAX_HISTORY, prune_history
from native_purchase_store import PurchaseError,transaction_lock
import rare_merchant_protocol
import rare_wish_protocol as wire
import rare_wish_state as rules


def handle(service,inner):
    mall = service.c.active[2]
    store = mall.store
    try:
        rows = wire.decode(inner,mall.actor)
    except ValueError as error:
        service.emit('rare_wish_rejected',actor=mall.actor,reason=str(error))
        return []
    try:
        rules.validate_pairs(rows)
        with transaction_lock(store):
            store.assert_current_save()
            now = int(store.wall_clock())
            if not 1<=now<=2**31-1:
                raise PurchaseError('奇珍心愿时间超出原协议')
            command = dict(operation='rare_wish_set',rows=rows)
            token = 'cv_'+sha256(mall.nonce.encode()+bytes(1)+b'equipment'+bytes(1)+bytes(inner)).hexdigest()
            previous = store.state.cultivation_history.get(token)
            if previous is not None:
                if previous['system'] != 'equipment' or previous['command'] != command:
                    raise PurchaseError('奇珍心愿回执冲突')
                return [rare_merchant_protocol.info(store.state,now),wire.result(0,store.state.rare_wishes)]
            if len(rows) > rules.slots(store.state.rare_collection):
                raise PurchaseError('奇珍收藏数量尚未达到心愿栏位要求')
            if store.state.rare_wishes and now < store.state.rare_wishes['updated']:
                raise PurchaseError('奇珍心愿时间早于上次设置')
            proposed = deepcopy(store.state)
            proposed.rare_wishes = dict(updated=now,rows=rows)
            reply = wire.result(0,proposed.rare_wishes)
            prune_history(proposed.cultivation_history)
            proposed.cultivation_history[token] = dict(system='equipment',command=command,response=[reply.hex()])
            packets = [rare_merchant_protocol.info(proposed,now),reply]
            store._commit(proposed)
            mall._restore()
        service.emit('rare_wish_saved',actor=mall.actor,count=len(rows),week=rules.week(proposed.rare_wishes))
        return packets
    except (ValueError,OSError) as error:
        service.emit('rare_wish_rejected',actor=mall.actor,reason=str(error))
        return [wire.result(-120008,store.state.rare_wishes)]
