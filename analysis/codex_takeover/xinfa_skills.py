"""Original heart skill IDs, native ranks and paid learning requirements."""
import json,copy
from pathlib import Path
from functools import lru_cache
from native_skill_entries import entry_from_resource
from xinfa_catalog import rows,integer,use_reset_credit
from xinfa_protocol import bag_update,skill_response
ROOT=Path(__file__).resolve().parent/'static/xinfa'
@lru_cache(None)
def metadata():
    snapshot=json.loads((ROOT/'skill_metadata_runtime.json').read_text('utf-8'))
    return {r['id']:entry_from_resource(r) for r in snapshot['rows'] if 19000000<=r['id']<=191000000}
@lru_cache(None)
def cost_rows():
    path=ROOT/'skill_client_rows.json'
    if not path.exists():raise ValueError('心法技能原始消耗表尚未采集')
    return {r['id']:r for r in json.loads(path.read_text('utf-8'))}

def equipped_skills(progress):
    """Learned skills exposed by equipped hearts: main old heart skills plus all equipped V2 Chengwu skills."""
    page=str(progress.get('page',0));oldpos=progress.get('pages',{}).get(page,{}).get('0')
    modern_attached=progress.get('pages_new',{}).get(page,{})
    if oldpos is not None and '0' in modern_attached:raise ValueError('主心法槽来源冲突')
    if oldpos is not None:
        row=progress.get('bag',{}).get(str(oldpos))
        if row is None:raise ValueError('主心法未收藏')
        known=metadata();result=[]
        for sid in row.get('skills',[]):
            if sid not in known:raise ValueError('主心法技能身份缺失')
            result.append(sid)
        return result
    if modern_attached:
        nb=progress.get('new_bag',{});result=[];seen=set()
        for skey in sorted(modern_attached.keys(),key=lambda x:int(x)):
            row=nb.get(str(modern_attached[skey]))
            if row is None:raise ValueError('已装用的新心法背包项缺失')
            for sid,level in zip(row.get('cw_ids',[]),row.get('cw_efficiency',[])):
                if not sid:continue
                found=[r for r in rows('XinFa2ChengwuSkillMapTable') if integer(r,'m_nSrcXinfaID')==sid and integer(r,'m_nEfficiencyLevel')==level]
                if len(found)!=1:raise ValueError('承武技能映射未核验')
                msid=integer(found[0],'m_nSkillID')
                if msid not in seen:seen.add(msid);result.append(msid)
        return result
    return []
def quote(role,progress,request,wall_now):
    new=copy.deepcopy(progress);pos=request['position'];sid=request['skill_id']
    row=new.get('bag',{}).get(str(pos))
    if row is None:raise ValueError('该位置没有心法')
    original=[r for r in rows('XinFaSkillTable') if integer(r,'m_nXinFaID')==row['id'] and integer(r,'m_nSkillID')==sid]
    if len(original)!=1:raise ValueError('该技能不属于此心法')
    gate=original[0];entry=metadata().get(sid);cost=cost_rows().get(sid)
    if entry is None or cost is None:raise ValueError('原技能身份/费用缺失')
    effective_awake=row.get('awake_level',0)
    if not row.get('is_awake',0):
        for aw in rows('XinFaAwakeTable'):
            if integer(aw,'m_nXinFaID')==row['id'] and integer(aw,'m_nCycle')<=row.get('cycle',0):
                effective_awake=max(effective_awake,integer(aw,'m_nAwakeLevel'))
    for current,required in [(row.get('level',0),integer(gate,'m_nXinFaLevel')),(row.get('cycle',0),integer(gate,'m_nXinFaCycle')),(effective_awake,integer(gate,'m_nAwakeLevel')),(role['level'],cost['required_actor_level'])]:
        if current<required:raise ValueError('心法技能等级/突破/觉醒前置不足')
    if effective_awake>row.get('awake_level',0):row['awake_level']=effective_awake
    learned=row.setdefault('skills',[]);old=[s for s in learned if metadata().get(s) and metadata()[s].group_id==entry.group_id]
    rank=max((metadata()[s].level for s in old),default=0)
    if entry.level!=rank+1:raise ValueError('心法技能须逐级学习')
    amount=cost['cost_xiuwei']
    if type(amount) is not int or amount<0:raise ValueError('非法原技能费用')
    credit=use_reset_credit(new,amount)
    row['skills']=[s for s in learned if s not in old]+[sid]
    if len(row['skills'])>5:raise ValueError('心法技能槽超出原生上限')
    return dict(progress=new,costs={'xiuwei':amount-credit} if amount>credit else {},materials=[],grants=[],skills=[sid],
        notifications=[bag_update(pos,row,0)],response=skill_response(pos,sid,new.get('reset_xiuwei',0)),source={'skill_id':sid,'native_group':entry.group_id,'rank':entry.level,'xiuwei':amount,'reset_credit_used':credit})
