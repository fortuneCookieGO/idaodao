"""Bounded public-map monsters and guild-residence event attackers.

Original properties, positions and wire codecs; selected and audited area damage
use existing declared offline arithmetic. Feique's900ms landing scheduler is an
explicit local reconstruction, not a recovered official server dispatch rule.
No fabricated drops or quest credit.
"""
import copy,hashlib,json,math,random,time
from contextlib import contextmanager
from pathlib import Path
from family_drunk_state import STAY_SECONDS as DRUNK_STAY_SECONDS
import family_feitian as feitian
import family_xiaoye as xiaoye
import family_haihe as haihe
import family_league as league
import family_league_siege as league_siege
import family_league_towers as league_towers
import family_manor_battle as manor_battle
import family_manor_bids as manor_bids
import family_manor_guards as manor_guards
import family_manor_raid_guards as raid_guards
from npc_protocol import NpcSpawn,build_npc_leave
from npc_terrain import HEIGHT_QUERY_SECONDS
from native_buff_protocol import build_buff_add,build_buff_remove
from native_dungeon_damage import POLICY,DamageRejected,player_from_profile,skill_metadata,damage_row,damage_parts
from native_dungeon_packets import build_unit_powers,build_unit_dead,build_npc_attack,append_damage_feedback
from native_partner_summons import PARTNER_REACH
from native_skill_cooldowns import binding as cd_binding,build_skill_cooldown
from skill_protocol import decode_cast_request,build_cast_visual_probe
from skill_support import build_cast_failure
from story_places import SYSTEM_STORY_SCENES
from world_mob_combat import (quote_selected_cast,apply_quote,request_target,WorldCombatRejected,
                              quote_target_batch,apply_batch_quote)
from world_mob_targeting import resolve_targets,LINGSE,FEIQUE,FEIQUE_VISUAL,FEIQUE_DAMAGE
from static.world_mobs.world_mob_packets import accepted_identity,spawn_feedback,hit_feedback

VIEW_RADIUS=12000
MAX_VISIBLE=32
CORPSE_SECONDS=3 # Local display lifetime, not an inferred original AI value.
PARTNER_ASSIST_SECONDS=4
PARTNER_ENGAGEMENT_SECONDS=16
FEIQUE_LANDING_SECONDS=.9
FEIQUE_MAX_LATENESS=2.
FEIQUE_LANDING_POLICY='offline-owned-surrounding-feique-900ms-landing-v1'

def enabled(root):
    path=Path(root)/'offline_world_mob_rules.json'
    if not path.exists():return False
    value=json.loads(path.read_text(encoding='utf8'))
    return value.get('version')==1 and value.get('enabled') is True and value.get('policy')==POLICY and value.get('spawns')=='original-fixed-auto'

def actor_id(scene,map_id,point_id,generation):
    key=f'offline-world-mob:{scene}:{map_id}:{point_id}:{generation}'.encode()
    return (2<<48)|int.from_bytes(hashlib.sha256(key).digest()[:6],'big')

class WorldMobRuntime:
    def __init__(self,coordinator,terrain,emit,*,catalog=None,clock=time.monotonic,rng=None):
        self.c=coordinator;self.terrain=terrain;self.emit=emit;self.clock=clock;self.rng=rng or random.Random()
        if catalog is None:
            from static.world_mobs.native_world_mob_catalog import catalog as original
            catalog=original()
        factory=getattr(terrain,'enable_world_names',None)
        self.world_names=factory() if callable(factory) else None
        self.league_cannons=None
        self.league_shade_attacks=None
        self.league_tower_layers=0
        self.league_unmatched=False
        self.league_siege_aura=0
        self.league_siege_aura_timed=False
        self.league_siege_aura_until=0
        self.league_routes=None
        self.catalog=catalog;self.serial=0;self.reset()
    @property
    def mall(self):return self.c.active[2]
    @property
    def store(self):return self.mall.store
    def reset(self):
        from native_career_wudu_tracking import cleanup as cleanup_tracking
        cleanup_tracking(self,scene_released=True)
        cleanup = self.league_cannons.close() if self.league_cannons is not None else []
        if self.league_shade_attacks is not None:
            cleanup.extend(self.league_shade_attacks.clear_debuff())
        cleanup.extend(self._set_league_team_buffs(0, False))
        cleanup.extend(self._set_league_siege_aura(0))
        if self.league_routes is not None:
            cleanup.extend(self.league_routes.project(None, 0))
        if self.world_names is not None:self.world_names.revoke()
        self.scene=None;self.map_id=None;self.points={};self.definitions={};self.entries={}
        self.family_scope=self.family_wave=self.family_drunk=None
        self.drunk_scope=None
        self.haihe_scope=self.haihe_phase=None
        self.haihe_targets=set();self.haihe_poll=0
        self.feitian_scope=self.feitian_panel=None
        self.feitian_targets=set();self.feitian_poll=0
        self.feitian_asleep=False
        self.xiaoye_scope = None
        self.story_instance = None
        self.league_instance = None
        self.manor_instance = None
        self.manor_guard_side = None
        self.manor_guards_active = False
        self.manor_guard_totals = {}
        self.manor_guard_poll = 0
        self.manor_guard_combat = None
        self.manor_raid_guard_point = None
        self.league_side = None
        self.league_totals = {}
        self.league_defended = frozenset()
        self.league_shade_points = frozenset()
        self.league_shade_winners = {}
        self.league_siege_point = None
        self.league_siege_announced = False
        self.league_siege_progress = None
        self.league_siege_seen = 0
        self.league_siege_poll = 0
        self.league_routes = None
        self.league_poll = 0
        self.league_combat = False
        self.league_decided = False
        self.league_archers = None
        self.league_cannons = None
        self.league_shade_attacks = None
        self.xiaoye_combat = False
        self.xiaoye_poll = 0
        self.xiaoye_attack_ready = {}
        self.xiaoye_attack_flow = 0
        self.xiaoye_attack_rng = random.Random()
        self.feitian_cast = None
        self.feitian_attack_ready = {}
        self.feitian_attack_flow = 0
        self.feitian_attack_rng = random.Random()
        self.haihe_attack_ready = {}
        self.haihe_attack_flow = 0
        self.haihe_attack_rng = random.Random()
        self.state={};self.heights={};self.pending=None;self.pending_deadline=0;self.retry_at=0
        self.casts={};self.cooldowns={};self.visible=set();self.resource=None;self.landings={}
        self.partner_assist_at=0
        self.partner_engagement=None
        self._dummy_pos_resync={}
        return cleanup
    def active(self):
        if not(self.resource and self.c.scene_ready and self.scene==self.c.npcs.scene
               and self.c.travel.location['map_id']==self.map_id):return False
        if self.family_scope is not None:
            from native_family import active_home
            return active_home(self.c)==self.family_scope[1]
        if self.drunk_scope is not None:
            visit=self.c.family_drunk.active_visit()
            return (visit is not None and visit['id']==self.drunk_scope[1]
                    and self.store.wall_clock()<visit['created']+DRUNK_STAY_SECONDS)
        if self.haihe_scope is not None:
            travel=self.store.state.travel
            context=travel['instance']
            if (context is None or context['id']!=self.haihe_scope or context['phase']!='active'
                    or travel['pending'] is not None or self.store.wall_clock()>=context['created']+haihe.DURATION):
                return False
            family=self.c.social.membership(self.mall.actor)['family_id']
            return bool(family and haihe.instance_id(family,context['created'])==self.haihe_scope)
        if self.feitian_scope is not None:
            travel=self.store.state.travel
            context=travel['instance']
            return bool(context and (context['id'],context['created'])==self.feitian_scope
                        and context['phase']=='active' and travel['pending'] is None)
        if self.xiaoye_scope is not None:
            travel = self.store.state.travel
            context = travel['instance']
            return bool(context and context['phase'] == 'active' and travel['pending'] is None
                        and (context['map_id'], context['created'], context.get('xiaoye_family')) == self.xiaoye_scope)
        if self.league_instance is not None:
            travel = self.store.state.travel
            context = travel['instance']
            return bool(context and context['id'] == self.league_instance
                        and context['phase'] == 'active' and travel['pending'] is None)
        if self.manor_instance is not None:
            return manor_battle.pvp_identity(self) is not None
        if self.story_instance is not None:
            travel = self.store.state.travel
            context = travel['instance']
            spec,stages = SYSTEM_STORY_SCENES[self.map_id]
            return bool(context and context['id']==self.story_instance and context['plane_id']==spec.plane
                        and context['phase']=='active' and travel['pending'] is None
                        and self.store.state.story_opening.get('quest') in stages)
        return not self.store.state.travel.get('instance')
    def scene_loaded(self,map_id):
        if self.scene==self.c.npcs.scene and self.map_id==map_id:return []
        leaves=[build_npc_leave(a) for a in sorted(self.visible)]
        leaves.extend(self.reset());self.scene=self.c.npcs.scene;self.map_id=map_id
        context=self.store.state.travel.get('instance')
        visitor_boss=None
        if context:
            if map_id==250014:
                from native_family import active_home
                family=active_home(self.c)
                if family is None:
                    visitor=self.c.family_drunk.active_visit()
                    if visitor is None:return leaves
                    self.drunk_scope=(self.scene,visitor['id'])
                    visitor_boss=self.c.family_drunk._scoped_boss(self)
                    resource=dict(points=[],definitions={})
                else:
                    self.family_scope=(self.scene,family)
                    from family_brewing_state import pirate_scene
                    resource=pirate_scene(self.c.role['level'])
            elif map_id==haihe.MAP and context['plane_id']==haihe.PLANE and context['phase']=='active':
                battle=self.c.social.haihe_battle(context['id'])
                if battle is None:return leaves
                self.haihe_scope=context['id']
                resource=haihe.scene(battle[0],self.haihe_scope)
            elif map_id==feitian.MAP and context['plane_id']==feitian.PLANE and context['phase']=='active':
                self.feitian_scope=context['id'],context['created']
                resource=feitian.scene()
            elif 'xiaoye_family' in context and map_id == context['map_id'] and context['phase'] == 'active':
                self.xiaoye_scope = map_id, context['created'], context['xiaoye_family']
                resource = xiaoye.scene(map_id)
            elif 'manor_match' in context and map_id == context['map_id'] and context['phase'] == 'active':
                self.manor_instance = context['id']
                side = manor_battle.pvp_identity(self)
                snapshot = self._manor_guard_snapshot(side)
                if snapshot:
                    from family_manor_guard_combat import GuardCombat

                    self.manor_guard_side = side
                    self.manor_guards_active = True
                    self.manor_guard_combat = GuardCombat(self)
                    resource = raid_guards.scene(side.site) if side.raid else manor_guards.scene(side.site, snapshot)
                else:
                    resource = dict(points=[], definitions={})
            elif 'league_match' in context and map_id == league.MAP and context['phase'] == 'active':
                from family_league_archers import GuardAttacks
                from family_league_cannons import CannonCrew
                from family_league_routes import LaneCommands
                from family_league_shades import UnmatchedAttacks
                self.league_instance = context['id']
                self.league_side = context['league_match']['side']
                self.league_archers = GuardAttacks(self)
                self.league_cannons = CannonCrew(self)
                self.league_routes = LaneCommands(self, context)
                self.league_shade_attacks = UnmatchedAttacks(self)
                entry = self.c.active[0].entry_skills
                if entry is not None:
                    entry.league_player_projection = self.league_player_combatant
                resource = league_towers.scene()
            elif map_id in SYSTEM_STORY_SCENES:
                from native_story_quick_scenes import owner as quick_scene_owner
                if quick_scene_owner(context) is not None:
                    return leaves
                spec,stages = SYSTEM_STORY_SCENES[map_id]
                if ((context['plane_id'],context['phase'])!=(spec.plane,'active')
                        or self.store.state.story_opening.get('quest') not in stages):
                    return leaves
                self.story_instance = context['id']
                resource = dict(points=[],definitions={})
            else:return leaves
        else:resource=self.catalog.map(map_id)
        from story_opening import SCHOOL_BATTLE_MAPS,SCHOOLS
        school = SCHOOLS.get(self.c.profile['id'],{})
        school_battle = (map_id in SCHOOL_BATTLE_MAPS and self.c.profile['id'] == SCHOOL_BATTLE_MAPS[map_id]
                         or map_id==10010 and (5407 in school.get('hangzhou',()) or 10803 in school.get('jiangnan',()))
                         or map_id==10011 and 7350 in school.get('jiangnan',())
                         or map_id==11111 and 9012 in school.get('jiangnan',()))
        if resource is None and (school_battle or map_id==13950 and self.c.profile['id']==11):
            resource=dict(map_id=map_id,definitions={},points=[])
        if resource is None:
            if self.c.profile.get('_description_semantics_enabled')is not True:return leaves
            # A real public scene without spawn material still owns player
            # resources, cooldowns and self effects. Its empty registry grants
            # no NPC, target, spawn, hostility, damage or fabricated catalog.
            self.resource=dict(definitions={},points=[],empty_description_scope=True)
            self.state=dict(map_id=map_id,scene=self.scene,owner=self.mall.actor,mobs={},receipts=[],deaths=[])
            if self.terrain and not self.c.npcs.ready:self.terrain.activate(self.scene,self.mall.actor,map_id)
            self.emit('career_empty_public_scope_ready',map_id=map_id,policy='existing-player-owner-empty-target-registry')
            return leaves
        self.resource=resource;self.definitions=dict(resource['definitions'])
        self.points={str(p['point_id']):p for p in resource['points']
            if self.definitions[p['definition_key']].get('native_verified') is True
            and self.definitions[p['definition_key']].get('spawn_allowed',True)}
        excluded = len(resource['points']) - len(self.points)
        if school_battle or self.story_instance is not None:
            from story_opening import add_story_mobs
            add_story_mobs(self)

        self.state=dict(map_id=map_id,scene=self.scene,owner=self.mall.actor,mobs={},receipts=[],deaths=[])
        if visitor_boss is not None:
            self.set_family_drunk(visitor_boss)
        if self.terrain and not self.c.npcs.ready:self.terrain.activate(self.scene,self.mall.actor,map_id)
        from camp_protocol import build_camp_info
        values=[0]*256;flags=bytearray(32)
        if (map_id==13950 and self.c.profile['id']==11) or (map_id==10003 and self.c.profile['id']==3):
            values[9]=-1200;flags[1]|=2
        for p in self.points.values():
            if self.league_side is not None and p['league_side'] == self.league_side:
                continue
            if self.manor_guard_side is not None and self.manor_guard_side.side == 2:
                continue
            camp=self.definitions[p['definition_key']]['camp']
            values[camp]=-1200;flags[camp//8]|=1<<(camp%8)
        self.emit('world_mobs_ready',map_id=map_id,points=len(self.points),excluded_unverified=excluded,
                  policy=POLICY,selection='explicit-selected-hostile',loot='not-inferred')
        return [*leaves,build_camp_info(values,bytes(flags),required_camp_ids=range(256))]
    def _sample(self):
        return self.entry_sample(self.scene,self.mall.actor,self.map_id)
    def entry_sample(self,scene,actor,map_id):
        if self.terrain is None:return None
        pose=getattr(self,'_basic_attack_pose',None)
        if pose is not None:
            scope,sample=pose
            if scope==(scene,actor,map_id):
                return copy.deepcopy(sample)
            return None
        return self.terrain.player_sample(scene,actor,map_id)
    @contextmanager
    def basic_attack_pose(self):
        """一次同步施放或结算使用同一份原生位置采样。"""
        previous=getattr(self,'_basic_attack_pose',None)
        if previous is not None:
            yield
            return
        scope=(self.scene,self.mall.actor,self.map_id)
        self._basic_attack_pose=(scope,self._sample())
        try:yield
        finally:self._basic_attack_pose=None
    def _definition(self,p):return self.definitions[p['definition_key']]
    def spawn_training_dummy(self,mode='normal'):
        """Spawn an official Yanwu training dummy (10112320/10112322) 3.5m ahead on any public map."""
        if not self.active():
            raise ValueError('召唤木桩仅在角色进入大世界地图后可用（请先离开话本）')
        sample=self._sample()
        if sample is None and self.terrain is not None:
            sample=self.terrain.player_sample(self.scene,self.mall.actor,self.map_id,fresh=False)
        if sample is None:
            raise ValueError('当前未能读取角色实时坐标，请稍微移动一下再试')
        from native_yanwu import resources as yanwu_resources
        template_id=10112322 if mode=='boss' else 10112320
        ydata=yanwu_resources()
        ydef=ydata['definitions'][str(template_id)]
        ynat=ydata['native_definitions'][str(template_id)]
        attrs=ydef['attributes']
        hp_max=int(attrs['nMAX_HP']);dingli_max=int(attrs.get('nMAX_DINGLI',0))
        camp=int(attrs.get('dwGang',9));nature=int(attrs.get('dwAttitude',3))
        level=int(attrs.get('nLevel',110));name=ynat['name']
        pos=sample['physical_position'];wire=sample['position'];layer=wire[3]
        facing_info=sample.get('native_facing') or {}
        heading=facing_info.get('radians') if isinstance(facing_info.get('radians'),(int,float)) and math.isfinite(facing_info.get('radians')) else 0.0
        dist=350.0
        dx=round(pos[0]+math.cos(heading)*dist);dy=round(pos[1]+math.sin(heading)*dist)
        dummy_heading=(heading+math.pi)%(2*math.pi)
        key='990001'
        packets=[]
        old_entry=self.entries.get(key)
        gen=1
        if old_entry is not None:
            gen=old_entry['generation']+1
            if old_entry['actor'] in self.visible:
                packets.append(self._leave(old_entry['actor']))
            self.state['mobs'].pop(old_entry['actor'],None)
        defn=dict(
            template_id=template_id,id=template_id,name=name,level=level,hp=hp_max,
            camp=camp,nature=nature,attributes=attrs,original_definition=ydef,
            native_verified=True,spawn_allowed=True,
        )
        point=dict(
            point_id=key,source_point=990001,instance_id=990001,template_id=template_id,definition_key=key,
            x=dx,y=dy,z=pos[2],layer=layer,heading_radians=dummy_heading,
            respawn_seconds=1.0,auto_respawn=True,
        )
        self.definitions[key]=defn
        self.points[key]=point
        self.heights[key]=dict(physical_z=float(pos[2]),wire_z=int(wire[2]))
        actor=self._actor_id(key,gen)
        entry=dict(
            key=key,point_id=key,generation=gen,actor=actor,alive=True,
            hp=(hp_max,hp_max),dingli=(dingli_max,dingli_max),dead_at=None,respawn_at=None,
        )
        self.entries[key]=entry
        mob=dict(
            entry,map_id=self.map_id,scene=self.scene,template_id=template_id,
            service=False,enemy=True,visible=True,
            physical_position=(dx,dy,float(pos[2]),layer),
            wire_position=(dx,dy,int(wire[2]),layer),
            original_definition=ydef,
            owned_facing_radians=float(dummy_heading),owned_facing_verified=True,
            owned_facing_origin='server-authored original NpcSpawn direction;not client observation',
        )
        from camp_protocol import build_camp_info
        values=[0]*256;flags=bytearray(32)
        for p in self.points.values():
            c_id=self.definitions[p['definition_key']]['camp']
            values[c_id]=-1200;flags[c_id//8]|=1<<(c_id%8)
        values[camp]=-1200;flags[camp//8]|=1<<(camp%8)
        packets.append(build_camp_info(values,bytes(flags),required_camp_ids=range(256)))
        spawn=NpcSpawn(actor,template_id,dx,dy,int(wire[2]),layer=layer,name=name,
                       direction=dummy_heading,level=level,instance_id=990001,
                       hp=(hp_max,hp_max),camp=camp,nature=nature)
        packets.extend(spawn_feedback(spawn,dingli=(dingli_max,dingli_max)))
        import native_pve_boss_engine as pve_engine
        packets.extend(pve_engine.init_world_mob(mob))
        packets.extend(self._dummy_born_buffs(mob))
        self.state['mobs'][actor]=mob
        self.visible.add(actor)
        self._dummy_pos_resync.pop(actor,None)
        self._request_world_name(entry,point)
        self.emit('world_mob_spawned',actor=actor,template=template_id,point=990001,map_id=self.map_id,
                  name=name,generation=gen,hp=(hp_max,hp_max),position=mob['wire_position'],gm_dummy=True)
        return packets
    @staticmethod
    def _dummy_born_buffs(mob):
        """Apply official Yanwu born_actions buffs (e.g. 1002 StatusBind / 1036 / 2122) to GM dummy.

        Buff 1002 officially carries ModifyStatus(StatusBind, 1) -> native status 12 (E_ST_BIND).
        GM training dummies (point 990001) also keep server-side control_immune=True so neither
        server knockback paths nor client SkillBehavior defender MoveBehavior (overridden via
        15F tag 35 -> 8004) can knock them away or trigger rubber-banding.
        """
        ydef=mob.get('original_definition') or {}
        actions=ydef.get('born_actions') or ()
        actor=mob['actor']
        already_bati=bool(mob.get('pve_bati_active'))
        born=[];packets=[]
        for action in actions:
            if (action.get('attributes') or {}).get('mName')!='AddBuff':continue
            params={p['mName']:p['mValue'] for p in action.get('params') or ()}
            buff=int(params['sBuffID'])
            born.append(buff)
            if buff==2122 and already_bati:continue
            statuses=((12,1),) if buff==1002 else ()
            packets.append(build_buff_add(actor,buff,actor,0x59570000+len(born),0,statuses=statuses,run_forever=True))
        if mob.get('point_id')=='990001':
            mob['control_immune']=True
        if born:
            mob['born_buffs']=born
            if 2122 in born:
                mob['control_immune']=True
                mob['super_armor']=True
        return packets
    def _apply_control_immune_hurt_behavior(self,packets):
        """Override defender hurt behavior via native 15F tag 35 (8004) for control-immune mobs.

        Client CHorzMoveBehavior/CMove3DBehavior executes defender knockback unconditionally on
        default 15F casts regardless of buff 2122; native 15F tag 35 (stEffectChangeHurtBehavior)
        with official behavior 8004 replaces the defender's hurt behavior with zero-displacement
        bati hit feedback while keeping caster animations and 1.0x native damage intact.
        """
        if not packets:
            return packets
        mobs=self.state.get('mobs') or {}
        if not mobs:
            return packets
        from native_dungeon_packets import BATI_HURT_BEHAVIOR_ID,with_hurt_behavior
        overrides={actor:BATI_HURT_BEHAVIOR_ID for actor,mob in mobs.items()
                   if mob.get('control_immune') or mob.get('point_id')=='990001'}
        if not overrides:
            return packets
        out=[]
        for packet in packets:
            if (isinstance(packet,(bytes,bytearray)) and len(packet)>=46
                    and packet[4:8]==b'\x00\x00\x01\x5f'):
                try:
                    packet=with_hurt_behavior(bytes(packet),overrides)
                except ValueError:
                    pass
            out.append(packet)
        return out
    def _schedule_dummy_pos_resync(self,mob,now):
        if mob.get('point_id')!='990001' or mob.get('control_immune'):return
        actor=mob['actor']
        if not mob.get('alive'):
            self._dummy_pos_resync.pop(actor,None)
            return
        gen=mob['generation']
        prev=self._dummy_pos_resync.get(actor)
        if prev is not None and prev[0]==gen and prev[1]:
            times=sorted({prev[1][0],now+0.45,now+0.90})
        else:
            times=[now+0.12,now+0.45,now+0.90]
        self._dummy_pos_resync[actor]=(gen,times)
    def _poll_dummy_pos_resync(self,now):
        if not self._dummy_pos_resync:return []
        from native_career_target_runtime import blocks_ai
        from native_dungeon_packets import build_npc_stop
        entry=getattr(self.c.active[0],'entry_skills',None) if self.c.active else None
        packets=[]
        mobs=self.state.get('mobs') or {}
        for actor,(gen,times) in list(self._dummy_pos_resync.items()):
            mob=mobs.get(actor)
            if actor not in self.visible or mob is None or not mob.get('alive') or mob.get('generation')!=gen:
                self._dummy_pos_resync.pop(actor,None)
                continue
            if blocks_ai(self,entry,actor):
                continue
            if not any(t<=now for t in times):
                continue
            remaining=[t for t in times if t>now]
            if remaining:
                self._dummy_pos_resync[actor]=(gen,remaining)
            else:
                self._dummy_pos_resync.pop(actor,None)
            wire=mob['wire_position']
            pos=(round(wire[0]),round(wire[1]),round(wire[2]),int(wire[3]))
            direction=float(mob.get('owned_facing_radians',0.0))
            packets.append(build_npc_stop(actor,pos,direction))
        return packets
    def remove_training_dummy(self):
        """Remove the GM-summoned training dummy if present."""
        packets=[]
        for key in ('990001','gm_training_dummy'):
            old_entry=self.entries.pop(key,None)
            self.points.pop(key,None)
            self.definitions.pop(key,None)
            self.heights.pop(key,None)
            if old_entry is not None:
                self._dummy_pos_resync.pop(old_entry['actor'],None)
                if old_entry['actor'] in self.visible:
                    packets.append(self._leave(old_entry['actor']))
                self.state['mobs'].pop(old_entry['actor'],None)
        return packets
    def set_family_wave(self,wave):
        if wave==self.family_wave:return []
        boss_key=self.family_drunk.key if self.family_drunk is not None else None
        packets=[self._leave(actor) for actor in sorted(self.visible) if self.state['mobs'][actor]['point_id']!=boss_key]
        self.family_wave=wave
        self.entries={key:entry for key,entry in self.entries.items() if key==boss_key}
        return packets

    def set_family_drunk(self,view):
        old=self.family_drunk
        packets=[]
        if old is not None and (view is None or old.token!=view.token):
            key=old.key
            entry=self.entries.pop(key,None)
            if entry is not None and entry['actor'] in self.visible:packets.append(self._leave(entry['actor']))
            self.points.pop(key,None)
            self.definitions.pop(old.point['definition_key'],None)
        self.family_drunk=view
        if view is None:return packets
        key=view.key
        if view.hp[0] and key not in self.points:
            self.points[key]=dict(view.point,family_drunk=True)
            self.definitions[view.point['definition_key']]=view.definition
        if key not in self.points:return packets
        entry=self._entry(key)
        if entry['hp']==view.hp and entry['dingli']==view.dingli:return packets
        was_alive=entry['alive']
        entry.update(hp=view.hp,dingli=view.dingli,alive=bool(view.hp[0]))
        if was_alive and not entry['alive']:entry['dead_at']=self.clock()
        actor=entry['actor']
        if actor in self.visible:
            self.state['mobs'][actor].update(hp=view.hp,dingli=view.dingli,alive=entry['alive'])
            packets.append(build_unit_powers(actor,hp=view.hp,dingli=view.dingli))
            if was_alive and not entry['alive']:
                packets.append(build_unit_dead(actor,timestamp=int(self.store.wall_clock())))
        return packets

    def _actor_id(self,key,generation):
        if self.haihe_scope is not None:
            scene=f'haihe:{self.haihe_scope}'
        elif self.feitian_scope is not None:
            scene=f'feitian:{self.feitian_scope[0]}'
        elif self.xiaoye_scope is not None:
            scene = f'xiaoye:{xiaoye.instance_id(*self.xiaoye_scope[:2])}'
        elif self.league_instance is not None:
            scene = f'family-league:{self.league_instance}'
        elif self.manor_guard_side is not None:
            scene = f'family-manor:{self.manor_instance}'
        elif self.family_drunk is not None and key==self.family_drunk.key:
            scene=f'{self.scene}:{self.family_drunk.token}'
        else:
            scene=f'{self.scene}:{self.family_wave}' if self.family_scope is not None else self.scene
        return actor_id(scene,self.map_id,key,generation)

    def _entry(self,key,credit_floor=0):
        if key not in self.entries:
            p=self.points[key];d=self._definition(p);attrs=d['attributes']
            self.entries[key]=dict(point_id=key,generation=1,actor=self._actor_id(key,1),
                hp=(d['hp'],d['hp']),dingli=(int(attrs.get('nMAX_DINGLI',0)),)*2,alive=True,
                dead_at=None,respawn_at=None)
            if self.family_scope is not None:self.entries[key]['credit_floor']=credit_floor
        return self.entries[key]
    def _leave(self,actor):
        from native_career_wudu_tracking import cleanup as cleanup_tracking
        # NPCLeave destroys its Buff view; discard old-object removal packets.
        cleanup_tracking(self,actor)
        self._dummy_pos_resync.pop(actor,None)
        self.visible.discard(actor);self.state['mobs'].pop(actor,None)
        return build_npc_leave(actor)
    def _request_world_name(self,entry,point):
        if self.world_names is None:return
        try:
            token=self.world_names.request(self.scene,self.mall.actor,self.map_id,
                entry['actor'],point['template_id'],entry['generation'])
        except Exception as error:
            self.emit('world_mob_name_request_failed',scene=self.scene,actor=self.mall.actor,map_id=self.map_id,
                target=entry['actor'],template_id=point['template_id'],generation=entry['generation'],reason=str(error))
            return
        self.emit('world_mob_name_requested' if token else 'world_mob_name_request_unavailable',
            token=token,scene=self.scene,actor=self.mall.actor,map_id=self.map_id,target=entry['actor'],
            template_id=point['template_id'],generation=entry['generation'])
    def _poll_world_names(self):
        if self.world_names is not None:
            for event in self.world_names.take_events():
                self.emit('world_mob_name_result',**{k:v for k,v in event.items() if k!='kind'})

    def _sync_guild_boss_powers(self, totals, tick, now):
        defeated=set();packets=[]
        for key,point in self.points.items():
            entry=self._entry(key)
            definition=self._definition(point)
            hp_max,dp_max=definition['hp'],definition['attributes']['nMAX_DINGLI']
            lost_hp,lost_dp=totals.get(key,(0,0))[:2]
            hp,dp=(max(0,hp_max-lost_hp),hp_max),(max(0,dp_max-lost_dp),dp_max)
            if not hp[0]:defeated.add(key)
            if (entry['hp'],entry['dingli'])==(hp,dp):continue
            lethal=entry['alive'] and not hp[0]
            entry.update(hp=hp,dingli=dp,alive=bool(hp[0]))
            if lethal:entry['dead_at']=tick
            actor=entry['actor']
            if actor in self.visible:
                self.state['mobs'][actor].update(hp=hp,dingli=dp,alive=entry['alive'])
                packets.append(build_unit_powers(actor,hp=hp,dingli=dp))
                if lethal:packets.append(build_unit_dead(actor,timestamp=now))
        return defeated,packets

    def sync_xiaoye(self, tick, *, force=False):
        now = int(self.store.wall_clock())
        map_id, week, _ = self.xiaoye_scope
        if (not force and tick < self.xiaoye_poll
                and self.xiaoye_combat == xiaoye.in_combat(xiaoye.battle_for_map(map_id), week, now)):
            return []
        self.xiaoye_poll = tick + 0.4
        totals = self.c.social.xiaoye_battle(self.xiaoye_scope)
        self.xiaoye_combat = totals is not None
        if totals is None:
            return [self._leave(actor) for actor in sorted(self.visible)]
        return self._sync_guild_boss_powers(totals, tick, now)[1]

    def _league_defense(self):
        match, owner = league.pvp_identity(self), self.c.player_combat
        if match is None or owner is None:
            return frozenset()
        teams = owner.league_views(match)
        positions = tuple([view.physical for view in teams[guild]] for guild in match.pair)
        defended = league_towers.defended_towers(positions)
        pose = self._league_escort_pose()
        if pose is not None:
            point = self.league_siege_point
            side = league_towers.TARGETS[point].side
            allies = sum(league_siege.close_to_escort(position, pose.physical) for position in positions[side - 1])
            if allies >= league_siege.SHIELD_REQUIRED:
                defended |= {point}
        return defended

    def _sync_league_towers(self, tick, defended, *, force=False, advance_siege=False):
        import family_league_shades as shades

        match = league.pvp_identity(self)
        now_ms = int(self.store.wall_clock()*1000)
        now = now_ms//1000
        combat = match is not None and league.round_phase(match.week, now, match.round_no) == 2
        shade_points = shades.active_points(match.week, match.round_no, now) if combat else frozenset()
        siege_point = league_siege.active_point(match.week, match.round_no, now, self.league_totals,
                                                self.league_shade_winners) if combat else None
        siege_tick = advance_siege and tick >= self.league_siege_poll
        if not combat:
            defended = frozenset()
        if (not force and tick < self.league_poll and combat == self.league_combat and defended == self.league_defended
                and shade_points == self.league_shade_points and siege_point == self.league_siege_point
                and not (siege_tick and siege_point in league_siege.ROUTES)):
            return []
        self.league_poll = tick + .4
        battle, self.league_shade_winners, self.league_siege_progress = self.c.social.league_snapshot(self.league_instance)
        self.league_totals = battle[1]
        self.league_routes.refresh(league_siege.NEUTRAL in self.league_shade_winners)
        self.league_decided = bool(league_towers.base_fallen_at(self.league_totals))
        if siege_tick and combat and not self.league_decided and league_siege.NEUTRAL in self.league_shade_winners:
            self.league_siege_poll = tick + .4
            self._advance_league_siege(now_ms, defended)
            self.league_decided = bool(league_towers.base_fallen_at(self.league_totals))
        self.league_combat = combat and not self.league_decided
        self.league_defended = defended if self.league_combat else frozenset()
        self.league_shade_points = shade_points if self.league_combat else frozenset()
        self.league_siege_point = (league_siege.active_point(match.week, match.round_no, now, self.league_totals,
                                                            self.league_shade_winners) if self.league_combat else None)
        _, packets = self._sync_guild_boss_powers(self.league_totals, tick, now)
        packets.extend(self.league_routes.project(match if self.league_combat else None, now_ms))
        packets.extend(self._league_siege_feedback(now_ms))
        packets.extend(self._sync_league_team_buffs())
        if self.league_siege_point in league_siege.ROUTES and not self.league_siege_announced:
            from intro_protocol import build_generic_event

            won = self.league_shade_winners[league_siege.NEUTRAL] == self.league_side
            packets.append(build_generic_event(1, league.EVENT, league_siege.WIN_NOTICE if won else league_siege.LOSS_NOTICE))
            self.league_siege_announced = True
        if not self.league_combat or not self.store.state.powers[0][0]:
            packets.extend(self._set_league_siege_aura(0))
        for actor in sorted(self.visible):
            mob = self.state['mobs'][actor]
            point = mob['point_id']
            if (point in shades.WAVES and point not in self.league_shade_points
                    or point in league_siege.POINTS and point != self.league_siege_point):
                packets.append(self._leave(actor))
            else:
                packets.extend(self._project_league_target(mob))
        return packets

    def _advance_league_siege(self, now_ms, defended):
        side = self.league_shade_winners[league_siege.NEUTRAL]
        captured = self.league_totals[league_siege.NEUTRAL][2]
        progress = league_siege.attack(side, captured, now_ms, self.league_totals, defended, self.league_siege_progress,
                                       lane=self.league_routes.lane(side))
        if progress is None:
            return
        try:
            league_siege.save(self.c.social.root, self.league_instance, progress)
        except OSError as error:
            self.emit('family_league_siege_save_failed', instance=self.league_instance, reason=str(error))
            return
        self.league_siege_progress = progress
        strike = progress.last
        if strike.hp:
            prior_hp, prior_dp, _ = self.league_totals.get(strike.point, (0, 0, 0))
            self.league_totals[strike.point] = prior_hp+strike.hp, prior_dp, progress.damage[strike.point][2]

    def _league_siege_feedback(self, now_ms):
        progress = self.league_siege_progress
        if progress is None or progress.last.at_ms <= self.league_siege_seen:
            return []
        strike = progress.last
        if now_ms - strike.at_ms >= league_siege.ATTACK_INTERVAL_MS:
            self.league_siege_seen = strike.at_ms
            return []
        escort = league_siege.ESCORTS[progress.side]
        source, target = self.entries[escort]['actor'], self.entries[strike.point]['actor']
        if source not in self.visible or target not in self.visible:
            return []
        pose = league_siege.position(escort, progress.captured, strike.at_ms/1000, progress.first_attack_ms,
                                      lane=self.league_routes.lane(progress.side))
        tower = league_towers.TARGETS[strike.point]
        facing = math.atan2(tower.y-pose.physical[1], tower.x-pose.physical[0])
        flow = strike.at_ms & 65535
        packet = build_cast_visual_probe(league_siege.ATTACK, source, flow, routine=0x101, target=target,
                                         caster_direction=facing)
        if strike.hp:
            hp = tower.hp - self.league_totals[strike.point][0]
            packet = append_damage_feedback(packet, [(target, strike.hp, hp, 0)])
        self.league_siege_seen = strike.at_ms
        return [packet]

    def _sync_league_team_buffs(self):
        from family_league_shades import WAVES

        layers = (min(league_towers.TEAM_STAT_CAP, league_towers.demolished_towers(self.league_totals, self.league_side))
                  if self.league_combat else 0)
        unmatched = self.league_combat and any(self.league_shade_winners.get(point) == self.league_side for point in WAVES)
        return self._set_league_team_buffs(layers, unmatched)

    def _set_league_team_buffs(self, layers, unmatched):
        from family_league_shades import VICTORY_BUFF

        if (layers, unmatched) == (self.league_tower_layers, self.league_unmatched):
            return []
        actor = self.state['owner']
        packets = []
        if layers != self.league_tower_layers:
            if self.league_tower_layers:
                packets.extend(build_buff_remove(actor, buff, buff) for buff in league_towers.TEAM_STAT_BUFFS)
            if layers:
                packets.extend(build_buff_add(actor, buff, actor, buff, 0, layers=layers, run_forever=True)
                               for buff in league_towers.TEAM_STAT_BUFFS)
        if unmatched != self.league_unmatched:
            packets.append(build_buff_add(actor, VICTORY_BUFF, actor, VICTORY_BUFF, 0, run_forever=True)
                           if unmatched else build_buff_remove(actor, VICTORY_BUFF, VICTORY_BUFF))
        self.league_tower_layers, self.league_unmatched = layers, unmatched
        return packets

    def league_player_combatant(self, combatant):
        if self.league_shade_attacks is not None and league.pvp_identity(self) is not None:
            aura = self.league_has_siege_aura(combatant.position)
            combatant = league_towers.team_stat_bonus(combatant, self.league_tower_layers, self.league_unmatched, aura)
            return self.league_shade_attacks.apply_debuff(combatant, self.clock())
        return combatant

    def _league_escort_pose(self):
        point = self.league_siege_point
        if point not in league_siege.ROUTES or self.league_totals.get(point, (0, 0, 0))[2]:
            return None
        progress = self.league_siege_progress
        return league_siege.position(point, self.league_totals[league_siege.NEUTRAL][2], self.store.wall_clock(),
                                      progress.first_attack_ms if progress else 0,
                                      lane=self.league_routes.lane(self.league_shade_winners[league_siege.NEUTRAL]))

    def _league_siege_aura_source(self, position):
        point = self.league_siege_point
        if (point != league_siege.ESCORTS[self.league_side]
                or not self.store.state.powers[0][0]):
            return 0
        pose = self._league_escort_pose()
        if pose is None or not league_siege.close_to_escort(position, pose.physical):
            return 0
        return self.entries[point]['actor']

    def league_has_siege_aura(self, position):
        return bool(self.store.state.powers[0][0] and (self._league_siege_aura_source(position)
                    or self.clock() < self.league_siege_aura_until))

    def _poll_league_siege_aura(self, position, now):
        if self.league_combat and self.store.state.powers[0][0]:
            source = self._league_siege_aura_source(position) if position is not None else 0
            if source:
                self.league_siege_aura_until = now + league_siege.AURA_LINGER_SECONDS
                return self._set_league_siege_aura(source)
            if now < self.league_siege_aura_until:
                if not self.league_siege_aura_timed:
                    self.league_siege_aura_until = now + league_siege.AURA_LINGER_SECONDS
                return self._set_league_siege_aura(self.league_siege_aura,
                    remaining_ms=league_siege.AURA_LINGER_SECONDS*1000)
        return self._set_league_siege_aura(0)

    def _set_league_siege_aura(self, actor, *, remaining_ms=0):
        if not actor:
            self.league_siege_aura_until = 0
        timed = bool(remaining_ms)
        if (self.league_siege_aura, self.league_siege_aura_timed) == (actor, timed):
            return []
        buff = league_siege.AURA_BUFF
        owner = self.state['owner']
        packets = [build_buff_remove(owner, buff, buff)] if self.league_siege_aura else []
        if actor:
            packets.append(build_buff_add(owner, buff, actor, buff, remaining_ms, run_forever=not timed))
        self.league_siege_aura = actor
        self.league_siege_aura_timed = timed
        return packets

    def _move_league_escort(self, mob, pose, factor):
        from native_dungeon_packets import build_npc_move, build_npc_stop, build_npc_walk_speed

        x, y, z = pose.physical
        wire = x, y, int(z/factor), 0
        tx, ty, tz = pose.destination
        end = tx, ty, int(tz/factor), 0
        mob.update(physical_position=(*pose.physical, 0), wire_position=wire,
                   owned_facing_radians=pose.direction, owned_facing_verified=True,
                   owned_facing_origin='server-authored league patrol')
        motion = end, wire != end, pose.speed
        if mob.get('league_escort_motion') == motion:
            return []
        mob['league_escort_motion'] = motion
        rid = mob['actor']
        if wire == end:
            return [build_npc_stop(rid, wire, pose.direction)]
        return [build_npc_walk_speed(rid, pose.speed), build_npc_move(rid, wire, end, pose.direction, speed=pose.speed)]

    def _project_league_target(self, mob):
        target = league_towers.TARGETS[mob['point_id']]
        mob['enemy'] = self.league_combat and target.side != self.league_side
        if target.kind == 'base':
            guards = league_towers.guard_count(self.league_totals, target.side)
            mob['league_base_guards'] = guards
        if target.kind == 'siege_escort':
            mob['league_damage_bonus'] = ((self.state['owner'], league_siege.UNMATCHED_ESCORT_BONUS)
                                          if mob['enemy'] and self.league_unmatched else ())
        previous = mob.get('league_defense_buff', 0)
        buff = 0
        if self.league_combat and mob['alive'] and target.point in self.league_defended:
            buff = league_siege.SHIELD_BUFF if target.kind == 'siege_escort' else league_towers.DEFENSE_BUFFS[target.kind]
        mob['league_defense_buff'] = buff
        if previous == buff:
            return []
        actor = mob['actor']
        if buff:
            return [build_buff_add(actor, buff, actor, buff, 0, run_forever=True)]
        return [build_buff_remove(actor, previous, previous)]

    def _sync_haihe(self, tick):
        if tick < self.haihe_poll:
            return []
        self.haihe_poll=tick+0.4
        battle=self.c.social.haihe_battle(self.haihe_scope)
        if battle is None:
            self.haihe_targets.clear()
            self.haihe_phase = None
            return []
        _, totals=battle
        context=self.store.state.travel['instance']
        now=int(self.store.wall_clock())
        defeated,packets=self._sync_guild_boss_powers(totals,tick,now)
        phases=haihe.phases(self.haihe_scope)
        preparing=now < context['created']+haihe.PREPARATION
        stage=-1 if preparing else next((i for i,rows in enumerate(phases)
            if any(key not in defeated for _,key in rows)),len(phases))
        phase=phases[stage] if 0<=stage<len(phases) else ()
        self.haihe_targets={key for _,key in phase if key not in defeated}
        panel=(stage,frozenset(defeated))
        if panel==self.haihe_phase:return packets
        from native_system_chat import build_system_chat
        from static.dungeons.designer_event_protocol import full_data, notify_section

        values=[0]*32
        values[haihe.COUNTDOWN_SLOT - 1] = haihe.seconds_left(context['created'], now)
        for step in phases:
            for slot,point in step:
                values[slot-1]=int(point in defeated)
        packets.append(full_data(haihe.EVENT,context['created'],event_ints=values))
        if self.haihe_phase is None or self.haihe_phase[0]!=stage:
            if preparing:
                section = 12
                message = '帮派荡寇正在准备，首领将在开启两分钟后出现。'
            elif not phase:
                section = 7
                message = '本帮已击败血战海河洲的全部首领。'
            else:
                section = haihe.combat_panels(self.haihe_scope)[stage]
                locations=[]
                for _,key in phase:
                    point=self.points[key]
                    name=self._definition(point)['name']
                    locations.append(f"{name}（{point['x']//100}，{point['y']//100}）")
                message='当前首领：'+'、'.join(locations)
            packets.append(notify_section(section, context['created']))
            packets.append(build_system_chat(message,server_time=now))
        self.haihe_phase=panel
        return packets

    def _sync_feitian(self, tick, *, force=False):
        if not force and tick < self.feitian_poll:
            return []
        self.feitian_poll=tick+0.4
        now=int(self.store.wall_clock())
        battle=self.c.social.feitian_battle(self.feitian_scope,now)
        if battle is None:
            self.feitian_targets.clear()
            self.feitian_asleep=False
            return [self._leave(actor) for actor in sorted(self.visible)]
        from intro_protocol import build_generic_event
        from static.dungeons.designer_event_protocol import full_data, notify_section

        totals,family,_=battle
        elite=self.mall.actor in family['elites']
        defeated,packets=self._sync_guild_boss_powers(totals,tick,now)
        section,self.feitian_targets=feitian.encounter_state(totals,now,elite)
        asleep=bool(self.feitian_targets & feitian.GUARDS.keys())
        tianshu=self.entries[feitian.TIANSHU_POINT]['actor']
        if self.feitian_asleep and not asleep and tianshu in self.visible:
            self.state['mobs'][tianshu]['enemy']=True
            packets.extend(build_buff_remove(tianshu,buff,buff) for buff in feitian.TIANSHU_BUFFS)
        self.feitian_asleep=asleep
        king=self.entries[feitian.KING_POINT]
        if not elite and king['alive'] and king['actor'] in self.visible:
            packets.append(self._leave(king['actor']))
        panel=(section,frozenset(defeated & feitian.BOSS_POINTS))
        previous=self.feitian_panel
        if panel==previous:
            return packets
        values=[0]*32
        for key,_,_,slot,killed,next_notice,*_ in feitian.WAVES:
            values[slot-1]=int(key in defeated)
            if previous is not None and key in defeated and key not in previous[1]:
                packets.append(build_generic_event(1,feitian.EVENT,killed))
                if next_notice is not None:
                    packets.append(build_generic_event(1,feitian.EVENT,next_notice))
        values[feitian.KING_SLOT-1]=int(feitian.KING_POINT in defeated)
        if previous is not None and feitian.KING_POINT in defeated - previous[1]:
            packets.append(build_generic_event(1,feitian.EVENT,feitian.KING_DEATH))
        opened=self.feitian_scope[1]
        packets.append(full_data(feitian.EVENT,opened,event_ints=values))
        if previous is None or section!=previous[0]:
            packets.append(notify_section(section,opened))
        self.feitian_panel=panel
        return packets

    def _haihe_counterattack(self, sample, now):
        from native_family_npc_combat import strike

        if not self.store.state.powers[0][0]:
            return []
        scope = self.haihe_scope
        dealt = self.store.state.social['haihe_damage'].get(f'{scope:016x}', {})
        for point in sorted(self.haihe_targets.intersection(dealt)):
            entry = self.entries[point]
            actor = entry['actor']
            attack = haihe.DIRECT_ATTACKS.get(self.points[point]['template_id'])
            if not attack or actor not in self.visible or now < self.haihe_attack_ready.get(actor, 0):
                continue
            skill, limit = attack

            def still_active():
                current = self.c.social.haihe_battle(scope)
                return current is not None and current[1].get(point, (0, 0))[0] < entry['hp'][1]

            flow = self.haihe_attack_flow + 1
            rng = copy.deepcopy(self.haihe_attack_rng)
            result = strike(self, sample, actor, skill, now, flow, rng, event='family_haihe', encounter=scope,
                            confirm=still_active, limit=limit)
            if result is not None:
                packets, self.haihe_attack_ready[actor], _ = result
                if packets:
                    self.haihe_attack_flow, self.haihe_attack_rng = flow, rng
                return packets
        return []

    def _xiaoye_counterattack(self, sample, now):
        from native_family_npc_combat import strike

        if not self.xiaoye_combat or not self.store.state.powers[0][0]:
            return []
        scope = self.xiaoye_scope
        _, week, guild = scope
        dealt = self.store.state.social['xiaoye_damage'].get(str(week), {}).get(f'{guild:016x}', {})
        for point, row in self.points.items():
            if row['area_id'] not in dealt:
                continue
            entry = self.entries[point]
            actor = entry['actor']
            if actor not in self.visible or not entry['alive'] or now < self.xiaoye_attack_ready.get(actor, 0):
                continue

            def still_active():
                totals = self.c.social.xiaoye_battle(scope)
                return totals is not None and totals.get(point, (0, 0))[0] < entry['hp'][1]

            flow = self.xiaoye_attack_flow + 1
            rng = copy.deepcopy(self.xiaoye_attack_rng)
            result = strike(self, sample, actor, xiaoye.OFFLINE_BASIC_ATTACK, now, flow, rng,
                            event='family_xiaoye', encounter=scope, confirm=still_active)
            if result is not None:
                packets, ready, _ = result
                if packets:
                    self.xiaoye_attack_ready[actor] = ready
                    self.xiaoye_attack_flow, self.xiaoye_attack_rng = flow, rng
                return packets
        return []

    def _feitian_counterattack(self, sample, now):
        from native_all_dungeon_attacks import inside_npc_shape
        from native_family_npc_combat import blocks_public_windup, strike
        from native_story_quick_buffs import story_stealth_active

        if not self.store.state.powers[0][0] or story_stealth_active(self.store):
            self.feitian_cast = None
            return []
        scope = self.feitian_scope
        dealt = self.store.state.social['feitian_damage'].get(f'{scope[0]:016x}', {})
        engaged = sorted(self.feitian_targets.intersection(dealt))
        if not engaged:
            self.feitian_cast = None
            return []
        position = (*sample['physical_position'], sample['position'][3])
        entry_skills = self.c.active[0].entry_skills
        data = feitian.attack_data()
        ready = self.feitian_attack_ready
        pending = self.feitian_cast
        if pending is not None:
            point, actor, sid, direction, due = pending
            if point not in engaged or actor not in self.visible or blocks_public_windup(entry_skills, self.state['mobs'][actor], now):
                self.feitian_cast = None
                return []
            if now < due:
                return []
            self.feitian_cast = None
        else:
            for point in engaged:
                entry = self.entries[point]
                actor = entry['actor']
                if (actor not in self.visible or now < ready.get((actor, 0), 0)
                        or blocks_public_windup(entry_skills, self.state['mobs'][actor], now)):
                    continue
                origin = self.state['mobs'][actor]['physical_position']
                if position[3] != origin[3]:
                    continue
                distance = math.dist(position[:3], origin[:3])
                direction = math.atan2(position[1] - origin[1], position[0] - origin[0])
                for sid in feitian.normal_attacks(point, entry['hp'][0]):
                    geometry = data[str(sid)]['selection']
                    maximum = 700 if sid == 99516 else geometry['distanceMax']
                    if (now >= ready.get((actor, sid), 0) and geometry['distanceMin'] <= distance <= maximum
                            and (geometry['method'] == 0 or inside_npc_shape(geometry, origin, position, direction))):
                        break
                else:
                    continue
                break
            else:
                return []
        with self.c.social.lock:
            wall = int(self.store.wall_clock())
            battle = self.c.social.feitian_battle(scope, wall)
            if battle is None:
                return []
            totals, family, _ = battle
            _, targets = feitian.encounter_state(totals, wall, self.mall.actor in family['elites'])
            hp = self.entries[point]['hp'][1] - totals.get(point, (0,))[0]
            if point not in targets or sid not in feitian.normal_attacks(point, hp):
                return []
            move = data[str(sid)]
            flow = self.feitian_attack_flow + 1
            if pending is None and move['cast_ms']:
                self.feitian_cast = (point, actor, sid, direction, now + move['cast_ms'] / 1000)
                return [build_cast_visual_probe(sid, actor, flow & 65535, routine=0x21, caster_direction=direction)]
            geometry = move['selection']
            origin = self.state['mobs'][actor]['physical_position']
            if geometry['method'] != 0 and not inside_npc_shape(geometry, origin, position, direction):
                self.feitian_attack_flow = flow
                packets = [build_cast_visual_probe(sid, actor, flow & 65535, routine=0x101, caster_direction=direction)]
                self.emit('family_feitian_counter_missed', actor=self.mall.actor, npc=actor, spell=sid)
            else:
                rng = copy.deepcopy(self.feitian_attack_rng)
                result = strike(self, sample, actor, sid, now, flow, rng, event='family_feitian', encounter=scope[0],
                                confirm=lambda: True, catalog_data=feitian.impact_catalog(), direction=direction, routine=0x101)
                if result is None:
                    return []
                packets, retry_at, _ = result
                if not packets and retry_at == now:
                    self.feitian_cast = pending
                    return []
                if packets:
                    self.feitian_attack_flow, self.feitian_attack_rng = flow, rng
            self.feitian_attack_ready[actor, sid] = now + move['cooldown']['length_ms'] / 1000
            self.feitian_attack_ready[actor, 0] = now + move['gcd_ms'] / 1000
            return packets

    def haihe_cleared(self):
        return (self.scene == self.c.npcs.scene and self.haihe_phase is not None
                and len(self.haihe_phase[1]) == len(self.points))

    def _manor_guard_snapshot(self, side):
        if side is None:
            return None
        from family_manor import sites
        from family_manor_raid import KIND

        kind = KIND if side.raid else manor_bids.SITE_TYPES[sites()[side.site]['kind']]
        admitted = self.c.social.manor_entrant(side.site, kind, int(self.store.wall_clock()))
        if admitted is None or admitted[0] != side:
            return None
        _, progress, snapshot = admitted
        self.manor_guard_totals = manor_guards.totals(side.instance, side.pair, progress) if snapshot else {}
        if side.raid:
            self.manor_raid_guard_point = raid_guards.active_point(self.manor_guard_totals)
        return snapshot

    def _sync_manor_guards(self, now, *, force=False):
        if not force and now < self.manor_guard_poll:
            return []
        self.manor_guard_poll = now+.5
        side = self.manor_guard_side
        if not self._manor_guard_snapshot(side):
            self.manor_guards_active = False
            self.points.clear()
            self.entries.clear()
            return [self._leave(actor) for actor in sorted(self.visible)]
        packets = []
        for point, (lost_hp, lost_dingli) in self.manor_guard_totals.items():
            if point not in self.points:
                continue
            entry = self._entry(point)
            hp_max, dingli_max = entry['hp'][1], entry['dingli'][1]
            if lost_hp > hp_max or lost_dingli > dingli_max:
                raise ValueError('领地战守卫累计伤害超出气血或定力。')
            hp, dingli = (hp_max-lost_hp, hp_max), (dingli_max-lost_dingli, dingli_max)
            if (entry['hp'], entry['dingli']) == (hp, dingli):
                continue
            died = entry['alive'] and not hp[0]
            entry.update(hp=hp, dingli=dingli, alive=bool(hp[0]))
            if died:
                entry['dead_at'] = now
            actor = entry['actor']
            if actor in self.visible:
                self.state['mobs'][actor].update(hp=hp, dingli=dingli, alive=entry['alive'])
                packets.append(build_unit_powers(actor, hp=hp, dingli=dingli))
                if died:
                    packets.append(build_unit_dead(actor, timestamp=int(self.store.wall_clock())))
        return packets

    def poll_replies(self):
        if self.league_instance is not None and self.active():
            defended = self._league_defense()
            with self.c.social.lock:
                return [*self._sync_league_towers(self.clock(), defended, force=bool(self.landings), advance_siege=True),
                        *self._poll_replies()]
        if self.xiaoye_scope is not None:
            with self.c.social.lock:
                state = self.sync_xiaoye(self.clock(), force=bool(self.landings)) if self.active() else []
                return [*state, *self._poll_replies()]
        if self.manor_guard_side is not None and self.active():
            with self.c.social.lock:
                return [*self._sync_manor_guards(self.clock(), force=bool(self.landings)), *self._poll_replies()]
        return self._poll_replies()

    def _poll_replies(self):
        import family_league_shades as shades
        from native_entry_motion import poll as poll_entry_motion
        movement=poll_entry_motion(self)
        self._poll_world_names()
        self._cancel_invalid_landings()
        if not self.active():
            self.partner_engagement=None
            if (self.family_scope is not None or self.drunk_scope is not None or self.haihe_scope is not None
                    or self.feitian_scope is not None or self.xiaoye_scope is not None or self.league_instance is not None
                    or self.story_instance is not None or self.manor_instance is not None):
                movement.extend(build_npc_leave(actor) for actor in sorted(self.visible))
                movement.extend(self.reset())
            return movement
        if self.terrain is None:return movement
        now=self.clock();packets=list(movement)
        if self.haihe_scope is not None:packets.extend(self._sync_haihe(now))
        if self.feitian_scope is not None:packets.extend(self._sync_feitian(now))
        sample=self._sample()
        from native_career_target_runtime import tick as poll_target_motion
        packets.extend(poll_target_motion(self,getattr(self.c.active[0],'entry_skills',None)))
        packets.extend(self._poll_dummy_pos_resync(now))
        allows_pirates,credits=(self.c.family_brewing.pirate_availability() if self.family_scope is not None else (True,{}))
        wall_ms=int(self.store.wall_clock()*1000) if self.family_scope is not None else 0
        defeated={key for key,until in credits.items() if until>wall_ms}
        boss_key=self.family_drunk.key if self.family_drunk is not None else None
        for key,e in self.entries.items():
            if not e['alive'] and e['actor'] in self.visible and now>=e['dead_at']+CORPSE_SECONDS:
                packets.append(self._leave(e['actor']))
            ready=(key!=boss_key and allows_pirates and key not in defeated if self.family_scope is not None
                   else e['respawn_at'] is not None and now>=e['respawn_at'])
            if not e['alive'] and ready:
                if e['actor'] in self.visible:packets.append(self._leave(e['actor']))
                p=self.points[key];d=self._definition(p);e.update(generation=e['generation']+1,alive=True,
                    hp=(d['hp'],d['hp']),dingli=(int(d['attributes'].get('nMAX_DINGLI',0)),)*2,dead_at=None,respawn_at=None)
                e['actor']=self._actor_id(key,e['generation'])
                if self.family_scope is not None:e['credit_floor']=credits.get(key,0)
        if sample is None:
            packets.extend(self._poll_league_siege_aura(None, now))
            if self.league_cannons is not None:
                packets.extend(self.league_cannons.poll(None, now)[0])
            if self.league_shade_attacks is not None:
                packets.extend(self.league_shade_attacks.poll(None, now))
            return packets
        pos=sample['physical_position'];layer=sample['position'][3]
        escort = self._league_escort_pose()
        points = self.points
        if escort is not None:
            key = self.league_siege_point
            x, y, z = escort.physical
            points = dict(points)
            points[key] = dict(points[key], x=x, y=y, z=z, heading_radians=escort.direction)
            self.heights[key] = dict(physical_z=z, wire_z=int(z/sample['z_factor']))
        if self.league_instance is not None:
            packets.extend(self._poll_league_siege_aura((*pos, layer), now))
        active_groups=set()
        from story_opening import active_story_groups,add_story_mobs,STORY_MOBS
        if self.map_id in STORY_MOBS:
            active_groups=active_story_groups(self.store.state.story_opening,self.map_id)
            active_points = (self.points.get(str(group)) for group in active_groups)
            if any(p is None or not (p.get('story_group') or p.get('story_credit')) for p in active_points):
                add_story_mobs(self)
        nearby=[(key,p) for key,p in points.items() if (key==boss_key or allows_pirates and key not in defeated) and p['layer']==layer and
                (self.haihe_scope is None or key in self.haihe_targets) and
                (self.feitian_scope is None or key in self.feitian_targets or key==feitian.TIANSHU_POINT and self.feitian_asleep) and
                (self.xiaoye_scope is None or self.xiaoye_combat) and
                (self.manor_guard_side is None or not self.manor_guard_side.raid or key == self.manor_raid_guard_point) and
                (self.league_instance is None or key not in shades.WAVES or key in self.league_shade_points) and
                (key not in league_siege.POINTS or self.league_instance is None or key == self.league_siege_point) and
                (not p.get('story_group') or p.get('source_point',p['point_id']) in active_groups) and
                (p['x']-pos[0])**2+(p['y']-pos[1])**2<=VIEW_RADIUS**2 and self._entry(key,credits.get(key,0))['alive']]
        nearby.sort(key=lambda kv:((kv[1]['x']-pos[0])**2+(kv[1]['y']-pos[1])**2,kv[0]))
        nearby=nearby[:MAX_VISIBLE];wanted={self._entry(k)['actor'] for k,_ in nearby}
        for actor in list(self.visible):
            mob=self.state['mobs'][actor]
            if actor not in wanted and (mob['alive'] or (mob['physical_position'][0]-pos[0])**2+(mob['physical_position'][1]-pos[1])**2>VIEW_RADIUS**2):
                packets.append(self._leave(actor))
        if self.pending:
            answer=self.terrain.take(self.pending)
            if answer is not None or now >= self.pending_deadline:
                self.pending=None
                if answer is not None and answer.get('scene')==self.scene:
                    for row in answer.get('points',[]):
                        if row.get('ok') and (row['key'] in self.points
                                or self.league_cannons is not None and row['key'] in self.league_cannons.height_keys):
                            self.heights[row['key']]=dict(row)
                self.retry_at=now+2
        for key,p in nearby:
            e=self._entry(key);ground=self.heights.get(key)
            if self.manor_guard_side is not None:
                ground = dict(physical_z=p['z'], wire_z=int(p['z']/sample['z_factor']))
                self.heights[key] = ground
            if e['actor'] in self.visible:
                import native_pve_boss_engine as pve_engine
                packets.extend(pve_engine.sync_world_mob_super_armor(self.state['mobs'][e['actor']], now))
                if escort is not None and key == self.league_siege_point:
                    packets.extend(self._move_league_escort(self.state['mobs'][e['actor']], escort, sample['z_factor']))
                continue
            if ground is None:continue
            d=self._definition(p)
            asleep=key==feitian.TIANSHU_POINT and self.feitian_asleep
            enemy = not asleep and (self.manor_guard_side is None or self.manor_guard_side.side == 1)
            mob=dict(e,map_id=self.map_id,scene=self.scene,template_id=p['template_id'],service=False,enemy=enemy,visible=True,
                physical_position=(p['x'],p['y'],ground['physical_z'],p['layer']),
                wire_position=(p['x'],p['y'],ground['wire_z'],p['layer']),original_definition=d['original_definition'])
            spawn=NpcSpawn(e['actor'],p['template_id'],p['x'],p['y'],ground['wire_z'],layer=p['layer'],
                name=d['name'],direction=p['heading_radians'],level=d['level'],instance_id=p.get('source_point',p['point_id']),hp=e['hp'],camp=d['camp'],nature=d['nature'])
            generated=spawn_feedback(spawn,dingli=e['dingli'])
            if self.league_instance is not None:
                generated.extend(self._project_league_target(mob))
                if league_towers.TARGETS[key].kind == 'guard':
                    from family_league_archers import BASIC, IMPACT
                    mob['attack_facts'] = {str(skill): {'attack_is_ranged': True} for skill in (BASIC, IMPACT)}
                elif key in shades.WAVES:
                    context = self.store.state.travel['instance']
                    end = shades.opened_at(context['created'], context['league_match'].get('round', 1), key) + shades.LIFETIME
                    remaining = max(1, int((end-self.store.wall_clock())*1000))
                    buff = shades.WITHDRAWAL_BUFF
                    generated.append(build_buff_add(e['actor'], buff, e['actor'], buff, remaining))
            if asleep:
                generated.extend(build_buff_add(e['actor'],buff,e['actor'],buff,0,run_forever=True)
                                 for buff in feitian.TIANSHU_BUFFS)
            mob.update(owned_facing_radians=float(spawn.direction),owned_facing_verified=True,
                owned_facing_origin='server-authored original NpcSpawn direction;not client observation')
            import native_pve_boss_engine as pve_engine
            generated.extend(pve_engine.init_world_mob(mob))
            if key=='990001':
                generated.extend(self._dummy_born_buffs(mob))
            if escort is not None and key == self.league_siege_point:
                generated.extend(self._move_league_escort(mob, escort, sample['z_factor']))
            self.state['mobs'][e['actor']]=mob;self.visible.add(e['actor']);packets.extend(generated)
            self._request_world_name(e,p)
            self.emit('world_mob_spawned',actor=e['actor'],template=p['template_id'],point=p['point_id'],map_id=self.map_id,
                name=d['name'],generation=e['generation'],hp=e['hp'],position=mob['wire_position'])
        if self.league_siege_progress is not None:
            packets.extend(self._league_siege_feedback(int(self.store.wall_clock()*1000)))
        missing=[dict(key=k,x=p['x'],y=p['y'],layer=p['layer']) for k,p in nearby if k not in self.heights]
        if self.league_cannons is not None:
            cannon_packets, cannon_missing = self.league_cannons.poll(sample, now)
            packets.extend(cannon_packets)
            missing.extend(cannon_missing)
        if missing and not self.pending and now>=self.retry_at:
            self.pending=self.terrain.request(self.scene,self.mall.actor,self.map_id,missing,sample['position'][2])
            self.pending_deadline=now+HEIGHT_QUERY_SECONDS
            if not self.pending:self.retry_at=now+1
        if self.family_drunk is not None or self.feitian_scope is not None and self.landings:
            with self.c.social.lock:
                if self.feitian_scope is not None:packets.extend(self._sync_feitian(now,force=True))
                packets.extend(self._poll_landings())
        else:
            packets.extend(self._poll_landings())
        if self.partner_engagement is not None:
            packets.extend(self._poll_partner_engagement(sample, self.clock()))
        if self.family_drunk is not None:
            packets.extend(self.c.family_drunk.counterattack(self,sample))
        if self.haihe_scope is not None:
            packets.extend(self._haihe_counterattack(sample, now))
        if self.feitian_scope is not None:
            packets.extend(self._feitian_counterattack(sample, now))
        if self.xiaoye_scope is not None:
            packets.extend(self._xiaoye_counterattack(sample, now))
        if self.league_archers is not None:
            packets.extend(self.league_archers.poll(sample, now))
        if self.league_shade_attacks is not None:
            packets.extend(self.league_shade_attacks.poll(sample, now))
        if self.manor_guard_combat is not None:
            packets.extend(self.manor_guard_combat.poll(sample, now))
        return self._apply_control_immune_hurt_behavior(packets)
    def preflight(self,mid,inner):
        if mid!=0x172 or not self.active():return None
        if int.from_bytes(inner[16:24],'big')!=self.mall.actor:return []
        req=decode_cast_request(inner)
        from family_league_routes import COMMANDS as LEAGUE_ROUTES
        if req['spell_id'] in LEAGUE_ROUTES:
            if self.league_routes is None:
                return [build_cast_failure(req['spell_id'], req['request_flow'])]
            return self.league_routes.request(req)
        if self.league_cannons is not None:
            from family_league_cannons import COMMANDS, SUPPORT
            if req['spell_id'] in COMMANDS or req['spell_id'] == SUPPORT and self.league_cannons.carried is not None:
                return self.league_cannons.request(req)
        from native_jump_request import normalize_self_jump_request
        req=normalize_self_jump_request(req,inner,self.mall.actor,self.c.profile)
        if req['spell_id'] in (17109010,17101009,17104001,17104404):
            from native_wudu_description_source import replacement_request
            try:req=replacement_request(req,self.c.active[0])
            except ValueError:return [build_cast_failure(req['spell_id'],req['request_flow'])]
        key=(req['spell_id'],req['request_flow'])
        entry=getattr(self.c.active[0],'entry_skills',None)
        from native_zhenwu_self_request import project as project_self_request
        try:req=project_self_request(req,inner,self.mall.actor,entry)
        except ValueError as error:
            self.emit('career_self_request_rejected',spell=key[0],reason=str(error));return [build_cast_failure(*key)]
        from native_taibai_current_source import self_cast as taibai_self_cast
        if taibai_self_cast(self.c.profile,req['spell_id']):
            req=dict(req,selected_target_id=0,target_type=3,target_raw='')
        if key[0]==16400000:
            from native_taibai_current_source import acknowledge_jianlv_repeat,paid_jianlv
            paid=paid_jianlv(entry,(self.mall.actor,self.map_id,self.scene,0),owner=self)
            if paid is not None and acknowledge_jianlv_repeat(entry,paid,key[1],self.clock()):return []
        entry_owned=bool(entry and entry.handles(req['spell_id']))
        from native_career_image_entry import preflight as image_preflight
        try:image_alias,resolved_request=image_preflight(self,entry,inner,req)
        except ValueError as error:
            self.emit('career_image_request_rejected',spell=key[0],reason=str(error));return [build_cast_failure(*key)]
        from native_career_dedicated_bridge import enabled as dedicated_enabled,allows_recast as dedicated_recast
        dedicated=dedicated_enabled(entry,req['spell_id'])
        if key in self.casts:
            ground=getattr(entry,'_feique_ground',None)
            if ground is not None and ground['cast'] is self.casts[key]:return []
            if not(entry_owned or dedicated)or self.casts[key].get('charged'):return []
            self.casts.pop(key,None)
        meta=skill_metadata(req['spell_id'],self.c.profile);binding=cd_binding(req['spell_id'])
        cd=binding['cd_id'] if binding else req['spell_id']
        if self.store.state.powers[0][0]<=0 or not entry_owned and (self.clock()<self.cooldowns.get(cd,0)and not dedicated_recast(entry,req['spell_id'])or meta['mp_cost']>self.store.state.powers[1][0]):
            return [build_cast_failure(*key)]
        try:target=request_target(resolved_request)
        except WorldCombatRejected:target=0
        player_relation=None;zhenwu_area_aim=0
        if key[0]==18110001 and not target and entry is not None:
            from native_career_counter_owner import pursuit_lease
            pursuit=pursuit_lease(entry)
            if pursuit is not None:
                target=pursuit['target'];req=dict(req,selected_target_id=target)
        if req['spell_id']==18102001:
            from native_career_driver_parent import _service as driver_service
            driver=driver_service(entry)
            if driver and driver.window and (driver.window.target>>48)&15==1:target=driver.window.target
        if (target>>48)&15==1 and target!=self.mall.actor and image_alias is None:
            from native_career_entity_runtime import friend_target
            from native_tianxiang_fusion import stopping as liufeng_stopping
            friendly=entry_owned and(friend_target(self,entry,key[0],target,flow=key[1])is not None
                or liufeng_stopping(entry,key[0]))
            if not friendly:
                if self.c.player_combat is None:return [build_cast_failure(*key)]
                try:
                    from native_player_combat_zhenwu_area import aimed as zhenwu_aimed
                    aimed=zhenwu_aimed(self.c.player_combat,req,target)
                    if aimed is None:player_relation=self.c.player_combat.preflight(req)
                    else:req=aimed;zhenwu_area_aim=target;target=0
                except ValueError as error:
                    self.emit('player_combat_preflight_rejected',spell=key[0],reason=str(error))
                    return [build_cast_failure(*key)]
        mob=self.state['mobs'].get(target)
        if mob is not None and self.manor_guard_side is not None and not mob['enemy']:
            return [build_cast_failure(*key)]
        if mob is not None and self.league_instance is not None:
            match = league.pvp_identity(self)
            point = mob['point_id']
            if match is None or self.points[point]['league_side'] == self.league_side:
                return [build_cast_failure(*key)]
            from family_league_shades import WAVES, active_points
            if point in WAVES and point not in active_points(match.week, match.round_no, int(self.store.wall_clock())):
                return [build_cast_failure(*key)]
            if point in league_siege.POINTS and point != league_siege.active_point(
                    match.week, match.round_no, int(self.store.wall_clock()), self.league_totals, self.league_shade_winners):
                return [build_cast_failure(*key)]
        self.serial+=1
        self.casts[key]=dict(request=req,created=self.clock(),serial=self.serial,generation=mob['generation'] if mob else None,
            generation_map={rid:m['generation'] for rid,m in self.state['mobs'].items()},
            charged=False,hit=False,entry_accepted=False,landing_scheduled=False,
            rollback=self._feique_checkpoint() if key[0]==FEIQUE else None)
        summons=getattr(self.c,'partner_summons',None)
        if (summons is not None and type(self) is WorldMobRuntime and mob is not None
                and not self.store.state.travel['instance'] and self.family_scope is None
                and self.drunk_scope is None and self._explicit_target(req)==target):
            point=self.points[mob['point_id']]
            if not (point.get('story_group') or point.get('story_credit')):
                self.casts[key]['partner_entity']=summons.combat_entity()
        if player_relation is not None:
            self.casts[key].update(player_relation=player_relation,generation=player_relation.target_snapshot.entry_id)
        if zhenwu_area_aim:self.casts[key]['zhenwu_area_aim']=zhenwu_area_aim
        if image_alias is not None:self.casts[key].update(image_alias=image_alias,resolved_request=resolved_request)
        from native_career_image_remote import Request as RemoteImageRequest
        if type(image_alias)is RemoteImageRequest:
            self.casts[key]['generation_map'][image_alias.selection.actor]=image_alias.selection.offer['subject_generation']
        from native_career_image_remote import lock_candidates as lock_remote_images
        lock_remote_images(self,entry,self.casts[key])
        while len(self.casts)>512:del self.casts[next(iter(self.casts))]
        return None
    def accepted(self,packets):
        if self.manor_guard_side is not None and self.active() and packets:
            with self.c.social.lock:
                return [*self._sync_manor_guards(self.clock(), force=True), *self._accept_packets(packets)]
        if self.league_instance is not None and self.active() and packets:
            defended = self._league_defense()
            with self.c.social.lock:
                return [*self._sync_league_towers(self.clock(), defended, force=True), *self._accept_packets(packets)]
        if self.xiaoye_scope is not None:
            with self.c.social.lock:
                return [*self.sync_xiaoye(self.clock()), *self._accept_packets(packets)]
        if self.feitian_scope is not None:
            with self.c.social.lock:
                return [*self._sync_feitian(self.clock(),force=True),*self._accept_packets(packets)]
        if self.family_drunk is not None:
            with self.c.social.lock:
                return self._accept_packets(packets)
        return self._accept_packets(packets)

    def _accept_packets(self,packets):
        self._cancel_invalid_landings()
        if not self.active():return packets
        result=[]
        for packet in packets:
            from native_career_image_transfer import accepted_feedback as remote_image_feedback
            image_feedback=remote_image_feedback(self,packet)
            if image_feedback is not None:result.extend(image_feedback);continue
            from native_tianxiang_follow_motion import accepted as accept_tianxiang_follow
            follow=accept_tianxiang_follow(self,packet)
            if follow is not None:result.extend(follow);continue
            from native_yihua_return_owner import accepted as accept_yihua_return
            yihua_return=accept_yihua_return(self,packet)
            if yihua_return is not None:result.extend(yihua_return);continue
            from native_taibai_return_owner import accepted as accept_taibai_return
            owned_return=accept_taibai_return(self,packet)
            if owned_return is not None:result.extend(owned_return);continue
            from native_career_tangmen_owned_channel import owns as owns_baoyu,accept as accept_baoyu
            if owns_baoyu(self,packet):
                result.extend(accept_baoyu(self,packet)or[]);continue
            from native_shendao_fenghuo_owner import owns as owns_fenghuo,accept as accept_fenghuo
            if owns_fenghuo(self,packet):
                result.extend(accept_fenghuo(self,packet)or[]);continue
            from native_career_driver_parent import owns as owns_driver,accept as accept_driver
            if owns_driver(self,packet):
                result.extend(accept_driver(self,packet)or[]);continue
            from native_entry_world import owns_visual,accept
            if owns_visual(self,packet):
                result.extend(accept(self,packet)or[]);continue
            if int.from_bytes(packet[4:8],'big')!=0x15f:
                result.append(packet);continue
            gx=getattr(self.c.active[0],'gaibang_xp',None)if self.c.active else None
            if gx is not None:
                stage=gx.authorize(packet)
                if stage is not None and stage.get('scope',{}).get('scope')=='world_mob':
                    result.extend(self._gaibang_stage_hit(packet,stage))
                    continue
            try:info=accepted_identity(packet)
            except ValueError as error:
                self.emit('world_mob_feedback_unhandled',error=str(error));result.append(packet);continue
            matches=[(k,v) for k,v in self.casts.items() if k[1]==info['request_flow'] and not v['hit']]
            if info['caster']!=self.mall.actor or len(matches)!=1:result.append(packet);continue
            key,cast=matches[0];newstate=None;quotes=[];feedback=[packet]
            if key[0]==FEIQUE:
                # A child with matching flow is not authority for a new entry.
                # Require the actual entry and its owner's accepted-state receipt.
                if info['skill_id']==FEIQUE and info['is_default'] and self._feique_entry_owned(key):
                    extra=self._charge(key,cast,packet=packet)
                    if cast.get('charge_failed'):result.extend(extra);continue
                    cast['entry_accepted']=True
                    result.extend([packet,*extra]);continue
                if info['skill_id']in(FEIQUE_VISUAL,17104201) and info['is_default'] and cast['entry_accepted'] and cast['charged']:
                    self._schedule_landing(key,cast)
                result.append(packet);continue
            # Original AREA_ORIENT/RECTANGLE targets every valid point in the
            # authored shape even when a selected RID is present or behind us.
            area=key[0]==LINGSE
            if info['is_default'] and (cast['generation'] is not None or area):
                sample=self._sample()
                if sample:
                    try:
                        feedback,newstate,quotes=self._prepare_hit(packet,key,cast,info,sample,area=area)
                    except (DamageRejected,WorldCombatRejected,ValueError) as error:
                        feedback=[packet];newstate=None
                        self.emit('world_mob_hit_rejected',spell=key[0],flow=key[1],reason=str(error))
            extra=(self._charge(key,cast,packet=packet,world_draft=newstate) if type(self)is WorldMobRuntime
                   else self._charge(key,cast,packet=packet))
            if cast.get('charge_failed'):result.extend(extra);continue
            if newstate is not None:
                extra.extend(self._install_hit(newstate,quotes,key,cast,info)or[])
                extra.extend(self._xinfa_after_hit(quotes,key,info))
                if feedback[0] is not packet:
                    from npc_terrain import show_native_damage_if_missing
                    show_native_damage_if_missing(self.terrain,(self.mall.actor,self.map_id,self.scene,0),feedback[0])
                if cast.get('partner_assisted'):
                    self._show_partner_feedback(cast['partner_entity']['actor'],feedback)
            elif info['is_default'] and (area or cast['generation'] is None):cast['hit']=True
            result.extend([*feedback,*extra])
        from native_career_effects import current_local_control_packets
        return self._apply_control_immune_hurt_behavior(current_local_control_packets(self,result))

    @staticmethod
    def _explicit_target(request):
        try:return request_target(request)
        except WorldCombatRejected:return 0

    def _caster(self,sample):
        physical=tuple(sample['physical_position'])+(sample['position'][3],)
        caster=player_from_profile(self.c.profile,self.mall.actor,hp=self.store.state.powers[0],position=physical)
        entry=getattr(self.c.active[0],'entry_skills',None)
        return entry.modify_combatant(caster)if entry else self.league_player_combatant(caster)

    def _prepare_hit(self,packet,key,cast,info,sample,*,area=False,landing=False):
        caster=self._caster(sample)
        if area or landing:
            selection=resolve_targets(self.state,caster,cast['request'],self.state['mobs'],
                accepted_spell=info['skill_id'],phase='landing' if landing else 'accepted',
                self_buffs={171041} if landing else (),service_actor_ids=self.c.npcs.by_actor,
                generation_map=cast['generation_map'])
            batch=quote_target_batch(self.state,caster,cast['request'],self.state['mobs'],selection=selection,
                cast_serial=cast['serial'],receipts=self.state['receipts'],service_actor_ids=self.c.npcs.by_actor,
                policy=POLICY,rng=self.rng,now=self.clock())
            # Build every target's feedback before installing any HP/death state.
            quotes=batch['quotes'];damages=[];tail=[]
            for quote in quotes:
                plan=quote['damage_plan'];target=quote['target']
                if plan['damage']:damages.append(damage_row(target,plan))
                tail.append(build_unit_powers(target,hp=plan['new_hp'],dingli=plan['new_dingli']))
                if plan['killed']:tail.append(build_unit_dead(target,timestamp=int(time.time())))
            changed=append_damage_feedback(packet,damages,caster=self.mall.actor,skill_id=info['skill_id'],request_flow=key[1]) if damages else packet
            newstate,_=apply_batch_quote(self.state,batch)
            if not landing:
                newstate,quotes=self._stage_selected_partner_assist(newstate,cast,quotes,tail)
            return [changed,*tail],newstate,quotes
        from native_shenbing_hit import enabled as drinking_root,quote_selected as quote_drinking_hit
        from native_normal_event_bridge import arguments as event_arguments
        event_args=event_arguments(self,key,cast,info['skill_id'],self._explicit_target(cast['request']))
        quote=quote_drinking_hit(self,caster,cast,info['skill_id'],**event_args)if drinking_root(self,key[0])else quote_selected_cast(self.state,caster,cast['request'],self.state['mobs'],accepted_spell=info['skill_id'],
            cast_serial=cast['serial'],target_generation=cast['generation'],receipts=self.state['receipts'],
            service_actor_ids=self.c.npcs.by_actor,policy=POLICY,rng=self.rng,now=self.clock(),**event_args)
        plan=quote['damage_plan'];feedback=[packet]
        if plan['non_damaging']:return feedback,None,[]
        if plan['damage']:
            feedback=hit_feedback(packet,target=quote['target'],damage=plan['damage'],hp=plan['new_hp'],
                caster=self.mall.actor,skill_id=info['skill_id'],request_flow=key[1],
                critical=int(any(h['critical'] for h in plan['hits'])),dingli=plan['new_dingli'],parts=damage_parts(plan['hits']),
                timestamp=int(time.time()) if plan['killed'] else None)
        newstate,_=apply_quote(self.state,quote)
        newstate,quote=self._stage_partner_assist(newstate,cast,quote,feedback)
        return feedback,newstate,[quote]

    def _stage_selected_partner_assist(self,world,cast,quotes,feedback):
        if cast.get('partner_entity') is None:
            return world,quotes
        selected=self._explicit_target(cast['request'])
        for i,quote in enumerate(quotes):
            if quote['target']==selected:
                world,assisted=self._stage_partner_assist(world,cast,quote,feedback)
                return world,[*quotes[:i],assisted,*quotes[i+1:]]
        return world,quotes

    def _stage_partner_assist(self,world,cast,quote,feedback):
        partner=cast.get('partner_entity')
        plan=quote['damage_plan']
        target=quote['target']
        if (partner is None or plan['caster']!=self.mall.actor
                or not plan['damage'] or plan['killed']
                or self._explicit_target(cast['request'])!=target):
            return world,quote
        mob=world['mobs'][target]
        if not mob['alive'] or cast['generation']!=quote['generation'] or quote['generation']!=mob['generation']:
            return world,quote
        summons=self.c.partner_summons
        distance=math.dist(partner['position'][:3],mob['wire_position'][:3])
        attack_profile=summons.attack_profile(partner,distance,now=self.clock())
        stats=summons.combat_stats(partner,mob,maximum_range=attack_profile[1] if attack_profile else PARTNER_REACH)
        if stats is None:
            return world,quote
        quote=dict(quote,partner_engagement=partner)
        if cast.get('partner_assisted') or self.clock()<self.partner_assist_at:
            return world,quote
        if attack_profile is None:
            return world,quote
        current,maximum=mob['hp']
        damage=summons.attack_damage(partner,mob,stats)
        if not damage:
            return world,quote
        hp=(current-damage,maximum)
        death=f"{self.scene}:{target}:{mob['generation']}" if hp[0]==0 else None
        assist_plan=dict(policy=POLICY,caster=self.mall.actor,target=target,expected_hp=mob['hp'],
                         new_hp=hp,expected_dingli=mob['dingli'],new_dingli=mob['dingli'])
        world,_=apply_quote(world,dict(quote,receipt=quote['receipt']+':partner',
                                      damage_plan=assist_plan,death_token=death))
        feedback.extend(self._partner_hit_packets(partner,mob,attack_profile[0],cast['serial'],
                                                  damage,hp,int(self.store.wall_clock())))
        return world,dict(quote,partner_assist=(partner['actor'],damage,hp),partner_skill=attack_profile)

    def _show_partner_feedback(self,source,packets):
        from npc_terrain import show_native_damage_if_missing
        scope=(self.mall.actor,self.map_id,self.scene,0)
        for packet in packets:
            if packet[4:8]==b'\0\0\x01\x5f' and int.from_bytes(packet[16:24],'big')==source:
                show_native_damage_if_missing(self.terrain,scope,packet,owned_source=source)

    @staticmethod
    def _partner_hit_packets(partner, mob, skill_id, serial, damage, hp, timestamp):
        px, py = partner['position'][:2]
        mx, my = mob['wire_position'][:2]
        packets = list(build_npc_attack(skill_id, partner['actor'], serial & 0xffff,
            routine=0x100, direction=math.atan2(my - py, mx - px), target=mob['actor'], damage=damage,
            current_hp=hp[0], maximum_hp=hp[1]))
        if hp[0] == 0:
            packets.append(build_unit_dead(mob['actor'], timestamp=timestamp))
        return packets

    def _poll_partner_engagement(self, sample, now):
        from native_partner_combat_ai import commit_attack
        entity, target, generation, due, expires = self.partner_engagement
        mob = self.state['mobs'].get(target)
        if (now >= expires or self.store.state.travel['instance'] or mob is None
                or mob['generation'] != generation or not mob['alive'] or not mob['enemy']
                or target not in self.visible or not mob['visible']
                or sample['position'][3] != mob['wire_position'][3]
                or math.dist(sample['position'][:3], mob['wire_position'][:3]) > PARTNER_REACH):
            self.partner_engagement = None
            return []
        summons = self.c.partner_summons
        if now < due:
            return []
        if now < self.partner_assist_at:
            self.partner_engagement = (entity, target, generation, self.partner_assist_at, expires)
            return []
        position = entity['position']
        target_position = mob['wire_position']
        if position[3] != target_position[3]:
            self.partner_engagement = (entity, target, generation, now + PARTNER_ASSIST_SECONDS, expires)
            return []
        distance = math.dist(position[:3], target_position[:3])
        attack_profile = summons.attack_profile(entity, distance, now=now)
        if attack_profile is None:
            self.partner_engagement = (entity, target, generation, now + PARTNER_ASSIST_SECONDS, expires)
            return []
        skill_id, reach, _ = attack_profile
        stats = summons.combat_stats(entity, mob, maximum_range=reach)
        if stats is None:
            self.partner_engagement = None
            return []

        packets = []
        damage = summons.attack_damage(entity, mob, stats)
        if not damage:
            self.partner_engagement = (entity, target, generation, now + PARTNER_ASSIST_SECONDS, expires)
            return []
        current, maximum = mob['hp']
        hp = (current - damage, maximum)
        killed = hp[0] == 0
        timestamp = int(self.store.wall_clock())
        partner_hp = entity['hp']
        if damage and not killed:
            attrs = mob['original_definition']['attributes']
            scale = 200 + 40 * entity['revision'][0]
            external = (int(attrs['nWAIGONG_ATK_MIN']) + int(attrs['nWAIGONG_ATK_MAX'])) / 2
            internal = (int(attrs['nNEIGONG_ATK_MIN']) + int(attrs['nNEIGONG_ATK_MAX'])) / 2
            retaliation = int(external / (1 + max(0, stats['waigong_def']) / scale)
                              + internal / (1 + max(0, stats['neigong_def']) / scale))
            partner_hp = (entity['hp'][0] - min(entity['hp'][0], max(0, retaliation)), entity['hp'][1])
        retaliation_packets = []
        if partner_hp != entity['hp']:
            retaliation_packets.append(build_unit_powers(entity['actor'], hp=partner_hp))
            if partner_hp[0] == 0:
                retaliation_packets.append(build_unit_dead(entity['actor'], timestamp=timestamp))
        if damage:
            serial = self.serial + 1
            plan = dict(policy=POLICY, caster=self.mall.actor, target=target, damage=damage,
                        killed=killed, expected_hp=mob['hp'], new_hp=hp,
                        expected_dingli=mob['dingli'], new_dingli=mob['dingli'])
            quote = dict(context=dict(map_id=self.map_id, scene=self.scene, owner=self.mall.actor),
                         receipt=f'{self.scene}:{self.mall.actor}:{serial}:partner-tick',
                         target=target, template_id=mob['template_id'], generation=generation,
                         expected_position=mob['physical_position'], damage_plan=plan,
                         death_token=f'{self.scene}:{target}:{generation}' if killed else None)
            draft, _ = apply_quote(self.state, quote)
            packets.extend(self._partner_hit_packets(entity, mob, skill_id, serial, damage, hp, timestamp))
            try:
                self._capture_deaths(draft)
            except OSError as error:
                self.partner_engagement = (entity, target, generation, now + 1, expires)
                self.emit('partner_kill_save_failed', actor=entity['actor'], target=target, reason=str(error))
                return []
            packets.extend(self._install_hit(draft, [quote], None, dict(serial=serial), None))
            commit_attack(entity, attack_profile, now)
            self.serial = serial
            self.partner_assist_at = now + PARTNER_ASSIST_SECONDS
            from npc_terrain import show_native_damage_if_missing
            show_native_damage_if_missing(self.terrain,(self.mall.actor,self.map_id,self.scene,0),
                                          packets[0],owned_source=entity['actor'])
            self.emit('partner_active_hit', actor=entity['actor'], owner=self.mall.actor,
                      target=target, generation=generation, damage=damage, hp=hp, killed=killed)

        if retaliation_packets:
            received = entity['hp'][0] - partner_hp[0]
            summons.receive_hit(entity, partner_hp)
            packets.extend(retaliation_packets)
            self.emit('partner_received_hit', actor=entity['actor'], target=target,
                      generation=generation, damage=received, hp=partner_hp)
        if killed or partner_hp[0] == 0:
            self.partner_engagement = None
        else:
            next_due = now + PARTNER_ASSIST_SECONDS
            self.partner_engagement = (
                entity, target, generation, next_due,
                next_due + PARTNER_ENGAGEMENT_SECONDS - PARTNER_ASSIST_SECONDS,
            )
        return packets

    def _install_hit(self,newstate,quotes,key,cast,info):
        from world_experience_state import require_captured
        require_captured(self,newstate)
        updates=[];now=self.clock()
        for quote in quotes:
            mob=newstate['mobs'][quote['target']];e=self.entries[mob['point_id']]
            if e['actor']!=mob['actor'] or e['generation']!=mob['generation']:raise WorldCombatRejected('stale_world_entry')
            updates.append((mob,e,quote))
        from native_wudu_chuanfeng import quote_owner,install_owner
        wind=None if key is None or cast.get('entry_controller')is not None else quote_owner(self,key[0],[q['damage_plan']for q in quotes],f'world:{self.scene}:{cast["serial"]}')
        tracking_packets=[]
        if self.manor_guard_side is not None:
            for point, (hp, dingli) in haihe.damage_deltas(self, newstate, self.points).items():
                old_hp, old_dingli = self.manor_guard_totals.get(point, (0, 0))
                self.manor_guard_totals[point] = (old_hp+hp, old_dingli+dingli)
            if self.manor_guard_side.raid:
                self.manor_raid_guard_point = raid_guards.active_point(self.manor_guard_totals)
        if self.league_instance is not None:
            for point, (hp, dp) in haihe.damage_deltas(self,newstate,league_towers.TARGETS).items():
                old_hp, old_dp, _ = self.league_totals.get(point, (0, 0, 0))
                _, saved = newstate['league_tower_commit'][point]
                self.league_totals[point] = old_hp+hp, old_dp+dp, saved[2]
                if saved[2] and (league_towers.TARGETS[point].kind == 'unmatched' or point == league_siege.NEUTRAL):
                    self.league_shade_winners[point] = self.league_side
                    if point == league_siege.NEUTRAL:
                        from intro_protocol import build_generic_event
                        tracking_packets.append(build_generic_event(1, league.EVENT, league_siege.KILL_HONOR_NOTICE))
            if league_towers.base_fallen_at(self.league_totals):
                self.league_decided = True
                self.league_combat = False
            tracking_packets.extend(self._sync_league_team_buffs())
            for actor in self.visible:
                tracking_packets.extend(self._project_league_target(newstate['mobs'][actor]))
        _cap=96 if __import__('os').environ.get('TD_FAST_MOVEMENT')=='1' else 512
        self.state=newstate;self.state['receipts']=self.state['receipts'][-_cap:];self.state['deaths']=self.state['deaths'][-_cap:]
        for mob,e,quote in updates:
            e.update(hp=mob['hp'],dingli=mob['dingli'],alive=mob['alive'])
            if mob['alive']:
                import native_pve_boss_engine as pve_engine
                tracking_packets.extend(pve_engine.sync_world_mob_super_armor(mob,now))
                self._schedule_dummy_pos_resync(mob,now)
            if not mob['alive']:
                self._dummy_pos_resync.pop(mob['actor'],None)
                from native_career_wudu_tracking import cleanup as cleanup_tracking
                tracking_packets.extend(cleanup_tracking(self,quote['target']))
                seconds=self.points[mob['point_id']]['respawn_seconds']
                e.update(dead_at=now,respawn_at=now+seconds if seconds is not None else None)
            plan=quote['damage_plan']
            assist=quote.get('partner_assist')
            if key is not None:
                self.emit('world_mob_hit',actor=mob['actor'],spell=key[0],resolved=info['skill_id'],damage=plan['damage'],
                    hp=plan['new_hp'] if assist else mob['hp'],killed=plan['killed'] if assist else not mob['alive'],
                    point=mob['point_id'],generation=mob['generation'])
            if assist:
                from native_partner_combat_ai import commit_attack
                actor,damage,hp=assist
                commit_attack(quote['partner_engagement'],quote['partner_skill'],now)
                cast['partner_assisted']=True
                self.partner_assist_at=now+PARTNER_ASSIST_SECONDS
                self.emit('partner_assist_hit',actor=actor,owner=self.mall.actor,target=mob['actor'],
                          damage=damage,hp=hp,killed=hp[0]==0,generation=mob['generation'])
            partner=quote.get('partner_engagement')
            if (partner is not None and mob['alive']
                    and self.c.partner_summons.attack_profile(partner) is not None):
                current=self.partner_engagement
                due=(current[3] if current and current[0] is partner
                     and current[1:3]==(mob['actor'],mob['generation']) and now<current[4]
                     else now+PARTNER_ASSIST_SECONDS)
                expires = max(
                    now + PARTNER_ENGAGEMENT_SECONDS,
                    due + PARTNER_ENGAGEMENT_SECONDS - PARTNER_ASSIST_SECONDS,
                )
                self.partner_engagement = (
                    partner, mob['actor'], mob['generation'], due, expires,
                )
        cast['hit']=True

        return [*tracking_packets,*install_owner(self,wind)]

    def _xinfa_after_hit(self,quotes,key,info):
        xinfa_combat=getattr(self.c,'xinfa_combat',None)
        if xinfa_combat is None or key is None or not quotes:
            return []
        out=[];is_shayi=bool((key[0]//10000)%10==4)
        sid=info['skill_id'] if isinstance(info,dict) and 'skill_id' in info else key[0]
        for q in quotes:
            out.extend(xinfa_combat.on_player_hit(
                sid,q['damage_plan'],target_actor=q['target'],world_mobs=self,is_shayi=is_shayi))
        return out

    def _capture_deaths(self,world):
        from world_experience_state import capture
        proposed=copy.deepcopy(self.store.state)
        if capture(self,proposed,world):
            self.store._commit(proposed)
            self.mall._restore()

    def _charge(self,key,cast,*,packet=None,world_draft=None):
        if cast['charged']:
            self._capture_deaths(world_draft)
            return []
        meta=skill_metadata(key[0],self.c.profile);cost=meta['mp_cost'];extra=[]
        entry=getattr(self.c.active[0],'entry_skills',None);transition=None
        if entry and entry.common and entry.state:
            from native_entry_world import snapshot
            try:
                context=snapshot(self,dict(spell=key[0],flow=key[1],target=0,observe_only=True))
                transition=entry.common.quote_skill_out(entry,key[0],context)
            except ValueError as error:
                cast['charge_failed']=True;cast['hit']=True
                self.emit('world_mob_cast_rejected',spell=key[0],reason=str(error))
                return[build_cast_failure(*key)]
        from native_purchase_store import copy_store_draft
        proposed=copy_store_draft(self.store.state);current,maximum=proposed.powers[1]
        if current<cost:
            cast['charge_failed']=True;cast['hit']=True
            return [build_cast_failure(*key)]
        changes={}
        if cost:proposed.powers[1]=(current-cost,maximum);changes[1]=proposed.powers[1]
        from world_experience_state import capture
        captured=capture(self,proposed,world_draft)
        from native_story_quick_buffs import prepare_skill_out,publish_skill_out
        story_plan=prepare_skill_out(self.c,proposed,key[0])
        from native_shenbing_ordinary import prepare as prepare_god_root,validate as validate_god_root,installed as installed_god_root
        try:
            god_root=prepare_god_root(self,key,cast,packet,proposed,changes)
            if god_root is not None:proposed=god_root['plan'].after_state;changes=god_root['plan'].changes
            validate_god_root(self,god_root)
        except ValueError as error:
            cast['charge_failed']=True;cast['hit']=True
            self.emit('shenbing_ordinary_root_rejected',spell=key[0],reason=str(error))
            return [build_cast_failure(*key)]
        if cost or god_root is not None or captured or story_plan is not None:
            try:self.store._commit(proposed)
            except OSError:
                self._restore_failed_feique(cast);self.landings.pop(cast['serial'],None);self.casts.pop(key,None)
                raise
            self.mall._restore()
            extra.extend(installed_god_root(self,god_root))
            if cost:extra.append(build_unit_powers(self.mall.actor,powers={1:proposed.powers[1]}))
        extra.extend(publish_skill_out(story_plan))
        binding=cd_binding(key[0]);cd=binding['cd_id'] if binding else key[0]
        self.cooldowns[cd]=self.clock()+meta['cooldown_ms']/1000
        if binding and meta['cooldown_ms']:extra.append(build_skill_cooldown(binding,total_ms=meta['cooldown_ms']))
        cast['charged']=True;cast.pop('rollback',None)
        if transition:
            if entry.fresh_state(transition['scope'])['version']!=transition['expected_version']:
                raise ValueError('World SkillOut owner version changed')
            transition['state']['version']+=1;entry.scope=transition['scope'];entry.state=transition['state']
            extra.extend(transition['packets'])
        return extra

    def _gaibang_entry(self,proposal):
        """Open-world XP500/MP/cooldown transaction for Gaibang 13400001."""
        from native_power4 import validated_pair,original_spec
        from native_purchase_store import copy_store_draft
        from native_gaibang_xp import ROOT,COST,POLICY as XP_POLICY
        gx=getattr(self.c.active[0],'gaibang_xp',None)if self.c.active else None
        if (not self.active() or self.c.profile.get('id')!=3 or gx is None or gx.actor!=self.mall.actor
                or self.store.state.powers[0][0]<=0 or (sample:=self._sample()) is None):
            raise ValueError('xp_world_scope_unavailable')
        pair=validated_pair(self.store.state.powers.get(4));maximum,_=original_spec(self.c.profile)
        if pair!=tuple(proposal['expected_xp']) or pair[1]!=maximum or pair[0]<COST:
            raise ValueError('xp_pair_or_threshold_changed')
        meta=skill_metadata(ROOT,self.c.profile);mp,mmax=self.store.state.powers[1]
        binding=cd_binding(ROOT);cd_key=binding['cd_id'] if binding else ROOT
        if mp<meta['mp_cost'] or self.clock()<self.cooldowns.get(cd_key,0):
            raise ValueError('xp_mp_or_cooldown')
        new_xp=(pair[0]-COST,pair[1]);new_mp=(mp-meta['mp_cost'],mmax)
        proposed=copy_store_draft(self.store.state);proposed.powers[4]=new_xp;proposed.powers[1]=new_mp
        self.store._commit(proposed)
        self.mall._restore()
        self.cooldowns[cd_key]=self.clock()+meta['cooldown_ms']/1000
        powers={4:new_xp}
        if meta['mp_cost']:powers[1]=new_mp
        packets=[build_unit_powers(self.mall.actor,powers=powers)]
        if binding and meta['cooldown_ms']:
            packets.append(build_skill_cooldown(binding,total_ms=meta['cooldown_ms']))
        self.emit('world_gaibang_xp_committed',actor=self.mall.actor,flow=proposal['flow'],
                  generation=proposal['generation'],policy=XP_POLICY)
        return dict(scope='world_mob',scene=self.scene,map_id=self.map_id,actor=self.mall.actor,
                    generation=proposal['generation'],sample=sample),packets

    def _gaibang_stage_hit(self,packet,stage):
        """Apply AoE damage to nearby visible world mobs for a Gaibang XP stage."""
        if stage.get('kind')!='stage_default' or not stage.get('damage'):
            return [packet]
        sample=self._sample()
        if not sample or not self.visible:
            return [packet]
        caster=self._caster(sample)
        cx,cy=caster['position'][0],caster['position'][1]
        radius=max(float(stage.get('range_cm') or 600), 600.0)
        mobs=self.state.get('mobs') or {}
        targets=[]
        for actor in list(self.visible):
            mob=mobs.get(actor)
            if not mob or mob['hp'][0]<=0 or mob.get('dead'):
                continue
            pos=mob['physical_position']
            if math.hypot(pos[0]-cx,pos[1]-cy)<=radius:
                targets.append((actor,mob))
        if not targets:
            return [packet]
        from native_dungeon_damage import quote_damage
        from npc_terrain import show_native_damage_if_missing
        damages=[];tail=[]
        sid=stage['skill_id'];flow=stage['flow']
        for actor,mob in targets:
            try:
                plan=quote_damage(caster,mob,sid,policy=POLICY,rng=self.rng)
            except (DamageRejected,ValueError):
                continue
            mob['hp']=plan['new_hp'];mob['dingli']=plan['new_dingli']
            if plan['damage']:
                damages.append(damage_row(actor,plan))
            tail.append(build_unit_powers(actor,hp=plan['new_hp'],dingli=plan['new_dingli']))
            if plan['killed']:
                mob['dead']=True;mob['respawn_at']=self.clock()+CORPSE_SECONDS
                tail.append(build_unit_dead(actor,timestamp=int(time.time())))
        changed=append_damage_feedback(packet,damages,caster=self.mall.actor,skill_id=sid,request_flow=flow) if damages else packet
        if changed is not packet:
            show_native_damage_if_missing(self.terrain,(self.mall.actor,self.map_id,self.scene,0),changed)
        return [changed,*tail]

    def _advanced(self):return getattr(self.c.active[0],'wudu_advanced',None)

    def _feique_checkpoint(self):
        w=self._advanced()
        if w is None or w.actor!=self.mall.actor:return None
        skills=self.c.active[0];effect=w.power_effect
        return dict(owner=w,buffs=copy.deepcopy(w._buffs),seen=copy.deepcopy(w._seen),instance=w._instance,
            last_result=copy.deepcopy(w.last_result),effect=effect,powers=copy.deepcopy(effect.powers) if effect else None,
            skill_seen=copy.deepcopy(getattr(skills,'seen',{})),skill_pending=copy.deepcopy(getattr(skills,'pending',[])))

    def _restore_failed_feique(self,cast):
        old=cast.get('rollback');w=self._advanced()
        if not old or w is not old['owner'] or w.actor!=self.mall.actor:return
        w._buffs=old['buffs'];w._seen=old['seen'];w._instance=old['instance'];w.last_result=old['last_result']
        if old['effect'] is w.power_effect and old['powers'] is not None:
            w.power_effect.powers.clear();w.power_effect.powers.update(old['powers'])
        skills=self.c.active[0]
        if hasattr(skills,'seen'):skills.seen=old['skill_seen']
        if hasattr(skills,'pending'):skills.pending=old['skill_pending']

    def _feique_entry_owned(self,key):
        w=self._advanced();last=getattr(w,'last_result',None)
        return bool(w is not None and w.actor==self.mall.actor and isinstance(last,dict)
            and last.get('accepted') is True and last.get('spell')==FEIQUE and last.get('flow')==key[1]
            and key in w._seen)

    def _schedule_landing(self,key,cast):
        if cast['landing_scheduled'] or cast.get('charge_failed'):return
        w=self._advanced();marker=w._buffs.get(171041) if w else None;now=self.clock();due=now+FEIQUE_LANDING_SECONDS
        if not self._feique_entry_owned(key) or not marker or due>marker[1]:
            self.emit('world_feique_landing_cancelled',flow=key[1],reason='owned_marker_does_not_cover_deadline');cast['hit']=True;return
        self.landings[cast['serial']]=dict(key=key,serial=cast['serial'],owner=w,actor=self.mall.actor,
            scene=self.scene,map_id=self.map_id,marker=tuple(marker),due=due,expires=due+FEIQUE_MAX_LATENESS)
        cast['landing_scheduled']=True
        self.emit('world_feique_landing_scheduled',flow=key[1],due=due,marker_instance=marker[0],
            marker_until=marker[1],policy=FEIQUE_LANDING_POLICY)

    def _landing_invalid(self,job):
        if not self.active() or job['scene']!=self.scene or job['map_id']!=self.map_id:return 'scene_changed'
        if job['actor']!=self.mall.actor or self.state.get('owner')!=job['actor']:return 'owner_changed'
        if self.store.state.powers[0][0]<=0:return 'player_dead'
        if self.clock()>job['expires']:return 'landing_deadline_expired'
        w=self._advanced()
        if w is not job['owner'] or w.actor!=job['actor']:return 'marker_owner_changed'
        # clear() removes the entry receipt, while natural expiry only removes
        # the Buff. This distinguishes an expired authorization from cancellation.
        if job['key'] not in w._seen:return 'entry_or_buffs_cleared'
        marker=w._buffs.get(171041)
        if marker is not None and tuple(marker)!=job['marker']:return 'marker_replaced'
        if marker is None and self.clock()<job['marker'][1]:return 'marker_removed_early'
        cast=self.casts.get(job['key'])
        if cast is None or cast['serial']!=job['serial'] or cast['hit'] or not cast['charged']:return 'cast_no_longer_pending'
        return None

    def _cancel_invalid_landings(self):
        for serial,job in list(self.landings.items()):
            reason=self._landing_invalid(job)
            if reason:
                self.landings.pop(serial,None);cast=self.casts.get(job['key'])
                if cast and cast['serial']==serial:cast['hit']=True
                self.emit('world_feique_landing_cancelled',flow=job['key'][1],reason=reason)

    def _poll_landings(self):
        packets=[];self._cancel_invalid_landings()
        for serial,job in list(self.landings.items()):
            if self.clock()<job['due']:continue
            sample=self._sample()
            if sample is None:continue # bounded by the independently checked2s grace
            key=job['key'];cast=self.casts[key]
            packet=build_cast_visual_probe(FEIQUE_DAMAGE,self.mall.actor,key[1],routine=0x101,
                caster_direction=cast['request']['caster_direction'])
            info=accepted_identity(packet)
            try:
                import native_career_feique_landing as career_feique
                career=career_feique.prepare_public(self,key,cast,packet,sample,job)
                if career is None:
                    feedback,newstate,quotes=self._prepare_hit(packet,key,cast,info,sample,landing=True)
                    self._capture_deaths(newstate)
                else:
                    career_feique.validate(career)
                    self.store._commit(career.store)
                    self.mall._restore()
                    feedback,newstate,quotes=career_feique.installed(career)
                feedback.extend(self._install_hit(newstate,quotes,key,cast,info)or[])
            except (DamageRejected,WorldCombatRejected,ValueError) as error:
                cast['hit']=True;self.emit('world_feique_landing_cancelled',flow=key[1],reason=str(error))
            else:
                packets.extend(feedback)
                if feedback[0] is not packet:
                    from npc_terrain import show_native_damage_if_missing
                    show_native_damage_if_missing(self.terrain,(self.mall.actor,self.map_id,self.scene,0),feedback[0])
                self.emit('world_feique_landing_resolved',flow=key[1],targets=len(quotes),policy=FEIQUE_LANDING_POLICY)
            self.landings.pop(serial,None)
        return packets
