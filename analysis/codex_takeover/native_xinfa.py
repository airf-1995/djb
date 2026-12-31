"""Original Xinfa gates and approved offline rolls; caller commits atomically."""
import copy,os
from xinfa_protocol import (info,place_response,take_response,bag_update,
                            simple_response,yanxi_response,yanxi_break_response,training_response,combine_scroll_response)
import xinfa_catalog as catalog

def initial(actor,progress):
    view=copy.deepcopy(progress)
    if not view.get('page_names'):view['page_names']=['心法一']
    packets=[info(view)]
    selected=view.get('training_position')
    if selected is not None and str(selected) in view.get('bag',{}):
        packets.append(training_response(selected))
    from xinfa_slot_growth import info_response as slot_info_response
    packets.append(slot_info_response(view))
    return packets

def _pages(role,state):
    # Original AcupointGlobalTable.m_nXinfaPageLevelArray; no invented fee.
    from xinfa_attributes import ROOT
    import json
    tables=json.loads((ROOT/'jingmai/resource_tables.json').read_text('utf-8'))
    source=next(t for t in tables if t['source']['name'].endswith('AcupointGlobalTable'))
    gates=[int(r['attributes']['v']) for r in source['rows'] if r['tag']=='m_nXinfaPageLevelArray' and 'v' in r['attributes']]
    count=max(1,sum(role['level']>=gate for gate in gates))
    names=state.setdefault('page_names',[])
    while len(names)<count:names.append('心法'+str(len(names)+1))

def quote(role,progress,request,wall_now):
    if request.get('mid')in (0x4576,0x457a):
        from xinfa_choices import quote as choice_quote
        return choice_quote(role,progress,request,wall_now)
    if request.get('mid')==0x4578:
        from xinfa_milestones import quote as milestone_quote
        return milestone_quote(role,progress,request,wall_now)
    if request.get('mid')==0x456e:
        from xinfa_decompose import quote as decompose_quote
        return decompose_quote(role,progress,request,wall_now)
    if request.get('mid')==0x457c:
        from xinfa_decompose import quote_lock
        return quote_lock(role,progress,request,wall_now)
    if request.get('mid')==0x456c:
        from native_system_chat import build_system_chat
        from xinfa_tengxin import quote as tengxin_quote

        plan=tengxin_quote(role,progress,request,wall_now)
        plan['notifications'].append(build_system_chat(plan.pop('policy_notice'),server_time=int(wall_now)))
        return plan
    if request.get('mid')==0x457e:
        item,count=request['item_id'],request['count']
        if not 1<=count<=65535:
            raise ValueError('衍心卷合成数量无效')
        scroll=next((r for r in catalog.rows('XinFa2HuajuanTable')
                     if catalog.integer(r,'m_nHuajuanItemID')==item and 'm_nFragmentItemID' in r),None)
        if scroll is None:
            raise ValueError('该衍心卷没有原残页兑换配置')
        fragment=catalog.integer(scroll,'m_nFragmentItemID')
        required=catalog.integer(scroll,'m_nFragmentExchangeNum')*count
        return dict(progress=progress,materials=[dict(template_id=fragment,count=required)],
                    grants=[dict(template_id=item,count=count,flags=1)],
                    response=combine_scroll_response(item,count))
    if request.get('mid') in (0x4580,0x4582):
        from xinfa_slot_growth import quote as slot_growth_quote
        return slot_growth_quote(role,progress,request,wall_now)
    if request.get('mid') in (0x45a5,0x4556):
        from xinfa_potential import quote as potential_quote
        return potential_quote(role,progress,request,wall_now)
    if request.get('mid')==0x459b:
        from xinfa_potential import quote_reset as potential_reset
        return potential_reset(role,progress,request)
    if request.get('action')=='upgrade' and request.get('type')==1:
        from xinfa_nodes import quote as node_quote
        return node_quote(role,progress,request,wall_now)
    if request.get('action')=='batch_upgrade' and request.get('type')==1:
        from xinfa_nodes import quote_batch as node_batch_quote
        return node_batch_quote(role,progress,request,wall_now)
    if request.get('mid')==0x45ad:
        from xinfa_skills import quote as skill_quote
        return skill_quote(role,progress,request,wall_now)
    if request.get('mid')==0x459f:
        from xinfa_exchange import quote as exchange_quote
        return exchange_quote(role,progress,request,wall_now)
    if request.get('mid')==0x45b5:
        from xinfa_reset import quote as reset_quote
        return reset_quote(progress,request)
    new=copy.deepcopy(progress);mid=request['mid'];bag=new.get('bag',{})
    costs={};materials=[];notifications=[]
    _pages(role,new)
    if mid==0x45ab:
        reply=info(new)
    elif mid==0x45a3:
        pos=request['position']
        if type(pos) is not int or not 0<=pos<=65535:raise ValueError('心法修炼位置无效')
        if pos==65535:
            new.pop('training_position',None)
        else:
            row=bag.get(str(pos))
            if row is None:raise ValueError('该修炼位置没有已学习心法')
            if row.get('level',0)>=catalog.old_cap(row):raise ValueError('心法已达到本层等级上限')
            new['training_position']=pos
        reply=training_response(pos)
    elif mid in (0x4592,0x45a9):
        from jingmai_protocol import build_page_switch,build_page_name
        if request['type']!=1:raise ValueError('心法页面类型无效')
        page=request['page']
        if not 0<=page<len(new['page_names']):raise ValueError('该心法页未达到原等级要求')
        if mid==0x4592:
            new['page']=page;reply=build_page_switch(1,page)
        else:
            if len(request['name'].encode('utf-8'))+1>32:raise ValueError('心法页名称超出原生长度')
            new['page_names'][page]=request['name'];reply=build_page_name(1,page,request['name'])
        notifications=[info(new)]
    elif mid in (0x45af,0x45b1):
        source=request['source']
        if source not in (0,1):raise ValueError('心法来源无效')
        slot=request['slot']
        if type(slot) is not int or not 0<=slot<5:raise ValueError('心法槽位无效')
        # AcupointLockTable200..203: slot1/2/3 level73, slot4 level81.
        # Slot0 is the initial slot. Root merges unlocked slot state from the
        # shared Acupoint UNLOCK flow; level alone must not unlock it silently.
        if role['level']<({1:73,2:73,3:73,4:81}.get(slot,1)):raise ValueError('心法槽位等级不足')
        if slot and slot not in new.get('unlocked_slots',[]):raise ValueError('心法槽位尚未解锁')
        page=str(new.get('page',0));key='pages_new' if source else 'pages'
        attached=new.setdefault(key,{}).setdefault(page,{})
        opposite=new.setdefault('pages' if source else 'pages_new',{}).setdefault(page,{})
        if mid==0x45af:
            pos=request['position'];active_bag=new.get('new_bag',{}) if source else bag;row=active_bag.get(str(pos))
            if not row:raise ValueError('该位置没有已学习心法')
            if any(active_bag.get(str(p),{}).get('id')==row['id'] for s,p in attached.items() if s!=str(slot) and p!=pos):
                raise ValueError('不能重复装用同一本心法')
            for s,p in list(attached.items()):
                if p==pos:del attached[s]
            opposite.pop(str(slot),None)
            attached[str(slot)]=pos;reply=place_response(pos,slot,source)
        else:
            if str(slot) not in attached:raise ValueError('心法槽位为空')
            del attached[str(slot)];reply=take_response(slot,source)
        from xinfa_slot_growth import info_response as slot_info_response
        notifications.append(info(new))
        notifications.append(slot_info_response(new))
    elif mid in (0x459d,0x45a1):
        pos=request['position'];row=bag.get(str(pos))
        if row is None:raise ValueError('该位置没有已学习心法')
        if mid==0x459d:
            row=catalog.old_upgrade(row,request['exp'])
            costs={'xiuwei':request['exp']};reply=simple_response(0x459e)
        else:
            row,materials=catalog.old_breakthrough(row);reply=simple_response(0x45a2)
        bag[str(pos)]=row;notifications=[bag_update(pos,row,0)]
    elif mid in (0x4572,0x4574):
        pos=request['position'];active=new.get('new_bag',{});row=active.get(str(pos))
        if row is None:raise ValueError('该位置没有新心法')
        if mid==0x4572:
            row,costs,materials,_=catalog.yanxi_quote(row,request['node'])
            reply=yanxi_response(pos,request['node'])
        else:
            row=catalog.yanxi_breakthrough(row);reply=yanxi_break_response(pos,row['cycle'])
        active[str(pos)]=row;notifications=[info(new)]
    else:raise ValueError('心法操作成本/门槛仍待恢复，未扣除资源')
    return dict(progress=new,costs=costs,materials=materials,grants=[],skills=[],response=reply,
                notifications=notifications,effects=catalog.effect_ids(new))
