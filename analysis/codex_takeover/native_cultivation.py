"""Atomic cultivation plans on the owning game's existing purchase store.

Adapters own original codecs and resource rules. This executor only charges,
delivers, journals and applies an already validated complete plan once.
"""
import copy,hashlib,time
from dataclasses import asdict,replace
from native_items import NormalItem,EquipmentItem,build_update,build_result,decode_transfer,decode_batch_transfer
from native_purchase_store import PurchaseError,Offer,MAX_MONEY,integer,transaction_lock
from cultivation_state import SYSTEMS,MAX_HISTORY,validate_json,validate_progress,prune_history
from native_local_server import wire
from wenxin_item import COLLECTION_CONTAINER,COLLECTION_SLOTS,without_owned_items

def packets(value):
    result=[value] if type(value) is bytes else list(value or [])
    for packet in result:
        if type(packet) is not bytes:raise PurchaseError('Cultivation adapter must return native packets')
        wire(packet)
    return result

class Cultivation:
    def __init__(self,mall,role,nonce,emit,*,adapters=None,prepare_profile=None,post_commit=None,prepare_effects=None,lingshi_power=None,lingshi_item_power=None,clock=time.time):
        if role.get('actor_id')!=mall.actor:raise ValueError('Cultivation actor mismatch')
        self.mall=mall;self.role=role;self.nonce=nonce;self.emit=emit;self.clock=clock
        self.adapters=adapters or {};self.prepare_profile=prepare_profile;self.post_commit=post_commit
        self.prepare_effects=prepare_effects
        self.lingshi_power=lingshi_power
        self.lingshi_item_power=lingshi_item_power
        self._condition_state_sent=False
        if any(key not in SYSTEMS for key in self.adapters):raise ValueError('Unknown cultivation adapter')
        self.routes={}
        for key,adapter in self.adapters.items():
            for mid in adapter.REQUESTS:
                if mid in self.routes:raise ValueError('Overlapping cultivation opcode')
                self.routes[mid]=key

    def begin_client_login(self):
        """A fresh character entry resets native client condition readiness."""
        self._condition_state_sent=False

    def expire_items(self):
        return self._expire_items()[0]

    def _expire_items(self,action=None):
        """拥有线程在进角色、请求前和轮询中提交背包/已穿装备到期。

        原时效模板目前不允许安装为背包或心法残篇，因此不改变这两个
        容器的容量/关联进度。礼券可依据原表的定日截止时间判定到期。
        """
        from native_item_lifetime import epoch_seconds, expires_at
        store=self.mall.store
        if action is None:now=epoch_seconds(store.wall_clock())
        else:
            from native_cultivation_expiry_action import wall_at
            now=epoch_seconds(wall_at(action))
        expired=[item for item in [*store.state.items,*store.state.equipped,*store.state.wenxin_collection]
                 if (deadline:=expires_at(item)) and deadline<=now]
        if not expired:return [],None
        guids={item.guid for item in expired};worn=any(item.container not in (2,COLLECTION_CONTAINER) for item in expired)
        proposed=copy.deepcopy(store.state)
        proposed.items=[item for item in proposed.items if item.guid not in guids]
        proposed.equipped=[item for item in proposed.equipped if item.guid not in guids]
        proposed.wenxin_collection=[item for item in proposed.wenxin_collection if item.guid not in guids]
        old_fusion=proposed.cultivation['fusion']
        proposed.cultivation['fusion']=without_owned_items(old_fusion,guids)
        plans_changed=proposed.cultivation['fusion']!=old_fusion
        profile=None
        if worn or plans_changed:
            if self.prepare_profile is None or self.post_commit is None:raise PurchaseError('Expired equipment requires owning profile callbacks')
            profile,powers=self.prepare_profile(proposed.cultivation,equipped=proposed.equipped)
            proposed.powers=copy.deepcopy(powers)
        from original_bag_layout import update_packets
        reply=update_packets([],[(item.container,item.position)for item in expired])
        prepared=None
        effects=self.prepare_effects(proposed) if self.prepare_effects else None
        if action is not None:
            from native_cultivation_expiry_action import prepare
            prepared=prepare(self,action,now,expired,proposed,profile,plans_changed,reply,equipment_effects=effects)
        with transaction_lock(store):
            if action is not None:action.before.validate()
            store.assert_current_save()
            store._commit(proposed)
        self.mall._restore()
        if effects is not None and prepared is None:reply.extend(packets(effects.install()))
        if profile is not None:
            if prepared is not None:reply.extend(packets(prepared[7].install(action)))
            else:reply.extend(packets(self.post_commit(profile)))
        if plans_changed:reply.extend(packets(self.adapters['fusion'].initial(self.mall.actor,proposed.cultivation['fusion'])))
        receipt=None
        if prepared is not None:
            from native_cultivation_expiry_action import complete
            receipt=complete(prepared,reply)
        self.emit('items_expired',actor=self.mall.actor,items=[dict(guid=item.guid,template_id=item.template_id,container=item.container,position=item.position)for item in expired])
        return reply,receipt

    def initial(self,other_completed=None,*,gongli=None,zhanli=None,attributes=None,family_level=None,
                family_union_status=None,condition_values=None,ready_conditions=None):
        from native_achievements import initial_packets
        from jingmai_protocol import build_xiuwei_sync
        condition_init=[];condition_ready=[]
        if not self._condition_state_sent:
            # Original condition manager must be ready before it can consume
            # the level refresh accompanying meridian INFO. Do not reset its
            # cache on later map loads or cultivation mutations.
            state=self.mall.store.state
            from achievement_state import record_login
            draft=copy.deepcopy(state)
            from achievement_progress import cultivation_achievement_counts
            for key, minimum in cultivation_achievement_counts(state.cultivation_history).items():
                recorded=draft.achievements.get('counters',{}).get(key,0)
                if minimum>recorded:
                    from achievement_state import ensure
                    ensure(draft)['counters'][key]=minimum
            if record_login(draft,int(self.mall.store.wall_clock())) or draft.achievements!=state.achievements:
                with transaction_lock(self.mall.store):
                    self.mall.store.assert_current_save()
                    self.mall.store._commit(draft)
                state=self.mall.store.state
            condition_init=initial_packets(state,self.role,gongli=gongli,zhanli=zhanli,other=other_completed,
                                           attributes=attributes,family_level=family_level,
                                           family_union_status=family_union_status,now=self.mall.store.wall_clock(),
                                           condition_values=condition_values,ready_conditions=ready_conditions)
            condition_ready=[packet for packet in condition_init if int.from_bytes(packet[4:8],'big')==0x1d79]
            condition_init=[packet for packet in condition_init if int.from_bytes(packet[4:8],'big')!=0x1d79]
        pending=[]
        if self.mall.store.state.cultivation['lingshi'].get('pending_refine'):
            from native_lingshi_gold import pending_notification
            role=dict(self.role,inventory=[asdict(item) for item in self.mall.store.state.items],equipped=[asdict(item) for item in self.mall.store.state.equipped],bag_slots=self.mall.store.state.bag_slots)
            pending=pending_notification(role,self.mall.store.state.cultivation['lingshi'])
        if 'affix'in self.adapters:
            from native_affix_refine import pending_notification
            pending.extend(pending_notification(dict(inventory=[asdict(item)for item in self.mall.store.state.items]),self.mall.store.state.cultivation['affix']))
        from original_bag_layout import update_packets
        fragments=update_packets(self.mall.store.state.xinfa_fragments)if self.mall.store.state.xinfa_fragments else []
        result=[*condition_init,*fragments,*[packet for key,adapter in self.adapters.items() for packet in packets(adapter.initial(self.mall.actor,self.mall.store.state.cultivation[key]))],*pending,
                build_xiuwei_sync(self.mall.store.state.wallets.get('xiuwei',0)),*condition_ready]
        self._condition_state_sent=True
        return result

    def _wenxin_collection_clears(self,command):
        # A retried command must reflect the current contents of affected slots.
        if command['action']=='collection_transfer':
            touched={row['source_slot'] for row in command['rows'] if row.get('source')==COLLECTION_CONTAINER}
        elif command['action']=='decompose' and command['container']==COLLECTION_CONTAINER:
            touched=set(command['slots'])
        else:
            return []
        occupied={item.position for item in self.mall.store.state.wenxin_collection if item.container==COLLECTION_CONTAINER}
        clear=[(COLLECTION_CONTAINER,slot) for slot in sorted(touched-occupied)]
        return [build_update(clear=clear)] if clear else []

    def _sync(self,key,*,include_system=True,pre_clear=()):
        # Native DX12 0x3e82 container-52 handler (0x3e67aae) dereferences
        # [m_slots[pos] + 0x24] without a NULL check when clearing a slot;
        # NEVER emit clear entries for already-empty container 52 slots, and
        # only push container 52 updates when the lingshi system itself runs.
        lingshi_worn=[item for item in self.mall.store.state.equipped if item.container==52] if key=='lingshi' else []
        clear_first=list(dict.fromkeys(pre_clear))
        result=[build_update([],clear=clear_first)] if clear_first else []
        result.extend(self.mall.snapshot_packets())
        if lingshi_worn:result.append(build_update(lingshi_worn))
        result.append(self.mall.money())
        if key=='xinfa' and self.mall.store.state.xinfa_fragments:
            from original_bag_layout import update_packets
            result.extend(update_packets(self.mall.store.state.xinfa_fragments))
        if key in ('equipment','zhenpai'):
            # Select the page before3E82 marks the avatar dirty;497 alone only
            # refreshes the equipment UI and leaves the old physical weapon.
            from native_equipment import initial as equipment_initial
            result.extend(packets(equipment_initial(self.mall.actor,self.mall.store.state.cultivation['equipment'])))
            worn=[item for item in self.mall.store.state.equipped if item.container in (1,8)]
            occupied={(item.container,item.position) for item in worn}
            from native_equipment_catalog import physical_slots
            result.append(build_update(worn,clear=[(c,p) for c in (1,8) for p in physical_slots() if (c,p) not in occupied]))
        from jingmai_protocol import build_xiuwei_sync
        result.append(build_xiuwei_sync(self.mall.store.state.wallets.get('xiuwei',0)))
        if include_system and key!='equipment':result.extend(packets(self.adapters[key].initial(self.mall.actor,self.mall.store.state.cultivation[key])))
        if key=='zhenpai':
            from fashion_protocol import build_wardrobe_info
            state=self.mall.store.state
            result.append(build_wardrobe_info(state.fashion_owned.items(),sets={i:bytes.fromhex(v)for i,v in state.fashion_sets.items()},selected=state.fashion_active,
                locked=tuple(0 if i==1 or i in state.fashion_sets else 1 for i in range(1,31))))
        return result

    def _charge(self,proposed,costs):
        if type(costs) is not dict:raise PurchaseError('Invalid cultivation costs')
        for currency,amount in costs.items():
            if currency=='xinfa_xiuwei':currency='xiuwei' # original D39 and Xinfa getter share one native pool
            amount=integer(amount,0,MAX_MONEY,'cultivation cost')
            if currency=='silver_total':
                bound=proposed.wallets.get('bound_silver',0);silver=proposed.wallets.get('silver',0)
                if bound+silver<amount:raise PurchaseError('碎银及银两不足')
                used=min(bound,amount)
                proposed.wallets['bound_silver']=bound-used;proposed.wallets['silver']=silver-(amount-used)
            else:
                if currency not in ('points','bound_points','score','silver','bound_silver','tiankui','shenbing_soul','xiuwei','xinfa_xiuwei'):
                    raise PurchaseError('Unsupported cultivation currency')
                before=proposed.wallets.get(currency,0)
                if before<amount:raise PurchaseError('养成所需资源不足：'+currency)
                if amount:proposed.wallets[currency]=before-amount

    def execute(self,key,command,inner,quote):
        """quote may be a custom native-item import using the same transaction."""
        if key not in self.adapters:raise PurchaseError('Cultivation system unavailable')
        if type(command) is not dict:raise PurchaseError('Invalid cultivation command')
        validate_json(command)
        store=self.mall.store
        original=store.state
        token='cv_'+hashlib.sha256(self.nonce.encode()+b'\0'+key.encode()+b'\0'+bytes(inner)).hexdigest()
        previous=store.state.cultivation_history.get(token)
        if previous:
            if previous['system']!=key or previous['command']!=command:raise PurchaseError('Cultivation request identity collision')
            self.mall._restore()
            if key=='affix':
                from native_affix_refine import pending_notification,repeated_snapshot
                role=dict(inventory=[asdict(item)for item in store.state.items])
                if command['action']in('repeated_refine','confirm_repeated'):
                    return [*self._sync(key),repeated_snapshot(role,store.state.cultivation[key])]
                reply=[]if command.get('action')in('refine','confirm_refine')else[bytes.fromhex(raw)for raw in previous['response']]
                return [*self._sync(key),*reply,*pending_notification(role,store.state.cultivation[key])]
            if key=='lingshi' and command['action']=='refine_start':
                from native_lingshi_gold import pending_notification
                role=dict(self.role, inventory=[asdict(item) for item in store.state.items],
                          equipped=[asdict(item) for item in store.state.equipped])
                return [*self._sync(key),*pending_notification(role,store.state.cultivation[key])]
            if key=='lingshi' and command['action'] in ('mix_start','mix_confirm'):
                current=self._sync(key)
                if command['action']=='mix_confirm' and 'pending_mix' not in store.state.cultivation[key]:
                    result,=map(bytes.fromhex,previous['response'])
                    guid=int.from_bytes(result[-8:],'big')
                    if any(item.guid==guid for item in (*store.state.items,*store.state.equipped)):
                        return [*current,result]
                return current
            import canpian_protocol
            if key=='longzhu'or key=='xinfa'and command.get('mid')in canpian_protocol.REQUESTS:
                return [*[bytes.fromhex(raw)for raw in previous['response']],*self._sync(key)]
            if key=='xinfa' and command.get('mid') in (0x45ad,0x45b5):
                from xinfa_protocol import reset_response,skill_response
                xinfa=store.state.cultivation[key]
                position=command['position'];credit=xinfa.get('reset_xiuwei',0)
                if command['mid']==0x45b5:
                    return [*self._sync(key),reset_response(position,credit)]
                skill=command['skill_id']
                learned=xinfa.get('bag',{}).get(str(position),{}).get('skills',[])
                response=[skill_response(position,skill,credit)] if skill in learned else []
                return [*self._sync(key),*response]
            if key=='fusion':
                # An old successful merge/separate ACK would roll the native
                # selection cache back after a newer operation. Replay only
                # the currently committed absolute snapshot.
                reply=[bytes.fromhex(raw) for raw in previous['response']] if command['action'] in ('decompose','collection_transfer','save_loadout','reset_training','extract') else []
                if command['action']=='identify':
                    from fusion_protocol import replay_identify
                    owned={item.guid for item in [*store.state.items,*store.state.wenxin_collection]}
                    packet,=previous['response']
                    reply=[replay_identify(bytes.fromhex(packet),owned)]
                if command['action']=='train':
                    from fusion_protocol import training_result
                    reply=[training_result(node=command['node'])]
                if command['action']=='breakthrough':
                    from fusion_protocol import breakthrough_result
                    records=store.state.cultivation[key]['training'].get('breakthroughs',{})
                    entry=records.get(str(command['node']))
                    reply=[breakthrough_result(-7822708 if entry is None else 0,
                                               success=bool(entry and entry['success']),node=command['node'])]
                if command['action']=='drink_wuxing':
                    reply=[bytes.fromhex(previous['response'][-1])]
                return [*self._sync(key),*self._wenxin_collection_clears(command),*reply]
            if key=='equipment':
                # A delayed retry must never restore an older loadout or page
                # after a later successful equip/unequip/switch transaction.
                if command.get('action')=='switch':
                    from equipment_state import active_container
                    from equipment_protocol import switch_page
                    reply=[switch_page(active_container(store.state.cultivation[key]))]
                else:reply=[bytes.fromhex(raw) for raw in previous['response'] if int.from_bytes(bytes.fromhex(raw)[4:8],'big')==0x3e81]
                return [*self._sync(key),*reply]
            if key=='zhenpai':
                # 分离可能清空装备栏；迟到重试只重发当前快照和结果，不能清除后来换上的装备。
                reply=[bytes.fromhex(raw)for raw in previous['response']if int.from_bytes(bytes.fromhex(raw)[4:8],'big')in (0x45e8,0x45ec,0x45ee,0x45f1)]
                return [*self._sync(key),*reply]
            if key=='xinfa' and command.get('mid')in (0x456c,0x4576,0x4578,0x457a,0x4580):
                # 旧生成/选择/领取回执含旧状态；最后发送当前快照。
                return [*[bytes.fromhex(raw) for raw in previous['response']],*self._sync(key)]
            return [*self._sync(key),*[bytes.fromhex(raw) for raw in previous['response']]]
        progress=copy.deepcopy(store.state.cultivation[key])
        role=copy.deepcopy(self.role)
        if key=='xinfa' and command.get('mid') in (0x456c,0x4576,0x4578,0x457a):
            from xinfa_tengxin_intro import quest_states
            role['quest_states']=quest_states(progress)
        role['inventory']=[asdict(item) for item in store.state.items]
        role['equipped']=[asdict(item) for item in store.state.equipped]
        if key=='fusion':
            role['wenxin_collection']=[asdict(item) for item in store.state.wenxin_collection]
            role['wallets']=dict(store.state.wallets)
        role['xinfa_fragments']=[asdict(item)for item in store.state.xinfa_fragments]
        role['bag_slots']=store.state.bag_slots
        role['next_guid']=store.state.next_guid
        role['affix_seed']=hashlib.sha256(self.nonce.encode()+b'\0affix\0'+bytes(inner)).digest()
        role['jingmai_point']=store.state.cultivation['jingmai'].get('point',0)
        role['jingmai_progress']=copy.deepcopy(store.state.cultivation['jingmai'])
        role['lingshi_seed']=hashlib.sha256(self.nonce.encode()+bytes(inner)).digest()
        if self.lingshi_power:role['lingshi_power_for_skills']=self.lingshi_power
        if self.lingshi_item_power:role['lingshi_power_for_item']=self.lingshi_item_power
        plan=quote(role,progress,command,self.clock())
        if type(plan) is not dict or type(plan.get('progress')) is not dict:raise PurchaseError('Invalid cultivation plan')
        reply=packets(plan.get('response'));notifications=packets(plan.get('notifications'))
        costs=plan.get('costs',{});materials=plan.get('materials',[]);grants=plan.get('grants',[]);consumes=plan.get('consumes',[])
        wallet_grants=plan.get('wallet_grants',{})
        allowed_wallet_rewards=('bound_silver','langwen_smelt_points')if key=='longzhu'else('bound_silver',)
        if type(wallet_grants) is not dict or any(currency not in allowed_wallet_rewards for currency in wallet_grants):raise PurchaseError('Unsupported cultivation wallet reward')
        move=plan.get('equipment_move')
        equipment_updates=plan.get('equipment_updates',[])
        if type(equipment_updates) is not list or len(equipment_updates)>30:raise PurchaseError('Invalid equipment update list')
        equipment_consumes=plan.get('equipment_consumes',[])
        wenxin_consumes=set(plan.get('wenxin_consumes',()))
        if wenxin_consumes and (key!='fusion' or command['action']!='decompose' or len(wenxin_consumes)>30):
            raise PurchaseError('文心武学只能通过文心分解请求消耗')
        wenxin_moves=plan.get('wenxin_moves',{})
        if wenxin_moves and (key!='fusion' or command['action']!='collection_transfer'):
            raise PurchaseError('文心武学只能通过收藏请求转移')
        zhenpai_consumes=plan.get('zhenpai_consumes',[])
        fashion_grants=plan.get('fashion_grants',[])
        if (zhenpai_consumes or fashion_grants)and key!='zhenpai':raise PurchaseError('镇派分离与外观奖励必须由镇派事务执行')
        bag_replacement=plan.get('bag_replacement')
        canpian_transfer=plan.get('canpian_transfer')
        affix_change=plan.get('affix_change')
        from original_bag_layout import total_slots,valid_item_position
        if bag_replacement is not None and (key!='equipment' or type(bag_replacement) is not list or len(bag_replacement)>total_slots(store.state.bag_slots) or any(not valid_item_position(item,item.position,store.state.bag_slots) for item in bag_replacement)):raise PurchaseError('Invalid bag sorting replacement')
        if type(equipment_consumes) is not list or len(equipment_consumes)>20:raise PurchaseError('Invalid equipment consumption list')
        changed=plan['progress']!=store.state.cultivation[key] or any(costs.values()) or bool(materials) or bool(grants) or bool(consumes) or bool(move) or bool(wallet_grants) or bool(equipment_updates) or bool(equipment_consumes) or bool(wenxin_consumes) or bool(wenxin_moves) or bool(zhenpai_consumes) or bool(fashion_grants) or bag_replacement is not None or canpian_transfer is not None or affix_change is not None
        if not changed:return [*notifications,*reply]
        proposed=copy.deepcopy(store.state);proposed.cultivation[key]=copy.deepcopy(plan['progress'])
        if key=='jingmai' and command['action']=='upgrade':
            from achievement_events import record
            record(proposed,65)
        elif key=='longzhu' and command['action']=='jinggong':
            from achievement_events import record
            record(proposed,155)
        elif key=='xinfa' and command.get('mid') in (0x45a1,0x4574):
            from achievement_events import record
            record(proposed,158)
        elif key=='lingshi':
            from achievement_events import record
            from native_lingshi_catalog import enum_quality,tables
            action=command['action']
            if action=='forge':
                forge=next(row for row in tables()['LingshiForgeTable'] if int(row['iId'])==command['forge_id'])
                record(proposed,433,(enum_quality(forge['eQualityType']),))
            elif action=='evolve':
                tid=equipment_consumes[0]['expected']['template_id']
                template=next(row for row in tables()['LingshiTable'] if int(row['iItemId'])==tid)
                record(proposed,434,(enum_quality(template['eQualityType']),))
            elif action=='mix_start':record(proposed,435)
            elif action=='refine_start':record(proposed,436)
        if plan.get('cooldown'):
            now=store.mono_clock()
            proposed.gift_ready_at={tid:deadline for tid,deadline in proposed.gift_ready_at.items() if deadline>now}
            proposed.gift_ready_at[command['template_id']]=now+plan['cooldown']
        if affix_change is not None:
            if key!='affix'or move or grants or consumes or materials or equipment_updates or equipment_consumes or bag_replacement is not None or canpian_transfer is not None:
                raise PurchaseError('词缀洗练不能混合其他背包事务')
            if affix_change['expected_inventory']!=role['inventory']:raise PurchaseError('词缀洗练前背包状态已变化')
            proposed.items=copy.deepcopy(affix_change['items']);proposed.next_guid=affix_change['next_guid']
        if canpian_transfer is not None:
            if key!='xinfa':raise PurchaseError('Dongjian transfer must use the Xinfa owner')
            if (canpian_transfer['expected_inventory']!=role['inventory']or
                    canpian_transfer['expected_fragments']!=role['xinfa_fragments']):raise PurchaseError('Dongjian source inventory changed')
            proposed.items=[(NormalItem if 'count'in row else EquipmentItem)(**row)for row in canpian_transfer['inventory']]
            proposed.xinfa_fragments=[NormalItem(**row)for row in canpian_transfer['fragments']]
        if bag_replacement is not None:
            if move or grants or consumes or materials or equipment_updates or equipment_consumes:raise PurchaseError('Sort cannot mix unrelated inventory mutations')
            proposed.items=copy.deepcopy(bag_replacement)
        if key=='jingmai' and 'unlocked_slots' in plan['progress']:
            proposed.cultivation['xinfa']['unlocked_slots']=copy.deepcopy(plan['progress']['unlocked_slots'])
        validate_progress(proposed.cultivation)
        self._charge(proposed,costs)
        if wenxin_consumes:
            rows=proposed.items if command['container']==2 else proposed.wenxin_collection
            rows[:]=[item for item in rows if item.guid not in wenxin_consumes]
        if wenxin_moves:
            if isinstance(wenxin_moves,dict):
                into=command['transfer_action']==1
                sc,dc=(2,COLLECTION_CONTAINER) if into else (COLLECTION_CONTAINER,2)
                move_list=[dict(guid=None,from_container=sc,from_slot=int(s),to_container=dc,to_slot=int(d)) for s,d in wenxin_moves.items()]
            else:
                move_list=list(wenxin_moves)
            moved_guids=set()
            for m in move_list:
                src_list=proposed.wenxin_collection if m['from_container']==COLLECTION_CONTAINER else proposed.items
                found=[item for item in src_list if (item.guid==m['guid'] if m.get('guid') is not None else item.position==m['from_slot']) and item.container==m['from_container']]
                if len(found)!=1 or found[0].wenxin is None or found[0].guid in moved_guids:
                    raise PurchaseError('文心转移源实例状态已变化')
                item=found[0];moved_guids.add(item.guid)
                dst_list=proposed.wenxin_collection if m['to_container']==COLLECTION_CONTAINER else proposed.items
                if any(other.guid!=item.guid and other.container==m['to_container'] and other.position==m['to_slot'] for other in dst_list):
                    raise PurchaseError('文心转移目标位置已占用')
                src_list.remove(item)
                dst_list.append(replace(item,container=m['to_container'],position=m['to_slot']))
        for expected in zhenpai_consumes:
            rows=proposed.items if expected['container']==2 else proposed.equipped
            source=next((item for item in rows if item.guid==expected['guid']),None)
            if type(source)is not EquipmentItem or source.lingshi is not None or asdict(source)!=expected:raise PurchaseError('镇派分离装备状态已变化')
            rows.remove(source)
            if source.container in (1,8):reply=[build_update([],clear=[(source.container,source.position)]),*reply]
        for fashion in fashion_grants:
            proposed.fashion_owned[integer(fashion,1,9999,'镇派外观')]=0
        for currency,value in wallet_grants.items():
            value=integer(value,0,MAX_MONEY,'cultivation reward')
            proposed.wallets[currency]=integer(proposed.wallets.get(currency,0)+value,0,MAX_MONEY,'cultivation rewarded balance')
        updated_guids=set()
        for update in equipment_updates:
            fields={'guid','expected','lingshi'}
            if type(update) is not dict or not fields<=set(update)<=fields|{'bind'}:
                raise PurchaseError('Invalid equipment update fields')
            if 'bind' in update and (key!='lingshi' or command['action']!='identify' or update['bind'] is not True):
                raise PurchaseError('灵势只能在首次鉴定时转换绑定')
            guid=integer(update['guid'],1,2**64-1,'equipment update GUID')
            if guid in updated_guids:raise PurchaseError('Duplicate equipment update GUID')
            updated_guids.add(guid)
            expected=update['expected']
            if type(expected) is not dict or set(expected)!={'template_id','container','slot','lingshi'}:raise PurchaseError('Invalid equipment update expectation')
            found=[(rows,item) for rows in (proposed.items,proposed.equipped) for item in rows if item.guid==guid]
            if len(found)!=1:raise PurchaseError('灵势更新实例不存在')
            collection,item=found[0]
            if type(item) is not EquipmentItem or item.lingshi is None or expected!={'template_id':item.template_id,'container':item.container,'slot':item.position,'lingshi':item.lingshi}:
                raise PurchaseError('灵势更新前状态已变化')
            from native_lingshi_catalog import validate_template_item
            validate_template_item(item.template_id,update['lingshi'])
            collection[collection.index(item)]=replace(item,lingshi=copy.deepcopy(update['lingshi']),
                                                       flags=1 if 'bind' in update else item.flags)
        for consume in equipment_consumes:
            if type(consume) is not dict or set(consume)!={'guid','expected'}:raise PurchaseError('Invalid equipment consumption fields')
            guid=integer(consume['guid'],1,2**64-1,'consumed equipment GUID')
            if guid in updated_guids:raise PurchaseError('Duplicate equipment modification GUID')
            updated_guids.add(guid)
            item=next((item for item in proposed.items if item.guid==guid),None)
            if type(item) is not EquipmentItem or item.lingshi is None or consume['expected']!={'template_id':item.template_id,'container':item.container,'slot':item.position,'lingshi':item.lingshi}:
                raise PurchaseError('蕴灵材料实例或状态已变化')
            mix_start=key=='lingshi' and command['action']=='mix_start'
            if item.container!=2 or item.flags not in ((0,1) if mix_start else (1,)):
                raise PurchaseError('灵势材料容器或绑定状态已变化')
            proposed.items.remove(item)
        if move:
            source_rows=proposed.items if move['source']==2 else proposed.equipped
            dest_rows=proposed.items if move['destination']==2 else proposed.equipped
            source=next((i for i in source_rows if i.guid==move['guid'] and i.container==move['source'] and i.position==move['source_slot']),None)
            ordinary=key=='equipment'
            if type(source) is not EquipmentItem or (source.lingshi is None)!=ordinary:raise PurchaseError('装备实例类型不匹配')
            destination=next((i for i in dest_rows if i.container==move['destination'] and i.position==move['destination_slot']),None)
            if destination is not None and (type(destination) is not EquipmentItem or (destination.lingshi is None)!=ordinary):raise PurchaseError('装备目标位置不支持交换')
            source_rows.remove(source)
            if destination is not None:dest_rows.remove(destination)
            flags=move.get('flags',{}) if ordinary else {}
            from native_item_lifetime import activate
            incoming=activate(source,store.wall_clock())if ordinary and move['destination']in(1,8)else source
            dest_rows.append(replace(incoming,container=move['destination'],position=move['destination_slot'],flags=flags.get(str(source.guid),source.flags)))
            if destination is not None:
                outgoing=activate(destination,store.wall_clock())if ordinary and move['source']in(1,8)else destination
                source_rows.append(replace(outgoing,container=move['source'],position=move['source_slot'],flags=flags.get(str(destination.guid),destination.flags)))
            moved=[i for i in [*proposed.items,*proposed.equipped] if (i.container,i.position) in ((move['source'],move['source_slot']),(move['destination'],move['destination_slot']))]
            occupied={(i.container,i.position) for i in moved}
            clear=[slot for slot in ((move['source'],move['source_slot']),(move['destination'],move['destination_slot'])) if slot not in occupied]
            if not (key=='lingshi' and any(int.from_bytes(p[4:8],'big')==0x3e82 for p in notifications)):
                reply=[build_update(moved,clear=clear),*reply]
        for row in consumes:
            guid=integer(row['guid'],1,2**64-1,'cultivation source GUID')
            count=integer(row['count'],1,65535,'cultivation source count')
            source=next((item for item in proposed.items if item.guid==guid),None)
            if type(source) is not NormalItem or source.subtype!=0 or source.count<count:
                raise PurchaseError('指定的养成材料不存在或数量不足')
            if source.expire_time and source.expire_time<=store.wall_clock():
                raise PurchaseError('养成材料已到期')
            proposed.items.remove(source)
            if source.count>count:proposed.items.append(replace(source,count=source.count-count))
        for row in materials:
            tid=integer(row['template_id'],1,2**32-1,'cultivation material')
            count=integer(row['count'],1,MAX_MONEY,'cultivation material count')
            store._item_currency('item.'+str(tid));store._consume_exchange_items(proposed,tid,count)
        created_equipment=[]
        for row in grants:
            tid=integer(row['template_id'],1,2**32-1,'cultivation grant')
            count=integer(row['count'],1,65535,'cultivation grant count')
            offer=Offer('cultivation.'+str(tid),tid,1,'points',0,row.get('flags',0))
            existing={item.guid for item in proposed.items}
            store._deliver(proposed,offer,count)
            if row.get('lingshi') is not None:
                if count!=1 or store.policies[tid].kind!='equipment':raise PurchaseError('灵势创建必须是单件装备')
                proposed.items=[replace(item,lingshi=copy.deepcopy(row['lingshi'])) if item.guid not in existing else item for item in proposed.items]
                created_equipment.extend(item for item in proposed.items if item.guid not in existing)
            elif 'wenxin' in row:
                if key!='fusion' or command['action']!='identify' or count!=1 or store.policies[tid].kind!='equipment':
                    raise PurchaseError('必须通过文心鉴定创建文心武学装备')
                made=[item for item in proposed.items if item.guid not in existing]
                if len(made)!=1:raise PurchaseError('文心鉴定产物实例数量异常')
                item=made[0];proposed.items.remove(item)
                used_slots={it.position for it in proposed.wenxin_collection if it.container==COLLECTION_CONTAINER}
                free=next((s for s in range(COLLECTION_SLOTS) if s not in used_slots),None)
                if free is None:raise PurchaseError('文心背包已满')
                placed=replace(item,container=COLLECTION_CONTAINER,position=free,wenxin=copy.deepcopy(row['wenxin']))
                proposed.wenxin_collection.append(placed)
                created_equipment.append(placed)
        after_grants=plan.get('response_after_grants')
        if after_grants:
            kind=after_grants.get('kind')
            if after_grants.get('equipment_count')!=len(created_equipment):
                raise PurchaseError('Invalid post-grant cultivation response')
            guids=[item.guid for item in created_equipment]
            if kind=='wenxin_identify' and key=='fusion' and command['action']=='identify':
                from fusion_protocol import identify_result
                result=identify_result(guids=guids)
            elif kind in ('lingshi_forge','lingshi_evolve'):
                from lingshi_protocol import forge_response
                result=forge_response(guids,after_grants['bonus_count'])
                if kind=='lingshi_evolve':
                    if len(guids)>5:raise PurchaseError('Lingshi evolve result capacity')
                    from skill_protocol import response
                    result=response(0x206f,result[12:])
            elif kind=='lingshi_mix' and key=='lingshi' and command['action']=='mix_confirm':
                from lingshi_protocol import mix_result
                guid,=guids
                result=mix_result(guid)
            else:raise PurchaseError('Invalid post-grant cultivation response')
            reply=packets(result)
        profile=None
        if self.prepare_profile:
            if canpian_transfer is not None:
                profile,powers=self.prepare_profile(proposed.cultivation,equipped=proposed.equipped,xinfa_fragments=proposed.xinfa_fragments)
            else:profile,powers=self.prepare_profile(proposed.cultivation,equipped=proposed.equipped)
            proposed.powers=copy.deepcopy(powers)
        prune_history(proposed.cultivation_history)
        proposed.cultivation_history[token]={'system':key,'command':copy.deepcopy(command),'response':[p.hex() for p in reply]}
        store._validate(proposed)
        effects=self.prepare_effects(proposed) if self.prepare_effects else None
        from gm_core import backup_store
        with transaction_lock(store):
            if store.state is not original:raise PurchaseError('养成前角色状态已变化')
            store.assert_current_save()
            backup_store(store,token)
            store._commit(proposed)
        self.mall._restore()
        extra=packets(effects.install()) if effects is not None else []
        if self.post_commit:
            try:extra.extend(packets(self.post_commit(profile)))
            except Exception as error:self.emit('cultivation_sync_error',system=key,error=str(error))
        self.emit('cultivation_committed',actor=self.mall.actor,system=key,command=command,costs=costs,materials=plan.get('affix_material_cost',materials))
        # Xinfa type0 notifications compare old/new cycle in the native manager.
        # Prepending full45AC would overwrite that old cache and suppress the
        # original WithTupo GFX refresh. Initial/query/recovery stay full-state.
        gem_delta=key=='jingmai' and command.get('action') in ('gem_place','gem_take','gem_upgrade')
        clears=self._wenxin_collection_clears(command) if key=='fusion' else []
        mix_started=key=='lingshi' and command['action']=='mix_start'
        if key=='lingshi' and command.get('action')=='equipment_move':
            # Delta-only 3E82 clear -> 3E82 update -> 3E83 avoids overwriting
            # the same GUID twice in container 52/2 right before 3E83.
            lingshi_state=packets(self.adapters[key].initial(self.mall.actor,self.mall.store.state.cultivation[key]))
            return [*notifications,*lingshi_state,*extra,*reply]
        if key=='equipment' and command.get('action')==5:
            # Bag sort only touches ordinary bag slots (container 2). Skip full
            # _sync('equipment') (which rewrote container 52/8 and 685 bag slots
            # and then re-sent duplicate delta 3E82, crashing client 0xc0000005).
            affected=plan.get('affected_slots') or []
            if affected:
                from original_bag_layout import update_packets
                by_pos={item.position:item for item in store.state.items if item.container==2}
                sort_packets=[
                    *update_packets([],[(2,slot) for slot in affected]),
                    *update_packets([by_pos[slot] for slot in affected if slot in by_pos],[]),
                ]
                return [*sort_packets,*reply]
            return [*reply]
        orig_occupied={(i.container,i.position) for i in (*original.items,*original.equipped)}
        pre_clear=tuple(slot for slot in (((move['source'],move['source_slot']),(move['destination'],move['destination_slot'])) if move else ()) if slot in orig_occupied)
        return [*self._sync(key,include_system=key!='xinfa' and not gem_delta and not mix_started,pre_clear=pre_clear),*clears,*notifications,*extra,*reply]

    def handle_request(self,mid,inner):
        if mid==0x3e80:
            from native_rare_inventory import handle as handle_rare_inventory
            result=handle_rare_inventory(self,mid,inner)
            if result is not None:return result
            if len(inner)>28 and inner[28]==5 and 'equipment' in self.adapters:
                return self.handle_bag_sort(inner)
            if len(inner)>28 and inner[28]==6 and 'fusion' in self.adapters:
                try:request=decode_batch_transfer(inner)
                except ValueError:return []
                if any(COLLECTION_CONTAINER in (row['source'],row['destination']) for row in request['rows']):
                    return self.handle_wenxin_transfer(inner,request)
            if len(inner)>28 and inner[28]==1:
                result=self.handle_equipment_transfer(inner)
                if result is not None:return result
            result=self.handle_item_use(inner)
            if result is not None:return result
        key=self.routes.get(mid)
        if mid in (0x458c,0x4592,0x45a9) and len(inner)>28 and inner[28]==1 and 'xinfa' in self.adapters:key='xinfa'
        elif mid==0x4566 and len(inner)>29 and inner[29]==1 and 'xinfa' in self.adapters:key='xinfa'
        if key is None:
            if 0x4560<=mid<=0x45c0:
                self.emit('cultivation_unknown_xinfa_request',actor=self.mall.actor,mid=mid,body=inner[28:].hex())
            return None
        adapter=self.adapters[key];request=None
        try:
            request=adapter.decode_request(inner,self.mall.actor)
            if key in ('xinfa','affix') or key=='equipment' and mid==0x496 or key=='fusion' and request['action']!='info':
                store=self.mall.store
                with transaction_lock(store):
                    store.assert_current_save()
                    return self.execute(key,request,inner,adapter.quote)
            return self.execute(key,request,inner,adapter.quote)
        except (ValueError,OSError) as error:
            self.emit('cultivation_rejected',actor=self.mall.actor,system=key,mid=mid,error=str(error))
            if key=='affix' and mid in (0x4346,0x437b):return []
            failure=getattr(adapter,'failure',None)
            if failure and request is not None:
                cultivation=self.mall.store.state.cultivation
                try:
                    return packets(failure(request,str(error),cultivation.get(key),cultivation.get('jingmai')))
                except TypeError:
                    try:
                        return packets(failure(request,str(error),cultivation.get(key)))
                    except TypeError:
                        return packets(failure(request,str(error)))
            return []

    def handle_equipment_transfer(self,inner):
        request=decode_transfer(inner)
        if int.from_bytes(inner[16:24],'big')!=self.mall.actor:return []
        if COLLECTION_CONTAINER in (request['source'],request['destination']) and 'fusion' in self.adapters:
            return self.handle_wenxin_transfer(inner,request)
        if any(c in (1,8) for c in (request['source'],request['destination'])):
            return self.handle_ordinary_equipment(inner)
        pending=self.mall.store.state.cultivation['lingshi'].get('pending_refine')
        if pending:
            locked=next((i for i in [*self.mall.store.state.items,*self.mall.store.state.equipped] if i.guid==pending['guid']),None)
            if locked and (locked.container,locked.position)==(request['source'],request['source_slot']):
                return [build_result(1,-120008,locked.template_id,request['callback'])]
        if 52 not in (request['source'],request['destination']):return None
        command=dict(request,action='equipment_move')
        source=next((i for i in [*self.mall.store.state.items,*self.mall.store.state.equipped] if i.container==request['source'] and i.position==request['source_slot']),None)
        tid=source.template_id if source else 0
        def quote(role,progress,cmd,now):
            from lingshi_equipment import quote_equip
            checked=quote_equip(role,progress,dict(cmd,action=1),now)
            if type(source) is not EquipmentItem or source.lingshi is None:raise PurchaseError('没有可装备的灵势')
            from native_lingshi_catalog import tables,enum_slot,validate_template_item
            validate_template_item(source.template_id,source.lingshi)
            template=next(r for r in tables()['LingshiTable'] if int(r['iItemId'])==tid)
            slot=cmd['destination_slot'] if cmd['destination']==52 else cmd['source_slot']
            bag_slot=cmd['source_slot'] if cmd['source']==2 else cmd['destination_slot']
            if slot!=enum_slot(template['eSlotType']) or not 0<=bag_slot<self.mall.store.state.bag_slots:raise PurchaseError('灵势装备位置不匹配')
            move=dict(cmd,guid=source.guid)
            return dict(progress=copy.deepcopy(progress),equipment_move=move,response=checked['response'],notifications=checked['notifications'])
        try:return self.execute('lingshi',command,inner,quote)
        except ValueError as error:
            self.emit('lingshi_equipment_rejected',actor=self.mall.actor,error=str(error))
            return [build_result(1,-120008,tid,request['callback'])]

    def handle_wenxin_transfer(self,inner,request):
        from native_fusion import quote_collection_transfer
        if int.from_bytes(inner[16:24],'big')!=self.mall.actor:return []
        action=request['action'];callback=request['callback']
        rows=request['rows'] if action==6 else [{key:request[key] for key in ('source','source_slot','destination','destination_slot','count')}]
        command=dict(action='collection_transfer',transfer_action=action,callback=callback,rows=rows)
        store=self.mall.store
        try:
            with transaction_lock(store):
                store.assert_current_save()
                return self.execute('fusion',command,inner,quote_collection_transfer)
        except ValueError as error:
            self.emit('wenxin_transfer_rejected',actor=self.mall.actor,error=str(error))
            return [build_result(action,-120008,0,callback)]

    def handle_ordinary_equipment(self,inner):
        from equipment_protocol import decode_request
        from native_equipment import quote
        request=decode_request(0x3e80,inner,self.mall.actor)
        source=next((i for i in [*self.mall.store.state.items,*self.mall.store.state.equipped] if (i.container,i.position)==(request['source'],request['source_slot'])),None)
        tid=source.template_id if source else 0
        try:return self.execute('equipment',request,inner,quote)
        except ValueError as error:
            self.emit('ordinary_equipment_rejected',actor=self.mall.actor,request=request,error=str(error))
            return [build_result(1,getattr(error,'code',None) or -120008,tid,request['callback'])]

    def handle_bag_sort(self,inner):
        from equipment_protocol import decode_sort
        from native_bag_sort import quote
        request=None
        try:
            request=decode_sort(inner,self.mall.actor)
            def plan(role,progress,command,now):
                role['bag_slots']=self.mall.store.state.bag_slots
                role['stack_limits']={tid:policy.stack_limit for tid,policy in self.mall.store.policies.items() if policy.kind=='normal'}
                pending=self.mall.store.state.cultivation['lingshi'].get('pending_refine')
                role['locked_guids']=[pending['guid']] if pending else []
                from native_affix_refine import repeated_source
                source=repeated_source(role,self.mall.store.state.cultivation['affix'])
                if source:role['locked_guids'].append(source['guid'])
                return quote(role,progress,command,now)
            with transaction_lock(self.mall.store):
                self.mall.store.assert_current_save()
                return self.execute('equipment',request,inner,plan)
        except (ValueError,OSError) as error:
            self.emit('bag_sort_rejected',actor=self.mall.actor,error=str(error))
            return [build_result(5,-117003,0,request['callback'])] if request else []

    def handle_item_use(self,inner):
        from native_items import decode_use,build_used,build_result
        if len(inner)<29 or inner[28] not in (3,7,8):return None
        request=decode_use(inner)
        if int.from_bytes(inner[16:24],'big')!=self.mall.actor:return []
        # Source may already have been consumed on a replay: consult the atomic
        # receipt before looking at the now empty/different physical bag slot.
        for key in ('xinfa','jingmai','jingwei','fusion','longzhu'):
            token='cv_'+hashlib.sha256(self.nonce.encode()+b'\0'+key.encode()+b'\0'+bytes(inner)).hexdigest()
            old=self.mall.store.state.cultivation_history.get(token)
            if old and old['command'].get('action') in ('learn_book','import_gem','import_chess','drink_wuxing','import_langwen'):
                return self.execute(key,old['command'],inner,None)
        source=self.mall.items.bag.items.get((request['container'],request['position']))
        if type(source) is not NormalItem:return None
        if 'fusion' in self.adapters:
            from wenxin_training import potion_rules
            potion=potion_rules().get(source.template_id)
            if potion is not None:return self.handle_wuxing_pill(inner,request,source,potion)
        if 'longzhu' in self.adapters:
            from langwen_items import item_rules
            rule=item_rules().get(str(source.template_id))
            if rule is not None:return self.handle_langwen_item(inner,request,source,rule)
        from xinfa_items import book_rules,quote_learn_item
        from jingmai_gems import item_catalog,import_item_quote,script_imports
        if source.template_id in book_rules():
            key='xinfa';action='learn_book'
            quote=lambda role,progress,command,now:quote_learn_item(role,progress,source.template_id)
        elif str(source.template_id) in script_imports() or item_catalog().get(str(source.template_id),{}).get('ext_param_type')==13:
            key='jingmai';action='import_gem'
            quote=lambda role,progress,command,now:import_item_quote(role,progress,source.template_id,flags=source.flags,guid=source.guid)
        elif item_catalog().get(str(source.template_id),{}).get('ext_param_type')==36:
            from jingwei_items import quote_import_item
            key='jingwei';action='import_chess'
            quote=lambda role,progress,command,now:quote_import_item(role,progress,source.template_id,command.get('count',1),flags=source.flags,guid=source.guid)
        else:return None
        if key not in self.adapters:return None
        from cultivation_item_use_rules import item_rules
        from native_item_lifetime import activate
        store=self.mall.store;rule=item_rules()[str(source.template_id)]
        count=request['batch'] or 1
        try:
            if (request['action']!=3 or request['container']!=2 or (key!='jingwei' and count!=1) or
                request['target_type']!=0 or any(request['target']) or request['reward'] or request['slots'] or request['amounts'] or source.subtype!=0):
                raise PurchaseError('未核验的养成物品批量或目标用法')
            command=dict(action=action,template_id=source.template_id,guid=source.guid,callback=request['callback'])
            if count>1:command['count']=count
            def item_plan(role,progress,command,now):
                if role['level']<rule['min_level'] or (rule['max_level'] and role['level']>rule['max_level']):
                    raise PurchaseError('养成物品使用等级不符')
                if store.mono_clock()<store.state.gift_ready_at.get(source.template_id,0):
                    raise PurchaseError('养成物品使用冷却')
                activate(source,store.wall_clock())
                plan=quote(role,progress,command,now)
                # Debit the clicked stack, never another stack of the same ID.
                plan['materials']=[];plan['consumes']=[dict(guid=source.guid,count=count)]
                if rule['cooldown_ms']:plan['cooldown']=rule['cooldown_ms']/1000
                plan['response']=[*packets(plan.get('response')),build_used(source.template_id,count,int(bool(source.flags&1))),
                                  build_result(request['action'],0,source.template_id,request['callback'])]
                return plan
            with transaction_lock(store):
                store.assert_current_save()
                return self.execute(key,command,inner,item_plan)
        except (ValueError,OSError) as error:
            self.emit('cultivation_item_rejected',actor=self.mall.actor,template_id=source.template_id,error=str(error))
            return [build_result(request['action'],-120008,source.template_id,request['callback'])]

    def handle_langwen_item(self,inner,request,source,rule):
        from langwen_items import quote_import
        from native_item_lifetime import activate
        from native_items import build_used

        store=self.mall.store;count=request['batch']or 1;tid=source.template_id
        command=dict(action='import_langwen',template_id=tid,guid=source.guid,count=count,callback=request['callback'])

        def plan(role,progress,command,now):
            activate(source,store.wall_clock())
            result=quote_import(role,progress,command,now)
            result['response']=[build_used(tid,count,source.flags&1),build_result(3,0,tid,request['callback'])]
            return result

        try:
            if (request['action']!=3 or request['container']!=2 or not 1<=count<=min(rule['batch_max'],source.count)
                    or request['target_type']or any(request['target'])or request['reward']
                    or request['slots']or request['amounts']or source.subtype!=0):
                raise PurchaseError('琅纹使用参数错误')
            with transaction_lock(store):
                store.assert_current_save()
                return self.execute('longzhu',command,inner,plan)
        except (ValueError,OSError)as error:
            self.emit('cultivation_item_rejected',actor=self.mall.actor,template_id=tid,error=str(error))
            return [build_result(request['action'],-120008,tid,request['callback'])]

    def handle_wuxing_pill(self,inner,request,source,rule):
        from fusion_protocol import wuxing_added
        from native_fusion import normalize
        from native_items import build_used
        from native_item_lifetime import activate
        from wenxin_training import empty

        store=self.mall.store
        batch=request['batch'] or 1
        tid=source.template_id;callback=request['callback']
        action=request['action']
        command=dict(action='drink_wuxing',template_id=tid,guid=source.guid,count=batch,callback=callback)

        def plan(role,progress,command,now):
            if store.mono_clock()<store.state.gift_ready_at.get(tid,0):
                raise PurchaseError('悟性丹使用冷却')
            activate(source,store.wall_clock())
            updated=normalize(progress,role['career'])
            training=updated.setdefault('training',empty(now))
            amount=rule['amount']*batch
            balance=training['wuxing']+amount
            if balance>MAX_MONEY:raise PurchaseError('文心悟性余额超出范围')
            training['wuxing']=balance
            return dict(progress=updated,consumes=[dict(guid=source.guid,count=batch)],cooldown=rule['cooldown'],
                response=[wuxing_added(amount,balance),build_used(tid,batch,source.flags&1),build_result(action,0,tid,callback)])

        try:
            if (action!=3 or request['container']!=2 or not 1<=batch<=min(rule['batch_max'],source.count)
                    or request['target_type'] or any(request['target']) or request['reward']
                    or request['slots'] or request['amounts'] or source.subtype!=0):
                raise PurchaseError('悟性丹使用参数错误')
            if self.role['level']<rule['min_level'] or (rule['max_level'] and self.role['level']>rule['max_level']):
                raise PurchaseError('等级不足，无法使用悟性丹')
            with transaction_lock(store):
                store.assert_current_save()
                return self.execute('fusion',command,inner,plan)
        except (ValueError,OSError) as error:
            self.emit('cultivation_item_rejected',actor=self.mall.actor,template_id=tid,error=str(error))
            return [build_result(action,-120008,tid,callback)]
