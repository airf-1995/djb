'use strict';
const $=id=>document.getElementById(id);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const walletNames={points:'点券',bound_points:'绑定点券',score:'积分',silver:'银两',bound_silver:'碎银',tiankui:'天魁币',shenbing_soul:'神魄',xiuwei:'修为',qingmei_tokens:'青梅令',langwen_smelt_points:'琅纹熔炼值'};
const money=value=>BigInt(value||0).toLocaleString('zh-CN');
function giftLabel(item){
 const labels={native_fixed:'固定礼包可开',offline_equal_choice:'离线等概率',native_select:'自选礼包可开',offline_guaranteed_only:'离线固定规则',native_weighted_normal:'随机礼包可开',native_key_box:'钥匙宝箱可开',native_cached_random:'随机礼包可开',native_nonrepeat_fashion:'不重复外观礼包可开',native_simple_rewards:'消耗品可使用',native_reusable_wallet_rewards:'消耗品可使用'};
 return item.gift_label||labels[item.gift_mode]||'礼包可开';
}
function bagView(role){
 const known=Number.isInteger(role.bag_slots)&&role.bag_slots>0&&role.bag_slots<=464;
 const slots=known?role.bag_slots:0;
 const specialSlots=Number.isInteger(role.special_bag_slots)&&role.special_bag_slots>=0?role.special_bag_slots:0;
 const installedSlots=Number.isInteger(role.installed_bag_slots)&&role.installed_bag_slots>=0&&role.installed_bag_slots<=8?role.installed_bag_slots:0;
 const items=(role.items||[]).filter(i=>i.container===2&&Number.isInteger(i.position));
 return {known,slots,specialSlots,installedSlots,
  ordinary:known?items.filter(i=>i.position>=0&&i.position<slots):[],
  special:known?items.filter(i=>i.position>=slots&&i.position<slots+specialSlots).sort((a,b)=>a.position-b.position):[],
  installed:(role.installed_bags||[]).filter(i=>i.container===3&&Number.isInteger(i.position)&&i.position>=0&&i.position<installedSlots)};
}
function bagSlot(item,position,label=''){
 const title=item?`${item.name}\n编号 ${item.template_id}\nGUID ${item.guid}\n${item.flags?'绑定':'未绑定'}`:'空格';
 return `<div class="slot ${item?'filled':''}" title="${esc(title)}"><div class="pos">${esc(label||String(position+1).padStart(2,'0'))}</div>${item?`<div class="name">${esc(item.name)}</div><span class="count">× ${item.count??1}</span>`:''}</div>`;
}
let actor='',chosen=null,page=0,total=0,rows=[],state=null,refreshBusy=false,refreshRequested=false,searchSeq=0,failedRequest=null;
const carts=new Map();
function cart(){if(!carts.has(actor))carts.set(actor,[]);return carts.get(actor)}
function toast(message,error=false){const box=$('toast');box.textContent=message;box.className='toast'+(error?' error':'');box.style.display='block';clearTimeout(toast.timer);toast.timer=setTimeout(()=>box.style.display='none',6000)}
async function api(path,data){const response=await fetch(path,{method:data?'POST':'GET',headers:{'X-GM-Token':GM_TOKEN,...(data?{'Content-Type':'application/json'}:{})},...(data?{body:JSON.stringify(data)}:{})});const value=await response.json();if(!response.ok)throw Error(value.error||'请求失败');return value}
function commandLabel(c,names){
 if(c.action==='open_zongxiang')return '开启佳节·粽飘香礼盒';
 if(c.action==='cloud_city_exchange')return '云城令 · 兑换并服用时光·云舒';
 if(c.action==='set_mentor')return '登记内门师父 · '+c.master_name;
 if(c.action==='yulingong_team')return '羽林宫多人本地规则 · '+({start:'发起确认',answer:c.accepted?'同意':'拒绝',status:'查询确认',prepare:'准备成员存档',admit:'共同入场',act:'共享宿主战斗',claim:'领取个人奖励',abort:'中止队伍运行',exit:'成员返回'}[c.operation]||c.operation);
 if(c.action==='yulingong_hunyuan')return '本地魂渊 · '+({query:'查询',challenge:'挑战',claim:'领奖',quit:'退出'}[c.operation]||c.operation)+(c.layer?' · 第'+c.layer+'层':'')+(c.operation==='challenge'?' · 档位'+c.drop_index:'');
 if(c.action==='yulingong_gear')return '本地装备 · '+({exchange:'兑换',open:'开启凭证',initialize:'初始化',polish:'打磨',quench:'淬炼',decompose:'分解',fuse:'四符合成'}[c.operation]||c.operation)+(c.operation==='exchange'?' '+c.kind+' × '+c.count:c.operation==='fuse'?' GUID '+c.items.map(item=>item.item_guid).join('、'):' GUID '+c.item_guid);
 if(c.action==='yulingong_plans')return '本地方案 '+c.plan_slot+' · '+({save:'保存',load:'加载',rename:'改名',delete:'删除',share:'只读分享'}[c.operation]||c.operation);
 if(c.action==='yulingong_final')return '本地终局配置 · 路线'+c.route_id+' · 节点'+c.node_id+' · '+c.affix_ids.length+'条词缀 · 首领气血+'+c.boss_value+'%';
 if(c.action==='yulingong_growth')return '本地成长 · '+({unlock:'激活天赋',upgrade:'升级天赋'}[c.operation]||c.operation)+' '+c.talent_id;
 if(c.action==='yulingong_season')return '本地赛季 '+c.season_id+' · '+({settle:'结算并冻结资格',claim:'领取赛季奖励',inherit:'领取继承奖励'}[c.operation]||c.operation);
 if(c.action==='yulingong_smelter')return '本地战牌冶炼 · '+({smelt:'生成候选',keep:'保留',discard:'放弃'}[c.operation]||c.operation)+' · GUID '+c.item_guid;
 if(c.action==='yulingong_fire')return '本地离火 · '+({start:'开始锻造',heat:'鼓风升温',cool:'淬火降温',forge:'消耗铁料锻造'}[c.operation]||c.operation);
 if(c.action==='grant')return `发放${names?'「'+names[0]+'」':'道具'} × ${c.count}${c.bound?'（绑定）':''}`;
 if(c.action==='grant_batch'){
  if(!names)return `批量发放道具，共 ${c.items.length} 行`;
  const head=names.slice(0,2).map((name,i)=>`「${name}」× ${c.items[i].count}`).join('、');
  return '批量发放'+head+(names.length>2?`等，共 ${names.length} 行`:'');
 }
 if(c.action==='wallet')return `增加 ${walletNames[c.currency]||c.currency} ${c.amount}`;
 if(c.action==='set_level')return `设置等级 ${c.level}`;
 if(c.action==='complete_partner_story')return `晋升剧情离线完成 · 伙伴${c.partner_id}`;
 if(c.action==='restore_resources')return {dingli:'补满定力',career:'补满职业资源',kill_intent:'补满杀意',all:'补满全部资源'}[c.scope];
 if(c.action==='dungeon_control'){
  if(c.operation==='set_difficulty')return '切换副本难度 · '+({solo:'单人标准',story:'剧情轻松',original:'原版团本'}[c.difficulty]||c.difficulty);
  if(c.operation==='reset_boss')return '重置当前副本首领';
  if(c.operation==='jump_stage')return `副本跳关 · 第 ${c.stage} 王`;
  if(c.operation==='force_leave')return '强制离开副本';
 }
 if(c.action==='set_skill_cd'){
  const nm={peacock:'孔雀翎',dabei:'大悲赋',zhenpai:'镇派技能',all:'神兵/镇派全部'}[c.target]||c.target;
  return `冷却设置 · ${nm} → `+(c.seconds===null?'正常':c.seconds===0?'0秒(无CD)':`${c.seconds}秒`);
 }
 return {restore:'恢复气血 / 内息',clear_item_cooldowns:'清除道具冷却',sort_bag:'整理背包',clear_bag:'一键清空背包',max_base_xinfa:'一键点满基础心法',max_identity_exp:'一键补满身份历练',complete_main_story:'一键完成全部主线',resync_skills:'重新同步职业技能'}[c.action]||c.action;
}
function showTab(name){document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',b.dataset.tab===name));document.querySelectorAll('.pane').forEach(p=>p.classList.toggle('active',p.id===name))}
function disabled(button,value){if(!button.dataset.busy)button.disabled=value}
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend','<div class="card tool" id="yulingong-fire-controls"><h3>羽林宫本地离火</h3><p>采用本地离线规则。开炉获得2份铁料，击败场内敌人补充铁料；炉温达到830可锻造，品质100通关。超过1100会损失品质。</p><div class="hint" id="yulingong-fire-status">进入离火挑战后启用。</div><div class="button-row"><button data-fire-operation="start">开始锻造</button><button data-fire-operation="heat">鼓风 +180</button><button data-fire-operation="cool">降温 −200</button><button data-fire-operation="forge">锻造 +20品质</button></div></div>');
function dungeonControl(){
 const d=state?.selected?.dungeon;
 if(!$('dungeon-status'))return;
 if(!d){$('dungeon-status').textContent='未选择角色';return}
 const bossInfo=d.boss_name?` · 第 ${d.stage}/${d.total_stages} 王 ${d.boss_name}（HP ${Number(d.boss_hp||0).toLocaleString()}/${Number(d.boss_max_hp||0).toLocaleString()}）`:`（地图 ${d.map_id}，已击杀 ${d.dead_count} 王）`;
 $('dungeon-status').textContent='当前难度：'+(d.difficulty_label||d.difficulty)+(d.in_dungeon?` · 副本中${bossInfo}`:' · 当前不在副本中');
 if($('dungeon-difficulty')&&document.activeElement!==$('dungeon-difficulty'))$('dungeon-difficulty').value=d.difficulty||'solo';
 if($('dungeon-reset-boss'))disabled($('dungeon-reset-boss'),!(d.in_dungeon&&state?.selected?.online));
 if($('dungeon-jump-stage'))disabled($('dungeon-jump-stage'),!(d.in_dungeon&&state?.selected?.online));
 if($('dungeon-force-leave'))disabled($('dungeon-force-leave'),!d.in_dungeon);
}
function skillCdControl(){
 const el=$('skill-cd-status');if(!el)return;
 const ov=state?.selected?.skill_cd_overrides;
 if(!ov){el.textContent='未选择角色';return}
 const fmt=v=>v===null||v===undefined?'正常':(v===0?'0秒（无CD）':`${v}秒`);
 el.textContent=`当前：孔雀翎 [${fmt(ov.peacock)}] · 大悲赋 [${fmt(ov.dabei)}] · 镇派 [${fmt(ov.zhenpai)}]`;
}
function identityExpControl(){
 const el=$('identity-exp-status');if(!el)return;
 const ie=state?.selected?.identity_exp;
 if(!ie){el.textContent='未选择角色';return}
 el.textContent=ie.max_exp?`当前可用历练：${money(ie.exp)} / ${money(ie.max_exp)}（已耗 ${money(ie.cost_exp)}）`:'尚未初始化身份历练，点击将按当前等级自动补满';
}
function mainStoryControl(){
 const el=$('main-story-status');if(!el)return;
 const ms=state?.selected?.main_story;
 if(!ms){el.textContent='未选择角色';return}
 el.textContent=ms.completed?`主线已全部完成（已完成 ${ms.done}/${ms.total} 项）`:`当前进度：${ms.done}/${ms.total} 项`+(ms.quest?`（进行中任务 #${ms.quest}）`:'（尚未接取开场主线）');
}
function fireControl(){
 const fire=state?.selected?.yulingong_fire;
 const enabled=!!(state?.selected?.online&&state.selected.actor_id===actor&&state.game_running&&state.live_gm_version>=6&&fire?.instance_phase==='active'&&['waiting','forging'].includes(fire.phase));
 const phases={waiting:'等待开炉',forging:'挑战中',complete:'已完成',failed:'已失败'};
 $('yulingong-fire-status').textContent=fire?'离火 '+fire.plane_id+' · '+phases[fire.phase]+' · 炉温 '+fire.temp+' · 品质 '+fire.quality+'/100 · 铁料 '+fire.iron+' · '+(fire.remaining===null?'尚未开炉':'剩余 '+fire.remaining+' 秒'):'进入游戏中的离火挑战后启用；需载入GM v6。';
 document.querySelectorAll('[data-fire-operation]').forEach(button=>disabled(button,!enabled||fire.plane_id===43004||button.dataset.fireOperation!=='start'&&fire.phase==='waiting'));
}
const smelterModes={'1':'火灵石 · 普通','5':'木灵石 · 普通','2':'土灵石 · 淬炼','4':'水灵石 · 定向','3':'金灵石 · 配平'};
let smelterActor='';
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend',`<div class="card tool" id="yulingong-smelter-controls"><h3>羽林宫本地战牌冶炼</h3><p>【本地规则】仅操作普通背包内已有战牌，只扣飞羽币，不发放材料。候选须保留才生效；放弃不退款。羽林宫内每个战牌槽位自动择一牌生效。</p><div class="hint" id="yulingong-smelter-status">等待角色数据。</div><label class="form-label">战牌（背包格从1显示）<select class="full" id="yulingong-smelter-item"></select></label><label class="form-label">冶炼方式<select class="full" id="yulingong-smelter-mode">${[1,5,2,4,3].map(mode=>`<option value="${mode}">${smelterModes[mode]}</option>`).join('')}</select></label><label class="form-label">定向属性（仅水灵石）<select class="full" id="yulingong-smelter-attr"></select></label><p class="hint" id="yulingong-smelter-price"></p><p id="yulingong-smelter-saved"></p><p id="yulingong-smelter-pending"></p><p class="hint">火/木普通随机属性；土淬炼自动选择已保存且未满7档的最低档属性；水定向选择属性；金配平需至少2条已保存属性，保持总档位重新分配。场景切换未完成时由服务端提示后重试。</p><div class="button-row"><button data-smelter-operation="smelt" id="yulingong-smelter-smelt">生成候选</button><button data-smelter-operation="keep" id="yulingong-smelter-keep">保留候选</button><button data-smelter-operation="discard" id="yulingong-smelter-discard">放弃候选</button></div></div>`);
function smelterAttributes(attributes,options=[]){const names=new Map(options.map(option=>[String(option.AttrID),option.AttrName]));return Object.entries(attributes).sort((a,b)=>Number(a[0])-Number(b[0])).map(([id,value])=>(names.get(id)||'属性'+id)+'：'+value+'档').join(' · ')||'无'}
function smelterReady(){return !!(state?.selected?.online&&state.selected.actor_id===actor&&state.game_running&&state.live_gm_version>=6&&state.selected.yulingong_smelter)}
function smelterControl(){
 const panel=state?.selected?.yulingong_smelter,items=panel?.items||[],pending=panel?.pending;
 const itemSelect=$('yulingong-smelter-item'),modeSelect=$('yulingong-smelter-mode'),attrSelect=$('yulingong-smelter-attr');
 const sameActor=smelterActor===actor,previousItem=sameActor?itemSelect.value:'',previousAttr=sameActor?attrSelect.value:'';
 smelterActor=actor;if(!sameActor)modeSelect.value='1';
 itemSelect.innerHTML=items.map(item=>`<option value="${esc(item.guid)}">${esc(item.name)} · 格${item.bag_pos+1} · GUID ${esc(item.guid)}</option>`).join('')||'<option value="">普通背包没有支持的战牌</option>';
 if(items.some(item=>item.guid===previousItem))itemSelect.value=previousItem;
 else if(pending&&items.some(item=>item.guid===pending.guid))itemSelect.value=pending.guid;
 const item=items.find(item=>item.guid===itemSelect.value);
 attrSelect.innerHTML=(item?.options||[]).map(option=>`<option value="${option.AttrID}">${esc(option.AttrName)} · 已保存${option.AttrValue}档</option>`).join('')||'<option value="">没有可定向属性</option>';
 if((item?.options||[]).some(option=>String(option.AttrID)===previousAttr))attrSelect.value=previousAttr;
 const mode=Number(modeSelect.value),cost=panel?.costs[String(mode)],enabled=smelterReady();
 const busy=Array.from(document.querySelectorAll('[data-smelter-operation]')).some(button=>button.dataset.busy);
 const attributes=item?.attributes||{},otherPending=!!(pending&&pending.guid!==item?.guid);
 let reason=!enabled?'需当前角色在线、游戏运行且载入LiveGM v6。':!item?'普通背包内没有可冶炼的真实战牌。':otherPending?'请先保留或放弃另一块战牌的候选。':panel.currency<cost?'飞羽币不足。':mode===2&&!Object.values(attributes).some(value=>value<7)?'淬炼需要已保存且未满7档的属性。':mode===3&&Object.keys(attributes).length<2?'配平需要当前战牌至少2条已保存属性。':mode===4&&!attrSelect.value?'请选择要定向冶炼的属性。':'';
 $('yulingong-smelter-status').textContent=(panel?'炉等级 '+panel.forge_level+' · 积分 '+panel.forge_score+' · 飞羽币 '+money(panel.currency)+'。':'等待冶炼快照。')+(busy?'请求处理中。':reason||'可生成候选；费用与结果在同一事务保存。');
 $('yulingong-smelter-price').textContent=panel?'本地本次费用：'+money(cost)+'飞羽币；火/木普通'+panel.costs['1']+'/'+panel.costs['5']+'，土淬炼'+panel.costs['2']+'，水定向'+panel.costs['4']+'，金配平'+panel.costs['3']+'。':'';
 $('yulingong-smelter-saved').textContent=item?'已保存 · GUID '+item.guid+'：'+smelterAttributes(attributes,item.options):'已保存：未选择战牌';
 $('yulingong-smelter-pending').textContent=pending?'待选 · GUID '+pending.guid+' · 格'+(pending.bag_pos+1)+' · '+(smelterModes[pending.forge_type]||pending.forge_type)+'：'+smelterAttributes(pending.forge_type===3?pending.attributes:{[pending.target_attr]:pending.value},items.find(item=>item.guid===pending.guid)?.options):'待选：无';
 itemSelect.disabled=!enabled||busy||!items.length;modeSelect.disabled=!enabled||busy||!item;attrSelect.disabled=!enabled||busy||!item||mode!==4;
 disabled($('yulingong-smelter-smelt'),busy||!!reason);
 disabled($('yulingong-smelter-keep'),!enabled||busy||!pending||!items.some(item=>item.guid===pending.guid&&item.bag_pos===pending.bag_pos));
 disabled($('yulingong-smelter-discard'),!enabled||busy||!pending);
}
async function sendSmelter(operation,button){
 if(!smelterReady()){toast('请等待当前角色在线并载入LiveGM v6',true);return}
 const panel=state.selected.yulingong_smelter;
 const item=operation==='smelt'?panel.items.find(item=>item.guid===$('yulingong-smelter-item').value):panel.pending;
 if(!item){toast(operation==='smelt'?'请选择真实战牌':'当前没有待选结果',true);return}
 const command={action:'yulingong_smelter',operation,item_guid:item.guid,bag_pos:item.bag_pos};
 if(operation==='smelt'){command.forge_type=Number($('yulingong-smelter-mode').value);command.target_attr=command.forge_type===4?Number($('yulingong-smelter-attr').value):0}
 const request=submit(command,button);smelterControl();await request;
}
let gearActor='',gearKind='',gearItemKey='',plansLoaded='';
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend','<div class="card tool" id="yulingong-gear-controls"><h3>羽林宫本地装备与材料</h3><p id="yulingong-gear-rules"></p><p id="yulingong-gear-summary"></p><p class="hint" id="yulingong-gear-status"></p><label class="form-label">兑换品类<select class="full" id="yulingong-gear-kind"></select></label><label class="form-label">兑换数量<input class="full" id="yulingong-gear-count" type="number" min="1" step="1" value="1"></label><p id="yulingong-gear-price"></p><button data-gear-operation="exchange" disabled>按显示费用兑换</button><label class="form-label">真实物品<select class="full" id="yulingong-gear-item"></select></label><p id="yulingong-gear-detail"></p><label class="form-label">打磨材料份数<input class="full" id="yulingong-gear-material" type="number" min="1" step="1"></label><p id="yulingong-gear-cost"></p><div class="button-row"><button data-gear-operation="open" disabled>免费开启一张凭证</button><button data-gear-operation="polish" disabled>消耗材料打磨</button><button data-gear-operation="quench" disabled>消耗材料淬炼</button><button data-gear-operation="decompose" disabled>按显示退款分解</button></div><label class="form-label">四个真实羽符（多选；Ctrl/Command 切换）<select class="full" id="yulingong-gear-fuse" multiple size="6"></select></label><p id="yulingong-gear-fuse-cost"></p><button data-gear-operation="fuse" disabled>消耗所选四符合成</button></div>');
function gearReady(){return !!(state?.selected?.online&&state.selected.actor_id===actor&&state.game_running&&state.live_gm_version>=7&&state.selected.yulingong_gear)}
function gearControl(){
 const panel=state?.selected?.actor_id===actor?state.selected.yulingong_gear:null,ready=gearReady();
 const buttons=Array.from(document.querySelectorAll('[data-gear-operation]')),busy=buttons.some(button=>button.dataset.busy);
 const kind=$('yulingong-gear-kind'),count=$('yulingong-gear-count'),itemSelect=$('yulingong-gear-item'),material=$('yulingong-gear-material'),fuse=$('yulingong-gear-fuse');
 const same=gearActor===actor,oldKind=same?kind.value:'',oldItem=same?itemSelect.value:'',oldFuse=same?Array.from(fuse.selectedOptions,option=>option.value):[];
 gearActor=actor;const exchanges=Object.entries(panel?.exchange||{}),items=panel?.items||[];
 kind.innerHTML=exchanges.map(([key,row])=>'<option value="'+esc(key)+'">'+esc(row.name)+'</option>').join('');
 if(exchanges.some(([key])=>key===oldKind))kind.value=oldKind;
 if(!same||gearKind!==kind.value){count.value='1';gearKind=kind.value}
 const exchange=panel?.exchange[kind.value],amount=Number(count.value),validCount=count.value.trim()!==''&&Number.isInteger(amount)&&amount>=1&&!!exchange&&amount<=exchange.max_count&&amount<=exchange.available_count;
 if(exchange){count.min=exchange.min_count;count.max=exchange.max_count}
 itemSelect.innerHTML=items.map(item=>'<option value="'+item.item_guid+'">'+esc(item.name)+' · 位置 '+item.bag_pos+' · GUID '+item.item_guid+'</option>').join('');
 if(items.some(item=>item.item_guid===oldItem))itemSelect.value=oldItem;
 const item=items.find(item=>item.item_guid===itemSelect.value),key=actor+':'+itemSelect.value+':'+item?.bag_pos,polish=item?.actions.polish;
 if(!same||gearItemKey!==key){material.value=polish?String(polish.suggested_count):'';gearItemKey=key}
 const units=Number(material.value),validMaterial=material.value.trim()!==''&&Number.isInteger(units)&&units>=1&&!!polish&&units<=polish.material_count_max;
 if(polish)material.max=polish.material_count_max;
 const yufu=items.filter(row=>row.kind==='yufu');
 fuse.innerHTML=yufu.map(row=>'<option value="'+row.item_guid+'"'+(oldFuse.includes(row.item_guid)?' selected':'')+(row.actions.fuse.enabled?'':' disabled')+'>'+esc(row.name)+' · '+row.item_guid+' · 位置 '+row.bag_pos+(row.actions.fuse.reason?' · '+esc(row.actions.fuse.reason):'')+'</option>').join('');
 const selected=Array.from(fuse.selectedOptions,option=>option.value),validFuse=selected.length===4&&selected.every(guid=>yufu.some(row=>row.item_guid===guid&&row.actions.fuse.enabled));
 $('yulingong-gear-rules').textContent=panel?Object.values(panel.features).join(' '):'【本地规则】等待装备面板。';
 $('yulingong-gear-summary').textContent=panel?'飞羽币 '+money(panel.currency)+' · 普通格 '+panel.bag.used+'/'+panel.bag.capacity+' · 可用材料 '+Object.values(panel.materials).map(row=>row.name+' × '+row.count).join('；'):'';
 $('yulingong-gear-status').textContent=!ready?'需当前角色在线、游戏运行且载入LiveGM v7。':busy?'请求处理中。':'所有费用、定位和方案保护会在宿主事务内再次校验。';
 $('yulingong-gear-price').textContent=exchange?'单价 '+exchange.price+' 飞羽币 · 合计 '+(Number.isInteger(amount)&&amount>=1?money(BigInt(exchange.price)*BigInt(amount)):'—')+' 飞羽币 · 当前可换 '+exchange.available_count+' · '+exchange.reason:'';
 $('yulingong-gear-detail').textContent=item?item.name+' · GUID '+item.item_guid+' · 位置 '+item.bag_pos+(item.record?' · 等级 '+item.record.level+' · 经验 '+item.record.exp+' · 淬炼 '+item.record.quench:'')+(item.protected?' · 受装配/方案保护':'')+(item.pending?' · 冶炼待选中':''):'';
 const costs=[];
 if(item?.actions.open)costs.push('开启消耗 '+item.actions.open.consume_count+' 张凭证，飞羽币 '+item.actions.open.cost+'；'+item.actions.open.reason);
 if(polish)costs.push('打磨消耗 '+material.value+' 份材料 '+polish.material_id+'，每份 '+polish.exp_per_material+' 经验；可用上限 '+polish.material_count_max+'；'+polish.reason);
 if(item?.actions.quench){const row=item.actions.quench;costs.push('淬炼消耗 '+row.material_count+' 份材料 '+row.material_id+'，成功率 '+(row.probability===null?'—':row.probability+'%')+'；失败也扣材料；'+row.reason)}
 if(item?.actions.decompose){const row=item.actions.decompose;costs.push('分解销毁该牌，绑定退款 '+Object.entries(row.refunded).map(([tid,n])=>tid+' × '+n).join('；')+'；'+row.reason)}
 $('yulingong-gear-cost').textContent=costs.join(' / ');
 $('yulingong-gear-fuse-cost').textContent='已选 '+selected.length+'/4；消耗四件真实羽符，不另扣飞羽币。'+(panel?panel.features.fuse:'');
 for(const input of [kind,count,itemSelect,fuse])input.disabled=!ready||busy;
 material.disabled=!ready||busy||!polish?.enabled;
 buttons.forEach(button=>{const operation=button.dataset.gearOperation,row=item?.actions[operation];button.hidden=!['exchange','fuse'].includes(operation)&&!row;disabled(button,!ready||busy||(operation==='exchange'?!(exchange?.enabled&&validCount):operation==='fuse'?!validFuse:!row?.enabled||operation==='polish'&&!validMaterial))});
}
async function sendGear(operation,button){
 gearControl();if(button.disabled){toast('当前装备操作不满足面板条件',true);return}
 const panel=state.selected.yulingong_gear,command={action:'yulingong_gear',operation};
 if(operation==='exchange'){command.kind=$('yulingong-gear-kind').value;command.count=Number($('yulingong-gear-count').value)}
 else if(operation==='fuse'){command.items=Array.from($('yulingong-gear-fuse').selectedOptions,option=>{const item=panel.items.find(row=>row.item_guid===option.value);return {item_guid:item.item_guid,bag_pos:item.bag_pos}})}
 else{const item=panel.items.find(row=>row.item_guid===$('yulingong-gear-item').value);Object.assign(command,{item_guid:item.item_guid,bag_pos:item.bag_pos});if(operation==='polish')command.material_count=Number($('yulingong-gear-material').value)}
 const request=submit(command,button);gearControl();await request;
}
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend','<div class="card tool" id="yulingong-plans-controls"><h3>羽林宫本地三套配装</h3><p>【本地规则】仅羽林宫内生效。保存、加载、改名、删除与只读分享不收币；加载不移动真实装备。方案引用物品受销毁保护。自动捕获仅选战牌；羽符须在自选中指定，辅助羽符依赖兼容主动羽符。</p><p id="yulingong-plans-summary"></p><p class="hint" id="yulingong-plans-status"></p><label class="form-label">方案<select class="full" id="yulingong-plan-number"><option value="1">方案1</option><option value="2">方案2</option><option value="3">方案3</option></select></label><label class="form-label">名称（保存时空白沿用原名或默认名）<input class="full" id="yulingong-plan-name" maxlength="32"></label><label class="form-label">保存内容<select class="full" id="yulingong-plan-mode"><option value="automatic">捕获当前自动战牌</option><option value="custom">自选真实 GUID（全部空位可保存空装）</option></select></label><div id="yulingong-plan-slots"></div><p id="yulingong-plans-detail"></p><div class="button-row"><button data-plans-operation="save" disabled>免费保存方案</button><button data-plans-operation="load" disabled>免费加载整套</button><button data-plans-operation="rename" disabled>免费改名</button><button data-plans-operation="delete" disabled>删除方案</button><button data-plans-operation="share" disabled>生成只读分享</button></div><pre id="yulingong-plans-share"></pre></div>');
function plansReady(){return !!(state?.selected?.online&&state.selected.actor_id===actor&&state.game_running&&state.live_gm_version>=7&&state.selected.yulingong_plans)}
function planSlotLabel(slot){const [kind,index]=slot.split(':');return ({card:'战牌',active:'主动羽符',exclusive:'专属辅助羽符',common:'通用辅助羽符'})[kind]+' '+index}
function plansControl(){
 const panel=state?.selected?.actor_id===actor?state.selected.yulingong_plans:null,ready=plansReady(),buttons=Array.from(document.querySelectorAll('[data-plans-operation]')),busy=buttons.some(button=>button.dataset.busy);
 const number=$('yulingong-plan-number'),name=$('yulingong-plan-name'),mode=$('yulingong-plan-mode');
 const previous=plansLoaded.split(':')[0]===actor?number.value:'1';number.value=previous;
 const entry=panel?.entries[number.value],key=actor+':'+number.value+':'+JSON.stringify(entry?.slots)+':'+entry?.name,changed=key!==plansLoaded;
 const old=Object.fromEntries(Array.from(document.querySelectorAll('[data-plan-slot]'),select=>[select.dataset.planSlot,select.value]));
 if(changed){name.value=entry?.saved?entry.name:'';mode.value=entry?.saved?'custom':'automatic';plansLoaded=key}
 const slots=panel?.equipment_slots||[],available=panel?.available_items||[];
 $('yulingong-plan-slots').innerHTML=slots.map(slot=>{
  const guid=changed?entry?.slots[slot]?.guid||'':old[slot]||'',candidates=available.filter(item=>item.slots.includes(slot));
  const missing=guid&&!candidates.some(item=>item.item_guid===guid)?'<option value="'+esc(guid)+'" selected disabled>失效引用 '+esc(guid)+'</option>':'';
  return '<label class="form-label">'+planSlotLabel(slot)+'<select class="full" data-plan-slot="'+slot+'"><option value="">不装配</option>'+missing+candidates.map(item=>'<option value="'+item.item_guid+'"'+(guid===item.item_guid?' selected':'')+(item.selectable?'':' disabled')+'>'+esc(item.name)+' · GUID '+item.item_guid+' · '+item.storage+'/'+item.bag_type+'/'+item.bag_pos+(item.reason?' · '+esc(item.reason):'')+'</option>').join('')+'</select></label>';
 }).join('');
 const selects=Array.from(document.querySelectorAll('[data-plan-slot]')),chosen=selects.filter(select=>select.value),guids=chosen.map(select=>select.value);
 const validSlots=new Set(guids).size===guids.length&&chosen.every(select=>available.some(item=>item.item_guid===select.value&&item.selectable&&item.slots.includes(select.dataset.planSlot)));
 const text=name.value,validName=text===''||text===text.trim()&&Array.from(text).length<=32&&!/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(text);
 $('yulingong-plans-summary').textContent=panel?'当前方案 '+(panel.selected===null?'自动战牌':panel.selected)+(panel.rating?' · 真实合成本地战力 '+panel.rating.zhanli+'（'+panel.rating.scope+'）':''):'';
 $('yulingong-plans-status').textContent=!ready?'需当前角色在线、游戏运行且载入LiveGM v7。':busy?'请求处理中。':!validName?'名称须为1至32个可显示字符，首尾无空白。':mode.value==='custom'&&!validSlots?'自选含失效、待选或重复 GUID。':'保存与加载会由宿主核验定位、孔位及羽符兼容性。';
 $('yulingong-plans-detail').textContent=entry?(entry.saved?entry.name+' · '+(entry.selected?'使用中':'未加载')+' · '+(entry.reason||'定位有效')+' · 已保存 GUID '+Object.entries(entry.slots).map(([slot,row])=>planSlotLabel(slot)+'='+row.guid).join('；')+(entry.invalid.length?' · 失效 '+JSON.stringify(entry.invalid):''):'此槽尚未保存方案'):'';
 $('yulingong-plans-share').textContent=panel?.shared_snapshot?'【本地只读分享，不提供导入】\n'+JSON.stringify(panel.shared_snapshot,null,2):'';
 for(const input of [number,name,mode])input.disabled=!ready||busy;
 for(const select of selects)select.disabled=!ready||busy||mode.value!=='custom';
 buttons.forEach(button=>{const operation=button.dataset.plansOperation,enabled=!!entry&&(operation==='save'?validName&&(mode.value==='automatic'||validSlots):operation==='load'?entry.load_enabled:operation==='rename'?entry.saved&&validName&&text!=='':entry.saved);disabled(button,!ready||busy||!enabled)});
}
async function sendPlans(operation,button){
 plansControl();if(button.disabled){toast('当前方案操作不满足面板条件',true);return}
 const command={action:'yulingong_plans',operation,plan_slot:Number($('yulingong-plan-number').value)};
 if(operation==='save'){command.slots=$('yulingong-plan-mode').value==='automatic'?null:Object.fromEntries(Array.from(document.querySelectorAll('[data-plan-slot]')).filter(select=>select.value).map(select=>[select.dataset.planSlot,select.value]));command.name=$('yulingong-plan-name').value||null}
 if(operation==='rename')command.name=$('yulingong-plan-name').value;
 const request=submit(command,button);plansControl();await request;
}
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend','<div class="card tool" id="yulingong-history-controls"><h3>羽林宫本地荣誉与历史</h3><p id="yulingong-history-rules">【本地记录】等待角色快照。</p><p id="yulingong-history-summary"></p><h4>正式首通时间</h4><div id="yulingong-history-first"></div><h4>终局最高纪录</h4><div id="yulingong-history-final"></div><h4>远端排行榜</h4><div id="yulingong-history-rankings"></div><h4>世界首通</h4><div id="yulingong-history-world"></div><p class="hint">无远端资料，榜单保持空；本地记录仅供查看。</p></div>');
function historyTime(at){return at===null?'时间未知':new Date(at*1000).toLocaleString('zh-CN')}
function historyControl(){
 const role=state?.selected,panel=role?.actor_id===actor?role.yulingong_history:null;
 $('yulingong-history-rules').textContent=panel?'【本地记录】'+panel.rules:'等待所选角色本地荣誉快照。';
 $('yulingong-history-summary').textContent=panel?'最高已通难度 '+panel.highest_level+' · 大统领 '+(panel.highest_master_node_id||'无'):'';
 $('yulingong-history-first').innerHTML=panel?panel.first_pass.map(row=>'<div class="resource">路线 '+row.route_id+' · 节点 '+row.node_id+'<strong>'+esc(historyTime(row.at))+'</strong></div>').join('')+panel.unrecorded_cleared_nodes.map(id=>'<div class="resource">节点 '+id+'<strong>已通，首通时间未知</strong></div>').join('')||'<span class="hint">暂无正式首通记录</span>':'';
 $('yulingong-history-final').innerHTML=panel?panel.final_best.map(row=>'<div class="resource">路线 '+row.route_id+' · 节点 '+row.node_id+'<strong>'+row.score+' 分 · '+esc(historyTime(row.at))+'</strong></div>').join('')||'<span class="hint">暂无终局胜利纪录</span>':'';
 $('yulingong-history-rankings').textContent='';$('yulingong-history-world').textContent='';
}
let finalActor='',finalNodeKey='',finalSaved='',growthActor='';
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend','<div class="card tool" id="yulingong-final-controls"><h3>羽林宫本地终局</h3><p id="yulingong-final-rules">【本地规则】等待终局快照。</p><div class="hint" id="yulingong-final-status"></div><label class="form-label">终局路线<select class="full" id="yulingong-final-route"></select></label><label class="form-label">节点<select class="full" id="yulingong-final-node"></select></label><label class="form-label">可执行词缀 ID（可多选；Ctrl/Command 切换选择）<select class="full" id="yulingong-final-affixes" multiple size="6"></select></label><label class="form-label">首领气血增幅 %<input class="full" id="yulingong-final-boss" type="number" min="0" max="100" step="1"></label><p id="yulingong-final-record"></p><p class="hint">配置在下次入场时快照生效；路线准入、活动挑战编辑限制与词缀互斥由宿主校验。保存配置不会自动入场。</p><div class="button-row"><button id="yulingong-final-configure" disabled>保存终局配置</button></div></div>');
function finalReady(){return !!(state?.selected?.online&&state.selected.actor_id===actor&&state.game_running&&state.live_gm_version>=7&&state.selected.yulingong_final)}
function finalControl(){
 const panel=state?.selected?.yulingong_final,ready=finalReady(),button=$('yulingong-final-configure'),busy=!!button.dataset.busy;
 const routeSelect=$('yulingong-final-route'),nodeSelect=$('yulingong-final-node'),affixSelect=$('yulingong-final-affixes'),boss=$('yulingong-final-boss');
 const sameActor=finalActor===actor,previousRoute=sameActor?routeSelect.value:'',previousNode=sameActor?nodeSelect.value:'';
 finalActor=actor;const routes=panel?.routes||[];
 routeSelect.innerHTML=routes.map(route=>'<option value="'+route.route_id+'">路线 '+route.route_id+'</option>').join('');
 if(routes.some(route=>String(route.route_id)===previousRoute))routeSelect.value=previousRoute;
 const route=routes.find(route=>String(route.route_id)===routeSelect.value),nodes=route?.nodes||[];
 nodeSelect.innerHTML=nodes.map(node=>'<option value="'+node.node_id+'">'+esc(node.title)+' · '+node.node_id+'</option>').join('');
 if(nodes.some(node=>String(node.node_id)===previousNode))nodeSelect.value=previousNode;
 const node=nodes.find(node=>String(node.node_id)===nodeSelect.value),key=actor+':'+routeSelect.value+':'+nodeSelect.value;
 const saved=node?JSON.stringify([node.affixes,node.boss_value]):'';
 if(!sameActor||key!==finalNodeKey||saved!==finalSaved){
  affixSelect.innerHTML=(node?.candidates||[]).map(id=>'<option value="'+id+'"'+(node.affixes.includes(id)?' selected':'')+'>词缀 '+id+'</option>').join('');
  boss.value=node?String(node.boss_value):'';finalNodeKey=key;finalSaved=saved;
 }
 const selected=Array.from(affixSelect.selectedOptions,option=>Number(option.value)),value=Number(boss.value);
 const valid=!!(node&&selected.length<=panel.max_affixes&&boss.value.trim()!==''&&Number.isInteger(value)&&value>=panel.boss_value_range[0]&&value<=panel.boss_value_range[1]);
 $('yulingong-final-rules').textContent=panel?'【本地规则】'+panel.rules:'【本地规则】等待终局快照。';
 $('yulingong-final-status').textContent=!ready?'需当前角色在线、游戏运行且载入LiveGM v7。':busy?'请求处理中。':!node?'没有可配置的终局节点。':!valid?'请检查词缀数量与首领气血增幅范围。':'已选 '+selected.length+'/'+panel.max_affixes+' 条词缀；保存时由宿主核验。';
 $('yulingong-final-record').textContent=node?'已保存词缀 '+(node.affixes.join('、')||'无')+' · 首领气血 +'+node.boss_value+'% · 最高分 '+node.highest_score+' · 最佳配置 '+(node.best_run?node.best_run.affixes.join('、')+' / 气血+'+node.best_run.boss_value+'% / '+node.best_run.score+'分':'尚无正式胜利纪录'):'';
 for(const input of [routeSelect,nodeSelect,affixSelect,boss])input.disabled=!ready||busy||!node;
 if(panel){boss.min=panel.boss_value_range[0];boss.max=panel.boss_value_range[1]}
 disabled(button,!ready||busy||!valid);
}
async function sendFinal(button){
 finalControl();if(button.disabled){toast('请等待在线LiveGM v7，并检查终局配置',true);return}
 const request=submit({action:'yulingong_final',operation:'configure',route_id:Number($('yulingong-final-route').value),node_id:Number($('yulingong-final-node').value),affix_ids:Array.from($('yulingong-final-affixes').selectedOptions,option=>Number(option.value)),boss_value:Number($('yulingong-final-boss').value)},button);finalControl();await request;
}
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend','<div class="card tool" id="yulingong-growth-controls"><h3>羽林宫本地成长与天赋</h3><p id="yulingong-growth-rules">【本地规则】等待成长快照。</p><div class="hint" id="yulingong-growth-status"></div><p id="yulingong-growth-summary"></p><label class="form-label">天赋系别<select class="full" id="yulingong-growth-category"></select></label><label class="form-label">天赋<select class="full" id="yulingong-growth-talent"></select></label><p id="yulingong-growth-description"></p><p class="hint" id="yulingong-growth-source"></p><p id="yulingong-growth-cost"></p><div class="button-row"><button data-growth-operation="unlock" disabled>消耗天赋点激活</button><button data-growth-operation="upgrade" disabled>消耗飞羽币升级</button></div></div>');
function growthReady(){return !!(state?.selected?.online&&state.selected.actor_id===actor&&state.game_running&&state.live_gm_version>=7&&state.selected.yulingong_growth)}
function growthControl(){
 const panel=state?.selected?.yulingong_growth,ready=growthReady(),buttons=Array.from(document.querySelectorAll('[data-growth-operation]'));
 const busy=buttons.some(button=>button.dataset.busy),categorySelect=$('yulingong-growth-category'),talentSelect=$('yulingong-growth-talent');
 const sameActor=growthActor===actor,previousCategory=sameActor?categorySelect.value:'',previousTalent=sameActor?talentSelect.value:'';
 growthActor=actor;const categories=panel?.categories||[];
 categorySelect.innerHTML=categories.map(category=>'<option value="'+category.category+'">'+esc(category.name)+'系</option>').join('');
 if(categories.some(category=>String(category.category)===previousCategory))categorySelect.value=previousCategory;
 const talents=categories.find(category=>String(category.category)===categorySelect.value)?.talents||[];
 talentSelect.innerHTML=talents.map(talent=>'<option value="'+talent.talent_id+'">'+esc(talent.name)+' · '+talent.level+'/'+talent.max_level+'级</option>').join('');
 if(talents.some(talent=>String(talent.talent_id)===previousTalent))talentSelect.value=previousTalent;
 const talent=talents.find(talent=>String(talent.talent_id)===talentSelect.value);
 $('yulingong-growth-rules').textContent=panel?panel.message:'【本地规则】等待成长快照。';
 $('yulingong-growth-status').textContent=!ready?'需当前角色在线、游戏运行且载入LiveGM v7。':busy?'请求处理中。':'激活与升级资格由宿主快照提供；扣费、保存及属性同步由同一事务处理。';
 $('yulingong-growth-summary').textContent=panel?'等级 '+panel.level+' · 经验 '+panel.exp+'/'+panel.exp_to_next+' · 天赋点 '+panel.points+'（累计'+panel.total_points+' / 已用'+panel.spent_points+'） · 飞羽币 '+money(panel.currency):'';
 $('yulingong-growth-description').textContent=talent?(talent.local_passive?'本地被动效果：':'效果：')+talent.description:'';
 $('yulingong-growth-source').textContent=talent?'原表说明（复杂效果以本地说明为准）：'+talent.source_description:'';
 $('yulingong-growth-cost').textContent=talent?'当前 '+talent.level+'/'+talent.max_level+'级 · 首次激活 '+talent.points_cost+' 天赋点 · 每次升级 '+talent.upgrade_cost+' 飞羽币'+(talent.level===talent.max_level?' · 已满级':!talent.level&&!talent.can_unlock?' · 当前天赋点或本系前置不足':talent.level&&!talent.can_upgrade?' · 当前飞羽币不足':''):'';
 categorySelect.disabled=!ready||busy||!categories.length;talentSelect.disabled=!ready||busy||!talent;
 buttons.forEach(button=>disabled(button,!ready||busy||!talent||!talent['can_'+button.dataset.growthOperation]));
}
async function sendGrowth(operation,button){
 if(!growthReady()){toast('请等待当前角色在线并载入LiveGM v7',true);return}
 const talent=state.selected.yulingong_growth.categories.flatMap(category=>category.talents).find(talent=>String(talent.talent_id)===$('yulingong-growth-talent').value);
 if(!talent||!talent['can_'+operation]||Array.from(document.querySelectorAll('[data-growth-operation]')).some(button=>button.dataset.busy)){toast('当前天赋不满足该操作条件',true);return}
 const request=submit({action:'yulingong_growth',operation,talent_id:talent.talent_id},button);growthControl();await request;
}
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend','<div class="card tool" id="yulingong-season-controls"><h3>【本地赛季6】羽林宫</h3><p>采用本地离线规则、原表变体18。只记录接入后宿主核算的普通通关和本地战力；主动结算后资格冻结，赛季奖励与继承奖励各领一次。领取仍需服务端校验背包空间和余额。</p><div class="hint" id="yulingong-season-status">等待宿主记录。</div><p id="yulingong-season-qualification"></p><p id="yulingong-season-claim"></p><p id="yulingong-season-inherit"></p><div class="button-row"><button data-season-operation="settle" disabled>结算并冻结资格</button><button data-season-operation="claim" disabled>领取赛季奖励</button><button data-season-operation="inherit" disabled>领取继承奖励</button></div></div>');
function seasonReady(){return !!(state?.selected?.online&&state.selected.actor_id===actor&&state.game_running&&state.live_gm_version>=7&&state.selected.yulingong_season)}
function seasonReward(reward){
 const items=reward.items.map(item=>item.name+' × '+item.count+'（'+(item.bound?'绑定':'未绑定')+'）');
 const currencies=reward.currencies.map(row=>(row.wallet==='native_money_27'?'飞羽币':walletNames[row.wallet]||'币种 '+row.money_type)+' × '+money(row.amount));
 const status=reward.claimed?'已领取':reward.eligible?'未领取':'无资格';
 return '奖励编号 '+(reward.reward_id===null?'待宿主记录':reward.reward_id)+' · '+status+(reward.claimed_at===null?'':' · '+new Date(reward.claimed_at*1000).toLocaleString('zh-CN'))+' · '+([...items,...currencies].join('；')||'无')+(reward.reason?' · '+reward.reason:'');
}
function seasonControl(){
 const role=state?.selected?.actor_id===actor?state.selected:null,panel=role?.yulingong_season,ready=seasonReady();
 const busy=Array.from(document.querySelectorAll('[data-season-operation]')).some(button=>button.dataset.busy);
 $('yulingong-season-status').textContent=(!ready?'需当前角色在线、游戏运行且载入LiveGM v7。':'')+(busy?'请求处理中。':panel?panel.settle_reason||'可按冻结资格领取奖励。':'等待本地赛季快照。');
 $('yulingong-season-qualification').textContent=panel?'最高普通难度 '+(panel.highest_level===null?'尚无宿主记录':panel.highest_level)+' · 最高战力 '+(panel.highest_zhanli===null?'尚无宿主记录':money(panel.highest_zhanli))+(role.yulingong_plans?.rating?' · 当前战力 '+money(role.yulingong_plans.rating.zhanli)+'（同本地公式）':'')+' · 资格冻结 '+(panel.settled?'已冻结 · '+new Date(panel.settled_at*1000).toLocaleString('zh-CN'):'未冻结'):'';
 $('yulingong-season-claim').textContent=panel?'赛季奖励 · '+seasonReward(panel.claim):'';
 $('yulingong-season-inherit').textContent=panel?'继承奖励 · '+seasonReward(panel.inherit):'';
 document.querySelectorAll('[data-season-operation]').forEach(button=>disabled(button,!ready||busy||!panel[button.dataset.seasonOperation+'_enabled']));
}
async function sendSeason(operation,button){
 if(!seasonReady()){toast('请等待当前角色在线并载入LiveGM v7',true);return}
 const panel=state.selected.yulingong_season;
 if(!panel[operation+'_enabled']){toast(operation==='settle'?panel.settle_reason:panel[operation].reason,true);return}
 const request=submit({action:'yulingong_season',operation,season_id:panel.season_id},button);seasonControl();await request;
}
let hunyuanSelection='';
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend','<div class="card tool" id="yulingong-hunyuan-controls"><h3>羽林宫本地魂渊</h3><p>【本地10波规则】九波守卫加一波首领，逐层真实战斗。免费训练不推进、不领奖；正式挑战的倍率、解锁时间和体力按宿主选项执行。每层奖励只领一次；101至999层无原表奖励。此处只提交挑战和领奖，不登记胜利。</p><p id="yulingong-hunyuan-rule"></p><p id="yulingong-hunyuan-summary"></p><p class="hint" id="yulingong-hunyuan-status"></p><p id="yulingong-hunyuan-battle"></p><label class="form-label">挑战层（宿主下一层）<select class="full" id="yulingong-hunyuan-layer"></select></label><label class="form-label">实际掉落档位与体力<select class="full" id="yulingong-hunyuan-drop"></select></label><p id="yulingong-hunyuan-cost"></p><label class="form-label">已通关待领奖层<select class="full" id="yulingong-hunyuan-reward"></select></label><div class="button-row"><button data-hunyuan-operation="query" disabled>查询魂渊状态</button><button data-hunyuan-operation="challenge" disabled>按显示体力挑战</button><button data-hunyuan-operation="claim" disabled>领取所选层奖励</button><button data-hunyuan-operation="quit" disabled>退出当前魂渊</button></div></div>');
function hunyuanReady(){return !!(state?.selected?.online&&state.selected.actor_id===actor&&state.game_running&&state.live_gm_version>=7)}
function hunyuanControl(){
 const panel=state?.selected?.actor_id===actor?state.selected.yulingong_hunyuan:null,ready=hunyuanReady();
 const buttons=Array.from(document.querySelectorAll('[data-hunyuan-operation]')),busy=buttons.some(button=>button.dataset.busy);
 const layer=$('yulingong-hunyuan-layer'),drop=$('yulingong-hunyuan-drop'),reward=$('yulingong-hunyuan-reward');
 const info=panel?.next_layer_info,key=actor+':'+(info?.layer??''),same=hunyuanSelection===key,previousDrop=same?drop.value:'',previousReward=same?reward.value:'';hunyuanSelection=key;
 layer.innerHTML=info?'<option value="'+info.layer+'">第'+info.layer+'层'+(info.infinite?' · 无尽':'')+'</option>':'<option value="">等待宿主层配置</option>';
 drop.innerHTML=(panel?.drop_options||[]).map(mode=>'<option value="'+mode.drop_index+'"'+(mode.enabled?'':' disabled')+'>'+ (mode.training?'免费训练':mode.factor+'倍挑战')+' · 体力 '+mode.stamina_cost+(mode.enabled?'':' · '+new Date(mode.available_at*1000).toLocaleString('zh-CN')+'解锁')+'</option>').join('')||'<option value="">等待宿主档位</option>';
 const options=panel?.drop_options||[];drop.value=String((options.find(mode=>String(mode.drop_index)===previousDrop)||options.find(mode=>mode.enabled&&!mode.training)||options.find(mode=>mode.enabled))?.drop_index??'');
 reward.innerHTML=(panel?.pending_layers||[]).map(value=>'<option value="'+value+'">第'+value+'层待领</option>').join('')||'<option value="">暂无待领奖励</option>';
 if((panel?.pending_layers||[]).some(value=>String(value)===previousReward))reward.value=previousReward;
 const mode=options.find(mode=>String(mode.drop_index)===drop.value),battle=panel?.battle;
 $('yulingong-hunyuan-rule').textContent=panel?panel.battle_rule:'';
 $('yulingong-hunyuan-summary').textContent=panel?'最高正式通关 '+panel.highest_layer+' / '+panel.max_layer+'层 · 待领奖 '+(panel.pending_layers.join('、')||'无')+' · 已领层 '+(panel.claimed_layers.join('、')||'无'):'';
 $('yulingong-hunyuan-status').textContent=!ready?'需当前角色在线、游戏运行且载入LiveGM v7。':busy?'请求处理中。':!panel?'请查询宿主魂渊状态。':panel.challenge_enabled?'可按宿主下一层及已解锁档位挑战。':'当前不能开始挑战；请检查120级、重伤、切图和当前副本状态。';
 $('yulingong-hunyuan-battle').textContent=battle?'当前第'+battle.layer+'层 · '+({loading:'加载中',active:'战斗中',complete:'已结束'}[battle.phase]||battle.phase)+' · 已清 '+battle.cleared_waves+'/10波'+(battle.result?' · '+({win:'胜利',training:'训练完成',loss:'失败'}[battle.result]||battle.result):''):'当前无魂渊实例。';
 $('yulingong-hunyuan-cost').textContent=mode?'本次体力 '+mode.stamina_cost+' · '+(mode.training?'免费训练，不推进、不发奖':mode.reward_factor+'倍层/十波奖励；首通不乘倍')+(info&&!info.configured_rewards?'；本层无原表奖励':''):'';
 layer.disabled=!ready||busy||!panel?.challenge_enabled;drop.disabled=layer.disabled;reward.disabled=!ready||busy||!panel?.pending_layers.length;
 for(const button of buttons){const operation=button.dataset.hunyuanOperation;disabled(button,!ready||busy||operation==='challenge'&&(!panel?.challenge_enabled||!mode?.enabled)||operation==='claim'&&!panel?.pending_layers.includes(Number(reward.value))||operation==='quit'&&!panel?.quit_enabled)}
}
async function sendHunyuan(operation,button){
 if(!hunyuanReady()){toast('请等待当前角色在线并载入LiveGM v7',true);return}
 if(Array.from(document.querySelectorAll('[data-hunyuan-operation]')).some(button=>button.dataset.busy))return;
 const panel=state.selected.yulingong_hunyuan,command={action:'yulingong_hunyuan',operation};
 if(operation==='challenge'){
  const layer=Number($('yulingong-hunyuan-layer').value),mode=panel?.drop_options.find(mode=>String(mode.drop_index)===$('yulingong-hunyuan-drop').value);
  if(!panel?.challenge_enabled||layer!==panel.next_layer_info.layer||!mode?.enabled){toast('请按宿主已解锁层和档位选择挑战',true);return}command.layer=layer;command.drop_index=mode.drop_index;
 }
 if(operation==='claim'){const layer=Number($('yulingong-hunyuan-reward').value);if(!panel?.pending_layers.includes(layer)){toast('当前没有该层待领奖励',true);return}command.layer=layer}
 if(operation==='quit'&&!panel?.quit_enabled){toast('当前不在可退出的魂渊实例',true);return}
 const request=submit(command,button);hunyuanControl();await request;
}
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend',"<div class='card tool' id='yulingong-team-controls'><h3>羽林宫多人本地规则</h3><p>队伍成员逐个确认并在各自 owner 线程准备；入场、体力、战斗状态和个人奖励由共享存档事务管理。hit / hurt 等战斗命令由本地 GM 宿主执行，不代表原生技能、命中判定或敌人 AI。</p><p class='hint' id='yulingong-team-status'>等待真实队伍快照。</p><div class='button-row'><label class='form-label'>路线<input class='full' id='yulingong-team-level' type='number' min='1' max='2147483647' value='1'></label><label class='form-label'>营地<input class='full' id='yulingong-team-camp' type='number' min='1' max='6' value='1'></label><label class='form-label'>节点<input class='full' id='yulingong-team-node' type='number' min='1' max='5' value='1'></label><label class='form-label'>双倍<select class='full' id='yulingong-team-double'><option value='0'>否</option><option value='1'>是</option></select></label><label class='form-label'>训练<input id='yulingong-team-training' type='checkbox'></label></div><label class='form-label'>确认 / 运行编号<input class='full' id='yulingong-team-token' spellcheck='false'></label><div class='button-row'><button data-team-operation='start'>队长发起确认</button><button data-team-operation='answer' data-team-answer='true'>同意</button><button data-team-operation='answer' data-team-answer='false'>拒绝</button><button data-team-operation='status'>查询状态</button><button data-team-operation='prepare'>本成员准备</button><button data-team-operation='admit'>队长共同入场</button><button data-team-operation='claim'>领取个人奖励</button><button data-team-operation='abort'>中止运行</button><button data-team-operation='exit'>本成员返回</button></div><label class='form-label'>共享战斗目标<select class='full' id='yulingong-team-target'></select></label><label class='form-label'>宿主动作<select class='full' id='yulingong-team-action'><option value='hit'>宿主伤害</option><option value='hurt'>成员承伤</option><option value='capture'>捕捉树灵</option><option value='wood_battle'>震木首领阶段</option><option value='fire'>离火锻造动作</option><option value='tick'>推进本地时钟规则</option></select></label><label class='form-label'>伤害 / 承伤<input class='full' id='yulingong-team-amount' type='number' min='1' max='2147483647' value='1000'></label><label class='form-label'>离火动作<select class='full' id='yulingong-team-fire'><option value='start'>开始锻造</option><option value='heat'>鼓风</option><option value='cool'>降温</option><option value='forge'>锻造</option></select></label><div class='button-row'><button id='yulingong-team-act'>提交本地共享动作</button></div><pre id='yulingong-team-detail'></pre></div>");
function teamReady(){return !!(state?.selected?.online&&state.selected.actor_id===actor&&state.game_running&&state.live_gm_version>=8&&state.selected.yulingong_team)}
function teamControl(){
 const panel=state?.selected?.actor_id===actor?state.selected.yulingong_team:null,ready=teamReady();
 const buttons=Array.from(document.querySelectorAll('[data-team-operation]')),busy=buttons.some(button=>button.dataset.busy)||$('yulingong-team-act').dataset.busy;
 const confirmations=panel?.confirmations||[],runs=panel?.runs||[],tokens=[...confirmations,...runs].map(row=>row.token),input=$('yulingong-team-token');
 if(tokens.length&&!tokens.includes(input.value))input.value=tokens[0];
 const run=runs.find(row=>row.token===input.value)||runs[0],targets=run?.targets||[];
 $('yulingong-team-target').innerHTML=targets.map(row=>'<option value="'+row.boss_id+'">目标 '+row.boss_id+' · 波次 '+row.wave+' · '+row.hp+'/'+row.max_hp+' HP</option>').join('')||'<option value="">当前没有共享目标</option>';
 $('yulingong-team-status').textContent=!ready?'需真实队伍成员在线并载入LiveGM v8。':!panel?'当前角色没有生产队伍绑定。':'队伍 '+panel.team_id+' · 队长 '+panel.leader+' · 成员 '+(panel.members||[]).join('、')+' · 确认 '+confirmations.length+' 项 · 运行 '+runs.length+' 项';
 $('yulingong-team-detail').textContent=panel?JSON.stringify({confirmations,runs},null,2):'';
 for(const button of buttons){const operation=button.dataset.teamOperation;disabled(button,!ready||busy||operation==='start'&&panel?.leader!==actor||operation==='admit'&&panel?.leader!==actor||!input.value&&operation!=='start')}
 disabled($('yulingong-team-act'),!ready||busy||!run||run.phase!=='active'||!input.value||['hit','hurt','capture'].includes($('yulingong-team-action').value)&&!$('yulingong-team-target').value);
}
async function sendTeam(operation,button){
 if(!teamReady()){toast('请等待队伍成员在线并载入LiveGM v8',true);return}
 const command={action:'yulingong_team',operation},token=$('yulingong-team-token').value.trim();
 if(operation==='start'){
  const level=Number($('yulingong-team-level').value),camp_pos=Number($('yulingong-team-camp').value),node_pos=Number($('yulingong-team-node').value),double_drop=Number($('yulingong-team-double').value),training=$('yulingong-team-training').checked;
  if(!Number.isInteger(level)||level<1||!Number.isInteger(camp_pos)||camp_pos<1||camp_pos>6||!Number.isInteger(node_pos)||node_pos<1||node_pos>5||training&&double_drop){toast('路线、营地、节点或训练 / 双倍组合无效',true);return}
  Object.assign(command,{level,camp_pos,node_pos,double_drop,training});
 }else{
  if(!/^[0-9a-f]{32}$/.test(token)){toast('请输入当前确认或共享运行编号',true);return}command.token=token;
  if(operation==='answer')command.accepted=button.dataset.teamAnswer==='true';
 }
 const request=submit(command,button);teamControl();await request;
}
async function sendTeamAction(button){
 if(!teamReady()){toast('请等待队伍成员在线并载入LiveGM v8',true);return}
 const token=$('yulingong-team-token').value.trim(),operation=$('yulingong-team-action').value,team_action={operation};
 if(!/^[0-9a-f]{32}$/.test(token)){toast('请输入当前共享运行编号',true);return}
 if(['hit','hurt','capture'].includes(operation)){team_action.boss_id=Number($('yulingong-team-target').value);if(operation!=='capture'){team_action.amount=Number($('yulingong-team-amount').value);if(!Number.isInteger(team_action.amount)||team_action.amount<1||team_action.amount>2147483647){toast('伤害值须为1至2147483647的整数',true);return}}}
 if(operation==='fire')team_action.action=$('yulingong-team-fire').value;
 const request=submit({action:'yulingong_team',operation:'act',token,team_action},button);teamControl();await request;
}
function canV2(){return !!state&&(!state.game_running||state.live_gm_version>=2)}
function canV3(){return !!state&&(!state.game_running||state.live_gm_version>=3)}
function canV4(){return !!state&&(!state.game_running||state.live_gm_version>=4)}
function walletControl(){
 const currency=$('currency').value,maximum=state?.wallet_limits?.[currency];
 disabled($('send-wallet'),!!maximum&&!canV4());
 $('wallet-limit').textContent=maximum?`余额上限 ${money(maximum)}${canV4()?'':'；下次正常启动游戏后载入新货币功能'}`:'';
}
function levelWaiting(data){return data.game_running&&data.live_gm_version<3?'等待载入新版或退出游戏':data.game_running&&!data.selected?.online?'等待此角色进入游戏':'等待等级同步'}
function promotionControl(){
 const button=$('complete-partner-story');
 if(button)disabled(button,!state?.selected||state.selected.actor_id!==actor||state.game_running&&state.live_gm_version<5);
}
const cloudCityRequests=new Map();
function cloudCityControl(){
 const button=$('cloud-city-exchange'),role=actor&&state?.selected?.actor_id===actor?state.selected:null;
 const city=role?.cloud_city,valid=city?.cost===330&&city.limit===60&&Number.isSafeInteger(city.tokens)&&city.tokens>=0&&Number.isSafeInteger(city.used)&&city.used>=0;
 const history=role?state.history.filter(r=>r.actor===actor&&r.command.action==='cloud_city_exchange'):[];
 // 轮询可能早于提交回执，已执行的回执也可能先于角色快照到达。
 const request=cloudCityRequests.get(actor);
 if(request&&history.some(r=>r.id===request))cloudCityRequests.delete(actor);
 const waiting=cloudCityRequests.has(actor)||history.some(r=>r.state==='pending'||r.state==='applied'&&r.result?.used>city?.used);
 let reason='';
 if(!role)reason='请先选择角色';
 else if(!(state.gm_version>=11&&role.gm_version>=11))reason='请载入新版 GM 和角色数据';
 else if(state.game_running&&!(state.live_gm_version>=11))reason='请载入新版在线 GM，或退出游戏后兑换';
 else if(!valid)reason='云城令数据不可用';
 else if(button.dataset.busy||waiting)reason='等待兑换结果';
 else if(city.used>=city.limit)reason='已达服用上限';
 else if(city.tokens<city.cost)reason='云城令不足，还差 '+(city.cost-city.tokens)+' 枚';
 $('cloud-city-tokens').textContent=valid?money(city.tokens)+' 枚':'—';
 $('cloud-city-remaining').textContent=valid?Math.max(0,city.limit-city.used)+' 次':'—';
 $('cloud-city-status').textContent=role?'当前角色 '+role.name+(reason?' · '+reason:''):reason;
 button.disabled=!!reason;
}
$('cloud-city-exchange').onclick=()=>{
 const button=$('cloud-city-exchange');
 cloudCityControl();
 if(button.disabled)return;
 const request=submit({action:'cloud_city_exchange'},button);
 cloudCityControl();
 return request;
};
const zongxiangRequests=new Map();
let zongxiangLoading=false;
function zongxiangControl(){
 const button=$('zongxiang-open'),role=!zongxiangLoading&&actor&&state?.selected?.actor_id===actor?state.selected:null;
 const boxes=Array.isArray(role?.items)?role.items.filter(i=>i.container===2&&i.subtype===0&&i.template_id===2400029):null;
 const first=boxes?.[0],valid=boxes&&Number.isInteger(role.level)&&boxes.every(i=>Number.isSafeInteger(i.count)&&i.count>0);
 const history=role?state.history.filter(r=>r.actor===actor&&r.command.action==='open_zongxiang'):[];
 const request=zongxiangRequests.get(actor);
 if(request&&history.some(r=>r.id===request&&r.state!=='pending'))zongxiangRequests.delete(actor);
 // 礼盒不可堆叠。已开启的实物还在背包中，说明快照尚未同步。
 const waiting=zongxiangRequests.has(actor)||history.some(r=>r.state==='pending'||
  r.state==='applied'&&(r.finished>role.updated_at||boxes?.some(i=>i.guid===r.command.item_guid)));
 let reason='';
 if(!role)reason='请先选择角色并等待资料加载';
 else if(!(state.gm_version>=12&&role.gm_version>=12))reason='请载入新版 GM 和角色数据';
 else if(state.game_running&&!(state.live_gm_version>=12))reason='请载入新版在线 GM，或退出游戏后开盒';
 else if(button.dataset.busy||waiting)reason='等待开盒结果和背包同步';
 else if(!valid)reason='角色或背包数据不可用';
 else if(role.level<30)reason='未满三十级';
 else if(!first)reason='背包中没有佳节·粽飘香礼盒';
 else if(typeof first.guid!=='string'||!/^[1-9]\d{0,19}$/.test(first.guid)||BigInt(first.guid)>18446744073709551615n)reason='礼盒数据不可用';
 $('zongxiang-count').textContent=valid?money(role.level<30?0:boxes.reduce((sum,i)=>sum+i.count,0))+' 盒':'—';
 $('zongxiang-tier').textContent=!valid||role.level<30?'—':role.level<51?'三十至五十级':'五十一级起';
 $('zongxiang-status').textContent=role?'当前角色 '+role.name+(reason?' · '+reason:''):reason;
 button.disabled=!!reason;
 return first;
}
$('zongxiang-open').onclick=()=>{
 const button=$('zongxiang-open'),item=zongxiangControl();
 if(button.disabled)return;
 const request=submit({action:'open_zongxiang',item_guid:item.guid},button);
 zongxiangControl();
 return request;
};
function mentorControl(){
 const select=$('mentor-master'),button=$('set-mentor');
 const student=state?.selected?.actor_id===actor?state.selected:null;
 const candidates=student?state.roles.filter(r=>r.actor_id!==actor):[];
 const current=candidates.find(r=>r.actor_id===student.master_id);
 const key=JSON.stringify([actor,student?.master_id,candidates.map(r=>[r.actor_id,r.name])]);
 if(select.dataset.roster!==key){
  select.dataset.roster=key;
  select.replaceChildren(new Option(candidates.length?'请选择师父角色名':'暂无其他本机角色',''),...candidates.map(r=>new Option(r.name,r.actor_id)));
 }
 const ready=student&&state.gm_version>=10&&(!state.game_running||state.live_gm_version>=10);
 const pending=student&&state.history.some(r=>r.actor===actor&&r.command.action==='set_mentor'&&r.state==='pending');
 const detail=student?.master_id?'内门师父为'+(current?.name||'已不在本机的角色'):'尚未登记内门师父';
 $('mentor-current').textContent=!student?'请先选择徒弟角色':!ready?'请载入新版 GM，或退出游戏后登记':student.name+' · '+detail+(pending?' · 等待登记':'');
 select.disabled=!ready||!candidates.length||pending||!!button.dataset.busy;
 button.textContent=student?.master_id?'重新指定师父':'登记内门师父';
 disabled(button,select.disabled||!select.value||select.value===student?.master_id);
}
$('mentor-master').onchange=mentorControl;
$('set-mentor').onclick=()=>{
 const master=state.roles.find(r=>r.actor_id===$('mentor-master').value);
 if(master&&master.actor_id!==actor)return submit({action:'set_mentor',master_name:master.name,master_id:master.actor_id},$('set-mentor'));
};
document.querySelector('#tools .actions').insertAdjacentHTML('beforeend','<div class="card tool"><h3>旧珑铸与新心元</h3><p>同部位选择一种生效，两套进度分别保存。未接通完整效果的旧组不消耗材料。</p><label class="form-label">部位与进度<select class="full" id="longzhu-slot"></select></label><p id="longzhu-state" class="hint"></p><div class="button-row"><button id="longzhu-legacy">使用旧珑铸</button><button id="longzhu-heart">使用新心元</button></div><label class="form-label">真实背包材料<select class="full" id="longzhu-material"></select></label><label class="form-label">本次最多喂养数量<input class="full" id="longzhu-count" type="number" min="1" max="65535" value="1"></label><button id="longzhu-feed" class="primary full">按当前选择培养</button><p class="hint">旧珑铸部分喂养不收升级费，升完本级才收该级银两，到换料边界停止。新心元沿用原激活规则。</p></div>');
let longzhuActor='';
function longzhuControl(){
 const current=state?.selected?.actor_id===actor?state.selected:null,rows=current?.longzhu||[];
 const select=$('longzhu-slot'),material=$('longzhu-material');
 const previous=longzhuActor===actor?select.value:'',previousMaterial=longzhuActor===actor?material.value:'';
 longzhuActor=actor;
 select.innerHTML=rows.map(r=>'<option value="'+r.position+'">部位'+r.position+' · 旧'+r.level+'级 · '+(r.mode==='legacy'?'旧珑铸生效':'新心元生效')+(r.ready?'':' · 效果待接通')+'</option>').join('')||'<option value="">本职业暂无原旧珑铸</option>';
 if(rows.some(r=>String(r.position)===previous))select.value=previous;
 const materials=(current?.items||[]).filter(i=>i.container===2&&[180901,180902,180903,180904].includes(i.template_id));
 material.innerHTML=materials.map(i=>'<option value="'+esc(i.guid)+'">'+esc(i.name)+' · 格'+(i.position+1)+' · 余'+i.count+' · GUID '+esc(i.guid)+'</option>').join('')||'<option value="">背包没有珑铸材料</option>';
 if(materials.some(i=>i.guid===previousMaterial))material.value=previousMaterial;
 const row=rows.find(r=>String(r.position)===select.value),ready=!!(current?.online&&state.game_running&&state.live_gm_version>=9);
 $('longzhu-state').textContent=row?'旧珑铸 '+row.current+' / 经验'+row.exp+'；新心元 '+row.heart_current+' / 经验'+row.heart_exp+'。'+(ready?'':'需当前角色在线并载入新版服务。'):'等待当前职业进度。';
 disabled($('longzhu-legacy'),!ready||!row||!row.ready||row.mode==='legacy');
 disabled($('longzhu-heart'),!ready||!row||row.mode==='heart');
 disabled($('longzhu-feed'),!ready||!row||!materials.length||(row.mode==='legacy'&&!row.ready));
}
$('longzhu-slot').onchange=longzhuControl;
for(const mode of ['legacy','heart'])$('longzhu-'+mode).onclick=()=>submit({action:'longzhu_select',slot:Number($('longzhu-slot').value),mode},$('longzhu-'+mode));
$('longzhu-feed').onclick=()=>{
 const item=state?.selected?.items.find(i=>i.guid===$('longzhu-material').value);
 const count=Number($('longzhu-count').value);
 if(!item||!Number.isInteger(count)||count<1||count>65535){toast('请选择实际材料与有效数量',true);return}
 return submit({action:'longzhu_feed',slot:Number($('longzhu-slot').value),material_position:item.position,item_guid:item.guid,count},$('longzhu-feed'));
};

function controls(){
 cloudCityControl();
 zongxiangControl();
 mentorControl();
 longzhuControl();
 hunyuanControl();
 teamControl();
 gearControl();
 plansControl();
 historyControl();
 finalControl();
 growthControl();
 seasonControl();
 smelterControl();
 fireControl();dungeonControl();skillCdControl();identityExpControl();mainStoryControl();
 promotionControl();
 document.querySelectorAll('[data-v2]').forEach(b=>disabled(b,!canV2()));
 document.querySelectorAll('[data-v3]').forEach(b=>disabled(b,!canV3()));
 disabled($('add-cart'),!chosen||!canV2());
 disabled($('set-level'),!canV2()||!!state?.history.some(r=>r.actor===actor&&r.state==='pending'&&r.command.action==='set_level'));
 walletControl();
 drawCart();
}
function drawCart(){
 $('cart-count').textContent=`${cart().length}/20`;
 $('cart-list').innerHTML=cart().map((r,n)=>`<div class="cart-row"><span>${esc(r.name||r.template_id)}<br><span class="muted">×${r.count} · ${r.bound?'绑定':'未绑定'}</span></span><button data-remove="${n}" aria-label="移出清单">移出</button></div>`).join('')||'<span class="hint">清单为空</span>';
 disabled($('send-batch'),!cart().length||!canV2());
}
function draw(data){
 state=data;longzhuControl();const role=data.selected,roleMap=Object.fromEntries(data.roles.map(r=>[r.actor_id,r]));
 cloudCityControl();
 zongxiangLoading=false;
 zongxiangControl();
 mentorControl();
 hunyuanControl();
 teamControl();
 gearControl();
 plansControl();
 historyControl();
 finalControl();
 growthControl();
 seasonControl();
 smelterControl();
 fireControl();dungeonControl();skillCdControl();identityExpControl();mainStoryControl();
 Object.assign(walletNames,data.currencies);
 for(const [key,label] of Object.entries({...data.effect_filters,...role?.preset_labels})){
  if(!Array.from($('support').options).some(o=>o.value===key))$('support').add(new Option(label,key));
 }
 for(const option of $('currency').options)option.disabled=!!data.currencies&&!Object.hasOwn(data.currencies,option.value);
 if($('currency').selectedOptions[0]?.disabled)$('currency').value='points';
 $('roles').innerHTML=data.roles.map(r=>`<button class="role ${r.actor_id===actor?'selected':''}" data-actor="${r.actor_id}"><div class="role-name">${esc(r.name)}</div><div class="role-sub">${esc(r.career)} · Lv.${r.level}</div></button>`).join('')||'<div class="hint">请先在游戏中新建角色</div>';
 $('server-dot').className='dot on';$('server-status').textContent=data.game_running?'游戏会话运行中':'离线存档模式';
 if(role){
  $('character-title').textContent=role.name;$('character-desc').textContent=`${role.career} · Lv.${role.level} · RID ${role.actor_id}`;$('online-tag').textContent=role.online?'● 在线角色':'离线存档';
  $('grant-target').textContent='发放给：'+role.name+' · '+role.career;
  const bags=bagView(role);
  $('bag-metric').innerHTML=bags.known?`${bags.ordinary.length} <small>/ ${bags.slots} 格</small>`:'—';$('points-metric').textContent=money(role.wallets.points);$('silver-metric').textContent=money(role.wallets.bound_silver);
  $('dingli-metric').textContent=role.powers['3']?.join(' / ')||'下次入场初始化';
  $('wallets').innerHTML=Object.entries(walletNames).map(([k,v])=>`<div class="wallet-chip">${v}<strong>${money(role.wallets[k])}</strong></div>`).join('');
  $('resources').innerHTML=Object.entries(role.powers).map(([k,v])=>`<div class="resource">${esc(role.power_labels?.[k]||({'0':'气血','1':'内息','3':'定力'}[k])||'职业资源')}<strong>${v.join(' / ')}</strong></div>`).join('');
  if($('level-input').dataset.actor!==actor){$('level-input').value=role.level;$('level-input').dataset.actor=actor}
  const map=Object.fromEntries(bags.ordinary.map(i=>[i.position,i]));
  $('bag-grid').innerHTML=bags.known?Array.from({length:bags.slots},(_,p)=>bagSlot(map[p],p)).join(''):'<p class="hint">当前游戏尚未同步背包容量。</p>';
  $('bag-layout-info').textContent=bags.known?`普通区 ${bags.ordinary.length}/${bags.slots} 格 · 食物与作物区 ${bags.special.length}/${bags.specialSlots} 格 · 扩展背包 ${bags.installed.length}/${bags.installedSlots} 槽`:'等待当前角色的背包布局信息';
  $('special-bag-grid').innerHTML=bags.known&&bags.specialSlots?(bags.special.map(i=>bagSlot(i,i.position-bags.slots)).join('')||'<p class="hint">特殊区暂无物品</p>'):'<p class="hint">尚未同步特殊区容量</p>';
  const installed=Object.fromEntries(bags.installed.map(i=>[i.position,i]));
  $('installed-bag-grid').innerHTML=Array.from({length:bags.installedSlots},(_,p)=>bagSlot(installed[p],p)).join('')||'<p class="hint">尚未同步扩展背包槽</p>';
  $('equipment').innerHTML=role.equipment.map(i=>`<span class="badge">槽${i.position} · ${esc(i.name)} · ${i.template_id}</span>`).join(' ')||'无装备';
  $('skills').textContent=role.skills.map(s=>s.name).join('、');
  $('cooldown-detail').textContent=Object.entries(role.cooldowns).map(([id,sec])=>`${id}：${sec}秒`).join(' · ')||'当前没有已保存的道具冷却';
  if($('attributes'))$('attributes').innerHTML=Object.entries(role.attributes||{}).map(([k,v])=>`<div class="resource">${esc(k)}<strong>${esc(v)}</strong></div>`).join('')||'<span class="hint">等待新版角色数据</span>';
  if($('ratings'))$('ratings').textContent=`功力 ${role.ratings?.gongli??'—'} · 战力 ${role.ratings?.zhanli??'—'} · 活力 ${role.vitality?.current??'—'} / ${role.vitality?.maximum??'—'}`;
  if($('progression'))$('progression').innerHTML=(role.progression||[]).map(r=>`<div class="resource">${esc(r.name)}<strong>${esc(r.detail)}</strong></div>`).join('')||'<span class="hint">等待新版角色数据</span>';
  if($('preset-growth'))$('preset-growth').innerHTML=Object.entries(role.preset_labels||{}).map(([key,name])=>`<button data-preset="${esc(key)}" data-v2>${esc(name)}</button>`).join('');
  if($('level-mode'))$('level-mode').textContent=role.online&&canV3()?'在线立即同步等级、五维、资源上限与评分。降级保留已完成的养成记录；部分旧界面资格缓存需重登刷新。':data.game_running?(canV3()?'当前选择的角色未在线，等待角色进入地图或游戏正常退出后执行。':'此运行会话尚未接通在线改级，命令将等待角色进入新版会话或游戏正常退出。'):'离线修改存档，下次进入游戏生效。';
 }
 document.querySelectorAll('[data-v2]').forEach(b=>disabled(b,!canV2()));
 document.querySelectorAll('[data-v3]').forEach(b=>disabled(b,!canV3()));
 disabled($('add-cart'),!chosen||!canV2());
 promotionControl();
 const levelPending=data.history.find(r=>r.actor===actor&&r.state==='pending'&&r.command.action==='set_level');
 $('level-pending').textContent=levelPending?`已排队：等级 ${levelPending.command.level}，${levelWaiting(data)}`:'';disabled($('set-level'),!!levelPending||!canV2());
 $('notice').textContent=data.game_running&&!canV3()?'GM页面已更新，当前游戏会话尚未载入v3；在线改级将在下次统一启动后启用。现有功能继续可用。':data.game_running&&!canV4()?'GM已更新至v4；青梅令与琅纹熔炼值在下次正常启动游戏后启用。':data.game_running&&!role?.online?'此角色当前未在线。命令会等待该角色进入，或游戏关闭后保存。':'';
 const pending=data.history.filter(r=>r.state==='pending');$('pending-count').textContent=pending.length?`(${pending.length})`:'';
 $('history').innerHTML=data.history.map(r=>{const value=r.result||{},who=roleMap[r.actor]?.name||r.actor;const label=r.state==='pending'&&r.command.action==='set_level'?levelWaiting({...data,selected:{online:data.active_actor===r.actor}}):({pending:'等待执行',applied:value.requires_relogin?'已保存，下次进入生效':value.delivery==='online'?'已同步在线角色':'已保存 / 等待进入',error:'执行失败',cancelled:'已取消'}[r.state]||r.state);return `<tr><td>${esc(new Date(r.created*1000).toLocaleString('zh-CN'))}<br><span class="muted">${esc(who)}</span></td><td>${esc(commandLabel(r.command,r.item_names))}</td><td class="status-${esc(r.state)}">${esc(label)}</td><td>${esc(value.message||'等待角色进入游戏或退出游戏后写入存档')}${r.state==='pending'&&!data.game_running?` <button class="small cancel" data-id="${esc(r.id)}">取消</button>`:''}</td></tr>`}).join('')||'<tr><td colspan="4" class="empty">还没有 GM 操作记录</td></tr>';
 $('refresh-time').textContent='更新于 '+new Date().toLocaleTimeString('zh-CN');$('error-banner').style.display=data.worker_error?'block':'none';$('error-banner').textContent=data.worker_error?'离线处理异常：'+data.worker_error:'';drawCart();walletControl();
}
async function refresh(){
 if(refreshBusy){refreshRequested=true;return}refreshBusy=true;const requested=actor;
 try{let data=await api('/api/state'+(actor?'?actor='+actor:''));if(requested&&actor!==requested){refreshRequested=true;return}
  if(!actor&&data.roles.length){const saved=localStorage.getItem('ty_gm_selected_actor');actor=data.roles.some(r=>r.actor_id===saved)?saved:data.active_actor||data.roles[0].actor_id;data=await api('/api/state?actor='+actor)}
  if(data.selected&&data.selected.actor_id!==actor){refreshRequested=true;return}draw(data);
 }catch(e){$('server-dot').className='dot';$('server-status').textContent='本地服务未连接';$('error-banner').textContent=e.message;$('error-banner').style.display='block'}finally{refreshBusy=false;if(refreshRequested){refreshRequested=false;queueMicrotask(refresh)}}
}
async function search(){
 const seq=++searchSeq;try{const result=await api('/api/catalog?q='+encodeURIComponent($('query').value)+'&kind='+$('kind').value+'&support='+$('support').value+'&page='+page);if(seq!==searchSeq)return;rows=result.items;total=result.total;
  $('catalog-total').textContent=total.toLocaleString()+'个匹配道具';$('page-desc').textContent=`第${page+1} / ${Math.max(1,Math.ceil(total/40))}页`;disabled($('prev'),page===0);disabled($('next'),(page+1)*40>=total);
  $('catalog').innerHTML=rows.map((i,n)=>`<tr data-index="${n}" class="${chosen?.template_id===i.template_id?'chosen':''}"><td><div class="item-name">${esc(i.name)}</div><div class="item-id">${i.template_id}</div></td><td><span class="badge">${i.kind==='equipment'?'装备':'道具'}</span></td><td>${i.level_min??'—'}</td><td>${i.usable?'<span class="badge good">恢复已实现</span>':i.gift_supported?`<span class="badge good" title="${esc(i.gift_note||'')}">${esc(giftLabel(i))}</span>`:i.effect_supported?`<span class="badge good" title="${esc(i.effect_note)}">${esc(i.effect_label)}</span>`:i.gift_note?`<span class="small muted" title="${esc(i.gift_note)}">暂未开放</span>`:'<span class="small muted">入包 / 查看</span>'}</td></tr>`).join('')||'<tr><td colspan="4" class="empty">没有匹配道具</td></tr>';
 }catch(e){toast(e.message,true)}
}
async function submit(command,button){
 if(!actor||state?.selected?.actor_id!==actor){toast('请先选择并等待角色资料加载',true);return false}
 const target=actor;button.dataset.busy='1';button.disabled=true;
 try{const key=JSON.stringify({target,command}),id=failedRequest?.key===key?failedRequest.id:crypto.randomUUID().replaceAll('-','');failedRequest={key,id};await api('/api/command',{actor_id:target,command,request_id:id});failedRequest=null;
  if(command.action==='cloud_city_exchange')cloudCityRequests.set(target,id);
  if(command.action==='open_zongxiang')zongxiangRequests.set(target,id);
  toast(`已提交给 ${state?.roles.find(r=>r.actor_id===target)?.name||target}，请查看操作记录`);await refresh();return true}
 catch(e){toast(e.message+'；请查看记录确认结果，重试将复用请求编号',true);return false}finally{delete button.dataset.busy;button.disabled=false;controls()}
}
function addRows(additions){
 if(!actor||!canV2()){toast('请先选择已加载新版GM的角色',true);return}
 const proposed=cart().map(r=>({...r}));
 for(const r of additions){const old=proposed.find(i=>i.template_id===r.template_id&&i.bound===r.bound);if(old){if(old.count+r.count>65535){toast('同类清单数量超过65535',true);return}old.count+=r.count}else proposed.push({...r})}
 if(proposed.length>20){toast('批量清单最多20行',true);return}carts.set(actor,proposed);drawCart();
}
function selectedGrant(){const count=Number($('count').value);if(!chosen||!Number.isInteger(count)||count<1||count>65535)throw Error('请选择道具，数量须为1至65535的整数');return {template_id:chosen.template_id,count,bound:Number($('bound').value)}}
$('roles').onclick=e=>{
 const b=e.target.closest('[data-actor]');
 if(!b)return;
 if(actor!==b.dataset.actor)zongxiangLoading=true;
 actor=b.dataset.actor;localStorage.setItem('ty_gm_selected_actor',actor);
 cloudCityControl();zongxiangControl();refresh();
};
document.querySelector('nav').onclick=e=>{const b=e.target.closest('[data-tab]');if(b)showTab(b.dataset.tab)};
$('catalog').onclick=e=>{
 const row=e.target.closest('[data-index]');if(!row)return;
 chosen=rows[Number(row.dataset.index)];
 const note=chosen.gift_note||chosen.effect_note;
 $('selected-item').innerHTML=`<strong>${esc(chosen.name)}</strong>${note?`<div class="small">${esc(note)}</div>`:''}<div class="item-id">单格上限 ${chosen.kind==='equipment'?1:chosen.stack_limit}</div>`;
 disabled($('send-grant'),false);disabled($('add-cart'),!canV2());
 document.querySelectorAll('#catalog tr').forEach(r=>r.classList.toggle('chosen',r===row));
};
$('search').onclick=()=>{page=0;search()};$('query').onkeydown=e=>{if(e.key==='Enter'){page=0;search()}};for(const id of ['kind','support'])$(id).onchange=()=>{page=0;search()};$('prev').onclick=()=>{page--;search()};$('next').onclick=()=>{page++;search()};
$('send-grant').onclick=()=>{try{submit({action:'grant',...selectedGrant()},$('send-grant'))}catch(e){toast(e.message,true)}};
$('add-cart').onclick=()=>{try{addRows([{...selectedGrant(),name:chosen.name}])}catch(e){toast(e.message,true)}};
$('cart-list').onclick=e=>{const b=e.target.closest('[data-remove]');if(b){cart().splice(Number(b.dataset.remove),1);drawCart()}};
$('send-batch').onclick=async()=>{const target=actor,items=cart().map(({template_id,count,bound})=>({template_id,count,bound}));if(await submit({action:'grant_batch',items},$('send-batch'))){carts.set(target,[]);drawCart()}};
for(const [id,key] of [['preset-medicine','medicine'],['preset-gear','starter_gear']])$(id).onclick=()=>{const preset=state?.selected?.presets?.[key]||[];if(!preset.length){toast('当前角色暂无该预设',true);return}addRows(preset);showTab('grant');toast('已加入清单，请检查后发放')};
if($('preset-growth'))$('preset-growth').onclick=e=>{const key=e.target.closest('[data-preset]')?.dataset.preset;if(!key)return;const rows=state?.selected?.presets?.[key]||[];if(!rows.length){toast('当前没有可发放的对应模板',true);return}addRows(rows);showTab('grant');toast('材料已加入清单，请检查数量与绑定状态后发放')};
if($('restore-kill-intent'))$('restore-kill-intent').onclick=()=>submit({action:'restore_resources',scope:'kill_intent'},$('restore-kill-intent'));
$('send-wallet').onclick=()=>{const raw=$('amount').value.trim();if(!/^\d{1,19}$/.test(raw)||BigInt(raw)<1n||BigInt(raw)>9007199254740991n){toast('请输入1至9007199254740991的整数',true);return}submit({action:'wallet',currency:$('currency').value,amount:Number(raw)},$('send-wallet'))};
$('currency').onchange=walletControl;
document.querySelectorAll('[data-fire-operation]').forEach(button=>button.onclick=()=>submit({action:'yulingong_fire',operation:button.dataset.fireOperation,instance_id:state.selected.yulingong_fire.instance_id},button));
for(const id of ['yulingong-smelter-item','yulingong-smelter-mode','yulingong-smelter-attr'])$(id).onchange=smelterControl;
document.querySelectorAll('[data-smelter-operation]').forEach(button=>button.onclick=()=>sendSmelter(button.dataset.smelterOperation,button));
for(const id of ['yulingong-gear-kind','yulingong-gear-count','yulingong-gear-item','yulingong-gear-material','yulingong-gear-fuse'])$(id).onchange=gearControl;
document.querySelectorAll('[data-gear-operation]').forEach(button=>button.onclick=()=>sendGear(button.dataset.gearOperation,button));
for(const id of ['yulingong-plan-number','yulingong-plan-mode','yulingong-plan-name'])$(id).onchange=plansControl;
$('yulingong-plan-name').oninput=plansControl;
$('yulingong-plan-slots').onchange=plansControl;
document.querySelectorAll('[data-plans-operation]').forEach(button=>button.onclick=()=>sendPlans(button.dataset.plansOperation,button));
document.querySelectorAll('[data-season-operation]').forEach(button=>button.onclick=()=>sendSeason(button.dataset.seasonOperation,button));
for(const id of ['yulingong-hunyuan-drop','yulingong-hunyuan-reward'])$(id).onchange=hunyuanControl;
document.querySelectorAll('[data-hunyuan-operation]').forEach(button=>button.onclick=()=>sendHunyuan(button.dataset.hunyuanOperation,button));
document.querySelectorAll('[data-team-operation]').forEach(button=>button.onclick=()=>sendTeam(button.dataset.teamOperation,button));
for(const id of ['yulingong-team-level','yulingong-team-camp','yulingong-team-node','yulingong-team-double','yulingong-team-training','yulingong-team-token','yulingong-team-target','yulingong-team-action','yulingong-team-amount','yulingong-team-fire'])$(id).onchange=teamControl;
$('yulingong-team-act').onclick=()=>sendTeamAction($('yulingong-team-act'));
for(const id of ['yulingong-final-route','yulingong-final-node','yulingong-final-affixes','yulingong-final-boss'])$(id).onchange=finalControl;
$('yulingong-final-configure').onclick=()=>sendFinal($('yulingong-final-configure'));
for(const id of ['yulingong-growth-category','yulingong-growth-talent'])$(id).onchange=growthControl;
document.querySelectorAll('[data-growth-operation]').forEach(button=>button.onclick=()=>sendGrowth(button.dataset.growthOperation,button));
$('set-level').onclick=()=>{const level=Number($('level-input').value);if(!Number.isInteger(level)||level<1||level>200){toast('等级须为1至200的整数',true);return}submit({action:'set_level',level},$('set-level'))};
if($('complete-partner-story'))$('complete-partner-story').onclick=()=>submit({action:'complete_partner_story',partner_id:Number($('promotion-partner').value)},$('complete-partner-story'));
for(const [id,command] of Object.entries({'send-restore':{action:'restore'},'restore-dingli':{action:'restore_resources',scope:'dingli'},'restore-career':{action:'restore_resources',scope:'career'},'restore-all':{action:'restore_resources',scope:'all'},'resync-skills':{action:'resync_skills'},'sort-bag':{action:'sort_bag'},'send-cooldowns':{action:'clear_item_cooldowns'}}))$(id).onclick=()=>submit(command,$(id));
if($('clear-bag'))$('clear-bag').onclick=()=>{if(!confirm('确定要清空该角色背包中的全部物品吗？\n\n此操作不影响已穿戴装备、扩展背包、货币与养成进度，且执行前会自动备份存档。'))return;submit({action:'clear_bag'},$('clear-bag'))};
if($('max-base-xinfa'))$('max-base-xinfa').onclick=()=>{if(!confirm('确定要将该角色心法背包中的全部非衍心基础心法点满至最高重数（最高九重）并学满心法技能吗？\n\n此操作不影响衍心新心法，且执行前会自动备份存档。'))return;submit({action:'max_base_xinfa'},$('max-base-xinfa'))};
if($('max-identity-exp'))$('max-identity-exp').onclick=()=>submit({action:'max_identity_exp'},$('max-identity-exp'));
if($('complete-main-story'))$('complete-main-story').onclick=()=>{if(!confirm('确定要为该角色一键完成全部主线剧情（含配套支线与剧情技能解锁）吗？\n\n执行前会自动备份存档，在线时立即刷新任务栏。'))return;submit({action:'complete_main_story'},$('complete-main-story'))};
if($('dungeon-set-diff'))$('dungeon-set-diff').onclick=()=>submit({action:'dungeon_control',operation:'set_difficulty',difficulty:$('dungeon-difficulty').value},$('dungeon-set-diff'));
if($('dungeon-reset-boss'))$('dungeon-reset-boss').onclick=()=>submit({action:'dungeon_control',operation:'reset_boss'},$('dungeon-reset-boss'));
if($('dungeon-jump-stage'))$('dungeon-jump-stage').onclick=()=>{const stage=Number($('dungeon-stage').value);if(!Number.isInteger(stage)||stage<1||stage>20){toast('目标阶段须为1–20的整数',true);return}submit({action:'dungeon_control',operation:'jump_stage',stage},$('dungeon-jump-stage'))};
if($('dungeon-force-leave'))$('dungeon-force-leave').onclick=()=>{if(!confirm('确定要强制离开当前副本并恢复满状态吗？'))return;submit({action:'dungeon_control',operation:'force_leave'},$('dungeon-force-leave'))};
document.querySelectorAll('[data-cd-target]').forEach(btn=>{btn.onclick=()=>{const target=btn.dataset.cdTarget;const raw=btn.dataset.cdSec;const seconds=raw==='normal'?null:Number(raw);submit({action:'set_skill_cd',target,seconds},btn)}});
document.querySelectorAll('[data-cd-apply]').forEach(btn=>{btn.onclick=()=>{const target=btn.dataset.cdApply;const inp=$('cd-input-'+target);const raw=(inp?.value||'').trim();if(raw===''){submit({action:'set_skill_cd',target,seconds:null},btn);return}const seconds=Number(raw);if(!Number.isInteger(seconds)||seconds<0||seconds>3600){toast('冷却秒数须为 0–3600 的整数',true);return}submit({action:'set_skill_cd',target,seconds},btn)}});
$('history').onclick=async e=>{const b=e.target.closest('.cancel');if(b)try{await api('/api/cancel',{request_id:b.dataset.id});refresh()}catch(error){toast(error.message,true)}};
$('quit').onclick=async()=>{try{await api('/api/shutdown',{});clearInterval(pollTimer);$('server-status').textContent='GM已关闭';$('server-dot').className='dot';toast('GM服务已关闭，可以关闭本页')}catch(e){toast(e.message,true)}};
refresh();search();const pollTimer=setInterval(refresh,2000);
