"""Reviewed offline recovery of the78 previously unsupported career entries.

Original rows/conditions/coefficients are retained. Family scheduling, absent
Buff durations, family scheduling and airborne/status windows below are
explicit offline policy,not recovered original authoritative server behavior.
Named career pools retain their proved original wire9/10 aliases.
Only authenticated learned roots are C2S permissions;hidden children are not.
"""
from pathlib import Path
from functools import lru_cache
from collections import OrderedDict
from contextlib import contextmanager
import copy,hashlib,json,math,os,pickle,random,struct,time
try:
    from td_native_rs import clone_plain as _rs_clone_plain, hash_py_graph as _rs_hash_py_graph
except ImportError:
    _rs_clone_plain = None
    _rs_hash_py_graph = None
from skill_protocol import build_cast_visual_probe
from skill_support import build_cast_failure
from native_buff_protocol import build_buff_add,build_buff_remove
from native_career_action_read import now as action_now
from native_career_mechanic_state import copy_transient_state

HERE=Path(__file__).resolve().parent;POLICY='offline-career-entry-families-v1'
# Original MatchRes/native cache and DA3 consumer mapping,not guessed names.
RESOURCE_INDEX={'XP':4,'Mana':1,'Custom0':9,'LI':9,'Yin':9,'XiangQi':9,'JI':10,'Yang':10,'Custom1':10}
from native_named_resources import ALIASES as _ORIGINAL_NAMED_RESOURCE_ALIASES
RESOURCE_INDEX.update(_ORIGINAL_NAMED_RESOURCE_ALIASES)
RESOURCE_INDEX['Life']=0
COMBOS=frozenset((18103001,13101001,14101001,17102001,11001001,11008005,12107001,12112001,
    19101001,19107001,20001001,20005001,11112000,11115001,11118001,11141018,11141026,11150001,11150101,11160001,11160501))
CHANNELS=frozenset((18112101,13102101,13108001,13115001,12108001,12114001,19108001,19130001,11150401,11160401))
SUPPORT=frozenset((13110001,11001001,12102001,12105001,12111001,12117001,12119001,20011001,11151801,11160601,11161201,11161401,11161501,11170060))
# Explicit base variants:repeat presses do not automatically execute upgrades.
BASE={17101001:17101101,17110001:17110101,12104001:12104101,11009001:11009101,
    11012000:11012204,11151401:11151402,11160701:11160702,11160901:11160902,18114001:18115201}
CONTROL=frozenset((13102101,12105001,18103001,11160401))
FALLBACK_HOLD=.8;COMBO_WINDOW=3.0

@lru_cache(maxsize=1)
def resources():
    base=HERE/'static/combat';rows={};sources=[]
    for i in range(1,7):
        p=base/f'65b19ffb1e734b85860f414ad20e25c2_entry_conditions_batch{i}.json';raw=p.read_bytes();d=json.loads(raw)
        if not d['capture_complete']or not d['stable']:raise ValueError('Original entry condition capture incomplete')
        rows.update({r['id']:r for r in d['conditions']['rows']});sources.append((p.name,hashlib.sha256(raw).hexdigest()))
    p=base/'65b19ffb1e734b85860f414ad20e25c2_tiger_tail_conditions.json';raw=p.read_bytes();d=json.loads(raw)
    if not d['capture_complete']:raise ValueError('Original TigerTail dependency capture incomplete')
    rows.update({r['id']:r for r in d['conditions']['rows']});sources.append((p.name,hashlib.sha256(raw).hexdigest()))
    # Exact selected fusion gates and motion-root gates were captured after
    # the original327-row audit. These are immutable source observations.
    p=HERE/'static/learning/5aa04bf06ca9409c98864b9e1849ac20_joint_fusion_motion.json'
    raw=p.read_bytes();d=json.loads(raw)
    if not d['capture_complete']or not d['conditions']['stable']:raise ValueError('Original fusion/motion condition capture incomplete')
    rows.update({r['id']:r for r in d['conditions']['rows']});sources.append((p.name,hashlib.sha256(raw).hexdigest()))
    baseline=json.loads((base/'entry_roots_normal_baseline.json').read_bytes());entries={}
    for old in baseline['rows']:
        if old['baseline']['classification']!='unsupported_career_branch'or old['spell']==13400001:continue
        sid=old['spell'];row=rows[sid];xp=any(op['operation_name']=='cost'and args(op)==['EventSource','Add','XP','500']
            for f in row['functions']['CostExtraFunc'].get('frames',[])for op in f['operations'])
        mode='xp_sequence'if xp else('chain'if row.get('cdLength',0)>0 else'combo')if sid in COMBOS else'channel'if sid in CHANNELS else'support'if sid in SUPPORT else'variant'
        entries[sid]=dict(career=old['career'],name=old['name'],mode=mode,xp=xp)
    if len(entries)!=78:raise ValueError('Exact78-entry recovery scope')
    return dict(entries=entries,rows=rows,sources=sources)

def args(cell):return [a['value']for a in cell['arguments']]
def exceeds_selection_height(selection,position,target_position):
    return 'heightMax' in selection and abs(target_position[2]-position[2])>selection['heightMax']
def signed(v):return struct.unpack('<i',struct.pack('<I',v))[0]
def fields(row):
    w=row['words'];f=lambda i:struct.unpack('<f',struct.pack('<I',w[i]))[0]
    return dict(type=signed(w[24]),flat=signed(w[25]),factor=f(26),param=f(27),gongli=f(28))
def damaging(row):
    f=fields(row);return f['type']>0 and any(f[k]>0 for k in('flat','factor','gongli'))
def healing(row):
    f=fields(row);return f['type']>0 and(f['flat']<0 or f['factor']<0)
def duration(row):
    # CastLength is original milliseconds. Missing animation timing is an
    # explicit800ms action hold,never called an original animation or GCD.
    delay=max(0,struct.unpack('<f',struct.pack('<I',row['words'][23]))[0])if(row['words'][21]==2 or row.get('common_source')and row['words'][21]==1)else 0
    return min(30,max(FALLBACK_HOLD,delay/1000+FALLBACK_HOLD)),min(20000,delay)

class EntrySkills:
    def __init__(self,actor,profile,clock=time.monotonic,emit=lambda *a,**k:None):
        self.actor=actor;self.profile=profile;self.clock=clock;self.emit=emit
        self._battle_sync_state=None
        self._battle_rest_state=None
        self._dafa_repeat_at=0.
        self._yuntai_repeat_at=0.
        self._row_profile_revision=0;self._row_projection_scopes=[]
        self._refresh_resources()
        self.authority=None;self.effect=None;self.state=None;self.scope=None;self.serial=0x45530000
        self._town_panel_bonus={}
        self.pending=None;self.issued={};self.seen=OrderedDict();self.generation=0;self.last_result={};self.interruption_serial=0;self.cancellation_serial=0
        self.cosmetic_rng=random.Random()
        self.league_player_projection=None
    def _refresh_resources(self):
        original=resources();self.data=dict(original,entries=dict(original['entries']));self.rows=dict(original['rows'])
        from native_basic_attacks import entry_resources as basic_resources
        basic=basic_resources(self.profile)
        self.rows.update(basic['rows']);self.data['entries'].update(basic['entries'])
        from native_entry_buff_drivers import rows as treatment_rows
        self.rows.update(treatment_rows(self.profile,self.rows[12106001]))
        from native_fusion import fusion_entry_resources
        fusion=fusion_entry_resources(self.profile)
        functions=('CostExtraFunc','NeedsCostExtraFunc','NeedsStatusFunc','SelectPositionFunc','OnLearnFunc','PreCastFunc','LogicFunc','ShowInDynamicFunc')
        for sid,row in fusion['rows'].items():
            if sid in self.rows:
                out=copy.deepcopy(self.rows[sid])
                for key in('words','selection','costMP','cdLength','behaviorID','subSkills'):out[key]=copy.deepcopy(row.get(key,out.get(key)))
            else:
                out=copy.deepcopy(row)
                if 'functions'not in out:
                    # Explicit offline omitted gates,not false evidence of an
                    # original null callback. Fusion material retains this gap.
                    out['functions']={name:dict(null=False,frames=[],offline_omitted_unknown=True)for name in functions}
            self.rows[sid]=out
        self.data['entries'].update(fusion['entries']);self.data['rows']=self.rows
        self.common=None;self.common_entries=frozenset()
        try:
            import native_common_skills
        except ImportError:pass
        else:
            if hasattr(native_common_skills,'common_entry_resources'):
                common=native_common_skills.common_entry_resources(self.profile)
                self.rows.update(copy.deepcopy(common.get('rows',{})))
                self.data['entries'].update(copy.deepcopy(common.get('entries',{})))
                self.common=native_common_skills;self.common_entries=frozenset(common.get('entries',{}))
        from native_bianfu_entry import attach as attach_bianfu
        attach_bianfu(self)
        from native_shenbing_entry import attach_active
        attach_active(self)
        from native_equipment_effects import entry_resources as equipment_resources
        equipment=equipment_resources(self.profile)
        self.rows.update(equipment['rows']);self.data['entries'].update(equipment['entries'])
        from literal_skill_books import entry_resources as literal_book_resources
        books=literal_book_resources(self.profile)
        self.rows.update(books['rows']);self.data['entries'].update(books['entries'])
        from fashion_weather_skills import entry_resources as weather_resources
        weather=weather_resources(self.profile)
        self.rows.update(weather['rows']);self.data['entries'].update(weather['entries'])
        from native_career_entry_resources import entry_resources as description_resources
        description=description_resources(self.profile,self.rows,self.data['entries'])
        self.rows.update(description['rows']);self.data['entries'].update(description['entries'])
        if self.profile['id']==5:
            from native_wudu_feique_ground import attach as attach_feique
            attach_feique(self)
        if self.profile['id']==10:
            from native_conglong_description_source import attach_xuan_stab
            attach_xuan_stab(self)
        from native_zhenwu_shouzhong_swords import entry_rows as shouzhong_sword_rows
        self.rows.update(shouzhong_sword_rows(self.profile))
        from native_zhenwu_visual_resources import attach as attach_zhenwu_visuals
        attach_zhenwu_visuals(self)
        self.description_dedicated=frozenset(description['dedicated'])
        self.entries=frozenset(s for s,r in self.data['entries'].items()if r['career']==self.profile['id'])
    def handles(self,spell):
        if spell not in self.entries:return False
        if spell==1114001:
            from fashion_shuangfei import receiving
            if receiving(self):return True
        if self.data['entries'][spell].get('mount_replacement'):
            return self.common.mount_replacement_allowed(self,self.state)
        if(spell in self.profile.get('skills',())or self.data['entries'][spell].get('intrinsic')is True
            or self.data['entries'][spell].get('literal_book')is True and spell in self.profile.get('_literal_book_skills',())):return True
        if self.data['entries'][spell].get('literal_temporary_sources'):
            from fashion_temporary_skills import grants
            return spell in grants(self,self.state)
        return False
    def _profile_row_key(self):
        if os.environ.get('TD_DEFERRED_SAVE') == '1':
            ref = self.__dict__.get('_row_profile_ref')
            if ref is not self.profile:
                self._row_profile_ref = self.profile
                self._row_profile_revision += 1
            return (id(self.profile), self._row_profile_revision)
        if _rs_hash_py_graph is not None:
            return _rs_hash_py_graph(self.profile)
        return pickle.dumps(self.profile,protocol=5)
    def row(self,sid):
        # Never overwrite scope[1] on _row_projection_scopes (shared with
        # native_career_phase_sources.profile_key which expects pickled bytes).
        scope=self._row_projection_scopes[-1]if self._row_projection_scopes else None
        if scope is None:
            profile_key=self._profile_row_key()
        else:
            fast=self.__dict__.get('_row_fast_scope_cache')
            if fast is not None and fast[0] is scope and fast[1]==self._row_profile_revision:
                profile_key=fast[2]
            else:
                profile_key=self._profile_row_key()
                self._row_fast_scope_cache=(scope,self._row_profile_revision,profile_key)
        return self._project_row(sid,profile_key)
    def _project_row(self,sid,profile_key):
        cached=self.__dict__.get('_projected_row_cache')
        if cached is None or cached[0]!=profile_key:
            cached=(profile_key,OrderedDict());self._projected_row_cache=cached
        rows=cached[1];source=self.rows[sid]
        saved=rows.get(sid)
        if saved is not None and (saved[0] is source if os.environ.get('TD_DEFERRED_SAVE') == '1' else saved[0]==source):
            rows.move_to_end(sid)
            if _rs_clone_plain is not None:
                return _rs_clone_plain(saved[1])
            return pickle.loads(saved[1])
        source_snapshot=source if os.environ.get('TD_DEFERRED_SAVE') == '1' else (_rs_clone_plain(source) if _rs_clone_plain is not None else copy.deepcopy(source))
        out=_rs_clone_plain(source) if _rs_clone_plain is not None else copy.deepcopy(source_snapshot)
        current=next((r for r in self.profile['resources']['rows']if r['id']==sid),None)
        if current:
            for key in('words','selection','costMP','cdLength','behaviorID'):
                val=current.get(key,out.get(key))
                out[key]=_rs_clone_plain(val) if _rs_clone_plain is not None else copy.deepcopy(val)
        from native_knack_semantics import runtime_row_overlay
        from native_shenbing_entry import row_overlay
        out=row_overlay(self.profile,runtime_row_overlay(self.profile,out,current))
        from native_equipment_effects import row_overlay as equipment_overlay
        out=equipment_overlay(self.profile,out)
        from native_zhenpai_combat import row_overlay as town_overlay
        out=town_overlay(out)
        from native_career_description_overrides import project_effective_row
        if sid==18108001 and self.profile['id']==0 and self.profile.get('_description_semantics_enabled') is True:
            from native_player_combat_heguang import CAST_HEIGHT_CM
            out['selection']['heightMax']=CAST_HEIGHT_CM
        out=project_effective_row(self.profile,out)
        if sid==17104001 and self.data['entries'].get(sid,{}).get('feique_ground'):
            form=self._project_row(17104404,profile_key)
            out.update(cdLength=form['cdLength'],costMP=form['costMP'])
        if _rs_clone_plain is not None:
            rows[sid]=(source_snapshot,_rs_clone_plain(out));rows.move_to_end(sid)
        else:
            rows[sid]=(source_snapshot,pickle.dumps(out,protocol=5));rows.move_to_end(sid)
        if len(rows)>128:rows.popitem(last=False)
        return out
    def stage_row(self,root,sid):
        if root==sid==1114001:
            from fashion_shuangfei import receiving
            if receiving(self):return self.row(sid)
        from native_zhenpai_recast import main as town_main
        town_root=town_main(self,root)
        from native_career_enhancements import enhance_entry_leaf
        if (self.data['entries'][root].get('literal_book')or self.data['entries'][root].get('mount_replacement')or
            town_root or (root in self.common_entries or self.data['entries'].get(root,{}).get('town_recast'))
            and self.data['entries'][root].get('intrinsic')is True and self.handles(root)):
            # Temporary/replacement rows retain their own fields after the
            # paid cast consumes the source; this projection grants no entry.
            row=self.row(sid)
        else:
            from native_basic_attack_damage import project as project_basic_damage
            row=enhance_entry_leaf(self.profile,root,project_basic_damage(self.profile,root,self.row(sid)))
        selection=row['selection']
        if selection is None:
            if self.profile.get('branches',{}).get(root)!=sid:
                raise ValueError('Original staged skill selection is missing outside its learned branch')
            selection=row['selection']=copy.deepcopy(self.row(root)['selection'])
        entry=self.row(root)['selection']
        rootmax=entry.get('distanceMax')or entry.get('range')or 0
        childmax=selection.get('distanceMax')or selection.get('range')or 0
        if rootmax>0:
            if root in (16101001,15301001) and sid!=root and childmax>rootmax and os.environ.get('TD_FAST_MOVEMENT')=='1':
                # 天峰五云剑 / 云龙五现续式原表射程大于起手 300cm（500cm / 1300cm）；
                # 实时模式下保留续式射程并给足 600cm 容差，避免位移后中段断连报超出射程。
                selection['distanceMax']=max(childmax,600)
            else:
                selection['distanceMax']=min(rootmax,childmax)if childmax>0 else rootmax
            selection['distanceMin']=max(entry.get('distanceMin',0),selection.get('distanceMin',0))
        return row
    def range_reason(self,root,row,context):
        if not context.get('target')or healing(row):return None
        target_effect=root in(CONTROL|{19290001,20009001,17112001})or any(
            op['operation_name']=='AddBuff'and len(args(op))>1 and args(op)[1]=='EventTarget'
            for frame in row['functions']['LogicFunc'].get('frames',[])for op in frame['operations'])
        if not target_effect:return None
        s=row['selection'];maximum=s.get('distanceMax')or s.get('range')or 0
        if maximum>0 and os.environ.get('TD_FAST_MOVEMENT')=='1':
            maximum=maximum+(120 if maximum>=400 else 45)
        if maximum>0 and not s.get('distanceMin',0)<=context['distance']<=maximum:return 'target_out_of_range'
        if 'heightMax' in s and exceeds_selection_height(s,context['position'],context['target_position']):
            return 'target_out_of_height'
        return None
    def bind_power_effect(self,effect):
        if getattr(effect,'actor_id',None)!=self.actor:raise ValueError('EntrySkills effect owner')
        self.effect=effect
    def bind_authority(self,callback):self.authority=callback
    def update_profile(self,p):
        from native_zhenpai_combat import profile_changed as town_profile_changed
        self._career_cleanup=getattr(self,'_career_cleanup',[])+town_profile_changed(self,p)
        from native_career_mechanic_state import profile_fingerprint
        if profile_fingerprint(self.profile)!=profile_fingerprint(p):
            bound=getattr(self,'_career_cast_owner',None)or getattr(self,'_career_tick_owner',None)
            image=getattr(getattr(bound,'c',None),'career_image_owner',None)
            if image is not None:
                from native_career_image_profile import after_profile_store
                after_profile_store(self,p,committed_store=image.owner.store.state)
        else:
            from native_career_image_profile import rebind_identical
            rebind_identical(self,p)
        from native_career_lifecycle import profile_changed as revoke_career_profile
        self._career_cleanup=getattr(self,'_career_cleanup',[])+revoke_career_profile(self,p)
        from fashion_wear_skills import profile_changed as fashion_profile_changed
        self._career_cleanup+=fashion_profile_changed(self,p)
        if(p['id']!=self.profile['id']or p.get('_fusion',{}).get('effective_serial')!=self.profile.get('_fusion',{}).get('effective_serial')
            or tuple(p.get('_knack_deco_groups',()))!=tuple(self.profile.get('_knack_deco_groups',()))
            or p.get('_shenbing_active')!=self.profile.get('_shenbing_active')
            or p.get('_equipment_town')!=self.profile.get('_equipment_town')
            or tuple(p.get('deco_ids',()))!=tuple(self.profile.get('deco_ids',()))):
            self.cancel('career_fusion_or_enhancement_changed')
            from native_bianfu_entry import clear as clear_bianfu
            self._bianfu_cleanup=getattr(self,'_bianfu_cleanup',[])+clear_bianfu(self,'knack_changed')
        self._row_profile_revision+=1
        self._town_panel_bonus={}
        self.profile=p;self._refresh_resources()
    def fresh_state(self,scope):
        from native_career_wudu_tracking import mirror_entry
        if self.scope==scope and self.state is not None:
            return mirror_entry(self,scope,copy_transient_state(self.state))
        state=dict(buffs={},virtual={},combos={},air_until=0.,version=0,status={},windows={})
        if self.profile.get('_description_semantics_enabled')is True and scope[3]==0:
            from native_career_public_combat import initial,NS
            state['status'][NS]=initial(scope)
        from native_career_lifecycle import fresh_namespace
        retained=fresh_namespace(self,scope)
        if retained:state['career_semantics']=retained
        return mirror_entry(self,scope,state)
    def cancel(self,reason='cancelled',*,packets=None,next_spell=None):
        if getattr(self,'_feique_ground',None) is not None:
            from native_wudu_feique_ground import cancel as cancel_ground
            cancel_ground(self)
        continuation=getattr(self,'_player_heguang_continuation',None)
        if continuation is not None:
            relations,token=continuation
            with relations.registry.lock:relations.heguang_continuations.pop(token,None)
            del self._player_heguang_continuation
        self.cancellation_serial+=1
        if reason not in('new_entry','other_accepted_cast'):self.interruption_serial+=1
        if self.pending:
            if self.pending['plan'].get('_current_taibai_feiyan_timing'):
                from native_taibai_current_source import interrupt_feiyan_visual
                stopped=interrupt_feiyan_visual(self,reason)
                if stopped is not None:
                    if packets is None:self._career_cleanup=getattr(self,'_career_cleanup',[])+[stopped]
                    else:packets.append(stopped)
            if self.pending['plan'].get('_shendao_channel_bar'):
                from native_shendao_description_source import interrupt_channel_bar
                stopped=interrupt_channel_bar(self,reason,next_spell=next_spell)
                if stopped is not None:
                    if packets is None:self._career_cleanup=getattr(self,'_career_cleanup',[])+[stopped]
                    else:packets.append(stopped)
            self.emit('entry_sequence_cancelled',actor=self.actor,reason=reason,policy=POLICY)
        self.pending=None
        for row in self.issued.values():
            if row['valid']:row['cancel_reason']=reason
            row['valid']=False
        if reason!='new_entry':
            from native_basic_attacks import interrupt
            interrupt(self.state)
    def reset(self):
        self._dafa_repeat_at=0.
        self._yuntai_repeat_at=0.
        from battle_state_protocol import sync_owned_combat
        self._career_cleanup=getattr(self,'_career_cleanup',[])+sync_owned_combat(self,False,{})
        from fashion_weather_skills import cleanup as cleanup_weather
        self._career_cleanup=getattr(self,'_career_cleanup',[])+cleanup_weather(self)
        from fashion_temporary_skills import changes as temporary_changes
        self._career_cleanup=getattr(self,'_career_cleanup',[])+temporary_changes(self,self.state,None)
        from native_career_lifecycle import revoke as revoke_career
        self._career_cleanup=getattr(self,'_career_cleanup',[])+revoke_career(self,'scene_reset')
        from native_bianfu_entry import clear as clear_bianfu
        self._bianfu_cleanup=getattr(self,'_bianfu_cleanup',[])+clear_bianfu(self)
        from native_career_target_motion_bridge import cancel as cancel_target_motion
        self._career_cleanup=getattr(self,'_career_cleanup',[])+list(cancel_target_motion(self))
        self.cancel('scene_reset');self.state=None;self.scope=None
        self._town_panel_bonus={}
        self._remote_image_pending=None;self._remote_image_retry=None
        self._remote_image_queue=()
        self._career_motion_bridge=None
        self._career_phase_retries={}
        self._career_puppet_requests={}
        self._career_sister_requests={}
        # Native request flows may restart on scene/role entry. Only the old
        # scene's replay cache is discarded; cancel still revokes its tokens.
        self.seen.clear()
    def clear(self):
        from native_mount_flight import before_clear as end_mount_flight
        packets=end_mount_flight(self)
        if self.state:
            for target,rows in self.state['buffs'].items():
                packets.extend(build_buff_remove(int(target),r['id'],r['serial'])for r in rows.values()if r.get('native'))
        self.reset();packets.extend(getattr(self,'_bianfu_cleanup',[]));self._bianfu_cleanup=[]
        packets.extend(getattr(self,'_career_cleanup',[]));self._career_cleanup=[]
        return list(dict.fromkeys(packets))
    def controlled(self,actor,*,context=None,include_npc_suppression=True):
        from native_career_event_read import get,values
        view=get(self,context or{});state,now,scope=values(self,context or{})
        owner=getattr(self,'_dungeon_control_owner',None)
        document=getattr(owner,'document_control',None)
        if view is not None:
            if view.window.document_controlled(actor,now):return True
        elif actor==self.actor and document is not None and document.active()and now<document.stagger_until:return True
        from native_career_effects import controlled as career_controlled
        if career_controlled(self,actor,context=context,include_npc_suppression=include_npc_suppression):return True
        from native_bianfu_local_bridge import controlled as bianfu_controlled
        if bianfu_controlled(self,actor,context=context):return True
        return bool(state and state['status'].get('control_actor')==actor and now<state['status'].get('control_until',0))
    def modify_combatant(self,combatant,*,context=None):
        from native_career_event_read import values
        state,now,scope=values(self,context or{})
        from native_career_effects import modify_combatant as career_modify
        combatant=career_modify(self,combatant,context=context)
        from native_player_combat_tangmen_bind import project as tangmen_bind_project
        combatant=tangmen_bind_project(self,combatant,context=context)
        from native_player_combat_wudu import project as wudu_soul_project
        combatant=wudu_soul_project(self,combatant,context=context)
        from native_zhenpai_combat import project as town_project
        combatant=town_project(self,combatant,context=context)
        from native_shenbing_dabei import project as dabei_project
        combatant=dabei_project(self,combatant,context=context)
        if combatant.actor_id==self.actor and self.profile.get('_manor_imprint_resonances'):
            from family_manor_imprints import project_combatant
            combatant=project_combatant(self.profile,combatant)
        if combatant.actor_id==self.actor and self.league_player_projection is not None:
            combatant=self.league_player_projection(combatant)
        if combatant.actor_id==self.actor:
            xinfa_combat=getattr(self,'xinfa_combat',None)
            if xinfa_combat is not None:combatant=xinfa_combat.project_combatant(combatant)
        if not state or combatant.actor_id!=self.actor:return combatant
        from dataclasses import replace
        status=state['status'];stats=combatant.stats
        if now<status.get('evade_until',0):stats=replace(stats,evasion_rate=stats.evasion_rate+8)
        if now<status.get('decoy_until',0):stats=replace(stats,block_rate=stats.block_rate+1,block_absorb=max(stats.block_absorb,.9))
        if now<status.get('offense_until',0):
            stats=replace(stats,external_attack=tuple(v*1.2 for v in stats.external_attack),internal_attack=tuple(v*1.2 for v in stats.internal_attack),
                typed_attack={k:v*1.2 for k,v in stats.typed_attack.items()})
        if now<status.get('ward_until',0):stats=replace(stats,dingli_absorb=max(stats.dingli_absorb,.2))
        from native_taibai_current_source import feiyan_block_rate,feiyan_protected
        if feiyan_protected(self.profile,state,scope,now):
            stats=replace(stats,block_rate=feiyan_block_rate(stats.block_rate))
        return replace(combatant,stats=stats)
    def _buff(self,state,target,buff,now):return state['buffs'].get(str(target),{}).get(str(buff),{}).get('until',0)>now
    def members(self,state,target,kind,value,now):
        active=[r for r in state['buffs'].get(str(target),{}).values()if r['until']>now]
        if kind=='ID':return any(r['id']==int(value)for r in active)
        if kind in('Category1','Category2','Category3','Category4'):
            index=int(kind[-1])-1
            return any(len(r.get('categories',[]))>index and r['categories'][index]==int(value)
                for r in active if r.get('definition_captured',r.get('native',False)))
        # Owned offline category windows are not native Buff definitions and
        # never create a made-up161 icon or change a template's categories.
        if kind=='Category'and state.get('windows',{}).get(f'{target}:category:{int(value)}',0)>now:return True
        key='group'if kind=='Group'else'category'
        return any((int(value)in r.get('effective_categories',r.get('categories',[]))if key=='category'else r[key]==int(value))for r in active)
    def condition(self,cells,state,context):
        stack=[];now=action_now(self);source=self.actor;target=context.get('target')or source
        cmp={'<':lambda a,b:a<b,'>':lambda a,b:a>b,'=':lambda a,b:a==b,'>=':lambda a,b:a>=b,'<=':lambda a,b:a<=b,'!=':lambda a,b:a!=b}
        for cell in cells:
            name=cell['operation_name'];v=args(cell)
            if name in('And','Or'):
                if len(stack)<2:raise ValueError('Original condition Boolean stack')
                b=stack.pop();a=stack.pop();stack.append(a and b if name=='And'else a or b);continue
            if name=='Not':
                if not stack:raise ValueError('Original condition Not stack')
                stack[-1]=not stack[-1];continue
            if name=='None':value=True
            elif name in ('CanJoinMultiInteract','IsMultiInteractSlotEmpty') and 'multi_interact_slots' in context:
                if name=='CanJoinMultiInteract':
                    value=v[:2]==['EventSource','EventTarget'] and int(v[2])==context['multi_interact_destination']
                else:value=v[0]=='EventTarget' and not context['multi_interact_slots'][int(v[1])]
            elif name=='IsInMultiInteract' and 'multi_interact_slots' in context and v==['EventTarget']:
                value=target in context['multi_interact_slots'][1:]
            elif name=='MatchBuffLayerSum' and v==['402016','>','40'] and 'star_stack_layers'in context:
                # 原402016最多40层。加入必须允许0层，并在达到原上限时停止。
                value=cmp[v[1]](int(v[2]),context['star_stack_layers'])
            elif name=='IsPetSkillActive' and v[0]=='EventSource' and 'active_fishing_pet_types' in context:
                value=int(v[1]) in context['active_fishing_pet_types']
            elif name=='IsHaveBuff':
                from native_entry_conditions import evaluate,OFFLINE_WINDOW_POLICY
                checked=source if v[0]=='EventSource'else target
                virtual=(len(v)==10 and v[1]=='Category'and checked==source
                    and state.get('windows',{}).get(f'{checked}:category:{int(v[2])}',0)>now
                    and v[3:7]==['Stack','1','Source','All']and v[7:]==['>=','0','True'])
                if context.get('shuangfei_air_recovery') is True and v==['EventSource','ID','1004','Stack','1','Source','All','>=','0','True']:
                    value=True
                elif virtual:
                    # An existing owned offline category lease, not a native
                    # Buff instance or a fabricated stack/source record.
                    value=True
                else:
                    from native_dungeon_heart_sword_cangwu import condition_state as heart_condition_state
                    checked_state=heart_condition_state(self,state,checked,now)
                    result=evaluate(cell,checked_state,dict(context,target=target),event_source=source,
                                    now=now,remaining_ms_policy=OFFLINE_WINDOW_POLICY)
                    if result['value']is None:
                        try:
                            own=state.get('buffs',{}).get(str(source),{})
                            self.emit('entry_condition_unavailable',actor=self.actor,selector=v[1],literal=v[2],
                                diagnostics=result.get('diagnostics',()),
                                active_buffs=[dict(key=str(key),id=row.get('id'),group=row.get('group'),
                                    until=row.get('until'),layers=row.get('layers'),source=row.get('source'),
                                    native=row.get('native'),definition_captured=row.get('definition_captured'),
                                    group_verified=row.get('group_verified'),
                                    categories_complete=row.get('categories_complete'),
                                    extra_categories_captured=row.get('extra_categories_captured'))
                                    for key,row in list(own.items())[:64] if isinstance(row,dict)])
                        except (AttributeError,TypeError,ValueError):pass
                        raise ValueError('Unimplemented original condition IsHaveBuff data unavailable')
                    value=result['value']
            elif name=='MatchRes':
                atom=v[1]
                if v[0]=='EventSource'or v[0]=='EventTarget'and target==source:
                    current,maximum=self.resource(state,context,atom)
                elif v[0]=='EventTarget':
                    if not context.get('target_powers'):raise ValueError('Original target resource snapshot unavailable')
                    if atom not in RESOURCE_INDEX or RESOURCE_INDEX[atom]not in context['target_powers']:
                        raise ValueError('Unimplemented original condition target resource '+atom+' unavailable')
                    current,maximum=self.resource(dict(virtual={}),dict(powers=context['target_powers']),atom)
                else:raise ValueError('Original resource subject unavailable')
                threshold=float(v[3])*(maximum/100 if v[4]=='Percent'else 1)
                value=cmp[v[2]](current,threshold)
            elif name=='CompareHeight':
                measured=context.get('native_height')
                if measured is None:
                    if os.environ.get('TD_FAST_MOVEMENT')=='1':
                        air=context.get('original_native_is_air')
                        if air is False:
                            measured=0
                        elif now<state['air_until'] or (air is True and v[1] in ('<','<=')):
                            measured=500
                        else:
                            measured=0
                    else:
                        measured=500 if now<state['air_until']else 0
                if type(measured)not in(int,float)or not math.isfinite(measured)or measured<0:raise ValueError('Invalid owned native height proof')
                value=cmp[v[1]](measured,float(v[2]))
            elif name=='CompareDistance':value=cmp[v[2]](context.get('distance',0),float(v[3]))
            elif name=='MatchTargetCount':value=cmp[v[0]](int(bool(context.get('target'))and(v[2]=='MatchAll'or context.get('target_is_player',False))),float(v[1]))
            elif name=='IsHaveSkillDeco':value=int(v[2])in(set(self.profile.get('_knack_deco_groups',()))|set(self.profile.get('deco_ids',())))
            elif name=='IsPlayer':value=context.get('source_is_player',True) if v[0]=='EventSource' else context.get('target_is_player',False)
            elif name=='CanUseTiankongHe'and self.data['entries'].get(context.get('literal_book_root'),{}).get('weather_skill'):
                from fashion_weather_skills import can_use as can_use_weather
                value=can_use_weather(self,state,context)
            elif name=='CheckSignInDay':
                from fashion_moon_rest import ROOT as MOON_REST
                if context.get('literal_book_root')!=MOON_REST or v[0]!='EventSource':
                    raise ValueError('Original moon rest sign-in condition changed')
                value=int(v[1])<=context['moon_rest_sign_in_total']<=int(v[2])
            elif context.get('literal_book_root')and name in('IsGender','IsCareer','IsFashionEquip','IsInMap','IsActorLearnSpell','CheckBoundingCylinder','RandomResultGen','RandomResultInRange'):
                from literal_skill_books import condition as literal_book_condition
                value=literal_book_condition(self,name,v,context)
            elif name=='IsCareer':value=int(v[-1])==self.profile['id']if v[0]=='EventSource'else context.get('target_career')==int(v[-1])
            elif name=='IsInMap':
                if v[0]!='EventSource':raise ValueError('Original target map snapshot unavailable')
                value=int(context['scope'][1])in{int(map_id)for map_id in v[1:]if int(map_id)!=0}
            elif name=='IsNPCType':
                value=v[0]=='EventTarget'and(v[-1]=='Boss'and context.get('target_is_boss',False))
                if v==['EventTarget','DoubleInteract']:value=context.get('original_owned_double_interact',False)
            elif context.get('carp_summon_interaction') and (name,v) in (('IsAllowSummonInteract',[]),('IsSummon',['EventSource'])):
                value=True
            elif name=='IsSummon'and context.get('owned_duet_target') and v==['EventSource']:
                value=context.get('original_owned_double_interact',False)
            elif name=='IsIdle' and v==['EventTarget'] and target!=source:
                value=context.get('owned_duet_target',{}).get('original_paired_flight_idle')
                if type(value) is not bool:raise ValueError('Original target idle state unavailable')
            elif name=='CanMoveLink' and v==['EventSource','EventTarget'] and context.get('literal_book_root')==1200015:
                other=context.get('owned_duet_target',{})
                value=context.get('native_move_link_free') is True and other.get('native_move_link_free') is True
            elif name=='IsAir':
                from native_air_fact import predicate as original_air
                value=original_air(context,v[0],self.actor)
                if value is None:
                    # Explicit legacy offline lease only when the original
                    # sample is unknown. A known native False always wins.
                    measured=context.get('native_height')
                    value=(measured>60)if state.get('status',{}).get('owned_air_geometry')and measured is not None else action_now(self)<state.get('air_until',0)
            elif name=='IsInStatus':
                if v[1]=='StatusBattle':
                    value=bool(context['owned_duet_target']['battle'] if v[0]=='EventTarget'and context.get('owned_duet_target')
                               else context.get('battle'))
                elif v[1]in('StatusBind','StatusInteraction','StatusHoldingHand','StatusTemporaryLeave')and v[0]=='EventSource':
                    from literal_skill_books import in_status as in_cosmetic_status
                    value=in_cosmetic_status(self,state,v[1])
                elif v[1]=='StatusWater':
                    if v[0]=='EventTarget'and target not in(None,self.actor):raise ValueError('Original target water status unavailable')
                    water=context.get('native_status',{}).get('water',{})
                    if water.get('known')is not True:raise ValueError('Fresh original water status unavailable')
                    value=water['value']
                else:value=False
            elif name in('IsWearingEquip','IsWearingCertainEquip'):
                equipment=context.get('equipment')
                if equipment is None:raise ValueError('Original equipment prerequisite snapshot unavailable')
                if v[0] in ('Head','SurfaceHead') and context.get('owned_duet_target'):
                    from fashion_sword_duet import equipped as sword_equipped
                    value=sword_equipped(name,v,context)
                else:
                    if v[-1]!='EventSource':raise ValueError('Target equipment snapshot unavailable')
                    value=(int(v[2])in equipment.get('categories',{}).get(v[0],()))if name=='IsWearingCertainEquip'and v[1]=='Category'else v[0]in equipment.get('kinds',())
            elif name=='IsHaveLabel':
                value=state.get('windows',{}).get(f'{target}:label:{v[2]}',0)>now
                if (self.profile['id']==0 and context.get('root')==18114001
                    and context.get('target_is_player')is not True and v==['EventSource','EventTarget','1']):
                    if 'shared_airborne_until'in context:value=now<context['shared_airborne_until']
                    if not value:
                        from native_zhenwu_mechanics import wuji_qisha_active
                        own=state.get('career_semantics',{}).get('0',{})
                        lease=own.get('statuses',{}).get(f'wuji_eligible:{target}')
                        value=wuji_qisha_active(lease,target,context.get('target_generation'),now)
            else:raise ValueError('Unimplemented original condition '+name)
            stack.append(bool(value))
        if not cells:return True
        if len(stack)!=1:raise ValueError('Original condition must have one result')
        return stack[0]
    def resource(self,state,context,atom):
        if atom in RESOURCE_INDEX:
            index=RESOURCE_INDEX[atom];pair=context['powers'].get(index)
            if not pair or len(pair)!=2:raise ValueError('Missing owned resource '+atom)
            if any(type(v)is not int for v in pair)or not 0<=pair[0]<=pair[1]<=0x7fffffff:raise ValueError('Invalid owned resource '+atom)
            return pair
        if atom in state['virtual']:return state['virtual'][atom],100
        raise ValueError('Unknown original resource atom '+atom)
    def check(self,row,state,context):
        for name in('NeedsCostExtraFunc','NeedsStatusFunc'):
            for frame in row['functions'][name].get('frames',[]):
                if self.condition(frame['conditions'],state,context)and any(o['operation_name']=='BlockEvent'for o in frame['operations']):raise ValueError('original_'+name+'_blocked')
    def add_buff(self,state,target,buff,milliseconds,packets,*,group=None,category=0,lifetime=None,layers=1,source=None,at=None,literal_book=False,native_statuses=()):
        source=self.actor if source is None else source
        original_lifetime=milliseconds
        if lifetime not in(None,'scene','cosmetic-scene'):raise ValueError('Unknown offline Buff lifetime policy')
        milliseconds=0 if lifetime=='cosmetic-scene'else 86400000 if lifetime=='scene'else max(1,min(86400000,int(milliseconds)if milliseconds>0 else 5000))
        from native_career_enhancements import buff_material
        from native_mount_status import FASHION_RIDE, MOUNT_GALLOP, reconcile_fashion_ride, source_status_parameters
        from native_zhenpai_combat import blocks_buff,replace_rank
        material=buff_material(buff)
        definition=material['definition']or{}
        from native_dungeon_heart_sword_fire import blocks_buff as heart_sword_blocks_buff
        if heart_sword_blocks_buff(self,target,buff,definition,source,action_now(self)if at is None else at):return
        from native_zhenwu_visual_resources import (PURSUIT_ARMOR,SHANGSHAN_COUNTER_ARMOR,
            active_shangshan_guard,counter_attacker_buff,pursuit_attacker_buff)
        if target==self.actor and source!=target and definition.get('categories',(0,))[0] in (1,4,5):
            now=action_now(self)if at is None else at
            if (active_shangshan_guard(self,state,self.scope,now)
                or counter_attacker_buff(self,state,SHANGSHAN_COUNTER_ARMOR,self.scope,now)
                or pursuit_attacker_buff(self,state,PURSUIT_ARMOR,self.scope,now)):
                return
        if blocks_buff(self,state,target,definition,source,action_now(self)if at is None else at):return
        from native_shenbing_dabei import blocks_buff as dabei_blocks_buff
        if dabei_blocks_buff(self,state,target,definition,source,action_now(self)if at is None else at):return
        from literal_skill_books import before_add_buff
        if before_add_buff(self,state,target,buff,packets):return
        own = state['buffs'].get(str(target), {})
        if target==self.actor and (FASHION_RIDE in state['status'] or str(MOUNT_GALLOP) in own):
            controlled=35 in definition.get('all_categories',definition.get('categories',()))
            flight=own.get('402045')
            flying=buff==402045 or bool(flight and flight['until']>action_now(self))
            dismount=buff==1012 or controlled and not flying
            stop_gallop=controlled or material['actual_group']==3100 or flying
            reconcile_fashion_ride(self,state,packets,dismount=dismount,stop_gallop=stop_gallop)
        statuses=native_statuses or definition.get('native_status_parameters') or source_status_parameters(buff,definition)
        if literal_book and not statuses:
            from literal_skill_books import status_parameters as cosmetic_status_parameters
            statuses=cosmetic_status_parameters(buff,definition)
        if target==self.actor:replace_rank(self,state,buff,packets)
        old=state['buffs'].setdefault(str(target),{}).get(str(buff))
        if old and old.get('native'):packets.append(build_buff_remove(target,buff,old['serial']))
        self.serial=(self.serial+1)&0xffffffff
        row=dict(id=buff,group=definition.get('group',buff if group is None else group),category=category,
            categories=definition.get('categories',[category]),serial=self.serial,until=float('inf')if lifetime in('scene','cosmetic-scene')else(action_now(self)if at is None else at)+milliseconds/1000,native=bool(definition)and definition.get('param',0)==0,
            original_lifetime_literal=original_lifetime,lifetime_policy='offline-scene-until-clear'if lifetime in('scene','cosmetic-scene')else'offline-literal-ms-or-default5000')
        row['effective_categories']=list(definition.get('all_categories',row['categories']))
        row['extra_categories_captured']=definition.get('extra_categories_captured',False)
        row['definition_captured']=bool(definition)
        if not definition:
            # Definition-less rows are offline markers. Their local identity
            # is the complete available group/category view; never expose an
            # unknown native group/category merely because the marker lacked
            # an original definition capture.
            row['group_verified']=True
            row['categories_complete']=True
        row['source']=source;row['layers']=layers
        if native_statuses:row['literal_native_statuses']=native_statuses
        state['buffs'][str(target)][str(buff)]=row
        from native_dungeon_hanyingying_input import propose_buff_in
        propose_buff_in(self,state,target,row)
        from native_dungeon_heart_sword_jump import propose_buff_in as heart_sword_buff_in
        heart_sword_buff_in(self,state,target,row)
        if row['native']:
            packet=build_buff_add(target,buff,source,row['serial'],milliseconds,statuses=statuses,layers=layers,run_forever=lifetime=='cosmetic-scene')
            packets.append(packet)
            if literal_book:row['literal_native_add']=packet.hex()
        if buff == 19050:
            from fashion_shangwan import on_snowball_jump
            on_snowball_jump(self, state, target, row, packets, now=self.clock() if at is None else at)
    def operations(self,row,name,state,context,packets,*,on_cast=None,on_respawn=None,on_operation=None):
        cast=[];costs={};source=self.actor;target=context.get('target')or source
        # Common toggle callbacks contain complementary HasBuff frames.
        # Evaluate their predicates against one invocation snapshot,then
        # apply operations to the proposed state;do not add-and-clear in one
        # invocation merely because an earlier frame changed the predicate.
        snapshot=row.get('common_source')or row.get('literal_book_source')
        predicate_state=copy.deepcopy(state)if snapshot else state
        predicate_context=copy.deepcopy(context)if snapshot else context
        for frame in row['functions'][name].get('frames',[]):
            if row['id']==1103200 and row.get('common_source'):
                from native_common_skills import already_interrupts
                if already_interrupts(row,name,frame):continue
            if not self.condition(frame['conditions'],predicate_state,predicate_context):continue
            for op in frame['operations']:
                n=op['operation_name'];v=args(op)
                if on_operation is not None:on_operation(n,v)
                if (n=='DelBuffLayer'and name=='CostExtraFunc'and self.profile.get('id')==7
                    and self.profile.get('_description_semantics_enabled')is True):
                    from native_tianxiang_layer_owner import consume_original_callback
                    if consume_original_callback(self,row,op,state,context):continue
                if n=='CastSkill':
                    cast.append(int(v[2]))
                    if on_cast is not None:on_cast(v)
                    if row.get('literal_book_source'):
                        context.setdefault('literal_logic_casts',[]).append((int(v[2]),int(v[3])))
                elif n=='AddBuff':
                    actors={'EventSource':source,'EventTarget':target}
                    if 'EventInteract' in v[:2]:
                        actors['EventInteract']=context['interaction_host']
                    if 'EventPuppet'in v[:2]and row.get('visual_source'):
                        index=row['selection']['cooperatorType']-1
                        puppets=context.get('presentation_puppets',{})
                        if index not in puppets:raise ValueError('Original EventPuppet binding unavailable: '+str(row['id']))
                        actors['EventPuppet']=puppets[index]
                    elif 'EventPuppet'in v[:2]:
                        # 动态分身仍由各职业已存在的生命周期负责；本次只接入有原始表现来源的静态绑定。
                        actors['EventPuppet']=source
                    at=actors[v[1]];buff_source=actors[v[0]]
                    literal=float(v[3]);scene_lifetime=(row.get('common_source')or row.get('literal_book_source'))and literal<=0
                    layers=int(v[4]) if v[2]=='11052' and (row['id'] in (1101811,1101812,1101813,1101814,1200003,1200033) or row.get('career_flight_stage')) else 1
                    maximum=context.get('cosmetic_stack_caps',{}).get(v[2])
                    if maximum is not None:
                        old=state['buffs'].get(str(at),{}).get(v[2])
                        layers=min(maximum,int(v[4])+(old['layers'] if old is not None and old['until']>self.clock() else 0))
                    cosmetic=row.get('literal_book_source',False) and not (row.get('shangwan_mount') and v[2]=='11017')
                    if row['id']==1200003:
                        from fashion_paired_flight import FLIGHT_BUFFS
                        cosmetic=int(v[2]) in FLIGHT_BUFFS
                    lifetime=('cosmetic-scene'if cosmetic else'scene')if scene_lifetime else None
                    if row.get('literal_random_source'):
                        from fashion_peach_skills import ROOT as PEACH,replace as replace_peach
                        if row['id']==PEACH:replace_peach(self,state,at,int(v[2]),packets)
                    self.add_buff(state,at,int(v[2]),literal,packets,lifetime=lifetime,layers=layers,source=buff_source,literal_book=cosmetic)
                    if cosmetic:
                        state['buffs'][str(at)][v[2]]['literal_book_source']=row['id']
                        state['buffs'][str(at)][v[2]]['literal_book_anchor']=context['literal_book_root']
                    if row.get('literal_tea_source'):
                        from fashion_tea_skills import bind as bind_tea
                        bind_tea(self,state,int(v[2]),packets)
                    if v[1]=='EventPuppet':state['status']['puppet_until']=action_now(self)+max(1,float(v[3])/1000)
                elif n in('ClearBuff','DelBuffLayer'):
                    at=source if 'EventSource'in v else target
                    kind=next((x for x in('ID','Group','Category','Category1','Category2','Category3','Category4')if x in v),None)
                    if kind:
                        value=int(v[v.index(kind)+1]);key={'ID':'id','Group':'group'}.get(kind)
                        for bid,b in list(state['buffs'].get(str(at),{}).items()):
                            if kind in('Category1','Category2','Category3','Category4'):
                                index=int(kind[-1])-1;matched=bool(b.get('definition_captured',b.get('native',False))and len(b['categories'])>index and b['categories'][index]==value)
                            else:matched=value in b.get('effective_categories',b.get('categories',[]))if kind=='Category'else b[key]==value
                            if matched:
                                if b.get('native'):packets.append(build_buff_remove(at,b['id'],b['serial']))
                                del state['buffs'][str(at)][bid]
                elif n=='cost':
                    atom=v[2];current,maximum=self.resource(state,context,atom);amount=float(v[3]);amount=round(amount*maximum)if v[1]=='MulUponUplimit'else round(amount)
                    # OFFLINE cost semantics:positive consumes,negative gains.
                    if current<amount:raise ValueError('insufficient_'+atom)
                    if RESOURCE_INDEX.get(atom)==0 and amount<0 and current>0:
                        from native_dungeon_healing import received
                        amount=-received(getattr(self,'_dungeon_control_owner',None),-amount)
                    after=max(0,min(maximum,current-amount))
                    if atom in state['virtual']and atom not in RESOURCE_INDEX:state['virtual'][atom]=after
                    else:
                        index=RESOURCE_INDEX[atom];costs[index]=(after,maximum);context['powers'][index]=(after,maximum)
                elif n=='RecycleSister':
                    state['buffs'].get(str(source),{}).pop('231004',None)
                elif n=='Noop'and row.get('literal_random_source'):
                    continue
                elif n=='InterruptSkill'and row.get('literal_tea_source'):
                    from fashion_tea_skills import interrupt as interrupt_tea
                    interrupt_tea(row,name,v)
                elif n=='InterruptSkill'and row.get('literal_pose_exit'):
                    if name!='LogicFunc' or v!=['EventSource']:
                        raise ValueError('Original pose exit self interruption changed')
                    # The accepted Entry install cancels the preceding action.
                elif n=='ChangeDirection'and row.get('weather_source'):
                    if v!=['EventSource','276','0','1']:raise ValueError('天地世相原朝向回调已改变')
                elif n=='TianKongHeUse'and row.get('weather_source'):
                    from fashion_weather_skills import prepare as prepare_weather
                    prepare_weather(self,row,state,context,packets,sky_id=int(v[0]))
                elif n=='RespawnMonsterByTarget' and on_respawn is not None:
                    on_respawn(v)
                # ChangeSkillBehavior/highlight/ModifyEventSkill/puppet motion
                # are retained in the plan for dedicated scalar/visual adapters.
        return cast,costs
    def clear_treatment_driver(self,state,packets):
        active=state['buffs'].get(str(self.actor),{})
        for sid in(121060,121061,121062,121063):
            old=active.pop(str(sid),None)
            if old and old.get('native'):packets.append(build_buff_remove(self.actor,sid,old['serial']))
    def plan(self,spell,flow,direction,context):
        xinfa_combat=getattr(self,'xinfa_combat',None)
        if xinfa_combat is not None:xinfa_combat.interrupt_channel()
        from fashion_temporary_skills import anchor,changes as temporary_changes
        before=self.fresh_state(context['scope'])
        from native_zhenwu_visual_resources import check_counter_skill,check_shangshan_guard
        check_counter_skill(self,before,context['scope'],spell,flow)
        if self.data['entries'][spell].get('literal_book'):anchor(self,spell,before)
        from literal_skill_books import before_cast as before_cosmetic_cast
        from native_zhenwu_fusion import skill_out as daquying_skill_out,stage_skill_out_end
        row=self.row(spell)
        check_shangshan_guard(self,before,context['scope'],row,flow)
        interrupt_daquying=daquying_skill_out(self,before,row,flow,context)
        from native_taibai_current_source import combo_skill_out,end_self_buffs_on_skill_out
        interrupt_taibai_combo=combo_skill_out(self,before,row,flow,context)
        before_cosmetic_cast(self,row,before,context)
        if self.data['entries'][spell].get('literal_book'):
            from literal_skill_books import context_now as cosmetic_context
            context=cosmetic_context(self.row(spell),context)
        from fashion_peach_skills import prepare as prepare_peach
        context,random_state=prepare_peach(self,spell,context)
        from fashion_prologue_skills import context_now as prologue_context
        context=prologue_context(spell,context)
        from native_zhenpai_recast import plan as town_plan
        town=town_plan(self,spell,flow,direction,context)
        if town is not None:
            from native_mount_status import apply_mount_skill_out
            if apply_mount_skill_out(self,row,town['state'],context,town['packets'],prior_state=before):
                town['_mount_dismounted']=True
        from native_career_cast_bridge import enabled,plan
        result=town if town is not None else plan(self,spell,flow,direction,context)if enabled(self,spell)else self._description_legacy_plan(spell,flow,direction,context)
        from fashion_stop_skills import prepare as prepare_cosmetic_stop
        prepare_cosmetic_stop(self,result,context,before)
        if spell==20200841:
            from fashion_wear_skills import prepare as prepare_worn_fashion
            prepare_worn_fashion(self,result['state'],result['packets'],spell)
        result['packets'].extend(temporary_changes(self,before,result['state']))
        if interrupt_daquying:stage_skill_out_end(self,result['state'],context['scope'],result['packets'])
        end_self_buffs_on_skill_out(self,before,context,interrupt_taibai_combo,result)
        if self.profile['id']==0:
            from native_roll_completion import ROLLS
            if spell in ROLLS:
                from native_zhenwu_visual_resources import stage_shangshan_roll
                stage_shangshan_roll(self,result)
        if '_career_cast'not in result:
            from native_mount_status import stage_speed as stage_mount_speed
            from fashion_speed_skills import stage as stage_cosmetic_speed
            mount_speed = ((result.get('common_policy') or result.get('_mount_dismounted')) and spell != 1108001
                           and stage_mount_speed(self,result['state'],context,result['packets']))
            if not mount_speed:
                result['state']=stage_cosmetic_speed(self,result['state'],context,result['packets'])
        if random_state is not None:
            result['cosmetic_random_state']=random_state
            result['cosmetic_random_value']=context['cosmetic_random']['value']
        if self.data['entries'][spell].get('literal_book'):
            from literal_skill_books import needs_native_battle
            if needs_native_battle(self.row(spell)):result['literal_native_battle']=context['battle']
        from fashion_weather_skills import finalize as finalize_weather
        finalize_weather(result)
        return result
    def _description_legacy_plan(self,spell,flow,direction,context):
        from native_shenbing_active import before_plan as before_shenbing_plan
        context=before_shenbing_plan(self,spell,context,air_motion_supported=True)
        from native_bianfu_entry import prepare as prepare_bianfu
        bianfu=prepare_bianfu(self,spell,flow,direction,context)
        if bianfu is not None:return bianfu
        state=self.fresh_state(context['scope']);row=self.row(spell);meta=self.data['entries'][spell];packets=[]
        if meta.get('literal_book'):
            from fashion_temporary_skills import anchor
            context=dict(context,literal_book_root=anchor(self,spell,state))
        god_passives=getattr(self,'shenbing_passive_entry',None)
        if god_passives is not None:
            state,removed=god_passives.black_state(state,context['scope']);packets.extend(removed)
        from native_basic_attacks import interrupt
        combo_slot=meta.get('combo_slot',spell)
        interrupt(state,combo_slot if meta.get('basic_attack')or combo_slot!=spell else None)
        expected_powers=copy.deepcopy(context['powers'])
        event_prestate=copy.deepcopy(state);event_precontext=copy.deepcopy(context)
        if self.common and spell in self.common_entries and hasattr(self.common,'before_check'):
            self.common.before_check(self,row,state,context,packets)
            if proxy:=context.get('career_flight_launch_proxy'):
                row=self.row(proxy);meta=self.data['entries'][proxy]
        overrides=[];root_precast={};precast_keys=[];precast_unresolved=[];costs={}
        import fashion_mahjong_draw as mahjong_draw
        from fashion_wear_skills import OUTFIT_MODES, YI_ROOT, YI_CHANGE, YIPO_ROOT, prepare, prepare_mode
        if spell in OUTFIT_MODES:prepare_mode(self,spell,state,packets)
        if spell==YIPO_ROOT:prepare(self,state,packets,spell)
        self.check(row,state,context)
        if meta.get('literal_book'):
            for frame in row['functions']['SelectPositionFunc']['frames']:
                if self.condition(frame['conditions'],state,context)and any(o['operation_name']=='BlockEvent'for o in frame['operations']):
                    raise ValueError('original_cosmetic_SelectPositionFunc_blocked')
            for frame in row['functions']['PreCastFunc']['frames']:
                if self.condition(frame['conditions'],state,context)and any(o['operation_name']=='BlockEvent'for o in frame['operations']):
                    raise ValueError('original_cosmetic_PreCastFunc_blocked')
        ordinary=not meta.get('basic_attack')and spell not in self.common_entries
        from fashion_feihua import ROOT as feihua_root, prepare as prepare_feihua
        if ordinary and spell!=feihua_root and row['functions']['PreCastFunc'].get('frames'):
            from native_entry_precast import prepare as prepare_precast
            pre=prepare_precast(self,spell,row,state,context)
            state,context=pre['state'],pre['context'];self.serial=max(self.serial,pre['serial_after'])
            packets.extend(pre['packets']);costs.update(pre['costs']);root_precast=pre['stage']
            precast_keys=pre['prepared_keys'];precast_unresolved.extend(pre['diagnostics'])
        elif not ordinary:
            for frame in row['functions']['PreCastFunc'].get('frames',[]):
                if self.condition(frame['conditions'],state,context):
                    overrides.extend(int(args(op)[0])for op in frame['operations']if op['operation_name']=='ChangeSkillBehavior')
            if len(set(overrides))>1:
                from native_shenbing_advanced import entry_behavior_override
                overrides=[entry_behavior_override(row,overrides)]
            if row.get('_equipment_precast'):
                for frame in row['_equipment_precast']['frames']:
                    if self.condition(frame['conditions'],state,context):
                        for op in frame['operations']:
                            if op['operation_name']=='ChangeSkillBehavior':overrides=[int(args(op)[0])]
                equipment_row=dict(row,functions=dict(row['functions'],PreCastFunc=row['_equipment_precast']))
                self.operations(equipment_row,'PreCastFunc',state,context,packets)
        _,extra_costs=self.operations(row,'CostExtraFunc',state,context,packets);costs.update(extra_costs)
        from fashion_peach_skills import MENG_ROOTS,meng_logic
        if spell in mahjong_draw.LEAVES:cast=[]
        elif spell in MENG_ROOTS:
            cast,logic_costs=meng_logic(self,row,state,context,packets);costs.update(logic_costs)
        else:
            cast,logic_costs=self.operations(row,'LogicFunc',state,context,packets);costs.update(logic_costs)
        import fashion_elegant_idle as elegant_idle
        if spell in elegant_idle.POSES:
            elegant_idle.activate(self,spell,state,packets)
        import fashion_moon_rest as moon_rest
        if spell==moon_rest.ROOT:
            moon_rest.bind(self,state,event_prestate)
        children=list(meta['stages']if 'stages'in meta else row['subSkills']['values']);mode=meta['mode']
        combo_seconds=None
        # Original COMBO_ENTRY/COMBO+CastGroupSN prove segment numbering;
        # param is deliberately not used as an assumed animation duration.
        combo=[s for s in children if s in self.rows and signed(self.row(s)['words'][30])==2]
        if combo and all(len(bytes.fromhex(self.rows[s].get('raw_hex','')))>=0xa0 for s in children):
            children=sorted(children,key=lambda s:struct.unpack_from('<i',bytes.fromhex(self.rows[s]['raw_hex']),0x9c)[0])
        if spell==12106001 and self.profile.get('_description_semantics_enabled')is True:
            # The described channel ledger already authorizes and quotes the
            # reinforcement. Do not require the obsolete three-step markers
            # or consume the old final-treatment thirty-percent fee again.
            selected=[spell]
        elif spell==12106001:
            if self._buff(state,self.actor,121063,action_now(self)):
                cur,maximum=self.resource(state,context,'XiangQi');consume=(maximum*30+99)//100
                if cur<consume:raise ValueError('original_tianxiang_driver_requires_thirty_percent_XiangQi')
                # The original Buff proves the30% gate,not this cost. Consuming
                #30% on the final offline treatment is an explicit local rule.
                costs[9]=(cur-consume,maximum);context['powers'][9]=costs[9];selected=[12106401]
            elif self._buff(state,self.actor,121062,action_now(self)):selected=[12106301]
            elif self._buff(state,self.actor,121060,action_now(self)):selected=[12106101]
            else:raise ValueError('offline_tianxiang_treatment_window_closed')
        elif meta.get('fusion_serial'):selected=children
        elif cast:selected=[spell,*cast]if meta.get('retain_root_before_logic_casts')else cast
        elif mode=='combo'and children:
            from native_basic_attacks import combo_input_index
            index=combo_input_index(state,combo_slot,action_now(self))
            groups=meta.get('input_groups')or[[sid]for sid in children]
            selected=list(groups[index%len(groups)])
            from native_career_enhancements import combo_window
            try:window=combo_window(self.profile,selected[0])['milliseconds']/1000
            except ValueError:window=COMBO_WINDOW
            combo_seconds=FALLBACK_HOLD+window
            state['combos'][str(combo_slot)]=dict(index=(index+1)%len(groups),until=action_now(self)+combo_seconds)
        elif mode in('xp_sequence','channel','chain','support')and children:selected=children
        elif spell==11006001:selected=children
        elif children:selected=[BASE.get(spell,children[0])]
        else:selected=[spell]
        if mode in('variant','support')and spell not in(12111001,):
            valid=[]
            for sid in selected:
                try:
                    if sid!=spell:self.check(self.row(sid),state,context)
                    valid.append(sid)
                except ValueError:pass
            selected=valid
            if not selected:
                from fashion_star_stack import LEAVE as STAR_LEAVE, EXIT_ROLL
                if spell!=STAR_LEAVE or cast!=[EXIT_ROLL]:
                    raise ValueError('original_no_valid_child_condition')
                # 原离开先清除加入状态，再发起翻滚。子技能不能施放时仍然离开。
                cast=[];selected=[spell]
        # Explicit support/stance routes with original markers.
        if spell==11170060:
            if self._buff(state,self.actor,150011,action_now(self)):
                b=state['buffs'][str(self.actor)].pop('150011')
                if b.get('native'):packets.append(build_buff_remove(self.actor,150011,b['serial']))
            else:self.add_buff(state,self.actor,150011,86400000,packets)
        stages=[]
        from fashion_fan_skills import ROOT as fan_root, holds as fan_holds
        import fashion_juling_rest as juling
        import fashion_spirit_formation as spirit
        fan_channel=meta.get('literal_book') and spell==fan_root
        for sid in selected:
            child=self.stage_row(spell,sid)if sid in self.rows else None
            if child is None:raise ValueError('Original entry child unavailable '+str(sid))
            hold,delay=duration(child);stage=dict(skill=sid,row=child,hold=hold,delay=delay,
                behavior=child['behaviorID'],override=overrides[0]if sid==spell and overrides else child.get('offline_behavior_override'),
                open_routine=3 if delay and child['words'][21]==1 else 0x21 if delay else 0x101,default_routine=0x101,strike_type=0)
            if spell==juling.ROOT or spell in spirit.ROOTS:
                chant_ms=juling.chant_length(child)
                stage.update(delay=chant_ms,hold=chant_ms/1000+FALLBACK_HOLD,open_routine=3,split_open=True)
            if (meta.get('literal_book')and sid!=spell and row['behaviorID']
                and child['behaviorID']==row['behaviorID']and child['words'][21]==1):
                chant_ms=struct.unpack('<f',struct.pack('<I',child['words'][23]))[0]
                if not math.isfinite(chant_ms)or not 0<chant_ms<=20000:raise ValueError('Original cosmetic CHANT length unavailable')
                stage.update(delay=chant_ms,hold=chant_ms/1000+FALLBACK_HOLD,open_routine=3,
                    literal_chant_policy='offline-selected-child-settlement-at-original-chant-end-v1')
            if sid==spell and meta.get('retain_root_before_logic_casts')and cast:stage['hold']=0
            if fan_channel:stage['hold']=fan_holds()[sid]
            if meta.get('basic_attack')and sid!=spell:
                from native_basic_attack_precast import prepare as prepare_basic_precast
                stage.update(prepare_basic_precast(self,spell,child,state,context,packets))
            elif ordinary:
                if sid==spell:
                    stage.update(root_precast)
                elif child['functions']['PreCastFunc'].get('frames'):
                    if len(selected)==1:
                        from native_entry_precast import prepare as prepare_precast
                        pre=prepare_precast(self,spell,child,state,context,prepared_keys=precast_keys)
                        state,context=pre['state'],pre['context'];self.serial=max(self.serial,pre['serial_after'])
                        packets.extend(pre['packets']);costs.update(pre['costs']);stage.update(pre['stage'])
                        precast_keys=pre['prepared_keys'];precast_unresolved.extend(pre['diagnostics'])
                    elif not fan_channel:
                        precast_unresolved.append(dict(skill=sid,reason='multi_stage_child_precast_timing_not_recovered',executed=False))
            if ordinary and len(selected)==1:
                from native_entry_event_bridge import stage as prepare_event_stage
                stage=prepare_event_stage(self,spell,stage,event_prestate,event_precontext,
                    flow=flow,generation=self.generation+1,ordinal=1)
            stages.append(stage)
        if not stages:stages=[dict(skill=spell,row=row,hold=FALLBACK_HOLD,delay=0,behavior=0)]
        state['version']+=1
        plan=dict(spell=spell,flow=flow,direction=direction,scope=context['scope'],state=state,costs=costs,
            expected_powers=expected_powers,packets=packets,stages=stages,mode=mode,generation=self.generation+1,policy=POLICY,
            precast_unresolved=precast_unresolved)
        if spell==16105001 and combo_seconds is not None:
            plan['_yuntai_combo_timing']=(combo_slot,combo_seconds)
        if meta.get('literal_book'):
            plan['literal_book_anchor']=context['literal_book_root']
            if spell==moon_rest.ROOT:plan['moon_rest_sign_in_total']=context['moon_rest_sign_in_total']
            if cast:
                selected_casts=[(sid,delay)for sid,delay in context['literal_logic_casts']if sid in selected]
                if len(selected_casts)!=1:raise ValueError('Original cosmetic single child binding required')
                if meta.get('literal_prologue'):
                    from fashion_prologue_skills import sequence as prologue_sequence
                    prologue_sequence(plan,selected_casts)
                else:
                    # 客户端 CastSkill stub 不读取延迟；这里明确采用离线毫秒规则。
                    plan['literal_cast_delay_ms']=selected_casts[0][1]
                    plan['literal_cast_delay_policy']='offline-literal-delay-ms-v1'
        if meta.get('literal_book')and self.common:
            if len(stages)!=1 and not (meta.get('literal_prologue') or fan_channel):raise ValueError('Original cosmetic parallel child scheduler unavailable')
        if spell==feihua_root:
            prepare_feihua(self,plan,event_prestate,context)
        if spell not in self.common_entries:
            from literal_skill_books import outgoing as literal_book_outgoing
            literal_book_outgoing(self,row,state,context,plan['packets'],event_prestate)
            from native_mount_status import apply_mount_skill_out
            if apply_mount_skill_out(self,row,state,context,plan['packets'],prior_state=event_prestate):
                plan['_mount_dismounted']=True
        if spell==mahjong_draw.ROOT or spell in mahjong_draw.LEAVES:
            mahjong_draw.resolve(self,plan,context,event_prestate)
        if spell==YI_ROOT:
            self.operations(self.row(YI_CHANGE),'LogicFunc',state,context,plan['packets'])
        if self.common and spell in self.common_entries:
            self.common.prepare_plan(self,plan,context)
            from native_wudu_fusion import common_plan as wudu_common_plan
            plan=wudu_common_plan(self,spell,plan)
            from native_tianxiang_fusion import common_plan as tianxiang_common_plan
            plan=tianxiang_common_plan(self,plan)
            from native_shendao_fusion import common_plan as shendao_common_plan
            plan=shendao_common_plan(self,plan,context)
            from native_changsheng_fusion_puppet import common_plan as fusion_puppet_common
            plan=fusion_puppet_common(self,plan)
        from native_shenbing_active import prepare_plan as prepare_shenbing_plan
        from native_zhenpai_recast import finalize as town_finalize
        return town_finalize(self,prepare_shenbing_plan(self,plan,context))
    @contextmanager
    def _row_projection_scope(self):
        self._row_projection_scopes.append([self._row_profile_revision,None])
        try:
            yield
        finally:
            self._row_projection_scopes.pop()
    def handle_entry(self,spell,flow,direction,target,*,sequence_id=0,spatial=None):
        with self._row_projection_scope():
            from native_career_image_transfer import interrupt_for_cast
            return interrupt_for_cast(self,self._handle_entry,spell,flow,direction,target,sequence_id=sequence_id,spatial=spatial)
    def _handle_entry(self,spell,flow,direction,target,*,sequence_id=0,spatial=None):
        if not self.handles(spell):return None
        if (spell,flow)in self.seen:return []
        cosmetic_serial=self.serial if self.data['entries'][spell].get('literal_book')else None
        from native_career_puppet_request import AwaitGround
        try:
            if self.authority is None:raise ValueError('entry_authority_unavailable')
            if spell==18101001:
                from native_career_cast_bridge import check_dafa_repeat
                check_dafa_repeat(self)
            from native_bianfu_entry import handles as bianfu_handles
            context=self.authority('snapshot',dict(spell=spell,flow=flow,target=0 if spatial is not None or bianfu_handles(self,spell)else target))
            context['source_sequence']=sequence_id
            if spell==16400000:
                from native_taibai_current_source import continue_jianlv
                continuation=continue_jianlv(self,flow,context['scope'])
                if continuation is not None:return continuation
            if spatial is not None:
                context=dict(context,fashion_spatial=spatial)
                if spatial['battle']is not None:context['battle']=spatial['battle']
            plan=self.plan(spell,flow,direction,context)
            if spatial is not None:plan['fashion_spatial']=spatial
            direction=plan['direction']
            ack_only=self.data['entries'][spell].get('native_prediction_ack_only')is True
            ack_routine=0x101 if ack_only else 1
            if plan.get('_current_taibai_feiyan_timing'):
                from skill_cast_routines import PREPARE
                ack_routine|=PREPARE
            ack=build_cast_visual_probe(plan.get('ack_spell',spell),self.actor,flow,routine=ack_routine,caster_direction=None if spell==1108001 else direction)
            if plan.get('stages'):
                ack_override=plan['stages'][0].get('override')
                if (spell==16108001 and ack_override==161081) or (
                    os.environ.get('TD_FAST_MOVEMENT')=='1' and ack_override and (
                        (spell==15307001 and ack_override==153081)
                        or (spell==15303001 and ack_override in (153042,153043,153045,153049,153053,154093,154094))
                    )
                ):
                    from skill_behavior_protocol import with_behavior
                    ack=with_behavior(ack,ack_override,strike_type=0)
            plan['ack']=ack
            # Encode every eventual native phase before the durable entry cost.
            for s in plan['stages']:
                open_routine=s.get('open_routine',0x21 if s['delay']else 0x101);default_routine=s.get('default_routine',0x101);strike=s.get('strike_type',0)
                from native_career_sequence import valid_stage_routines
                if not valid_stage_routines(plan,s,open_routine,default_routine,strike):raise ValueError('Unproved entry phase routine/strike')
                wire_skill=s.get('wire_skill',s['skill'])
                s['open']=build_cast_visual_probe(wire_skill,self.actor,flow,routine=open_routine,caster_direction=None if spell==1108001 else direction)
                s['default']=build_cast_visual_probe(wire_skill,self.actor,flow,routine=default_routine,caster_direction=None if spell==1108001 else direction)
                if s.get('wire_cooperator'):
                    from skill_direction_protocol import with_cooperator_direction
                    s['open']=with_cooperator_direction(s['open'],direction)
                    s['default']=with_cooperator_direction(s['default'],direction)
                if s.get('override')or strike:
                    from skill_behavior_protocol import with_behavior
                    behavior=s.get('override')or s['behavior']
                    if not behavior:raise ValueError('Missing original entry behavior for strike override')
                    s['open']=with_behavior(s['open'],behavior,strike_type=strike);s['default']=with_behavior(s['default'],behavior,strike_type=strike)
                if os.environ.get('TD_FAST_MOVEMENT')=='1' and spell in (15307001,15308001) and s['delay']>0 and open_routine==3:
                    ev2=struct.pack('>Bi',2,int(round(s['delay'])))
                    buf=bytearray(s['open'][:-8]+ev2+s['open'][-8:])
                    buf[37]+=1
                    struct.pack_into('>I',buf,0,len(buf))
                    s['open']=bytes(buf)
            from native_career_sequence import encode_legacy_motion
            from native_career_motion_bridge import should_skip_legacy_cast
            owner=getattr(self,'_career_cast_owner',None)
            movement=getattr(owner.c.active[0],'movement',None)if owner is not None else None
            if not should_skip_legacy_cast(self,plan):plan=encode_legacy_motion(self,plan,movement)
            from native_jump_cleanup import START as pursuit_start,STOP as pursuit_stop
            if spell in (pursuit_start,pursuit_stop) and owner is not None:
                from native_career_speed_owner import stage_pursuit
                stage_pursuit(owner,self,plan,context)
            from native_career_wudu_baohun import prepare as prepare_baohun
            baohun=prepare_baohun(self,plan,context)
            binding,reply=self.authority('commit',plan)
        except AwaitGround:
            if cosmetic_serial is not None:self.serial=cosmetic_serial
            self.last_result=dict(accepted=False,pending_ground=True,spell=spell,flow=flow)
            return []
        except (ValueError,OSError)as error:
            failure_spell=spell
            if spell==17104001 and self.data['entries'][spell].get('feique_ground'):
                owner=getattr(self,'_career_cast_owner',None)
                if owner and (spell,flow) in owner.casts:
                    failure_spell=owner.casts[(spell,flow)]['request']['feique_input']
                job=getattr(self,'_feique_ground',None)
                if job is not None and job['flow']==flow:
                    failure_spell=job['request']['feique_input']
                    from native_wudu_feique_ground import cancel as cancel_ground
                    cancel_ground(self)
            if cosmetic_serial is not None:self.serial=cosmetic_serial
            from native_career_action_read import active as current_action
            action=current_action(self)
            if action is not None:
                key=(spell,flow);cast=action.owner.casts.get(key)
                if cast is not None and not cast['accepted']:action.owner.casts.pop(key)
                if isinstance(error,OSError):raise
            self.last_result=dict(accepted=False,reason=str(error),spell=spell,flow=flow);self.emit('career_entry_rejected',**self.last_result,policy=POLICY)
            return [build_cast_failure(failure_spell,flow)]
        return self.install_entry(plan,binding,reply,ack_only=ack_only,baohun=baohun)

    def install_entry(self,plan,binding,reply,*,ack_only=False,baohun=None):
        """付款成功后安装同一份已编码草稿；调用方负责提交前验证。"""
        spell=plan['spell'];flow=plan['flow'];ack=plan['ack']
        if spell==1114001:
            from fashion_shuangfei import record_recovery
            record_recovery(self,plan,self.clock())
        from native_career_wudu_baohun import issue as issue_baohun
        from native_career_target_motion_bridge import cancel as cancel_target_motion
        reply.extend(cancel_target_motion(self))
        from native_tianxiang_current_source import enabled as tianxiang_enabled,other_cast as tianxiang_other_cast
        if tianxiang_enabled(self):
            from native_tianxiang_mechanics import ROOTS as tianxiang_roots
            if spell not in tianxiang_roots:tianxiang_other_cast(self)
        from native_changsheng_current_source import enabled as changsheng_enabled,other_cast as changsheng_other_cast
        if changsheng_enabled(self):
            from native_changsheng_mechanics import ROOTS as changsheng_roots
            if spell not in changsheng_roots:changsheng_other_cast(self)
        # Private Entry payment can cancel the previous action before publishing
        # the new draft. The paid roll carries its guard through that cancellation.
        roll_entry=plan.pop('_shangshan_roll_entry',None)
        if roll_entry is not None:roll_entry[1]=self.interruption_serial
        self.cancel('new_entry',packets=reply,next_spell=spell);self.scope=plan['scope'];self.state=plan['state'];self.generation=plan['generation'];now=action_now(self)
        if spell==16101001:
            from native_career_manual_groups import install_tianfeng
            install_tianfeng(self,plan,now)
        if spell==16113001:
            from native_career_missing_damage import install_yuluo
            install_yuluo(plan,now)
        if (combo_timing:=plan.pop('_yuntai_combo_timing',None)) is not None:
            slot,seconds=combo_timing
            self.state['combos'][str(slot)]['until']=now+seconds
        feiyan_timing=plan.get('_current_taibai_feiyan_timing')
        if feiyan_timing:
            from native_taibai_current_source import install_feiyan
            install_feiyan(self,plan,now)
        if spell in (18101001,16105001):
            stage,=plan['stages']
            row=stage['row']
            group=row['gcdGroups']['values'].index(0)
            until=now+row['gcdLengths']['values'][group]/1000.
            if spell==18101001:self._dafa_repeat_at=until
            else:self._yuntai_repeat_at=until
        from fashion_weather_skills import installed as install_weather
        install_weather(self,plan)
        from fashion_peach_skills import installed as install_peach
        install_peach(self,plan)
        from native_changsheng_fusion_puppet import common_installed as fusion_puppet_common_installed
        fusion_puppet_common_installed(self,plan)
        from native_career_driver_parent import install_automatic_driver
        automatic=install_automatic_driver(self,plan) if spell in (18103001,18108001) else None
        if spell==18108001:automatic=None  # 破军的本体和自动分身分别推进。
        self.pending=None if ack_only or automatic is not None else dict(plan=plan,index=0,mode='open',
            next_at=now+plan.get('literal_cast_delay_ms',0)/1000,binding=binding,valid=True)
        if self.pending is not None and feiyan_timing:
            first=plan['stages'][0]
            if first['delay']:
                # 付款确认包已携带 PREPARE，下一到期事件是首个 DEFAULT。
                opened=self.pending['next_at']
                self.pending.update(mode='default',next_at=opened+first['delay']/1000,end=opened+first['hold'])
        self.issued={ack:dict(kind='default'if ack_only else'root',skill=spell,root=spell,flow=flow,generation=self.generation,binding=binding,
            valid=True,ordinal=1 if ack_only else 0,last=ack_only,expires=now+5 if ack_only else float('inf'),
            literal_book_anchor=plan.get('literal_book_anchor'),
            mount_replacement_serial=plan.get('mount_replacement_serial'),
            common_motion_operations=[]if ack_only else self.phase_motion(plan,spell,0))}
        self.seen[(spell,flow)]=True
        while len(self.seen)>256:self.seen.popitem(last=False)
        stages=len(plan['stages']) if automatic is None else automatic
        self.last_result=dict(accepted=True,spell=spell,flow=flow,mode=plan['mode'],stages=stages)
        self.emit('career_entry_accepted',**self.last_result,policy=POLICY)
        packets=[*reply,*plan['packets'],ack,*issue_baohun(self,baohun)]
        from native_career_action_read import active as current_action
        action=current_action(self)
        if action is not None:action.record_entry(plan)
        elif self.taibai_startup_due(now):
            owner=self._career_cast_owner
            boundary=getattr(owner.c,'_request_boundary',None)
            pending=self.pending
            def first_phase():
                if self.pending is not pending or not self.taibai_startup_due(now):return []
                return owner.c.accepted_combat(self._next_entry_phase())
            if boundary is None or not boundary.source.after_payment(boundary,first_phase):
                packets.extend(self._next_entry_phase())
        return packets

    def taibai_startup_due(self,at):
        if self.profile['id']!=1:return False
        deadline=self._paid_phase_at()
        if deadline is None or deadline>at or self.pending['index']:return False
        from native_career_sequence import enabled as described_entry
        plan=self.pending['plan']
        spell=plan['spell']
        first=plan['stages'][0]
        manual_tianfeng=(spell==16101001 and plan.get('original_manual_chain')
            and not first['delay'] and not first.get('split_open'))
        return bool(described_entry(self,spell) or plan.get('_current_taibai_feiyan_timing')
                    or spell==16400000 or manual_tianfeng)

    def phase_motion(self,plan,skill,ordinal):
        return copy.deepcopy([op for op in plan.get('common_motion_operations',[])
            if op['skill_id']==skill or ordinal==1 and op['skill_id']==plan['spell']and op['callback']=='PreCastFunc'])

    def _pending_phase_at(self,pending):
        deadline=pending['next_at']
        if (pending['plan']['spell']==16400000 and pending['index'] and pending['mode']=='open'):
            owner=getattr(self,'_career_cast_owner',None)
            if owner is not None:
                # 原剑履自动续请求以根技能读取组0，系数为1。
                return max(deadline,owner.c.fashion_summons.cooldowns.get((self.actor,0),0))
        return deadline

    def _paid_phase_at(self):
        pending=self.pending
        if pending is None or not pending['valid']or pending.get('_tangmen_owned'):return None
        plan=pending['plan']
        if pending['index']>=len(plan['stages']):return None
        owner=getattr(self,'_career_cast_owner',None)
        if owner is None:return None
        cast=owner.casts.get((plan['spell'],plan['flow']))
        if(cast is None or not cast['charged']or cast.get('entry_controller')!=id(self)
           or cast.get('entry_generation')!=self.generation):return None
        return self._pending_phase_at(pending)

    def next_paid_phase_delay(self,*,include_due=False):
        """只读普通已付款阶段；收发等待仍用未到期的阶段。"""
        deadline=self._paid_phase_at()
        if deadline is None:return None
        delay=deadline-self.clock()
        if delay>0:return delay
        return 0. if include_due else None

    def poll(self):
        from fashion_weather_skills import poll as poll_weather
        packets=poll_weather(self)+self._poll_entry()
        from native_zhenpai_recast import poll as town_poll
        from native_zhenpai_combat import panel_update as town_panel_update
        packets.extend(town_poll(self))
        packets.extend(town_panel_update(self,self.state,self.clock()))
        return packets
    def _poll_entry(self):
        speed=(self.state or{}).get('status',{}).get('bianfu_native_speed')
        owner=getattr(self,'_bianfu_local_owner',None)
        alive=owner is not None and owner.store.state.powers[0][0]>0
        if speed is not None and owner is not None and(not alive or self.clock()>=speed['until']):
            from native_bianfu_entry import poll as poll_bianfu
            return poll_bianfu(self,speed_expiry_only=alive)
        from native_career_image_transfer import poll as poll_remote_image
        remote_image=poll_remote_image(self)
        if remote_image is not None:return remote_image
        from native_career_tangmen_owned_channel import poll as owned_baoyu_poll
        owned_baoyu=owned_baoyu_poll(self)
        from native_shendao_fenghuo_owner import poll as owned_fenghuo_poll
        owned_baoyu.extend(owned_fenghuo_poll(self))
        from native_xueyi_sister_command import poll as poll_xueyi_command
        xueyi_ready=poll_xueyi_command(self)
        if xueyi_ready or getattr(self,'_xueyi_sister_command_jobs',{}):return owned_baoyu+xueyi_ready
        from native_career_umbrella_source import poll as poll_umbrella
        umbrella_ready=poll_umbrella(self)
        if umbrella_ready:return owned_baoyu+umbrella_ready
        if getattr(self,'_feique_ground',None) is not None:
            from native_wudu_feique_ground import poll as poll_ground
            ground=poll_ground(self)
            if ground:return owned_baoyu+ground
        from native_career_sister_request import poll as poll_sister_requests
        summons,waiting=poll_sister_requests(self)
        if waiting:return owned_baoyu+summons
        from native_career_puppet_request import poll as poll_puppet_requests
        placements,waiting=poll_puppet_requests(self)
        if waiting:return owned_baoyu+placements
        from native_career_phase_guard import poll as poll_phase_retries
        retries=poll_phase_retries(self)
        if retries or getattr(self,'_career_phase_retries',{}):return owned_baoyu+retries
        from native_career_target_motion_bridge import poll as poll_target_motion
        from native_career_target_runtime import phase_waiting
        target_ready=poll_target_motion(self)
        if target_ready or phase_waiting(self):return owned_baoyu+target_ready
        from native_career_motion_bridge import poll as poll_description_motion
        raw_motion=poll_description_motion(self)
        bridge=getattr(self,'_career_motion_bridge',None)
        if raw_motion or bridge is not None and bridge.rows:return owned_baoyu+raw_motion
        from native_career_umbrella_source import waiting as umbrella_waiting
        if umbrella_waiting(self):return owned_baoyu
        from native_bianfu_entry import poll as poll_bianfu
        expired=owned_baoyu+list(getattr(self,'_bianfu_cleanup',[]));self._bianfu_cleanup=[]
        expired.extend(getattr(self,'_career_cleanup',[]));self._career_cleanup=[]
        # The input was already acknowledged. Dispatch Wudu's first ready
        # native phase before background description and cooldown work.
        if (self.profile['id']==5 and self.pending and self.pending['index']==0
            and self.pending['mode']=='open' and action_now(self)>=self.pending['next_at']):
            return expired+self._next_entry_phase()
        expired.extend(poll_bianfu(self))
        if self.profile.get('_description_semantics_enabled')is True:
            bound=getattr(self,'_career_cast_owner',None)
            if self.authority is not None and(bound is None or not bound.active()or bound.c.profile is not self.profile):
                try:self.authority('snapshot',dict(spell=0,flow=0,target=0,observe_only=True))
                except (ValueError,OSError):pass
            from native_career_tick_owner import poll as poll_career_tick
            expired.extend(poll_career_tick(self))
        owner=getattr(self,'_career_cast_owner',None)
        if owner is not None:
            from native_career_sequence import revoke
            with self._row_projection_scope():
                expired.extend(revoke(self,owner.cooldowns,expired_only=True))
        from fashion_private_scene import expiry as fashion_room_expiry
        room_expiry=fashion_room_expiry(self)
        if room_expiry is not None:expired.extend(room_expiry)
        elif self.state:
            before_expiry=None
            for target,buffs in list(self.state['buffs'].items()):
                for bid,row in list(buffs.items()):
                    if action_now(self)>=row['until']:
                        if before_expiry is None:
                            from native_career_state_patch import clone_plain
                            before_expiry=clone_plain(self.state)
                        if row.get('native'):expired.append(build_buff_remove(int(target),row['id'],row['serial']))
                        del buffs[bid]
                if not buffs:del self.state['buffs'][target]
            if before_expiry is not None:
                from fashion_temporary_skills import changes as temporary_changes
                expired.extend(temporary_changes(self,before_expiry,self.state))
        from native_career_tangmen_owned_channel import replaces_pending
        from native_xueyi_guard_channel import cancel_expired as cancel_expired_guard
        cancel_expired_guard(self)
        from native_tianxiang_current_source import cancel_interrupted as cancel_tianxiang_channel
        cancel_tianxiang_channel(self)
        if replaces_pending(self):return expired
        from native_changsheng_fusion_puppet import poll as fusion_puppet_poll
        puppet_ready=fusion_puppet_poll(self)
        if puppet_ready is not None:return expired+puppet_ready
        return expired+self._next_entry_phase()

    def _next_entry_phase(self,*,jianlv_requested=False):
        if self.pending and self.pending['index']>0:
            from fashion_fan_skills import ROOT as fan_root, STAGES as fan_stages, lock_active as fan_lock_active
            if (self.pending['plan']['spell']==fan_root and self.pending['index']<len(fan_stages)
                and not fan_lock_active(self)):
                self.cancel('fan_dance_lock_ended')
        # Treat the exact local deadline as due even when the monotonic clock
        # carries a sub-microsecond rounding remainder after fixed increments.
        if not self.pending or action_now(self)+1e-6<self._pending_phase_at(self.pending):return []
        p=self.pending;plan=p['plan'];now=action_now(self)
        from native_basic_attacks import may_advance
        if not may_advance(self,p):return []
        if p['index']>=len(plan['stages']):self.pending=None;return []
        motion_packets=()
        if plan['spell']==18112101 and p['index']>=2 and 18112200 in self.profile.get('_knack_deco_groups',()):
            from native_zhenwu_guixuan_gather import before_next_wave
            motion_packets=before_next_wave(self,p,now)
            if motion_packets is None:return []
        s=plan['stages'][p['index']];ordinal=p['index']+1
        if s.get('qisha_needs_npc_hit'):
            primary=self.issued[plan['stages'][0]['default']]
            if not primary.get('done'):
                if now>=primary['expires']:self.cancel('bailie_primary_expired')
                return []
            cast_key=f"cast:{plan['spell']}:{plan['flow']}:{plan['generation']}"
            cast=self.state['career_semantics']['3']['statuses'].get(cast_key)
            if not cast or not cast.get('qisha_npc_hit'):
                self.pending=None
                return []
        paid_clock=(plan.get('_current_taibai_feiyan_timing')
                    or plan['spell']==16101001 and plan.get('original_manual_chain'))
        phase_time=p['next_at'] if paid_clock else now
        if p['mode']=='open':
            split_open=s['delay'] or s.get('split_open')
            raw=s['open'];kind='open'if split_open else'default';p['end']=phase_time+s['hold']
            if split_open:p['mode']='default';p['next_at']=phase_time+s['delay']/1000
            else:p['index']+=1;p['next_at']=p['end']
        else:
            from native_career_sequence import minimum_gap
            raw=s['default'];kind='default';p['mode']='open';p['index']+=1;p['next_at']=max(p['end'],now+minimum_gap(s,FALLBACK_HOLD))
        self.issued[raw]=dict(kind=kind,skill=s['skill'],root=plan['spell'],flow=plan['flow'],generation=self.generation,
            binding=p['binding'],valid=True,ordinal=ordinal,expires=now+max(5,s['hold']+2),last=ordinal==len(plan['stages']),
            behavior=s.get('override') or s['behavior'],strike_type=s.get('strike_type',0),
            literal_book_anchor=plan.get('literal_book_anchor'),
            mount_replacement_serial=plan.get('mount_replacement_serial'),
            literal_stop_source=plan.get('literal_stop_source'),
            common_motion_operations=self.phase_motion(plan,s['skill'],ordinal))
        if plan['spell']==16400000 and ordinal>1 and kind=='default' and not jianlv_requested:
            self.issued[raw]['jianlv_automatic']=True
        from native_shenbing_active import phase_annotation as shenbing_phase_annotation
        self.issued[raw]['shenbing_active']=shenbing_phase_annotation(s)
        from native_zhenpai_recast import main as town_main
        self.issued[raw]['town_recast_source']=plan.get('_town_recast_source')if town_main(self,plan['spell'])else None
        self.issued[raw]['event_modifiers']=s.get('event_modifiers')
        from native_career_sequence import phase_annotation
        self.issued[raw]['career_sequence']=phase_annotation(plan,ordinal)
        from native_taibai_current_source import INPUT_ACTOR_ROOTS,input_actor_packets
        if (plan['spell'] in INPUT_ACTOR_ROOTS
                or kind=='default' and plan['spell']==16101001 and plan.get('original_manual_chain')):
            return [*motion_packets,raw,*input_actor_packets(self,self.issued[raw],s,now)]
        return [*motion_packets,raw]
    def authorize(self,packet,*,event_read=None):
        from native_career_event_read import KEY,get
        now=action_now(self)if event_read is None else get(self,{KEY:event_read}).at
        row=self.issued.get(packet)
        if not row or not row['valid']or row['generation']!=self.generation:return None
        if now>row.get('expires',float('inf')):
            from native_career_phase_guard import deadline
            if now>deadline(self,packet,row,now):return None
        from native_tianxiang_current_source import cancelled as tianxiang_cancelled
        if tianxiang_cancelled(self,row):return None
        return row
    def on_other_cast(self,spell):
        from native_changsheng_current_source import other_cast as changsheng_other_cast
        changsheng_other_cast(self)
        from native_tianxiang_current_source import other_cast as tianxiang_other_cast
        tianxiang_other_cast(self)
        self.cancel('other_accepted_cast')
        if self.authority:
            try:
                context=self.authority('snapshot',dict(spell=spell,flow=0,target=0,observe_only=True))
                if self.scope!=context['scope']:self.state=self.fresh_state(context['scope']);self.scope=context['scope']
            except (ValueError,OSError):return []
        if self.state is None:return []
        packets=[]
        if spell==12118001:
            if self._buff(self.state,self.actor,121180,action_now(self)):
                b=self.state['buffs'][str(self.actor)].pop('121180')
                if b.get('native'):packets.append(build_buff_remove(self.actor,121180,b['serial']))
                self.state.setdefault('windows',{}).pop(f'{self.actor}:category:17',None)
                self.clear_treatment_driver(self.state,packets)
            else:
                self.add_buff(self.state,self.actor,121180,0,packets,lifetime='scene')
                # Explicit five-second offline healing-entry window. Actual
                # captured121180 categories are zero,not category17.
                self.state.setdefault('windows',{})[f'{self.actor}:category:17']=action_now(self)+5
                self.add_buff(self.state,self.actor,121060,5000,packets)
        if spell in(11010000,11015001):
            if self._buff(self.state,self.actor,110100,action_now(self)):
                b=self.state['buffs'][str(self.actor)].pop('110100')
                if b.get('native'):packets.append(build_buff_remove(self.actor,110100,b['serial']))
            else:self.add_buff(self.state,self.actor,110100,86400000,packets)
        if spell==11141068:self.add_buff(self.state,self.actor,231004,5000,packets)
        if spell==13106001:self.add_buff(self.state,self.actor,131060,5000,packets,group=131060)
        if spell==14109001:
            # Original Category9 producer is absent from captured materials.
            # Explicit offline prerequisite:Shape/Spirit opens a short fusion
            # window,while the original fusion gate itself stays enforced.
            self.state.setdefault('windows',{})[f'{self.actor}:category:9']=action_now(self)+5
        if spell in(1105013,1105014):self.state['air_until']=action_now(self)+.8
        return packets

    def apply_transition(self,profile,root,row,state,context,plan,packets,changes,*,now):
        """Explicit short offline phase bridges using original gate marker IDs.

        Not original animation-event recovery;no permanent learned Buffs.
        The later original condition remains enforced and expires naturally.
        """
        sid=row['id']
        from native_career_cast_bridge import enabled
        described=enabled(self,root)
        if described and root in(12106001,11001001,13110001,17110001,17112001,19140001,11161501):return
        if sid==13115101 and plan and plan['damage']:self.add_buff(state,self.actor,131212,3000,packets,group=131212)
        if sid==12111101:self.add_buff(state,self.actor,121111,2500,packets)
        if root==12106001 and sid in(12106101,12106301,12106401):
            self.clear_treatment_driver(state,packets)
            if sid!=12106401:
                # Preserve the original20s entry cooldown. The explicit
                # offline driver lease must survive it,with five seconds
                # of input tolerance;this is not an original Buff duration.
                lease=max(5,self.row(root).get('cdLength',0)/1000+5)
                self.add_buff(state,self.actor,121062 if sid==12106101 else 121063,lease*1000,packets)
                state.setdefault('windows',{})[f'{self.actor}:category:17']=now+lease
            else:state.setdefault('windows',{}).pop(f'{self.actor}:category:17',None)
        if sid==11160402:
            self.add_buff(state,self.actor,150123,5000,packets);self.add_buff(state,self.actor,150155,5000,packets)
        if root==11001001 and sid==11001301 and plan and plan['damage']:
            # The retained tooltip grants ten Zen on the third actual hit.
            # Buff110100 is the opposite stance and blocks this entire entry;
            # a basic combo must never activate that stance by itself.
            cur,maximum=changes.get(9,context['powers'][9]);changes[9]=(min(maximum,cur+10),maximum)
        if root==13110001 and sid==13110401:self.add_buff(state,self.actor,131100,5000,packets)
        if root==17110001 and plan and plan['damage']and context.get('target'):
            self.add_buff(state,context['target'],171100,10000,packets,group=171100)
        if root==17112001 and context.get('target'):
            removed=False;target=context['target']
            for bid,buff in list(state['buffs'].get(str(target),{}).items()):
                if buff['group']in(171100,171401,171515):
                    if buff.get('native'):packets.append(build_buff_remove(target,buff['id'],buff['serial']))
                    del state['buffs'][str(target)][bid];removed=True
            if removed:
                cur,maximum=changes.get(9,context['powers'][9]);changes[9]=(min(maximum,cur+maximum//5),maximum)
        if root==19140001 and sid==19140002:
            state['status']['offense_until']=now+10
            from native_system_chat import build_system_chat
            packets.append(build_system_chat('【离线神鬼夜哭】10秒内攻击提升20%；这是重建的爆发支援规则。',server_time=int(time.time())))
        if root==11161501 and sid==11161502:
            state['status']['ward_until']=now+8
            from native_system_chat import build_system_chat
            packets.append(build_system_chat('【离线万嶂晴岚】8秒内有定力时吸收20%伤害；这是重建的防护支援规则。',server_time=int(time.time())))
        if not described and root in(12105001,19290001,20011001)and context.get('target'):
            target=context['target'];self.add_buff(state,target,1004,2000,packets,group=1004,category=10)
            state['status'].update(control_until=now+2,control_actor=target)
        if self.common and root in self.common_entries:
            self.common.apply_transition(self,profile,root,row,state,context,plan,packets,changes,now=now)
