"""Pure original identity plans. Does not spend currency or write a save.

The transaction owner must enforce all returned costs and apply every returned
effect atomically before accepting a plan. Unsupported predicates fail closed.
Cancellation's refund/reset rules remain an explicit evidence gap. One-click
uses the explicitly reconstructed offline-original-identity-one-click-v1 rule.
"""
from copy import deepcopy
import os
from identity_catalog import IdentityCatalog,identity_id,LEVEL_ENUM
import identity_protocol as protocol


class IdentityRuleError(ValueError):
    pass


def _role(role,key):return role[key] if isinstance(role,dict) else getattr(role,key)


def initial_core(level,gender,now,catalog=None):
    catalog=catalog or IdentityCatalog()
    if type(level) is not int or level not in catalog.exp:raise IdentityRuleError('original actor level missing')
    row=catalog.exp[level]
    # Native2fad340 opens only first empty slot when identity_count is zero.
    return {'talent_exp':{'exp':0,'max_exp':int(row['iExpMax']),'cost_exp':0,
            'max_cost_exp':int(row['iCostMax']),'daily_exp_get':0,'last_daily_exp_time':int(now)},
            'reset_times':0,'last_reset_time':0,'identities':[],
            'train':[],'has_return_auto_learn_exp':0,'auto_learn':[]}


def validate_core(core,catalog=None):
    if core=={}:return
    catalog=catalog or IdentityCatalog()
    try:
        encoded=protocol.initial(**core)
        if protocol.decode_snapshot(encoded)!=core:raise IdentityRuleError('noncanonical identity state')
        seen=set();indices=set()
        for row in core['identities']:
            idx=row['identity_index'];iid=row['identity_id'];state=row['identity_state']
            if not 1<=idx<=catalog.max_slots or idx in indices:raise IdentityRuleError('identity slot')
            indices.add(idx)
            if state not in (0,1,2):raise IdentityRuleError('identity state')
            if state==2:
                catalog.row(iid)
                if iid in seen:raise IdentityRuleError('duplicate selected identity')
                seen.add(iid)
            elif iid!=0 or row['talents']:raise IdentityRuleError('nonempty unselected slot')
            ts=set()
            for node in row['talents']:
                if node['talent_id'] in ts:raise IdentityRuleError('duplicate talent')
                ts.add(node['talent_id']);catalog.talent(iid,node['talent_id'],node['talent_level'])
        if any(type(v) is not int or v<0 for v in core['talent_exp'].values()):raise IdentityRuleError('identity exp bounds')
    except (KeyError,TypeError,ValueError) as error:
        if isinstance(error,IdentityRuleError):raise
        raise IdentityRuleError('invalid identity state: '+str(error)) from error


def _talents(record):return {x['talent_id']:x['talent_level'] for x in record['talents']}


def _already_linked(core,row,newlevel):
    # Native2fac930 examines row+1bc/1c0 onwards (seven pairs), returning
    # true when any selected linked identity already has the requested level.
    for i in range(1,8):
        name=row.get('enLinkIdentity'+str(i)+'Type');tid=int(row.get('iLinkTalent'+str(i)+'ID',0))
        if name and name!='IDENTITY_TYPE_NONE' and tid:
            iid=identity_id(name)
            if any(r['identity_state']==2 and r['identity_id']==iid and _talents(r).get(tid,0)>=newlevel for r in core['identities']):return True
    return False


def _can_add(core,catalog,level):
    if level<catalog.min_level:raise IdentityRuleError('identity actor level')
    staged={iid for iid,_ in catalog.levels}
    for row in core['identities']:
        if row['identity_id'] not in staged:continue
        if row['identity_state']==2 and catalog.level_for_talents(row['identity_id'],_talents(row))<1:
            raise IdentityRuleError('existing identities must meet original medium-stage talent gate')


def _check_talent(core,record,row,level,catalog):
    have=_talents(record)
    if row.get('m_bIsValid','0') not in ('1','TRUE'):raise IdentityRuleError('talent disabled')
    if level<int(row.get('iActorLevel',0)):raise IdentityRuleError('talent actor level')
    if catalog.level_for_talents(record['identity_id'],have)<LEVEL_ENUM[row['enIdentityLevel']]:raise IdentityRuleError('talent identity stage')
    prerequisites=[(int(row.get('iPreTalentID'+str(i),0)),int(row.get('iPreTalentLevel'+str(i),0))) for i in range(1,5)]
    prerequisites=[(tid,need) for tid,need in prerequisites if tid]
    # Native2faa980..2faaa22 records hasAny and anyPass, so these four
    # alternatives are OR branches, not a list of requirements to AND.
    if prerequisites and not any(have.get(tid,0)>=need for tid,need in prerequisites):raise IdentityRuleError('talent prerequisite')
    typ=row.get('enLearnedIdentityType1')
    if typ and typ!='IDENTITY_TYPE_NONE':
        iid=identity_id(typ);tid=int(row.get('iLearnedIdentityTalentID1',0));need=int(row.get('iLearnedIdentityLevel1',0))
        if not any(r['identity_id']==iid and _talents(r).get(tid,0)>=need for r in core['identities']):raise IdentityRuleError('learned identity prerequisite')
    condition=row.get('enTalentUnlockConditionType','ITUC_NONE')
    if condition!='ITUC_NONE' and not (condition=='ITUC_ACHV_REQUEST' and os.environ.get('TD_FAST_MOVEMENT')=='1'):
        raise IdentityRuleError('unsupported original unlock condition '+condition)


def quote(role,core,command,now,catalog=None):
    """Return a detached plan; caller must apply costs/effects before packets.

    Currency domain of original iConsumeMoney remains named ``money`` here;
    the caller must establish its wallet domain rather than silently guessing.
    """
    catalog=catalog or IdentityCatalog();level=_role(role,'level');gender=_role(role,'gender')
    current=deepcopy(core or initial_core(level,gender,now,catalog));validate_core(current,catalog)
    result={'progress':current,'packets':[],'costs':{'talent_exp':0,'money':0,'cultivation_exp':0,'items':[]},'effects':[],'grants':[]}
    action=command['action'];records=current['identities']
    if action=='change':
        iid=command['identity_id'];idx=command['identity_index'];catalog.require_identity(iid,level,gender)
        if not 1<=idx<=catalog.max_slots:raise IdentityRuleError('identity slot')
        target=next((r for r in records if r['identity_index']==idx),None)
        if target and target['identity_state']==2:raise IdentityRuleError('identity slot occupied')
        if not target and not (not records and idx==1):raise IdentityRuleError('identity slot locked')
        if any(r['identity_state']==2 and r['identity_id']==iid for r in records):raise IdentityRuleError('identity already selected')
        _can_add(current,catalog,level)
        selected={'identity_index':idx,'identity_id':iid,'identity_state':2,'level':0,'consume_exp':0,'talents':[]}
        if target:records[records.index(target)]=selected
        else:records.append(selected)
        result['packets']=[protocol.initial(**current),protocol.change()]
    elif action=='unlock':
        idx=command['identity_index'];_can_add(current,catalog,level)
        if not 1<=idx<=catalog.max_slots:raise IdentityRuleError('identity slot')
        if any(r['identity_index']==idx for r in records) or (not records and idx==1):raise IdentityRuleError('identity slot already unlocked')
        costrow=catalog.cost[idx]
        # This shipped table has no unlock item arrays. Refuse any future table
        # that adds them until those costs are incorporated in this plan.
        if any(k.startswith('nCostItem') for k in costrow):raise IdentityRuleError('unhandled original slot unlock items')
        records.append({'identity_index':idx,'identity_id':0,'identity_state':1,'level':0,'consume_exp':0,'talents':[]})
        result['packets']=[protocol.initial(**current),protocol.unlock(idx)]
    elif action=='learn':
        iid=command['identity_id'];tid=command['talent_id'];newlevel=command['talent_level']
        record=next((r for r in records if r['identity_id']==iid and r['identity_state']==2),None)
        if record is None:raise IdentityRuleError('identity not selected')
        if newlevel!=_talents(record).get(tid,0)+1:raise IdentityRuleError('talent level must advance once')
        row=catalog.talent(iid,tid,newlevel);_check_talent(current,record,row,level,catalog)
        costs=catalog.talent_cost(row,record['identity_index'])
        if _already_linked(current,row,newlevel):costs={'talent_exp':0,'money':0,'cultivation_exp':0,'items':[]}
        if costs['talent_exp']>current['talent_exp']['exp']:raise IdentityRuleError('insufficient identity exp')
        node=next((t for t in record['talents'] if t['talent_id']==tid),None)
        if node:node['talent_level']=newlevel
        else:record['talents'].append({'talent_id':tid,'talent_level':newlevel})
        record['level']=catalog.level_for_talents(iid,_talents(record));record['consume_exp']+=costs['talent_exp']
        current['talent_exp']['exp']-=costs['talent_exp'];current['talent_exp']['cost_exp']+=costs['talent_exp']
        result['costs']=costs;result['effects']=catalog.effects(row)
        # ACK mutates the client's talent cache, so authoritative full snapshot
        # follows ACK and replaces any duplicate node the native handler inserts.
        result['packets']=[protocol.learn(iid,tid,newlevel),protocol.initial(**current)]
    elif action=='one_click_upgrade':
        return quote_one_click(role,current,command,now,catalog)
    elif action=='cancel':
        raise IdentityRuleError('cancellation refund/reset and item-grant reversal not yet audited')
    else:raise IdentityRuleError('unknown identity action')
    validate_core(current,catalog)
    result['attributes']=catalog.attributes(current['identities'])
    result['packets'].append(protocol.attributes(result['attributes']))
    return result


def quote_one_click(role,core,command,now,catalog=None):
    """Atomic local reconstruction using original candidates, gates and prices.

    Policy is explicit: iterate the native preview order; learn only a current+1
    node whose original conditions pass, repeat until no further nodes resolve.
    Locked nodes are returned as skipped; no learned nodes is an explicit
    failure. Any insufficient exp rejects the entire detached plan, never
    selects an affordable subset.
    External money/material/cultivation-exp payment is checked once by owner.
    This does not claim to reproduce unavailable original server ordering.
    """
    catalog=catalog or IdentityCatalog()
    current=deepcopy(core or initial_core(_role(role,'level'),_role(role,'gender'),now,catalog));validate_core(current,catalog)
    iid=command['identity_id'];page=command['page']
    record=next((r for r in current['identities'] if r['identity_id']==iid and r['identity_state']==2),None)
    if record is None:raise IdentityRuleError('identity not selected')
    pending=catalog.one_click_preview(record,page)['candidates']
    if not pending:raise IdentityRuleError('one-click has no available original nodes')
    costs={'talent_exp':0,'money':0,'cultivation_exp':0,'items':[]};effects=[];grants=[];learned=[]
    item_costs={};last_errors={}
    # Every productive round removes at least one candidate, so the original
    # finite candidate count is also a strict round bound.
    for _ in range(len(pending)):
        remaining=[];changed=False
        for node in pending:
            try:plan=quote(role,current,dict(node,action='learn'),now,catalog)
            except (IdentityRuleError,ValueError) as error:
                if str(error)=='insufficient identity exp':raise
                remaining.append(node);last_errors[(node['talent_id'],node['talent_level'])]=str(error);continue
            current=plan['progress'];changed=True;learned.append(dict(node))
            for field in ('talent_exp','money','cultivation_exp'):costs[field]+=plan['costs'][field]
            for item in plan['costs']['items']:
                tid=item['template_id'];item_costs[tid]=item_costs.get(tid,0)+item['count']
            effects.extend(dict(effect,origin=dict(node)) for effect in plan['effects'])
            grants.extend(plan['grants'])
        pending=remaining
        if not pending:break
        if not changed:
            if not learned:
                detail='; '.join(str(k)+': '+v for k,v in sorted(last_errors.items())[:8])
                raise IdentityRuleError('one-click has no reachable original nodes: '+detail)
            break
    costs['items']=[{'template_id':tid,'count':count} for tid,count in sorted(item_costs.items())]
    attrs=catalog.attributes(current['identities']);validate_core(current,catalog)
    return {'policy':'offline-original-identity-one-click-v1','progress':current,
            'costs':costs,'effects':effects,'grants':grants,'attributes':attrs,'learned':learned,
            'skipped':[dict(node,reason=last_errors.get((node['talent_id'],node['talent_level']),'original gate')) for node in pending],
            'packets':[protocol.one_click_upgrade(iid,page),protocol.initial(**current),protocol.attributes(attrs)]}
