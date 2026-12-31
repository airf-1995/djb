"""Original-codec adapters; shared Acupoint packets dispatch by their type byte."""
import copy
from types import SimpleNamespace
import jingmai_protocol as jp
import jingmai_catalog as jc
import xinfa_protocol as xp
import native_xinfa as xq
import native_lingshi as ls
import jingwei_protocol as wp
import native_jingwei as wq
import native_canpian as cp
import xinfa_lock_decompose as ld

SHARED_TYPES=frozenset((0x4566,0x458c,0x4592,0x45a9))

def xinfa_decode(inner,actor):
    mid=int.from_bytes(inner[4:8],'big')
    if mid==0x456c:
        from xinfa_tengxin_protocol import decode_request
        return decode_request(inner,actor)
    if mid in ld.REQUESTS:
        return ld.decode_request(mid,inner,actor)
    result=cp.decode_request(mid,inner,actor)if mid in cp.REQUESTS else jp.decode_request(mid,inner,actor) if mid in SHARED_TYPES else xp.decode_request(mid,inner,actor)
    if result is None:raise ValueError('Unsupported Xinfa request')
    return dict(result,mid=mid)

def xinfa_initial(actor,progress):return [*xq.initial(actor,progress),*cp.initial(actor,progress)]

def xinfa_quote(role,progress,request,now):
    if request['mid']in cp.REQUESTS:return cp.quote(role,progress,request,now)
    if request['mid'] in ld.REQUESTS:return ld.quote(role,progress,request,now)
    return xq.quote(role,progress,request,now)

def xinfa_failure(request,error,progress=None,jingmai_progress=None):
    code=-120008;mid=request['mid']
    if mid in ld.REQUESTS:
        return ld.failure_response(request,code)
    if mid==0x4576:
        from xinfa_tengxin_protocol import ningxin_response
        return ningxin_response(request['position'],error=code)
    if mid==0x457a:
        from xinfa_tengxin_protocol import chengwu_response
        return chengwu_response(request['position'],request['slot'],error=code)
    if mid==0x4578:
        from xinfa_tengxin_protocol import milestone_claim_response
        return milestone_claim_response(request['group_id'],error=code)
    if mid==0x456c:
        from xinfa_tengxin_protocol import tengxin_response
        return tengxin_response(request['position'],request['item_id'],error=code)
    if mid==0x45ab:
        packet=xp.info(progress or {},jingmai_progress)
        return packet[:12]+code.to_bytes(4,'big',signed=True)+packet[16:]
    if mid in cp.REQUESTS:
        import canpian_protocol as wire
        if mid==0x4360:return wire.swap_in_response(request['bag_pos'],-1,code)
        if mid==0x4362:return wire.mount_response(request['canpian_pos'],request['cont_pos'],code)
        if mid==0x4364:return wire.unmount_response(request['canpian_pos'],code)
        if mid==0x4366:return wire.upgrade_response(request['cont_pos'],code)
        if mid==0x4368:return wire.sub_reset_response(request['cont_pos'],request['attr_pos'],code)
        if mid==0x436a:return wire.teji_reset_response(request['cont_pos'],code)
        if mid==0x436c:return wire.recycle_response(request['positions'],code)
        if mid==0x436e:return wire.swap_response(request['source_pos'],-1,request['destination_pos'],-1,code)
        return []
    if mid==0x45af:return xp.place_response(request['position'],request['slot'],request['source'],code)
    if mid==0x45b1:return xp.take_response(request['slot'],request['source'],code)
    if mid==0x45b5:return xp.reset_response(request['position'],0,code)
    if mid==0x459b:return xp.potential_reset_response(request['position'],0,code)
    if mid in (0x459d,0x45a1,0x45a5):return xp.simple_response(mid+1,code)
    if mid==0x45ad:return xp.skill_response(request['position'],request['skill_id'],0,code)
    if mid==0x459f:return xp.exchange_response(request['position'],0,code)
    if mid==0x45a3:return xp.training_response(request['position'],code)
    if mid==0x458c:return jp.build_upgrade(request,error=code)
    if mid==0x4566:return jp.build_batch_upgrade(code)
    if mid==0x457e:return xp.combine_scroll_response(request['item_id'],0,code)
    if mid==0x4580:
        from xinfa_slot_growth import upgrade_response
        return upgrade_response(request['slot'],request['mode'],False,progress or {},jingmai_progress,error=code)
    if mid==0x4582:
        from xinfa_slot_growth import info_response
        return info_response(progress or {},jingmai_progress)
    if mid==0x4572:return xp.yanxi_response(request['position'],request['node'],code)
    if mid==0x4574:return xp.yanxi_break_response(request['position'],0,code)
    return []

def jingmai_decode(inner,actor):
    mid=int.from_bytes(inner[4:8],'big');request=jp.decode_request(mid,inner,actor)
    if request is None:raise ValueError('Unsupported Acupoint request')
    return dict(request,mid=mid)

def jingmai_quote(role,progress,request,now):
    if request['action']=='info':return dict(progress=copy.deepcopy(progress),response=jc.initial(role['actor_id'],progress))
    return jc.quote(role,progress,request,now)

def jingmai_failure(request,error):
    action=request['action'];code=-120008
    if action=='upgrade':return jp.build_upgrade(request,error=code)
    if action=='batch_upgrade':return jp.build_batch_upgrade(code)
    if action=='unlock':return jp.build_unlock(request['value'],code)
    if action in ('gem_place','gem_take'):return jp.build_gem_attachment(request,0,code)
    if action=='gem_upgrade':return jp.build_gem_upgrade(code)
    return []

def jingwei_decode(inner,actor):
    mid=int.from_bytes(inner[4:8],'big');request=wp.decode_request(mid,inner,actor)
    if request is None:raise ValueError('Unsupported Chess request')
    return dict(request,action='query' if mid==0x19fb else 'schemes')

def jingwei_quote(role,progress,request,now):
    # Querying ownership is valid even below the operation's open level.
    reply=wp.data(progress) if request['action']=='query' else wp.scheme_data(progress)
    return dict(progress=copy.deepcopy(progress),response=reply)

def adapters(role=None):
    result={
        'xinfa':SimpleNamespace(REQUESTS=frozenset((0x45ab,0x45ad,0x45af,0x45b1,0x45b5,0x459b,0x459d,0x459f,0x45a1,0x45a3,0x45a5,0x4556,0x456c,0x456e,0x457c,0x4572,0x4574,0x4576,0x4578,0x457a,0x457e,0x4580,0x4582))|cp.REQUESTS|ld.REQUESTS,
            initial=xinfa_initial,decode_request=xinfa_decode,quote=xinfa_quote,failure=xinfa_failure),
        'jingmai':SimpleNamespace(REQUESTS=jp.REQUESTS,initial=jc.initial,decode_request=jingmai_decode,quote=jingmai_quote,failure=jingmai_failure),
        'lingshi':ls,
        'jingwei':wq,
    }
    if role is not None:
        from native_longzhu import adapter
        result['longzhu']=adapter(role)
        from native_knack import adapter as knack_adapter
        result['knack']=knack_adapter(role)
        import native_equipment
        result['equipment']=native_equipment
        from native_zhenpai import adapter as zhenpai_adapter
        result['zhenpai']=zhenpai_adapter(role)
        from native_affix import adapter as affix_adapter
        result['affix']=affix_adapter(role)
    return result
