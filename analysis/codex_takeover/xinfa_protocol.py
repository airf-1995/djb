"""Original stAcupoint_pkg heart-method codecs (selector39929B0).

Fields from generated decoders39897C0/3988C20,3983510,39886B0,
398BFE0/C200/C470/C620/C800 and their named printers. No native execution.
"""
import struct
from skill_protocol import request_body,response

def decode_request(mid,inner,actor):
    if int.from_bytes(inner[16:24],'big')!=actor:raise ValueError('Xinfa actor mismatch')
    body=request_body(mid,inner)
    if mid==0x456e:
        # XINFA2_MSGID_DECOMPOSE_REQ (sender 0x4079310): count + up to 20 new_bag indices (bagIndex).
        if len(body)<8:raise ValueError('short Xinfa2 decompose request')
        count,=struct.unpack_from('>i',body,0)
        if not 1<=count<=20 or len(body)!=4+4*count:raise ValueError('Xinfa2 decompose count/size')
        positions=list(struct.unpack_from('>'+str(count)+'i',body,4))
        return dict(mid=mid,positions=positions)
    if mid==0x4576:
        if len(body)<5:raise ValueError('short Xinfa Ningxin selection')
        pos,count=struct.unpack_from('>iB',body)
        if count>4 or len(body)!=5+4*count:raise ValueError('Xinfa Ningxin selection size')
        return dict(mid=mid,position=pos,attr_ids=list(struct.unpack_from('>'+str(count)+'i',body,5)))
    if mid==0x459f:
        cursor=0
        def take(fmt):
            nonlocal cursor
            n=struct.calcsize(fmt)
            if cursor+n>len(body):raise ValueError('short Xinfa exchange')
            result=struct.unpack_from(fmt,body,cursor);cursor+=n;return result
        def item_list():
            count,=take('>i')
            if not 0<=count<=764:raise ValueError('Xinfa exchange item count')
            nums=take('>'+str(count)+'H');positions=take('>'+str(count)+'i')
            return [{'count':n,'position':pos} for n,pos in zip(nums,positions)]
        position,item_id=take('>Hi');items=item_list();sheet_id,=take('>i');sheets=item_list();materials=item_list()
        if cursor!=len(body):raise ValueError('trailing Xinfa exchange')
        return dict(mid=mid,position=position,item_id=item_id,items=items,sheet_id=sheet_id,sheets=sheets,materials=materials)
    formats={0x45ab:('>i',('value',)),0x459b:('>H',('position',)),0x459d:('>Hi',('position','exp')),
             0x4572:('>iB',('position','node')),0x4574:('>i',('position',)),
             0x45ad:('>Hi',('position','skill_id')),
             0x45a1:('>H',('position',)),0x45a3:('>H',('position',)),
             0x4578:('>i',('group_id',)),0x457e:('>ii',('item_id','count')),
             0x4580:('>iii',('slot','mode','expected_growth')),0x4582:('>i',('reserve',)),
             0x457a:('>HBH',('position','slot','source_position')),
             0x457c:('>iB',('position','locked')),
             0x45a5:('>HB',('position','attribute')),0x4556:('>HB',('position','attribute')),
             0x45af:('>HBB',('position','slot','source')),
             0x45b1:('>BB',('slot','source')),0x45b5:('>H',('position',))}
    if mid not in formats:raise ValueError('Unsupported Xinfa request codec')
    fmt,fields=formats[mid]
    if len(body)!=struct.calcsize(fmt):raise ValueError('Xinfa request size')
    return dict(mid=mid,**dict(zip(fields,struct.unpack(fmt,body))))

def old_row(row,pos=None):
    """Only audited base arrays; optional activated nodes/skills stay explicit.

    attr_positions carries the new multi-attribute-group potential ranks of
    522/523/525/526: decoder3983510 reads up to five 12-byte rows that
    printer39830b0 names astAttr_pos[iPos,iLevel,iExp], and the client
    multiplies those ranks by XinFaAwakePeiyangNewTable per-rank values. An
    empty array leaves it reading uninitialised rank/exp slots. attr_common_base
    is the second optional array; it stays empty until every QianXiuAttrsType
    ordinal is audited (attr_qxt_enum_registration.txt lacks
    ESU_QXT_ATTR_PVP_EXTRA_CRIT_RATE), so rows carrying it are rejected.
    """
    if row.get('common'):raise ValueError('新版潜修通用属性缓存尚未核验属性枚举值')
    positions=row.get('attr_positions')
    if positions is None:
        from xinfa_catalog import potential_positions
        positions=potential_positions(row)
    if len(positions)>5:raise ValueError('Xinfa attr position limit')
    if any(type(r[k]) is not int or not 0<=r[k]<2**31 for r in positions for k in ('position','level','exp')):
        raise ValueError('Xinfa attr position value bounds')
    if 'node_levels' in row and pos is not None:
        try:
            from xinfa_nodes import selected_topology
            tid=selected_topology(row)
            active=[{'channel':pos,'position':int(k.split(':')[1]),'level':v}
                    for k,v in sorted(row['node_levels'].items()) if int(k.split(':')[0])==tid and v]
        except Exception:
            active=row.get('active',[])
    else:
        active=row.get('active',[])
    if len(active)>25 or len({r['position'] for r in active})!=len(active):raise ValueError('Xinfa active node limit/duplicate')
    if any(type(r[k]) is not int or not 0<=r[k]<256 for r in active for k in ('channel','position','level')):raise ValueError('Xinfa active node byte bounds')
    skills=row.get('skills',[])
    if len(skills)>5 or any(type(sid) is not int or sid<=0 for sid in skills):raise ValueError('Xinfa skill slots')
    prime=row.get('primary',[0]*8);levels=row.get('primary_levels',[0]*8);exp=row.get('primary_exp',[0]*8)
    if any(len(a)!=8 for a in (prime,levels,exp)):raise ValueError('Xinfa8 native primary slots')
    result=struct.pack('>iiBB',row['id'],row.get('exp',0),row.get('level',1),row.get('cycle',0))
    result+=struct.pack('>8ii8i8i',*prime,row.get('peiyang_value',0),*levels,*exp)
    result+=struct.pack('>i',len(positions))+b''.join(struct.pack('>3i',r['position'],r['level'],r['exp']) for r in positions)
    result+=struct.pack('>iB',0,len(active))+b''.join(struct.pack('>BBB',r['channel'],r['position'],r['level']) for r in active)
    result+=bytes([len(skills)])+struct.pack('>'+str(len(skills))+'i',*skills)
    awake_level=row.get('awake_level',0)
    is_awake=row.get('is_awake',0)
    if not is_awake and not awake_level and row.get('cycle',0)>0:
        from xinfa_catalog import rows as catalog_rows,integer
        for aw in catalog_rows('XinFaAwakeTable'):
            if integer(aw,'m_nXinFaID')==row['id'] and integer(aw,'m_nCycle')<=row.get('cycle',0):
                awake_level=max(awake_level,integer(aw,'m_nAwakeLevel'))
    result+=struct.pack('>BB',awake_level,is_awake)
    assert len(result)==122+12*len(positions)+4*len(skills)+3*len(active)
    return result

def new_row(row):
    """3984620: all authored compact CW/NX arrays and per-slot candidates."""
    cw=row.get('cw_ids',[]);eff=row.get('cw_efficiency',[])
    nx=row.get('nx_attrs',[]);qualities=row.get('nx_qualities',[]);candidates=row.get('nx_candidates',[[] for _ in nx])
    bitmap=bytes(row.get('bitmap',[]))
    if len(cw)!=len(eff) or len(cw)>2 or len(nx)!=len(qualities) or len(nx)>4 or len(nx)!=len(candidates) or len(bitmap)>40:
        raise ValueError('Xinfa2 compact arrays')
    if row.get('nx_quality_group'):
        # 存档保存AddAttrID供属性汇总；原30460D5..3046108的线协议使用m_nID属性组。
        import xinfa_catalog as catalog
        pools=[{catalog.integer(r,'m_nAddAttrID'):catalog.integer(r,'m_nID')
                for r in catalog.rows('XinFa2NingxinAttrPoolTable')
                if catalog.integer(r,'m_nNingxinQualityGroup')==row['nx_quality_group']
                and catalog.integer(r,'m_nNingxinQuality')==quality}for quality in qualities]
        nx=[pool[value] if value else 0 for pool,value in zip(pools,nx)]
        candidates=[[pool[value]for value in values]for pool,values in zip(pools,candidates)]
    result=struct.pack('>iiHB',row['id'],row['source_id'],row['source_position'],len(cw))+bytes(eff)
    result+=struct.pack('>'+str(len(cw))+'i',*cw)+struct.pack('>iBi',row.get('cw_quality_group',0),len(nx),row.get('nx_quality_group',0))
    result+=bytes(qualities)+struct.pack('>'+str(len(nx))+'i',*nx)
    result+=struct.pack('>BBB',row.get('direct_select',0),row.get('cycle',0),len(bitmap))+bitmap
    for values in candidates:
        if len(values)>5:raise ValueError('Xinfa2 candidate limit')
        result+=bytes([len(values)])+struct.pack('>'+str(len(values))+'i',*values)
    result+=struct.pack('>BQ',row.get('locked',0),int(row.get('instance_uid',0)))
    return result

def info(progress, jingmai_progress=None):
    """45AC full information, including new books and milestone progress."""
    names=progress.get('page_names',[])
    if len(names)>10:raise ValueError('Xinfa page count')
    body=struct.pack('>iBB',0,progress.get('page',0),len(names))
    for name in names:
        raw=name.encode('utf-8')+b'\0'
        if len(raw)>32:raise ValueError('Xinfa page name bound')
        body+=struct.pack('>i',len(raw))+raw
    pages=progress.get('pages',{})
    new_bag=progress.get('new_bag',{})
    for page in range(10):
        attached=pages.get(str(page),{})
        new_attached=progress.get('pages_new',{}).get(str(page),{})
        old_slots=[]
        new_slots=[]
        for i in range(5):
            si=str(i)
            npos=new_attached.get(si,-1)
            if npos!=-1 and str(npos) in new_bag:
                opos=int(new_bag[str(npos)].get('source_position',-1))
            else:
                opos=attached.get(si,-1)
            old_slots.append(opos)
            # Native 0x45AC receiver (0x32adc30) and 0x45B0 receiver (0x32b1480) both use
            # 1-based new_bag indices (npos + 1), with 0 meaning empty.
            new_slots.append(npos+1 if npos>=0 else 0)
        body+=struct.pack('>5h5i',*old_slots,*new_slots)
    bag=progress.get('bag',{})
    if len(bag)>100:raise ValueError('Xinfa bag bound')
    body+=struct.pack('>iQi',progress.get('reset_cd',0),progress.get('reset_xiuwei',0),len(bag))
    for pos,row in sorted(bag.items(),key=lambda item:int(item[0])):
        if not 0<=int(pos)<100:raise ValueError('Xinfa bag position')
        body+=struct.pack('>H',int(pos))+old_row(row,int(pos))
    new_bag=progress.get('new_bag',{})
    if len(new_bag)>500 or sorted(map(int,new_bag))!=list(range(len(new_bag))):raise ValueError('Xinfa2 bag indexes must be dense')
    body+=struct.pack('>Bi',progress.get('hide',0),len(new_bag))
    body+=b''.join(new_row(new_bag[str(i)]) for i in range(len(new_bag)))
    milestones=progress.get('milestones',{})
    if len(milestones)>200:raise ValueError('Xinfa2 milestone limit')
    from xinfa_tengxin_protocol import milestone_row
    body+=struct.pack('>i',len(milestones))
    body+=b''.join(milestone_row(row) for _,row in sorted(milestones.items(),key=lambda item:int(item[0])))
    # WeGame 2026-12-23 45AC tail (0x13f13f7 -> 0x13f0740): stXinfa2_slot_growth (5 x 12B slots + iPage_id = 64B).
    # Keep the persisted slot growth in sync with 0x4583, otherwise the client
    # keeps submitting stale expected_growth and every 0x4580 upgrade is refused.
    from xinfa_slot_growth import encode_slot_info
    body+=encode_slot_info(progress,jingmai_progress)
    return response(0x45ac,body)

def combine_scroll_response(item_id,count,error=0):
    return response(0x457f,struct.pack('>iii',error,item_id,count))


def bag_update(position,row,update_type=0):
    return response(0x459a,struct.pack('>H',position)+old_row(row,position)+struct.pack('>i',update_type))

def place_response(position,slot,source,error=0):return response(0x45b0,struct.pack('>iHBB',error,position,slot,source))
def take_response(slot,source,error=0):return response(0x45b2,struct.pack('>iBB',error,slot,source))
def simple_response(mid,error=0):
    if mid not in (0x459e,0x45a2,0x45a6,0x4557,0x456f,0x457d):raise ValueError('Xinfa simple reply')
    return response(mid,struct.pack('>i',error))

def exchange_response(position,value,error=0):return response(0x45a0,struct.pack('>iHi',error,position,value))

def potential_reset_response(position,heart,error=0):
    return response(0x45ba,struct.pack('>iHi',error,position,heart))

def yanxi_response(position,node,error=0):
    return response(0x4573,struct.pack('>iiBB',error,position,node,0))

def yanxi_break_response(position,cycle,error=0):
    return response(0x4575,struct.pack('>iiB',error,position,cycle))

def skill_response(position,skill_id,reset_xiuwei,error=0):
    return response(0x45ae,struct.pack('>HiQi',position,skill_id,reset_xiuwei,error))

def reset_response(position,reset_xiuwei,error=0):
    return response(0x45b6,struct.pack('>HQi',position,reset_xiuwei,error))

def reset_credit_update(reset_xiuwei):
    return response(0x45b7,struct.pack('>Q',reset_xiuwei))

def training_response(position,error=0):
    """45A4: selected old-heart bag position, FFFF means take out.

    Handler225CFC0 dispatches to1F60DB0 for a real position and clears
    manager1E360/1E36C for FFFF. This ACK does not grant training XP.
    """
    return response(0x45a4,struct.pack('>Hi',position,error))

