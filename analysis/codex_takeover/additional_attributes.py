"""Pure normalization of captured stEquipAdditionalProperty resource rows.

Offsets/types: native23FD2D0..23FECF0. Labels3043410, sum3042BB0.
Wire indices always XML Definition.Id-1, never the reflection enum ordinal.
This returns source contributions; it does not perform primary conversion.
"""
from functools import lru_cache
from pathlib import Path
from decimal import Decimal,InvalidOperation
import json,math,re,struct,xml.etree.ElementTree as ET
from native_attribute_units import wire_precision

HERE=Path(__file__).resolve().parent
DATA=HERE/'static/attributes'
PRIMARY=('Lidao','Gengu','Qijin','Shenfa','Dongcha','Renjin')
PRIMARY_FIELDS=('nLidao','nGengu','nYuanqi','nShenfa','nDongcha','nRenjin')
POLICY='original_level_flat + additional_raw_flat + primary_conversion_once'

# nJianxin is deliberately outside MAPPING. Original reflection23FD94F stores
# it as signed i32 row+0x88, alongside the separate nGongli correction. The
# score resources distinguish PrimeJianxin (primary cache7) from final PVE
# display wire99. Merely joining its name to XML JIANXIN Id100 would feed that
# final cache back into score inputs. Keep the source correction explicit;
# the owner adds cache7 once and publishes final99 only after rating calculation.

MAPPING={
 'nWaigongATK':('WAIGONG_ATK_MIN','WAIGONG_ATK_MAX'),
 'nNeigongATK':('NEIGONG_ATK_MIN','NEIGONG_ATK_MAX'),
 'nWaigongDEF':('WAIGONG_DEF',),'nNeigongDEF':('NEIGONG_DEF',),
 'nHpMax':('MAX_HP',),'nMpMax':('MAX_MP',),'nDingliMax':('DINGLI_MAX',),
 'fHitPCT':('HIT_RATE',),'fDodgePCT':('EVADE_RATE',),'fCritPCT':('CRIT_RATE',),
 'fCritDamage':('CRIT_MULTIPLE',),'fCritHoldOut':('RISIST_CRIT_RATE',),
 'fCritDamageHoldOut':('RISIST_CRIT_MULTIPLE',),
 'nWaigongAvoid':('WAIGONG_AVOID_DMG_VAL',),'nWaigongAvoidLv':('WAIGONG_AVOID_DMG_LVL',),
 'nNeigongAvoid':('NEIGONG_AVOID_DMG_VAL',),'nNeigongAvoidLv':('NEIGONG_AVOID_DMG_LVL',),
 'nWaigongAtkWeakVal':('WAIGONG_ATK_WEAK_VAL',),'nNeigongAtkWeakVal':('NEIGONG_ATK_WEAK_VAL',),
 'nWaigongDefWeakVal':('WAIGONG_DEF_WEAK_VAL',),'nNeigongDefWeakVal':('NEIGONG_DEF_WEAK_VAL',),
 'fWaigongDefWeakMult':('WAIGONG_DEF_WEAK_MULT',),'fNeigongDefWeakMult':('NEIGONG_DEF_WEAK_MULT',),
 'nDmgEnhanceLv':('DMG_ENHANCE_LVL',),'nCureEffect':('CURE_EFFECT',),
 'nPvpExtraCritRate':('PVP_EXTRA_CRIT_RATE',),'nExtraAtkMin':('EXTRA_ATK_MIN',),
 'nExtraAtkMax':('EXTRA_ATK_MAX',),'nExtraDef':('EXTRA_DEF',),'nExtraLevel':('EXTRA_LEVEL',),
 'nTotalCritMultipleLowLimit':('TOTAL_CRIT_MULTIPLE_LOW_LIMIT',),'nXPMax':('XP_MAX',),
}
for weather in ('Sunshine','Thunder','Snow'):
 for suffix in ('Atk','Def','AtkWeak','DefWeak'):
  enum=re.sub(r'(?<!^)(?=[A-Z])','_',weather+suffix).upper()
  MAPPING['n'+weather+suffix]=(enum,)

NODE_PRIMARY=('m_nLidao','m_nGengu','m_nQijin','m_nShenfa','m_nDongcha','m_nRenjin')
NODE_MAPPING={
 'm_nWaigongAtkMin':'WAIGONG_ATK_MIN','m_nWaigongAtkMax':'WAIGONG_ATK_MAX',
 'm_nNeigongAtkMin':'NEIGONG_ATK_MIN','m_nNeigongAtkMax':'NEIGONG_ATK_MAX',
 'm_nWaigongDef':'WAIGONG_DEF','m_nNeigongDef':'NEIGONG_DEF',
 'm_nHpMax':'MAX_HP','m_nMpMax':'MAX_MP','m_nDingliMax':'DINGLI_MAX',
 'm_fHitPCT':'HIT_RATE','m_fDodgePCT':'EVADE_RATE','m_fCritPCT':'CRIT_RATE',
 'm_fCritDamage':'CRIT_MULTIPLE','m_fCritResistancePCT':'RISIST_CRIT_RATE',
 'm_fCritResistanceMultiplePCT':'RISIST_CRIT_MULTIPLE','m_fCritHoldOut':'RISIST_CRIT_RATE',
 'm_fCritDamageHoldOut':'RISIST_CRIT_MULTIPLE',
 'm_nWaigongAvoid':'WAIGONG_AVOID_DMG_VAL','m_nWaigongAvoidLv':'WAIGONG_AVOID_DMG_LVL',
 'm_nNeigongAvoid':'NEIGONG_AVOID_DMG_VAL','m_nNeigongAvoidLv':'NEIGONG_AVOID_DMG_LVL',
 'm_nWaigongAtkWeakVal':'WAIGONG_ATK_WEAK_VAL','m_nNeigongAtkWeakVal':'NEIGONG_ATK_WEAK_VAL',
 'm_nWaigongDefWeakVal':'WAIGONG_DEF_WEAK_VAL','m_nNeigongDefWeakVal':'NEIGONG_DEF_WEAK_VAL',
 'm_fWaigongDefWeakMult':'WAIGONG_DEF_WEAK_MULT','m_fNeigongDefWeakMult':'NEIGONG_DEF_WEAK_MULT',
 'm_nDmgEnhanceLv':'DMG_ENHANCE_LVL','m_nCureEffect':'CURE_EFFECT',
 'm_fPvpExtraCritRate':'PVP_EXTRA_CRIT_RATE','m_nPvpExtraCritRate':'PVP_EXTRA_CRIT_RATE',
 'm_nExtraAtkMin':'EXTRA_ATK_MIN','m_nExtraAtkMax':'EXTRA_ATK_MAX','m_nExtraDef':'EXTRA_DEF',
 'm_nExtraLevel':'EXTRA_LEVEL','m_nTotalCritMultipleLowLimit':'TOTAL_CRIT_MULTIPLE_LOW_LIMIT',
 'm_nSunshineAtk':'SUNSHINE_ATK','m_nThunderAtk':'THUNDER_ATK','m_nSnowAtk':'SNOW_ATK',
}
NODE_CONFIGURATION={'m_nAcupointID','m_nAcupointGroup','m_nAcupointLevel','m_nIconType',
 'm_nLevelCond','m_nExp','m_nCostGem','m_nPreGroupID','m_nPreGroupLevel','m_nPreXinfaLevel',
 'm_nXiuWeiMax','m_nXinFaUpExp','m_nGemRecycleExp','m_nBackItemId','m_nAbilityType',
 'm_nAbilitySubType','m_nStageId','m_nUseBoundCond'}

def normalize_node_attributes(attrs,*,source_key='cultivation_nodes',scale=1):
    """Convert an original m_n/m_f dictionary from Normal/Gem/heartmethod nodes.

    Accepts both a raw resource row and an already additive attribute dict.
    No primary-derived fight values are inserted; the owner applies that once.
    Unknown nonzero attribute candidates remain visible for further audit.
    """
    if not isinstance(attrs,dict) or not isinstance(source_key,str):raise ValueError('Node attribute source required')
    factor=f32(float(scale))
    if not math.isfinite(factor) or not 0<=factor<=100:raise ValueError('Invalid node scale')
    fields={};unknown=[]
    for key,value in attrs.items():
        if key in NODE_CONFIGURATION or key.endswith('Name') or key.startswith('m_fXinFaAssis') or not key.startswith(('m_n','m_f')):continue
        try:number=Decimal(str(value))
        except InvalidOperation:continue
        if not number.is_finite():raise ValueError('Nonfinite node attribute')
        if key.startswith('m_n') and number!=number.to_integral_value():raise ValueError('Noninteger original node attribute '+key)
        converted=f32(f32(float(number))*factor)
        fields[key]=int(converted) if key.startswith('m_n') else converted
    primary=[fields.get(key,0) for key in NODE_PRIMARY];fight=[0]*169;applied=[];defs=definitions()
    used=set(NODE_PRIMARY)|{'m_nGongli','m_nJianxin'};emitted={}
    for key,suffix in NODE_MAPPING.items():
        value=fields.get(key,0);used.add(key)
        if not value:continue
        enum='E_RES_ATTR_'+suffix;definition=defs.get(enum)
        if definition is None:raise ValueError('Missing original node attribute definition '+enum)
        if enum in emitted:raise ValueError('Ambiguous duplicate node attribute aliases '+key+'/'+emitted[enum])
        emitted[enum]=key;index=int(definition['Id'])-1;precision=float(wire_precision(index,definition['m_fPrecision']))
        converted=f32(f32(float(value))*f32(1/precision));wire=int(converted)
        fight[index]+=wire
        applied.append(dict(field=key,enum=enum,definition_id=int(definition['Id']),wire_index=index,
                            precision=str(wire_precision(index,definition['m_fPrecision'])),resource_precision=definition['m_fPrecision'],scaled=value,wire_value=wire))
    for key,value in fields.items():
        if key not in used and value:unknown.append(dict(field=key,raw=str(attrs[key]),scaled=value,
                                                       reason='No established original packet definition mapping'))
    rating=fields.get('m_nGongli',0);pve_rating=fields.get('m_nJianxin',0)
    return dict(source_key=source_key,primary=primary,fight=fight,explicit_rating=rating,explicit_pve_rating=pve_rating,fields=fields,
                field_sources=applied,unresolved_nonzero=unknown,policy=POLICY,
                _rating_basis=dict(kind='explicit_original_node_m_nGongli',signed=True,scaled=rating,
                                   pve=dict(kind='explicit_original_node_m_nJianxin',signed=True,scaled=pve_rating),
                                   final_fight99_excluded=True,
                                   primary_secondary_rating_not_included=True),
                source_plan=[dict(key=source_key,kind='primary_flat',primary_conversion='once_by_owner'),
                             dict(key=source_key,kind='direct_secondary_flat',derived_from_primary=False),
                             dict(key=source_key,kind='explicit_rating_adjustment',signed=True),
                             dict(key=source_key,kind='explicit_pve_rating_adjustment',signed=True)])

def normalize_qianxiu(entries,*,scale=1,source_key='xinfa_potential'):
    """XinFaAwakePeiyangNewTable groups: QianXiuAttrsType names to wire values.

    The 潜修 enum ordinal is not the resource Id; only its ATTR members are
    mapped here, by E_RES_ATTR_<suffix>. PrimeAttr members and rating slots are
    emitted as primary by the owner. Values arrive already multiplied by the
    saved rank, and scale follows3032BB0 float32 multiply then truncation.
    """
    if not entries:raise ValueError('新版潜修属性来源为空')
    factor=f32(float(scale))
    if not math.isfinite(factor) or not 0<=factor<=100:raise ValueError('Invalid qianxiu scale')
    defs=definitions();fight=[0]*169;applied=[]
    for name,value in entries:
        if not name.startswith('ESU_QXT_ATTR_'):raise ValueError('未核验的新版潜修属性类型 '+name)
        enum='E_RES_ATTR_'+name[len('ESU_QXT_ATTR_'):]
        definition=defs.get(enum)
        if definition is None:raise ValueError('Missing original attribute definition '+enum)
        index=int(definition['Id'])-1;precision=float(wire_precision(index,definition['m_fPrecision']))
        if not 0<=index<169 or precision<=0:raise ValueError('Invalid original attribute definition')
        converted=f32(f32(f32(float(value))*factor)*f32(1/precision));wire=int(converted)
        fight[index]+=wire
        applied.append(dict(field=name,enum=enum,definition_id=int(definition['Id']),wire_index=index,
                            precision=str(wire_precision(index,definition['m_fPrecision'])),
                            resource_precision=definition['m_fPrecision'],scaled=value,wire_value=wire))
    return dict(source_key=source_key,primary=[0]*6,fight=fight,explicit_rating=0,explicit_pve_rating=0,
                fields={},field_sources=applied,unresolved_nonzero=[],policy=POLICY,
                _rating_basis=dict(kind='qianxiu_groups_no_rating_slot',signed=True,scaled=0,
                                   pve=dict(kind='qianxiu_groups_no_pve_slot',signed=True,scaled=0),
                                   final_fight99_excluded=True,primary_secondary_rating_not_included=True),
                source_plan=[dict(key=source_key,kind='direct_secondary_flat',derived_from_primary=False)])

@lru_cache(maxsize=1)
def metadata():return json.loads((DATA/'field_metadata.json').read_text(encoding='utf-8'))['fields']

@lru_cache(maxsize=1)
def rows():
    source=json.loads((HERE/'static/xinfa/additional_attribute_rows.json').read_text(encoding='utf-8'))
    out={r['id']:r for r in source}
    if len(out)!=20002:raise ValueError('Additional attribute resource count differs')
    return out

@lru_cache(maxsize=1)
def definitions():
    text=(HERE/'static/attr_definition_original.xml').read_text(encoding='utf-8-sig')
    text=re.sub(r'\s+\[[^\]]+\]="[^"]*"','',text)
    return {e.get('m_eAttrName'):dict(e.attrib) for e in ET.fromstring(text).iter() if e.get('m_eAttrName')}

def f32(value):return struct.unpack('<f',struct.pack('<f',value))[0]

def normalize(row_or_id,*,scale=1,source_kind='additional'):
    """Return primary6/fight169, signed explicit_rating/explicit_pve_rating.

    Nonzero percentage multipliers and unmapped fields are retained in
    unresolved_nonzero. No unproven multiplier order or derived secondary is
    inserted. Scaling follows3042BB0 float32 multiply+truncate for i32 fields.
    A tuple of factors preserves ordered float32 multiplication before conversion.
    Explicit rating scaling is an exposed local source policy, not a recovered
    whole-server rating formula.
    """
    row=rows().get(row_or_id) if type(row_or_id) is int else row_or_id
    if not isinstance(row,dict) or type(row.get('id')) is not int:raise ValueError('Unknown additional row')
    raw=bytes.fromhex(row['raw'])
    if len(raw)!=0x210 or struct.unpack_from('<i',raw)[0]!=row['id']:raise ValueError('Additional row shape/ID mismatch')
    factors=tuple(f32(float(factor)) for factor in (scale if type(scale) is tuple else (scale,)))
    if not factors or any(not math.isfinite(factor) or not 0<=factor<=100 for factor in factors):raise ValueError('Invalid additional scale')
    fields={};source_fields={};field_defs={r['name']:r for r in metadata()}
    for field in metadata():
        offset=field['offset'];value=struct.unpack_from('<i' if field['type']=='i32' else '<f',raw,offset)[0]
        if field['type']=='f32' and not math.isfinite(value):raise ValueError('Nonfinite additional float')
        source_fields[field['name']]=value
        if offset<0x2c or offset>=0x170:
            fields[field['name']]=value
        else:
            product=f32(float(value))
            for factor in factors:
                product=f32(product*factor)
            fields[field['name']]=int(product) if field['type']=='i32' else product
    # Metadata is never scaled into gameplay state.
    primary=[fields[n] for n in PRIMARY_FIELDS];fight=[0]*169;applied=[];used=set(PRIMARY_FIELDS)|{'nGongli','nJianxin'}
    defs=definitions()
    for name,enums in MAPPING.items():
        value=fields[name];used.add(name)
        if not value:continue
        field=field_defs[name]
        for suffix in enums:
            enum='E_RES_ATTR_'+suffix;definition=defs.get(enum)
            if definition is None:raise ValueError('Missing original attribute definition '+enum)
            index=int(definition['Id'])-1;precision=float(wire_precision(index,definition['m_fPrecision']))
            if not 0<=index<169 or precision<=0:raise ValueError('Invalid original attribute definition')
            # Source floats retain native f32 multiply/truncate. Cache units
            # use the verified consumer override rather than XML metadata.
            converted=f32(f32(float(value))*f32(1/precision));wire=int(converted)
            fight[index]+=wire
            applied.append(dict(field=name,offset=field['offset'],type=field['type'],raw=source_fields[name],scaled=value,
                                enum=enum,definition_id=int(definition['Id']),wire_index=index,
                                precision=str(wire_precision(index,definition['m_fPrecision'])),resource_precision=definition['m_fPrecision'],wire_value=wire))
    unknown=[]
    for field in metadata():
        name=field['name'];value=fields[name]
        if field['offset']<0x2c or name in used or not value or field['offset']>=0x170:continue
        unknown.append(dict(field=name,offset=field['offset'],type=field['type'],raw=source_fields[name],scaled=value,
                            reason='coefficient/application order or packet mapping not established'))
    source_key=f'{source_kind}:EquipAdditionalTable:{row["id"]}'
    return dict(row_id=row['id'],source_key=source_key,primary=primary,fight=fight,
                explicit_rating=fields['nGongli'],explicit_pve_rating=fields['nJianxin'],fields=fields,raw_fields=source_fields,
                field_sources=applied,unresolved_nonzero=unknown,raw_hex=raw.hex(),scale=factors[0] if len(factors)==1 else factors,
                policy=POLICY,_rating_basis=dict(kind='explicit_additional_nGongli',offset=0x16c,signed=True,
                    raw=source_fields['nGongli'],scaled=fields['nGongli'],primary_secondary_rating_not_included=True,
                    pve=dict(kind='explicit_additional_nJianxin',offset=0x88,signed=True,
                             raw=source_fields['nJianxin'],scaled=fields['nJianxin']),final_fight99_excluded=True),
                effects=dict(buffeffect=source_fields['nBuffeffect'],group=source_fields['nGroup']),
                wire_rounding_policy='float32(value * reciprocal(native cache precision)); truncate toward zero',
                source_plan=[dict(key=source_key,kind='primary_flat',primary_conversion='once_by_owner'),
                             dict(key=source_key,kind='direct_secondary_flat',derived_from_primary=False),
                             dict(key=source_key,kind='explicit_rating_adjustment',signed=True),
                             dict(key=source_key,kind='explicit_pve_rating_adjustment',signed=True)])

def normalize_additional_bundle(attr_ids,node_attributes=None,*,scale=1,source_key='xinfa2_base'):
    """Sum raw additional-row and node fields first, then convert to wire once.

    Native tooltip/panel aggregation accumulates stEquipAdditionalProperty float
    fields before dividing by cache precision. Converting each row separately
    truncates every row (e.g. 0.0562->56, 0.1086->108) and loses tenths of a percent.
    """
    ids=[int(a) for a in (attr_ids or ()) if a]
    factor=f32(float(scale))
    if not math.isfinite(factor) or not 0<=factor<=100:raise ValueError('Invalid additional bundle scale')
    fields={m['name']:0.0 for m in metadata()};defs=definitions()
    ar=rows()
    for aid in ids:
        row=ar.get(aid)
        if row is None:raise ValueError('Unknown additional row in bundle')
        raw=bytes.fromhex(row['raw'])
        if len(raw)!=0x210 or struct.unpack_from('<i',raw)[0]!=row['id']:raise ValueError('Additional row shape/ID mismatch')
        for m in metadata():
            off=m['offset']
            if not (0x2c<=off<0x170):continue
            v=struct.unpack_from('<i' if m['type']=='i32' else '<f',raw,off)[0]
            if m['type']=='f32' and not math.isfinite(v):raise ValueError('Nonfinite additional float')
            fields[m['name']]+=float(v)
    node_sum={};unknown=[]
    for key,value in (node_attributes or {}).items():
        if key in NODE_CONFIGURATION or key.endswith('Name') or key.startswith('m_fXinFaAssis') or not key.startswith(('m_n','m_f')):continue
        try:num=float(value)
        except (TypeError,ValueError,InvalidOperation):continue
        if not math.isfinite(num):raise ValueError('Nonfinite node attribute in bundle')
        if key=='m_nGongli':fields['nGongli']+=num;continue
        if key=='m_nJianxin':fields['nJianxin']+=num;continue
        if key in NODE_PRIMARY:
            idx=NODE_PRIMARY.index(key);fields[PRIMARY_FIELDS[idx]]+=num;continue
        enum_suffix=NODE_MAPPING.get(key)
        if enum_suffix is None:
            if num:unknown.append(dict(field=key,scaled=num,reason='No established original packet definition mapping'))
            continue
        node_sum[enum_suffix]=node_sum.get(enum_suffix,0.0)+num
    primary=[int(f32(f32(fields[n])*factor)) for n in PRIMARY_FIELDS]
    fight=[0]*169
    enum_raw={}
    for name,enums in MAPPING.items():
        val=fields.get(name,0.0)
        if not val:continue
        for suffix in enums:enum_raw[suffix]=enum_raw.get(suffix,0.0)+val
    for suffix,val in node_sum.items():
        if val:enum_raw[suffix]=enum_raw.get(suffix,0.0)+val
    for suffix,val in enum_raw.items():
        if not val:continue
        enum='E_RES_ATTR_'+suffix
        definition=defs.get(enum)
        if definition is None:raise ValueError('Missing original attribute definition '+enum)
        index=int(definition['Id'])-1
        precision=float(wire_precision(index,definition['m_fPrecision']))
        if not 0<=index<169 or precision<=0:raise ValueError('Invalid original attribute definition')
        converted=f32(f32(float(val)*factor)*f32(1/precision))
        fight[index]+=int(converted)
    rating=int(f32(f32(fields['nGongli'])*factor));pve_rating=int(f32(f32(fields['nJianxin'])*factor))
    return dict(row_id=ids[0] if ids else None,source_key=source_key,primary=primary,fight=fight,
                explicit_rating=rating,explicit_pve_rating=pve_rating,fields=fields,
                unresolved_nonzero=unknown,scale=factor,row_ids=ids,policy='bundle_raw_float_sum_then_convert_once')


@lru_cache(maxsize=1)
def level_rows():return json.loads((HERE/'static/attr_level_rows.json').read_text(encoding='utf-8'))

def level_primary_source(attrs_or_career,level=None):
    """Use the exact original level row's addi_attr_id; no hardcoded level IDs.

    Accepts an original attr_level_rows dict, an enum name, or numeric career ID.
    """
    if isinstance(attrs_or_career,dict):attrs=dict(attrs_or_career)
    else:
        career=attrs_or_career
        if type(career) is int:
            careers=json.loads((HERE/'static/careers/career_skill_profiles.json').read_text(encoding='utf-8'))['careers']
            career=next((r['enum'] for r in careers if r['career_id']==career),None)
        if not isinstance(career,str) or type(level) is not int:raise ValueError('Career and original level required')
        matches=[r for r in level_rows() if r['career']==career and int(r['level'])==level]
        if len(matches)!=1:raise ValueError('No unique original level row')
        attrs=matches[0]
    row_id=int(attrs.get('addi_attr_id',0))
    if not row_id:raise ValueError('Original level row has no additional attribute ID')
    out=normalize(row_id,source_kind='level_additional')
    out['level_source']=dict(career=attrs.get('career'),level=int(attrs['level']),addi_attr_id=row_id,
                             resource='static/attr_level_rows.json')
    return out
