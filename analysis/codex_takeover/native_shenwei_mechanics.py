"""Description-bound Shenwei proposals. All effects require an owning adapter.

Exact current UI percentages/times take precedence. Missing numbers use the
declared local rules below; no synthetic Buff IDs or hidden cast grants.
Basic/native motion and already-projected Knack scalars stay with their owners.
"""
import math,os,struct
from native_career_mechanic_state import Draft,profile_fingerprint
import native_shenwei_fusion as fusion

ROOTS=(15301001,15303001,15304001,15305001,15306001,15307001,15308001,
       15309001,15310001,15311001,15313001,15314001,15400001,*sorted(fusion.ROOTS))
LOCAL=dict(combo_window_seconds=3,followup_seconds=3,instant_seconds=5,
           control_seconds=2,control_radius_cm=500,dragon_rage_percent=20,
           fast_rage_gain_percent_per_actual_hit=2,bleed_seconds=5,
           bleed_interval_seconds=1,bleed_damage_fraction=.1,bleed_maximum_stacks=5,
           channel_base_seconds=3,channel_interval_seconds=.5,
           qisha_channel_ramp_per_hit=.1,qisha_channel_ramp_maximum=2,
           dragon_liefeng_followup_multiplier=2,
           jifeng_followup_delay_seconds=.5,jifeng_wuqu_followup_delay_seconds=0,
           backwater_pojun_extra_seconds_per_target=3,
           backwater_wuqu_full_pool_hp_capacity_percent=100,
           elite_kill_hp_percent=25,elite_kill_rage_percent=25,elite_kill_xp=50)


def _cast_tag(c):return 'cast:'+str(c.get('root'))+':'+str(c.get('flow',0))
def _target_tag(kind,c):return kind+':'+str(c.get('target',0))


def _control(d,kind='knockup',*,target='nearby',radius=500):
    d.action('control',control=kind,target=target,radius_cm=radius,seconds=2,
             provenance='visible_description; local radius/time',source_root=d.root)


def _instant(d,seconds=5,*,single=True):
    d.set_status('instant_sky',seconds,single=single)
    if os.environ.get('TD_FAST_MOVEMENT')=='1':
        tiger=d.status('tiger_qisha_instant_sky')
        rem=max(seconds,(tiger['until']-d.now) if tiger else 0)
        d.action('shenwei_instant_sky_buff',buff=153031,operation='add',seconds=rem,target='self')


def _backwater_duration(d):
    if d.selected(15311101):return 25,False
    if d.selected(15311201):return 17,False
    hp,maximum=d.pair(0);ratio=hp/maximum if maximum else 0
    return (min(40,25+3*math.floor((.5-ratio)/.05+1e-9)),True)if ratio<.5 else(17,False)


def _scalar_owned(c,gid):
    # The wrapper derives these from the actual selected phase projection.
    return gid in c.get('phase_scalar_groups',())


def evaluate(event,profile,state,context):
    if profile.get('id')!=2:return None
    root=context.get('root')
    if event in('cast','hit','before_damage')and root not in ROOTS:return None
    old_statuses=state.get('career_semantics',{}).get('2',{}).get('statuses',{})
    d=Draft(event,profile,state,context);c=d.context
    if d.duplicate:return d.finish()
    if event!='reset':
        if d.own.get('scope')is not None and tuple(d.own['scope'])!=d.scope:raise ValueError('Shenwei scope changed;owner reset required')
        if d.own.get('profile_sha',profile_fingerprint(profile))!=profile_fingerprint(profile):raise ValueError('Shenwei profile changed;owner reset required')
    d.own['scope']=list(d.scope);d.own['profile_sha']=profile_fingerprint(profile)
    if event=='reset':
        d.own.update(statuses={},once=[],counters={})
        d.action('revoke_owned_effects',career=2,reason=c.get('reason','owner reset'))
        return d.finish()
    if d.pair(0)[0]==0:
        if event=='cast':raise ValueError('Dead Shenwei cannot cast')
        return None
    for tag,skill in(('cloud_combo',15301001),('sky_repeat',15307001),('arrow_repeat',15308001)):
        old=old_statuses.get(tag)
        if old and d.now>=old['until']:
            d.action('restore_skill_cooldown',skill=skill,source_root=skill,reason='owned_recast_window_expired')
    back=d.status('backwater')
    fusion_back=back and back['source']in fusion.ROOTS
    rage_locked=back and back['source']!=fusion.POJUN
    if event=='hit'and root==fusion.POJUN and c.get('shenwei_pojun_reward')is True:
        from native_player_combat_shenwei_pojun import LOCAL_RULES,POLICY
        actors=c['player_hit_actors'];count=len(actors)
        if type(actors)is not tuple or len(set(actors))!=count or count!=c['actual_hit_count']:
            raise ValueError('龙罡破军收益人数必须来自去重受方应用ACK')
        tier=2 if count>=3 else 1 if count==2 else 0
        fusion.state(d,LOCAL_RULES['backwater_seconds'][tier])
        if tier:
            seconds=LOCAL_RULES['immunity_seconds'][tier]
            d.set_status('no_control',seconds,base_until=d.now+seconds,extensions=0)
            d.action('control_immunity',target='self',seconds=seconds)
            d.set_status(fusion.TEAM,LOCAL_RULES['team_seconds'][tier],flow=c['flow'],
                generation=c['generation'],created=d.now,policy=POLICY)
            d.cooldown(root,delta_ms=-min(LOCAL_RULES['cooldown_cap_ms'],
                LOCAL_RULES['cooldown_each_extra_player_ms']*(count-1)))
        return d.finish()
    if event=='hit'and root==fusion.POJUN and c.get('longgang_landed')is True:
        fusion.state(d,5);return d.finish()
    if event=='cast':
        if fusion.cast(d):return d.finish()
        if root==15313001:raise ValueError('Shenwei passive is not an active cast')
        if root in(15301001,15305001):d.modify('allow_low_airborne',1,operation='replace')
        if root==15305001 and d.selected(15305200):
            d.set_status('tiger_qisha_instant_sky',25)
            if os.environ.get('TD_FAST_MOVEMENT')=='1':
                d.action('shenwei_instant_sky_buff',buff=153031,operation='add',seconds=25,target='self')
        if root==15305001 and back and back['source']!=fusion.QISHA:d.modify('description_distance_max_cm',2500,operation='replace')
        if root==15305001 and os.environ.get('TD_FAST_MOVEMENT')=='1' and c.get('target'):
            tiger_max=2500 if (back and back['source']!=fusion.QISHA) else (2000 if d.selected(15305100) else 1500)
            d.action('movement',feature='tiger.approach',mode='rush_to_target',target=c['target'],
                     maximum_range_cm=tiger_max,stop_distance_cm=200,
                     provenance='visible_description; original 153060 dashType=0 distance=200')
        if root in(15310001,15311001):
            d.modify('allow_while_suppressed',1,operation='replace');d.modify('allow_airborne',1,operation='replace')
        if back and root not in(15308001,15310001)and(back['source']!=fusion.POJUN or root in fusion.GUNS):
            d.modify('cooldown_multiplier',.6,operation='multiply')
        if root==15309001:
            row=next(r for r in profile['resources']['rows']if r['id']==root)
            milliseconds=struct.unpack('<f',struct.pack('<I',row['words'][23]))[0]
            reading_applied=any(p['skill_id']==root and any(op['group_id']==15309100 and op['field']==1
                for op in p['scalar_operations'])for p in profile.get('_career_enhancement',{}).get('plans',()))
            if d.selected(15309100)and not reading_applied:milliseconds=max(0,milliseconds-300)
            if milliseconds>0:d.action('control_immunity',target='self',seconds=milliseconds/1000,until_phase='actual DEFAULT',original_reading_ms=milliseconds)
        if root in(15301001,15305001,15314001)and not c.get('target'):
            raise ValueError('Shenwei skill requires a selected hostile target')
        cloud=d.status('cloud_combo')
        if cloud and root!=15301001:
            d.remove_status('cloud_combo');d.action('restore_skill_cooldown',skill=15301001)
        if root==15301001:
            row=next(r for r in profile['resources']['rows']if r['id']==root)
            children=row['subSkills']['values']
            if len(children)!=5:raise ValueError('Original Shenwei five-stage vector required')
            index=cloud['index']if cloud else 0
            d.action('select_stage',skill=children[index],original_entry=root,
                     stage_index=index+1,source='original declared five-element vector')
            if os.environ.get('TD_FAST_MOVEMENT')=='1' and c.get('target'):
                d.action('movement',feature='cloud.approach',mode='rush_to_target',target=c['target'],
                         maximum_range_cm=1300 if index==4 else 500,stop_distance_cm=140,
                         provenance='visible_description; Yunlong target snap')
            d.set_status(_cast_tag(c),10,cloud_final=index==4)
            if back and back['source']==fusion.POJUN:
                d.modify('longgang_cloud',1,operation='replace')
                d.own['statuses'][_cast_tag(c)]['longgang_cloud']=True
            if cloud:d.action('owned_recast',skill=root,keep_server_cooldown=True,repeat_mana_cost=False)
            if index<4:
                d.set_status('cloud_combo',3,index=index+1)
                d.action('expose_recast',skill=root,seconds=3,remaining_steps=4-index)
            else:
                d.remove_status('cloud_combo');d.action('restore_skill_cooldown',skill=root)
        fulong_stage=0
        if root==15306001:
            old=d.status('fulong_combo');index=old['index']if old else 0
            fulong_stage=index+1
            row=next(r for r in profile['resources']['rows']if r['id']==root)
            children=row['subSkills']['values']
            if len(children)!=2:raise ValueError('Original Fulong two-stage vector required')
            d.action('select_stage',skill=children[index],original_entry=root,stage_index=index+1)
            d.set_status(_cast_tag(c),10,fulong_percent=2 if index==0 else 4)
            if index==0:d.set_status('fulong_combo',3,index=1)
            else:d.remove_status('fulong_combo')
        if root in(15304001,15305001,15306001,15314001) and not (os.environ.get('TD_FAST_MOVEMENT')=='1' and root==15306001 and fulong_stage==1):
            prev_follow=d.status('dragon_followup')
            recent_liefeng=d.status('liefeng_recent')
            d.cooldown(15303001,reset=True)
            ready=d.now+(0 if d.selected(15304100)else .5)if root==15304001 else d.now
            window=LOCAL['channel_base_seconds']+(2 if d.selected(15304200)else 0)+3 if root==15304001 else 3
            extra_follow={}
            if os.environ.get('TD_FAST_MOVEMENT')=='1':
                if root==15314001:
                    d.set_status('liefeng_recent',3)
                    if prev_follow and prev_follow.get('from_skill') in (15304001,15305001,15306001):
                        extra_follow['cross_ready']=True
                else:
                    if recent_liefeng or (prev_follow and prev_follow.get('from_skill')==15314001):
                        extra_follow['cross_ready']=True
                    if fulong_stage:
                        extra_follow['fulong_stage']=fulong_stage
            d.set_status('dragon_followup',window,from_skill=root,ready_at=ready,**extra_follow)
        if root==15304001:
            length=LOCAL['channel_base_seconds']+(2 if d.selected(15304200)else 0)
            d.action('channel_schedule',skill=root,seconds=length,interval_seconds=.5,
                     origin='local base3s; selected Qisha original extra2s')
        if root==15303001:
            previous=d.status('dragon_followup');from_skill=previous['from_skill']if previous else 0
            if previous and d.now<previous['ready_at']:raise ValueError('Jifeng followup before first LOCAL0.5s interval')
            cross_combo=bool(os.environ.get('TD_FAST_MOVEMENT')=='1' and previous and previous.get('cross_ready'))
            fulong_from=previous.get('fulong_stage',0) if previous else 0
            cast_meta=dict(from_skill=from_skill)
            if fulong_from:cast_meta['fulong_stage']=fulong_from
            if cross_combo:cast_meta['cross_combo']=True
            d.set_status(_cast_tag(c),10,**cast_meta)
            if from_skill==15305001:
                d.modify('allow_while_suppressed',1,operation='replace')
                d.action('superarmor_request',target='self',until_sequence_end=True)
            if from_skill==15314001 and d.selected(15314100):d.modify('cooldown_delta_ms',5000)
            if not from_skill:
                d.modify('description_range_add_cm',90)
            d.remove_status('dragon_followup')
            if cross_combo:d.remove_status('liefeng_recent')
            cross_wuqu=from_skill==15314001 and c.get('target_backwater_wuqu')is True
            cross=cross_wuqu or cross_combo
            # Only fill an uncaptured extra-cost domain. A recovered original
            # cost has its own single proposal and is never charged twice.
            if c.get('custom0_cost_owner')=='original':
                if back:d.action('custom_cost_adjustment',index=9,reduction_percent_of_maximum=5)
            else:
                percent=15 if back else LOCAL['dragon_rage_percent']
                amount=math.ceil(d.pair(9)[1]*percent/100)
                doubled=cross and d.pair(9)[0]>=amount*2
                d.spend(9,amount*(2 if doubled else 1))
                if cross:
                    # LOCAL: keep the cross-spear damage tier tied to the paid cast on retries.
                    d.set_status(_cast_tag(c),10,**cast_meta,cross_wuqu=cross_wuqu,cross_double=doubled)
            if back and d.pair(0)[0]*5>=d.pair(0)[1]:d.change_percent(0,-1.5,nonlethal=True)
        if root==15307001:
            repeat=d.status('sky_repeat');instant=d.status('instant_sky')
            if repeat:
                d.remove_status('sky_repeat');d.action('owned_recast',skill=root,keep_server_cooldown=True,repeat_mana_cost=False)
                d.set_status(_cast_tag(c),10,sky_repeat=True)
                d.modify('reading_time_ms',0,operation='replace')
            else:
                arrow_used=bool(d.own['counters'].pop('arrow_instant_sky',False))
                tiger_instant=d.status('tiger_qisha_instant_sky')
                if arrow_used or instant or tiger_instant or (back and back.get('instant_sky')):
                    d.modify('reading_time_ms',0,operation='replace')
                    if os.environ.get('TD_FAST_MOVEMENT')=='1' and arrow_used:
                        d.action('shenwei_instant_sky_buff',buff=153028,operation='remove',target='self')
                    if instant and instant.get('single'):
                        d.remove_status('instant_sky')
                        if os.environ.get('TD_FAST_MOVEMENT')=='1' and not tiger_instant:
                            d.action('shenwei_instant_sky_buff',buff=153031,operation='remove',target='self')
            if os.environ.get('TD_FAST_MOVEMENT')=='1':
                d.action('movement',feature='tianlong.dash',mode='rush_forward',distance_cm=1800,
                         provenance='visible_description; original 153080 dashType=5 distance=1800 forward')
        if root==15310001:
            _control(d);d.action('clear_control',target='self',remove_dingli_break=True)
            d.set_status('no_control',4,base_until=d.now+4,extensions=0)
            d.action('control_immunity',target='self',seconds=4)
        if root==15311001:
            seconds,instant=_backwater_duration(d)
            d.set_status('backwater',seconds,instant_sky=instant,variant=next((g for g in(15311001,15311101,15311201)if d.selected(g)),0),
                         no_rage_regeneration=True)
            d.change(9,d.pair(9)[1]-d.pair(9)[0])
            d.action('clear_control',target='self')
            if d.selected(15311001):
                d.change_percent(3,100)
                if 15305001 in profile['skills']:d.cooldown(15305001,delta_ms=-5000)
                d.set_status('backwater_wuqu_guard',1,extensions=0)
                d.action('control_immunity',target='self',seconds=1)
            _control(d,'suppress'if d.selected(15311201)else'knockup',radius=1000 if d.selected(15311201)else 500)
            d.action('resource_regeneration_lock',index=9,seconds=seconds)
            if os.environ.get('TD_FAST_MOVEMENT')=='1':
                bw_buff=(151113 if d.selected(15311001) else
                         151114 if d.selected(15311101) else
                         151115 if d.selected(15311201) else 151110)
                d.action('shenwei_backwater_buff',buff=bw_buff,seconds=seconds,target='self')
                if instant:
                    d.action('shenwei_instant_sky_buff',buff=151111,operation='add',seconds=seconds,target='self')

    if event=='before_damage':
        cast=d.status(_cast_tag(c))or{}
        fusion.before_damage(d,back)
        if root==fusion.POJUN and c.get('shenwei_pojun_stage')=='apply':
            from native_player_combat_shenwei_pojun import damage_factor
            d.modify('damage_multiplier',damage_factor(c['target_player_count']),operation='multiply')
        if root==15301001 and cast.get('longgang_cloud'):d.modify('damage_multiplier',.75,operation='multiply')
        if back and not fusion_back and d.selected(15311101):
            d.modify('damage_multiplier',1.2,operation='multiply')
            if c.get('target_is_player')is False:d.action('threat_multiplier',factor=1.2)
        if root==15301001 and cast.get('cloud_final')and c.get('target_super_armor')is True:
            d.modify('damage_multiplier',2,operation='multiply')
        if root==15303001:
            source=cast.get('from_skill')
            if source==15304001:
                d.modify('dingli_multiplier',2,operation='multiply')
                if d.selected(15304100):d.modify('damage_multiplier',2,operation='multiply')
                if d.selected(15304300):
                    bleed=d.status(_target_tag('bleed',c))or{}
                    d.modify('crit_add',.1*bleed.get('stacks',0))
            if source==15314001:
                cross=cast.get('cross_wuqu')is True
                d.modify('damage_multiplier',3 if cross else LOCAL['dragon_liefeng_followup_multiplier'],operation='multiply')
                if d.selected(15314200):d.modify('damage_multiplier',1.3,operation='multiply')
                if (cross or cast.get('cross_combo')) and cast.get('cross_double'):d.modify('damage_multiplier',2,operation='multiply')
            elif cast.get('cross_combo') and cast.get('cross_double'):
                d.modify('damage_multiplier',2,operation='multiply')
            if source==15305001 and d.selected(15305300)and 15305300 not in c.get('native_event_crit_groups',()):d.modify('crit_add',.5)
        if root==15305001:
            if d.selected(15305300)and 15305300 not in c.get('native_event_crit_groups',()):d.modify('crit_add',.5)
        if root==15304001 and d.selected(15304200) and c.get('target_is_player') is False:
            ramp=LOCAL['qisha_channel_ramp_per_hit']*max(0,c.get('ordinal',1)-1)
            d.modify('damage_multiplier',min(LOCAL['qisha_channel_ramp_maximum'],1+ramp),operation='multiply')
        if root==15307001 and cast.get('sky_repeat'):d.modify('reading_time_ms',0,operation='replace')
        if root==15308001:
            if d.selected(15308200)and cast.get('arrow_repeat'):
                d.modify('damage_multiplier',2,operation='multiply')
                if c.get('target_is_player') is False:d.action('threat_multiplier',factor=5)
            armor=d.status(_target_tag('armor',c))
            if not c.get('shenwei_receiver_armor') and d.selected(15308300)and armor and armor.get('stacks',0)>=5:
                d.modify('damage_multiplier',3,operation='multiply')
        if root==15309001:
            if d.selected(15309200)and c.get('target_is_player')is False:
                d.modify('damage_multiplier',1.5,operation='multiply')
            if d.selected(15309300)and not _scalar_owned(c,15309300):d.modify('damage_multiplier',1.15,operation='multiply')
        if root==15314001:
            hp=c.get('target_powers',{}).get(0)
            if hp and hp[0]*5<=hp[1]:
                d.modify('force_crit',1,operation='replace')
                if c.get('effect_owners',{}).get('drinking')!='existing':
                    d.modify('damage_multiplier',2,operation='multiply')
        crit=d.status('drinking_crit')
        if crit:d.modify('crit_add',.1)

    if event=='hit'and c.get('hit')is True and(c.get('damage',0)>0 or root==15311001 and c.get('target_count',0)>0):
        cast=d.status(_cast_tag(c))or{}
        if root==15301001:_instant(d)
        if root==fusion.POJUN and c.get('effect_owners',{}).get('shenwei_pojun_control')!='receiver':_control(d,'suppress',target='hit')
        if root==15304001 and not rage_locked:d.change_percent(9,2)
        if root==15306001 and not rage_locked:d.change_percent(9,cast.get('fulong_percent',2))
        if root==15305001:
            if c.get('target_is_player')is True:
                from native_shenwei_player_armor import STACKS,DURATION,DEFENSE
                d.set_status(_target_tag('armor',c),DURATION,stacks=STACKS,target=c['target'])
                d.action('target_stat',target=c['target'],field='external_defense',multiplier=DEFENSE,seconds=DURATION)
            if d.selected(15305200)and c.get('target_is_player')is False:
                d.action('threat_multiplier',factor=5,origin='local large-threat default')
        if root==15307001:
            if not cast.get('sky_repeat'):
                d.set_status('sky_repeat',5)
                d.action('expose_recast',skill=root,seconds=5,charges=1)
            else:_control(d,'knockdown',target='hit')
        if root==15308001:
            if d.once('arrow_cooldown:'+_cast_tag(c)+':'+str(c.get('generation',0))):
                d.cooldown(15305001,delta_ms=-3000)
                if d.selected(15308100):
                    d.own['counters']['arrow_instant_sky']=True
                    if os.environ.get('TD_FAST_MOVEMENT')=='1':
                        d.action('shenwei_instant_sky_buff',buff=153028,operation='add',run_forever=True,target='self')
            if not c.get('shenwei_receiver_armor') and d.selected(15308300)and(d.status(_target_tag('armor',c))or{}).get('stacks',0)>=5:
                d.remove_status(_target_tag('armor',c));_control(d,target='hit')
        if root==15309001:
            _control(d,'knockup',target=c['target'])
            if not rage_locked and d.once('kuanglong_rage:'+_cast_tag(c)+':'+str(c.get('generation',0))):d.change_percent(9,9)
        if root==15303001:
            source=cast.get('from_skill')
            for tag,guard_root,receipt in (('no_control',15310001,'guard_extension'),
                                           ('backwater_wuqu_guard',15311001,'backwater_wuqu_extension')):
                guard=d.status(tag)
                if (guard and guard['source']==guard_root and guard['extensions']<3
                    and d.once(f"{receipt}:{_cast_tag(c)}:{c.get('generation',0)}")):
                    guard['until']+=1;guard['extensions']+=1
                    d.own['statuses'][tag]=guard
                    d.action('control_immunity',target='self',seconds=guard['until']-d.now,source_root=guard_root)
            if source in(15304001,15305001):_control(d,'knockdown',target='hit')
            if source==15314001 and d.selected(15314100):_control(d,target='hit')
        bleed=(root==15304001 and d.selected(15304300)or d.selected(15305300)
               and(root==15305001 or root==15303001 and cast.get('from_skill')==15305001))
        if bleed and c.get('critical')is True:
            old=d.status(_target_tag('bleed',c))or{}
            d.set_status(_target_tag('bleed',c),5,kind='bleed',target=c['target'],generation=c.get('target_generation'),
                         stacks=min(5,old.get('stacks',0)+1),amount=max(1,int(c['damage']*.1)),next_tick=d.now+1)
        if root==15314001 and c.get('killed')is True and c.get('target_is_elite')is True:
            if c.get('effect_owners',{}).get('drinking_heal')!='existing':d.heal(25)
            if not rage_locked:d.change_percent(9,25)
            if 4 in d.powers:d.change(4,50)
            d.cooldown(root,reset=True)
        if(root==15314001 and d.selected(15314300)and c.get('drinking_triggered')is True
            and d.once('drinking_pojun:'+_cast_tag(c)+':'+str(c.get('generation',0)))):
            d.set_status('drinking_crit',60);_control(d)

    if event=='cast'and root==15308001 and d.selected(15308200):
        repeat=d.status('arrow_repeat')
        if repeat:
            d.remove_status('arrow_repeat');d.set_status(_cast_tag(c),10,arrow_repeat=True)
            d.action('owned_recast',skill=root,keep_server_cooldown=True,repeat_mana_cost=False)
        else:d.set_status('arrow_repeat',5);d.action('expose_recast',skill=root,seconds=5,charges=1)

    if event=='incoming':
        incoming=c.get('damage')
        if type(incoming)is not int or incoming<0:raise ValueError('Owned incoming damage required')
        if back and not fusion_back and d.selected(15311001):
            current,maximum=d.pair(9);hpmax=d.pair(0)[1]
            capacity=current*hpmax//maximum if maximum else 0
            absorbed=min(capacity,incoming)
            cost=min(current,(absorbed*maximum+hpmax-1)//hpmax)if hpmax else 0
            if incoming>capacity:cost=current
            d.spend(9,cost)
            d.modify('incoming_damage_override',incoming-absorbed,operation='replace')
        if back and(back['source']==fusion.QISHA or not fusion_back and d.selected(15311101)):
            d.modify('incoming_damage_multiplier',.9,operation='multiply')
        if d.status('tiger_qisha_instant_sky'):
            d.modify('internal_avoid_level_multiplier',1.45,operation='multiply')

    if event=='tick':
        for tag,value in list(d.own['statuses'].items()):
            if value.get('kind')=='bleed'and d.now>=value.get('next_tick',float('inf')):
                d.action('periodic_damage',target=value['target'],target_generation=value.get('generation'),
                         amount=value['amount']*value['stacks'],requires_same_scene_and_living_target=True,
                         source_root=value['source'])
                value['next_tick']=d.now+1
    return d.finish()


def profile_effects(profile):
    """The level XML is a base; expose the learned passive exactly once."""
    if profile.get('id')==2 and 15313001 in profile.get('skills',()):
        return [dict(source=15313001,field='max_dingli',operation='multiply',value=1.2,
                     origin='visible passive20%; local composition after base/equipment')]
    return []
