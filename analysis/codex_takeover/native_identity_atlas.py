"""Owned Atlas creation/collection adapter; atomic, explicit offline policies.

Root installs this on Identity and supplies a trusted asynchronous native region
and world-clock provider. This file does not attach, invoke target code or guess
geometry. See identity_performance_atlas_runtime for original/local distinctions.
"""
import copy,hashlib,json
from dataclasses import asdict
from identity_performance_atlas import atlas,catalog
import identity_performance_atlas_runtime as runtime
import identity_performance_atlas_protocol as wire
from native_items import NormalItem,decode_use,build_used,build_result
from skill_protocol import build_cast_visual_probe
from identity_performance import capabilities
from native_purchase_store import PurchaseError

ERROR=-120008  # Existing native general condition failure, never success-as-error.
WAIT_SECONDS=5

class Atlas:
    def __init__(self,host,context_provider=None):
        self.h=host;self.c=host.c;self.provider=context_provider
        self.waiting=None;self._missing_since=None
        self.books=dict(runtime.collection_book_map())
    @property
    def state(self):
        state=self.h.state['activities'].get('atlas',runtime.initial_state())
        runtime.validate_state(state);return state
    def _scope(self,atlas_id):
        self.h._ready()
        if getattr(self.c,'instance_id',0)or self.h.mall.store.state.travel.get('instance'):
            raise ValueError('atlas_public_world_required')
        movement=getattr(self.c,'movement',None)
        if movement is None or not movement.sampled:raise ValueError('atlas_actual_actor_position_required')
        scene=self.c.npcs.scene
        if type(scene)is not str or not scene:raise ValueError('atlas_owned_scene_required')
        return dict(actor=self.h.mall.actor,scene=scene,map_id=self.c.travel.location['map_id'],
            position=list(movement.position[:3]),now=int(self.h.clock()),atlas_id=atlas_id)
    def _context(self,atlas_id):
        scope=self._scope(atlas_id)
        ability=capabilities(self.h.state['core'],self.h.catalog)
        if not ability['creation_craft_skills']:raise ValueError('atlas_original_creation_talent_not_learned')
        provider=self.provider or getattr(self.c,'identity_atlas_context',None)
        if not callable(provider):return None
        value=provider(copy.deepcopy(scope))
        if value is None:return None
        if type(value)is not dict or any(value.get(k)!=scope[k]for k in('actor','scene','map_id')):
            raise ValueError('atlas_provider_scope_mismatch')
        if value.get('sample_position')!=scope['position']:raise ValueError('atlas_provider_actual_position_changed')
        sampled=value.get('sample_at')
        if type(sampled)is not int or not 0<=scope['now']-sampled<=2:raise ValueError('atlas_provider_sample_stale')
        book=self.h.state['craft']['skills'].get('1')
        prof=self.h.state['craft']['proficiency'].get('1')
        if book is None or prof is None:raise ValueError('atlas_original_creation_skill_not_learned')
        definitions=value.get('condition_definitions')
        conditions=runtime.time_condition_values(atlas_id,value.get('game_hour'),condition_definitions=definitions)
        # No global/local achievement cache is changed. Missing original
        # weather/exploration state is recorded as explicitly waived offline.
        counts={}
        for item in self.h.mall.store.state.items:
            if type(item)is NormalItem and item.container==2:
                key=str(item.template_id);counts[key]=counts.get(key,0)+item.count
        required={str(m['template_id'])for m in atlas(atlas_id)['materials']}
        materials=sorted((asdict(i)for i in self.h.mall.store.state.items
            if type(i)is NormalItem and i.container==2 and str(i.template_id)in required),key=lambda r:r['guid'])
        tools=sorted((asdict(i)for i in self.h.mall.store.state.equipped if i.container==7),key=lambda r:r['guid'])
        signature=lambda rows:hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        return dict(actor=scope['actor'],scene=scope['scene'],map_id=scope['map_id'],region_id=value['region_id'],
            dead=False,actor_level=self.h.role['level'],craft_skill_level=book['level'],
            craft_proficiency_level=prof['level'],materials={k:counts.get(k,0)for k in required},
            condition_values=conditions,condition_definitions=definitions,
            material_signature=signature(materials),tool_signature=signature(tools))
    def _operation(self,prefix,token):
        return prefix+'_'+hashlib.sha256(token.encode()).hexdigest()[:20]
    def _save_quote(self,q,operation,command,inner,*,finish=False):
        new=copy.deepcopy(self.h.state);new['activities']['atlas']=q['progress']
        packets=list(q['packets']);grants=[];template_costs=[]
        if finish:
            row=atlas(command['atlas_id'])
            progress=runtime.advance_creation_craft(new['craft'],row['atlas_id'])
            new['craft']=progress['progress'];packets+=progress['packets']
            grants=[dict(template_id=g['template_id'],amount=g['amount'],flags=int(g['bound']))for g in q['grants']]
            template_costs=[dict(template_id=m['template_id'],count=m['amount'])for m in q['costs'].get('items',[])]
            self.h.emit('identity_atlas_proficiency_policy',**progress['metadata'])
        plan=self.h._plan(new,template_costs=template_costs,grants=grants,response=packets)
        replies=self.h._commit(operation,command,inner,plan)
        for event in q.get('diagnostics',[]):self.h.emit('identity_atlas_diagnostic',detail=event)
        return replies
    def _cancel(self,reason):
        pending=self.state['pending']
        if pending is None:return []
        q=runtime.quote(None,self.state,{'action':'atlas_cancel'},int(self.h.clock()))
        q['packets']=[wire.create_result(pending['atlas_id'],error=ERROR)]
        q['diagnostics'].append(dict(event='atlas_native_cancel',reason=reason,token=pending['token']))
        self._missing_since=None
        return self._save_quote(q,self._operation('atlas_cancel',pending['token']),
            dict(action='atlas_cancel',token=pending['token'],reason=reason),b'cancel:'+pending['token'].encode())
    def initial(self):
        self.h.mall.store.assert_current_save()
        packets=[];pending=self.state['pending']
        if pending and (not getattr(self.c,'scene_ready',False)or pending['scope']['scene']!=self.c.npcs.scene):
            packets+=self._cancel('old_scene_or_login')
        q=runtime.quote(None,self.state,dict(action='atlas_collect_list'),int(self.h.clock()))
        return [*packets,*q['packets']]
    def close(self):
        packets=[]
        try:
            if self.waiting:packets.append(wire.create_result(self.waiting['command']['atlas_id'],error=ERROR))
            packets.extend(self._cancel('scene_or_connection_closed'))
        except PurchaseError as error:
            if str(error)!='角色存档已在其他会话更新，请重新登录。':raise
            return []
        finally:
            self.waiting=None;self._missing_since=None
        return packets
    def _replay_start(self,command,inner):
        previous=self.h.tx.previous('atlas_start',command,inner)
        if previous is None:return None
        token=self.h.tx.token('atlas_start',inner)
        # Once a round ended, replay its terminal response instead of restarting
        # a client read bar whose server-side pending round no longer exists.
        for prefix,label in (('atlas_finish',b'finish:'),('atlas_cancel',b'cancel:')):
            operation=self._operation(prefix,token);body=label+token.encode()
            receipt=self.h.state['history'].get(self.h.tx.token(operation,body))
            if receipt:
                terminal=self.h.tx.previous(operation,receipt['command'],body)
                return [*(p for p in terminal if int.from_bytes(p[4:8],'big')==0x45c6),
                    *self.h.craft_packets(),*self.h.mall.snapshot_packets()]
        if not self.state['pending']or self.state['pending']['token']!=token:
            return [wire.create_result(command['atlas_id'],error=ERROR),*self.h.mall.snapshot_packets()]
        return [*previous,*self.h.mall.snapshot_packets()]
    def _start(self,command,inner,context):
        previous=self._replay_start(command,inner)
        if previous is not None:return previous
        token=self.h.tx.token('atlas_start',inner)
        q=runtime.quote(context,self.state,dict(action='atlas_create',atlas_id=command['atlas_id'],token=token),int(self.h.clock()))
        # The original skill is used only in the validated original Atlas context.
        q['packets'].append(build_cast_visual_probe(atlas(command['atlas_id'])['cast_skill_id'],self.h.mall.actor,0,routine=0))
        return self._save_quote(q,'atlas_start',command,inner)
    def poll_replies(self):
        if not self.waiting:
            raw=self.h.state['activities'].get('atlas')
            if not raw or raw.get('pending') is None:return []
        now=int(self.h.clock())
        if self.waiting:
            wait=self.waiting
            try:
                scope=self._scope(wait['command']['atlas_id'])
                if any(scope[k]!=wait['scope'][k]for k in('actor','scene','map_id')):raise ValueError('atlas_wait_scope_changed')
                if now-wait['started']>=WAIT_SECONDS:raise ValueError('atlas_native_context_timeout')
                context=self._context(wait['command']['atlas_id'])
                if context is None:return []
                replies=self._start(wait['command'],wait['inner'],context);self.waiting=None;return replies
            except ValueError as error:
                self.waiting=None;self.h.emit('identity_atlas_rejected',reason=str(error))
                return [wire.create_result(wait['command']['atlas_id'],error=ERROR)]
        p=self.state['pending']
        if p is None:return []
        try:
            scope=self._scope(p['atlas_id'])
            if any(scope[k]!=p['scope'][k]for k in('actor','scene','map_id')):return self._cancel('scene_or_role_changed')
            context=self._context(p['atlas_id'])
            if context is None:
                if self._missing_since is None:self._missing_since=now
                if now-self._missing_since>=WAIT_SECONDS:return self._cancel('native_context_timeout')
                return []
            self._missing_since=None
            command=dict(action='atlas_finish',atlas_id=p['atlas_id'],token=p['token'])
            q=runtime.quote(context,self.state,dict(action='atlas_tick',token=p['token']),now)
            if q.get('waiting'):return []
            if q['progress']['pending']is None and not q['grants']:return self._cancel('requirement_or_material_changed')
            return self._save_quote(q,self._operation('atlas_finish',p['token']),command,b'finish:'+p['token'].encode(),finish=True)
        except ValueError as error:
            self.h.emit('identity_atlas_rejected',reason=str(error));return self._cancel('requirement_unavailable')
    def _collect(self,inner):
        request=decode_use(inner)
        if request is None:return None
        receipt=self.h.state['history'].get(self.h.tx.token('atlas_collect',inner))
        if receipt:
            template_id=receipt['command']['template_id']
        else:
            item=next((i for i in self.h.mall.store.state.items if(i.container,i.position)==(request['container'],request['position'])),None)
            if type(item)is not NormalItem or item.template_id not in self.books:return None
            template_id=item.template_id
        try:
            if receipt:
                return [*self.h.tx.previous('atlas_collect',receipt['command'],inner),*self.h.mall.snapshot_packets(),self.h.mall.money()]
            self.h._ready()
            if request['action']!=3 or request['batch']not in(0,1)or request['reward']or request['slots']or request['amounts']:
                raise ValueError('atlas_single_book_self_use_required')
            target_ok=(request['target_type']==0 and request['target']==bytes(4))or(request['target_type']in(1,3)and int.from_bytes(request['target'],'big')==self.h.mall.actor)
            if not target_ok:raise ValueError('atlas_collection_self_target_required')
            if not getattr(self.h.tx,'supports_wallet_grants',False):raise ValueError('atlas_atomic_wallet_grants_not_integrated')
            aid=self.books[item.template_id]
            if self.h.role['level']<atlas(aid)['actor_level']:raise ValueError('atlas_original_book_level_required')
            q=runtime.quote_collection(self.state,aid,asdict(item),int(self.h.clock()),known_templates=self.h.mall.store.policies,
                bag_slots=self.h.mall.store.state.bag_slots)
            new=copy.deepcopy(self.h.state);new['activities']['atlas']=q['progress']
            replies=[*q['packets'],build_used(item.template_id,1,item.flags&1),build_result(3,0,item.template_id,request['callback'])]
            command=dict(action='atlas_collect',atlas_id=aid,template_id=item.template_id,container=item.container,position=item.position,guid=item.guid)
            plan=self.h._plan(new,consumes=q['consumes'],grants=q['grants'],wallet_grants=q['wallet_grants'],response=replies)
            result=self.h._commit('atlas_collect',command,inner,plan)
            self.h.emit('identity_atlas_collection_policy',atlas_id=aid,**q['metadata']);return result
        except ValueError as error:
            self.h.emit('identity_atlas_collection_rejected',reason=str(error),template_id=template_id)
            return [build_result(request['action'],ERROR,template_id,request['callback'])]
    def handle_request(self,mid,inner):
        if mid not in wire.REQUESTS and mid!=0x3E80:return None
        if int.from_bytes(inner[16:24],'big')!=self.h.mall.actor:return []
        if mid==0x3E80:
            try:return self._collect(inner)
            except ValueError as error:
                self.h.emit('identity_atlas_collection_rejected',reason=str(error));return []
        command=None
        try:
            command=wire.decode_request(mid,inner,self.h.mall.actor)
            if command['action']=='atlas_collect_list':
                self.h.mall.store.assert_current_save()
                return runtime.quote(None,self.state,command,int(self.h.clock()))['packets']
            previous=self._replay_start(command,inner)
            if previous is not None:return previous
            if self.state['pending']is not None:raise ValueError('atlas_creation_already_pending')
            if self.waiting:
                if self.waiting['inner']==inner:return []
                raise ValueError('atlas_context_request_pending')
            context=self._context(command['atlas_id'])
            if context is None:
                self.waiting=dict(command=copy.deepcopy(command),inner=bytes(inner),scope=self._scope(command['atlas_id']),started=int(self.h.clock()))
                self.h.emit('identity_atlas_context_wait',atlas_id=command['atlas_id']);return []
            return self._start(command,inner,context)
        except ValueError as error:
            self.h.emit('identity_atlas_rejected',reason=str(error),mid=mid)
            return [wire.failure(command,ERROR)]if command else[]
