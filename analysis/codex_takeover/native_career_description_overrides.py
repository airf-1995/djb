"""Source-qualified current-description overrides, never selection authority.

Only opt-in callers use these pure candidates. Committed Knack/profile IDs
remain intact. Decoded old scalar/PreCast conflicts can be excluded before
execution. Uncaptured field72 is explicitly NOT parsed: wire-row withholding
is a separate candidate with required exact replacement/collateral owners.
No Store, packet, actor, resource cost, native call, timer or file writer.
"""
from functools import lru_cache
from dataclasses import replace
from pathlib import Path
import hashlib,json,math
from native_career_state_patch import clone_plain

POLICY='offline-source-qualified-current-description-overrides-v1'
EVIDENCE=Path(__file__).resolve().parent/'static/skill_semantics/description_override_evidence.json'
FUNCTION_FIELDS={55:'NeedsCostExtraFunc',62:'NeedsStatusFunc',68:'PreCastFunc',71:'LogicFunc'}

def _blob(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def _sha(v):return hashlib.sha256(_blob(v).encode()).hexdigest()
def enabled(profile):return profile.get('_description_semantics_enabled')is True
@lru_cache(maxsize=1)
def _evidence():
 raw=EVIDENCE.read_bytes();data=json.loads(raw);data['_file_sha256']=hashlib.sha256(raw).hexdigest()
 if data.get('schema')!='source-qualified-description-overrides-v1':raise ValueError('Description override evidence schema changed')
 root=EVIDENCE.parents[2]
 for source in data['source_files']:
  if hashlib.sha256((root/source['path']).read_bytes()).hexdigest()!=source['sha256']:raise ValueError('Description override original source file changed')
 return data

def _selected(profile):
 from native_knack_semantics import resources
 data=resources();catalog=data['catalog'];groups=profile.get('_knack_deco_groups',())
 if type(groups)not in(list,tuple)or len(groups)!=len(set(groups)):raise ValueError('Exact committed override selection required')
 committed=profile.get('deco_ids',())
 if type(committed)not in(list,tuple)or any(type(x)is not int or x<=0 for x in committed):raise ValueError('Exact committed physical decorator IDs required')
 for gid in groups:
  if(type(gid)is not int or str(gid)not in catalog['groups']or catalog['server_meta'][str(gid)]['career']!=profile['id']):raise ValueError('Override selected group career changed')
  if not set(catalog['groups'][str(gid)])<=set(committed):raise ValueError('Override selection is not physically committed')
 return data,set(groups)

def _rules(profile,source=None):
 if not enabled(profile):return ()
 data,groups=_selected(profile);out=[]
 for rule in _evidence()['rules']:
  if((source is not None and rule['row_id']!=source)or rule['career']!=profile['id']
   or rule['group_id']not in groups or rule['root']not in profile.get('skills',())):continue
  d=data['catalog']['definitions'][str(rule['row_id'])];t=data['tails'][str(rule['row_id'])]
  if _sha(d)!=rule['definition_sha256']or _sha(t)!=rule['tail_sha256']:raise ValueError('Override physical source/fields/frame guard changed')
  out.append(rule)
 return tuple(out)

def _for(profile,row,source=None):
 if type(row)is not dict or type(row.get('group_at8'))is not int:raise ValueError('Original effective row/group required')
 group=str(row['group_at8'])
 return tuple(r for r in _rules(profile,source)if group in r['target_groups'])

def field_decision(profile,row,definition,field):
 """Hook inside selected overlay, BEFORE applying one exact physical field."""
 if not enabled(profile):return dict(allow=True,reason='gate_off')
 rules=_for(profile,row,definition.get('id'))
 for rule in rules:
  if _sha(definition)!=rule['definition_sha256']:raise ValueError('Override supplied definition differs from original source')
  if field in rule['suppressed_fields']:
   return dict(allow=False,policy=POLICY,row_id=rule['row_id'],group_id=rule['group_id'],field=field,
    source_root=rule['root'],server_owner=rule['server_owner'],original_payload_known=field not in(9,72),
    original_source=clone_plain(rule['source_rows']),current_contract=clone_plain(rule['current_contract']))
 return dict(allow=True,reason='no_exact_current_description_conflict')

def filter_scalar_operations(profile,row,operations):
 """Same filter for exact scalar projection; retain all unrelated operands."""
 from native_knack_semantics import resources
 if not enabled(profile):return dict(operations=clone_plain(operations),suppressed=[])
 kept=[];suppressed=[];definitions=resources()['catalog']['definitions']
 for op in operations:
  did=op.get('row_id');d=definitions.get(str(did))
  decision=field_decision(profile,row,d,op.get('field'))if d else dict(allow=True)
  if decision['allow']:kept.append(clone_plain(op));continue
  if op.get('group_id')!=decision['group_id']:raise ValueError('Override scalar selected source group changed')
  from native_career_enhancements import FIELD_PREFIX
  rule=next(r for r in _for(profile,row,did)if op['field']in r['suppressed_fields'])
  value=rule['legacy_cd']if op['field']==64 else rule['legacy_prefix_numeric'][FIELD_PREFIX[op['field']]]
  if op.get('operation')!=('add','multiply','replace')[rule['type']]or op.get('value')!=value:
   raise ValueError('Override scalar operand differs from retained physical source')
  suppressed.append(dict(operation=clone_plain(op),decision=decision))
 return dict(operations=kept,suppressed=suppressed)

def filter_frames(profile,row,function,frames):
 """Verify the full original guard/operations before excluding a frame.

 No source annotation means a base/other owner frame and is preserved.
 """
 if not enabled(profile):return dict(frames=clone_plain(frames),suppressed=[])
 kept=[];suppressed=[]
 for frame in frames:
  src=frame.get('_knack_source')
  if not src:kept.append(clone_plain(frame));continue
  rule=next((r for r in _for(profile,row,src.get('row_id'))if src.get('field')in r['suppressed_fields']),None)
  if rule is None:kept.append(clone_plain(frame));continue
  if src.get('group_id')!=rule['group_id']or FUNCTION_FIELDS.get(src.get('field'))!=function:raise ValueError('Override frame selected source field/group changed')
  original=next((f for f in rule['legacy_frames']if f['field']==src['field']and f['index']==src.get('frame_index')),None)
  snapshot={k:frame[k]for k in('index','conditions','operations')}
  if original is None or frame['index']!=src.get('frame_index')or _sha(snapshot)!=original['sha256']:raise ValueError('Override original frame guards/operations changed')
  suppressed.append(dict(source=clone_plain(src),frame=clone_plain(original),source_root=rule['root'],server_owner=rule['server_owner']))
 return dict(frames=kept,suppressed=suppressed)

def project_effective_row(profile,row):
 """Repair an already-overlaid row without restoring other scalar fields.

 Prefer field_decision before overlay. This compatibility projection replays
 only CD64 from the retained original CD baseline and removes exact sourced
 callback frames. Damage/cast/range words and selection are never restored.
 """
 out=clone_plain(row);previous=out.get('_description_overrides')
 selection=list(profile.get('_knack_deco_groups',()))
 if previous and(previous.get('selected_groups')!=selection or not enabled(profile)):
  raise ValueError('Description projected row requires original owner recomposition after gate/selection change')
 if not enabled(profile):return out
 rules=_for(profile,out);removed=clone_plain(previous.get('suppressed',[]))if previous else[]
 if not rules:return out
 from native_knack_semantics import selected
 from native_career_enhancements import apply_scalar
 meta=out.get('_knack_semantics',{})
 cd_rules=[r for r in rules if 64 in r['suppressed_fields']]
 if cd_rules:
  base=meta.get('original_row')
  if base is None:
   # A raw row before overlay is safe. A decorated number without its base
   # proof cannot be reverse engineered by subtracting a guessed operand.
   reference=next((r for r in profile['resources']['rows']if r['id']==out['id']),None)
   if reference is None:raise ValueError('Override scalar original CD baseline unavailable')
   base=reference.get('_knack_semantics',{}).get('original_row',reference)
   if out.get('cdLength')!=base.get('cdLength'):raise ValueError('Override decorated CD lacks original baseline proof')
  value=base['cdLength']
  for definition,tail in selected(profile,out):
   if 64 not in definition['fields']:continue
   decision=field_decision(profile,out,definition,64)
   if not decision['allow']:removed.append(decision);continue
   kind=definition['type']
   if kind not in(0,1,2):continue
   value=apply_scalar(value,[dict(field=64,operation=('add','multiply','replace')[kind],value=tail['cd_length'])],64)
  out['cdLength']=int(min(2**31-1,value))
 for function,expression in out.get('functions',{}).items():
  result=filter_frames(profile,out,function,expression.get('frames',[]))
  expression['frames']=result['frames'];removed.extend(result['suppressed'])
 if meta and removed:
  old_applied=meta.get('applied',[])
  meta['applied']=[a for a in old_applied if not any(r['row_id']==a.get('row_id')and a.get('field')in r['suppressed_fields']for r in rules)]
 removed=list({_blob(item):item for item in removed}.values())
 out['_description_overrides']=dict(policy=POLICY,selected_groups=selection,suppressed=removed,evidence_sha256=_evidence()['_file_sha256'],
  source_qualified_only=True,physical_selection_preserved=True)
 return out

def filter_event_modifiers(profile,root,event):
 """Remove authenticated old event operands even if quoted before row filter.

 The current numeric replacement belongs to the career owner, never added
 here. Other selected PreCast modifiers retain their original arithmetic.
 """
 if event is None or not enabled(profile):return event
 from native_skill_event_modifiers import EventModifiers
 if type(event)is not EventModifiers or event.identity.root!=root:raise ValueError('Exact existing event modifier root required')
 rules={r['row_id']:r for r in _rules(profile)if r['root']==root};kept=[];crit=event.crit_add;reading=event.reading_ms
 for operand in event.operands:
  rule=rules.get(operand.row_id)
  if rule is None or 68 not in rule['suppressed_fields']:kept.append(operand);continue
  if operand.group_id!=rule['group_id']:raise ValueError('Override event group differs from original source')
  frame=next((f for f in rule['legacy_frames']if f['field']==68 and f['index']==operand.frame),None)
  if frame is None or not 0<=operand.operation<len(frame['frame']['operations']):raise ValueError('Override event original operation unavailable')
  op=frame['frame']['operations'][operand.operation]
  values=tuple(a['value']for a in op['arguments']);flags=tuple(a['flag']for a in op['arguments'])
  if op['operation_name']!='ModifyEventSkill'or operand.arguments!=values or operand.flags!=flags or(operand.property,operand.mode,operand.value)!=values[:3]:raise ValueError('Override event operand differs from original guard-qualified source')
  if operand.property=='CritRatio'and operand.mode=='Add':crit-=float(operand.value)
  elif operand.property=='ReadingTime'and operand.mode=='Replace':
   if reading!=int(operand.value):raise ValueError('Override conflicting original reading modifier')
   reading=None
  else:raise ValueError('New event override arithmetic not source-qualified')
 if crit< -1e-9:raise ValueError('Override aggregate event modifier does not include retained source operand')
 diagnostics=tuple(d for d in event.diagnostics if not(d.row_id in rules
  and 68 in rules[d.row_id]['suppressed_fields']and any(f['field']==68 and f['index']==d.frame for f in rules[d.row_id]['legacy_frames'])))
 return replace(event,crit_add=max(0,crit),reading_ms=reading,operands=tuple(kept),diagnostics=diagnostics)

def wire_decorator_filter(profile,*,implemented_owners=()):
 """Candidate wire IDs only; never overwrite committed profile/selection.

 ready=False forbids publishing effective_ids. Exact field72 payload is
 unknown. Entire physical rows are withheld only after all listed current
 and collateral-field owners have been explicitly supplied by the caller.
 """
 ids=clone_plain(profile.get('deco_ids',[]))
 rules=_rules(profile);removed=[];required=set();known=set(implemented_owners)
 for rule in rules:
  required.update(rule['required_owners'])
  removed.append(dict(row_id=rule['row_id'],group_id=rule['group_id'],source_root=rule['root'],
   whole_physical_row_fields=clone_plain(rule['fields']),suppressed_fields=clone_plain(rule['suppressed_fields']),
   collateral_fields=clone_plain(rule['wire_collateral_fields']),legacy_frames=clone_plain(rule['legacy_frames']),
   legacy_cd=rule['legacy_cd'],legacy_tips=rule['legacy_tips'],current_contract=clone_plain(rule['current_contract']),
   field72_payload=rule['legacy_field72_payload'],source_rows=clone_plain(rule['source_rows']),required_owners=list(rule['required_owners'])))
 remove={r['row_id']for r in rules};candidate=[did for did in ids if did not in remove]
 missing=sorted(required-known)
 return dict(policy=POLICY,effective_ids=candidate,original_ids=ids,removed=removed,
  ready=not missing,missing_owners=missing,required_owners=sorted(required),gate=enabled(profile),
  selection_changed=False,field72_parsed=False)

def source_report(profile):return clone_plain(_rules(profile))
