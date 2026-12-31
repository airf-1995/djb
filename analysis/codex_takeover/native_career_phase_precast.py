"""Original child PreCast at the exact sealed current DEFAULT stage.

Root callbacks already prepared by Entry.plan stay with that owner. Only the
Sequence's explicit actual-stage flag reaches this adapter. Original source
interpreter,detached allocator and the enclosing one phase Store are reused.
"""
import struct
from native_career_state_patch import clone_plain as _clone_plain

def _with_actual_behavior(packet,behavior,strike):
 """Upsert the one exact current PreCast pair;retain owned36/31 bytes."""
 if type(behavior)is not int or not 0<behavior<2**31 or type(strike)is not int or not 0<=strike<=6:raise ValueError('Original actual behavior/strike fields required')
 if(type(packet)is not bytes or len(packet)<46 or struct.unpack_from('>III',packet)!=(len(packet),0x15f,0x15f)
    or packet[32]!=0 or packet[-8:-4]!=bytes(4)or packet[37]>69):raise ValueError('Exact no-target original behavior15F required')
 from common_motion_protocol import _one
 raw=packet[38:-8];offset=0;events=[]
 for _ in range(packet[37]):
  if offset>=len(raw)or raw[offset]not in(31,36,58,59):raise ValueError('Unknown actual behavior event union')
  end=_one(raw,offset);events.append(raw[offset:end]);offset=end
 if offset!=len(raw):raise ValueError('Original actual behavior event/count mismatch')
 a=[i for i,v in enumerate(events)if v[0]==59];b=[i for i,v in enumerate(events)if v[0]==58]
 if(len(a),len(b))not in((0,0),(1,1)):raise ValueError('Unique complete original behavior/strike pair required')
 behavior_event=b'\x3b'+struct.pack('>i',behavior);strike_event=bytes([58,strike])
 if a:
  if events[a[0]]==behavior_event and events[b[0]]==strike_event:return packet
  events[a[0]]=behavior_event;events[b[0]]=strike_event
 else:
  if len(events)>67:raise ValueError('Bounded actual behavior event count')
  events.extend((behavior_event,strike_event))
 out=bytearray(packet[:38]+b''.join(events)+packet[-8:]);out[37]=len(events);struct.pack_into('>I',out,0,len(out));return bytes(out)

def prepare(worker,e,phase,row,state,context,visual):
 from fashion_fan_skills import ROOT as fan_root, STAGES as fan_stages
 fan=phase.get('literal_book_anchor')==fan_root and phase['root']==fan_root and row['id'] in fan_stages
 if not fan and context.get('career_actual_phase_precast_required')is not True:return state,context,visual,[],{}
 from native_career_sequence import resolve_phase_row
 if(not fan and e.profile.get('_description_semantics_enabled')is not True or e.authorize(phase_packet(e,phase))is not phase
    or phase.get('kind')!='default'or phase.get('done')or e.generation!=phase['generation']
    or row!=resolve_phase_row(e,phase,context)):
  raise ValueError('Exact current source-qualified DEFAULT PreCast required')
 # Empty callbacks need no invented operation,receipt or allocator change.
 if not row.get('functions',{}).get('PreCastFunc',{}).get('frames'):return state,context,visual,[],{}
 from native_entry_precast import prepare as original_prepare
 p=original_prepare(worker,phase['root'],row,state,context)
 worker.serial=p['serial_after']
 updated=visual
 if p['stage']:
  updated=_with_actual_behavior(visual,p['stage']['override'],p['stage']['strike_type'])
 out=_clone_plain(p['context'])
 out['actual_stage_precast']=dict(root=phase['root'],skill=row['id'],flow=phase['flow'],
  generation=phase['generation'],ordinal=phase['ordinal'],serial_after=p['serial_after'],
  override=_clone_plain(p['stage']),diagnostics=_clone_plain(p['diagnostics']),
  policy=p['policy'],native_animation_verified=False)
 return p['state'],out,updated,list(p['packets']),dict(p['costs'])

def phase_packet(e,phase):
 rows=[raw for raw,value in e.issued.items()if value is phase]
 if len(rows)!=1:raise ValueError('One actual original DEFAULT authority required')
 return rows[0]
