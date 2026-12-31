"""Explicit offline6m Common rolls and3m source-incomplete career dodges.

Original root gates/cost/CD remain owned by EntrySkills. A bounded native
ground query precedes event31; the original shared FORWARD dodge behavior
11061 is selected per cast with59/58. No global resource, position, spawn,
teleport or movement-save edit occurs. Issuance is not physical-arrival proof.
"""
import math,os,struct
from skill_behavior_protocol import with_behavior
from skill_movement_protocol import MovePoint,build_move_event
from common_motion_protocol import append_events,build_ascend_event,build_smash_event

IDS=frozenset((13117001,20004001,11141034,11160301))
ROLLS={1107005:(11061,0.),1107006:(11060,math.pi),1107007:(11062,math.pi/2),1107008:(11063,-math.pi/2),
       1107001:(11060,math.pi),1107002:(11061,0.),1107003:(11062,math.pi/2),1107004:(11063,-math.pi/2)}
POLICY='offline-missing-career-motion-ground-forward300-v1'
DISTANCE=300;FORWARD_BEHAVIOR=11061;QUERY_SECONDS=1.5
ROLL_DISTANCE=600;ROLL_POLICY='offline-common-roll-ground600-fresh-origin-v1'
MAX_STEP=80;MAX_DRIFT=60;MAX_JOBS=8
MAX_COMMIT_RETRIES=3;COMMIT_SECONDS=5.

def emit(r,name,**values):
    try:r.emit(name,**values)
    except OSError:pass

def controller(r):return getattr(r.c.active[0],'entry_skills',None)
def jobs(r):
    if not hasattr(r,'_entry_motion_jobs'):r._entry_motion_jobs={}
    return r._entry_motion_jobs
def key(phase):return phase['generation'],phase['root'],phase['flow'],phase['ordinal']

def build(packet,points,direction,behavior=FORWARD_BEHAVIOR):
    """Compose only our known direction template,59/58 and native event31."""
    result=with_behavior(packet,behavior)
    if points:
        event=build_move_event(points,direction)
        result=bytearray(result[:-8]+event+result[-8:]);result[37]+=1
        struct.pack_into('>I',result,0,len(result));result=bytes(result)
    return result

def common_geometry(phase,*,career=None):
    """Original Soar A/B offsets; other geometry is explicit offline policy.

    Original virtual speed/650 scaling and collision are not recovered here.
    We use factor1 (reference speed650), never reinterpret Slide gravity as
    distance. Unsupported server Ascend uses a separately named 3m/2.8m leap.
    """
    ops=phase.get('common_motion_operations',[])
    flight=next((op for op in ops if op.get('career_flight_stage') and op['operation'] in ('Soar','ExportPath')),None)
    if flight:
        from native_career_flight import geometry
        return geometry(flight,career=career,root=phase.get('root'))
    if phase['root']==1103200 and any(op['operation'] in ('Ascend','Slide') for op in ops):
        if os.environ.get('TD_FAST_MOVEMENT')=='1':
            ascend=next((op for op in ops if op['operation']=='Ascend'),None)
            slide=next((op for op in ops if op['operation']=='Slide'),None)
            dist=1200.;rise=0.
            if ascend and len(ascend.get('arguments',()))>=2:
                try:
                    dist=max(600.,min(2000.,float(ascend['arguments'][0])))
                    rise=max(0.,min(400.,float(ascend['arguments'][1])))
                except (TypeError,ValueError):
                    dist,rise=1200.,0.
            descend_args=dict(velocity=0,gravity=1500,speed_factor=1.0,velocity_max=400,start_time=0)
            if slide and len(slide.get('arguments',()))>=4:
                try:
                    descend_args=dict(
                        velocity=int(float(slide['arguments'][0])),
                        gravity=int(float(slide['arguments'][1])),
                        speed_factor=float(slide['arguments'][2]),
                        velocity_max=int(float(slide['arguments'][3])),
                        start_time=0,
                    )
                except (TypeError,ValueError):
                    pass
            return dict(kind='air_rush',distance=dist,height=rise,arc=40.,air_seconds=1.2,
                        land_after=max(1.6,dist/800.0+0.4),keep_altitude=True,descend_args=descend_args,
                        policy='offline-air-rush-keep-altitude-v3')
        return dict(kind='air_rush',distance=600.,height=280.,air_seconds=1.2,
                    policy='offline-air-rush-grounded-arc600-v2')
    soar=next((op for op in ops if op['operation']=='Soar'),None)
    if soar:
        a,b,c,d=soar['arguments']
        return dict(kind='soar',distance=float(a),height=float(b),air_seconds=2.,
                    policy='offline-soar-reference650-offset-owned-landing31-v2')
    if any(op['operation']=='Smash'for op in ops):
        return dict(kind='smash',distance=0.,height=0.,air_seconds=0.,policy='offline-native-ground-smash-path-v1')
    if any(op['operation']in('Ascend','Slide')for op in ops):
        return dict(kind='leap',distance=300.,height=280.,air_seconds=2.,policy='offline-missing-ascend-slide-forward300-up280-v1')
    return None

def sample(r,scope,*,allow_missing=False,allow_retained=False):
    if (not r.c.scene_ready or r.mall.actor!=scope[0]or r.c.npcs.scene!=scope[2]
        or r.store.state.powers[0][0]<=0 or r.store.state.travel.get('pending')is not None):raise ValueError('motion_owner_scene_changed')
    ctx=r.store.state.travel.get('instance')
    instance_id=ctx['id'] if ctx else 0
    if ctx and scope[3]==0 and (getattr(r,'family_scope',None)==(scope[2],instance_id)
            or getattr(r,'drunk_scope',None)==(scope[2],instance_id)
            or getattr(r,'haihe_scope',None)==instance_id
            or getattr(r,'feitian_scope',None)==(instance_id,ctx['created'])
            or getattr(r,'xiaoye_scope',None)==(ctx['map_id'],ctx['created'],ctx.get('xiaoye_family'))
            or getattr(r,'story_instance',None)==instance_id
            or 'manor_match' in ctx and r is r.c.world_mobs and r.manor_instance==instance_id
            or 'league_match' in ctx and r is r.c.world_mobs and r.league_instance==instance_id) and r.active():
        instance_id=0
    if instance_id!=scope[3] or ctx and ctx['map_id']!=scope[1]:raise ValueError('motion_instance_changed')
    reader=getattr(r,'entry_sample',None)
    if reader is None and r.terrain is not None:reader=r.terrain.player_sample
    sample_scope=(scope[2],scope[0],scope[1])
    s=reader(*sample_scope)if reader else None
    if s is None and allow_retained:
        s=r.terrain.player_sample(*sample_scope,fresh=False)
    if not s:
        if allow_missing:return None
        raise ValueError('motion_fresh_native_position_missing')
    if (len(s.get('physical_position',()))!=3 or len(s.get('position',()))!=4 or
        any(type(v)not in(int,float)or not math.isfinite(v)for v in(*s['physical_position'],*s['position']))):
        raise ValueError('motion_invalid_native_position')
    return s

def rush_origin_fits(job,s):
    """Reuse checked forward samples while the player is still in their corridor."""
    a,b=job['points'][:2];x,y=s['physical_position'][:2]
    dx=b['x']-a['x'];dy=b['y']-a['y'];step=math.hypot(dx,dy)
    if step<=0:return False
    ahead=((x-a['x'])*dx+(y-a['y'])*dy)/step
    sideways=abs((x-a['x'])*dy-(y-a['y'])*dx)/step
    return 0<=ahead<=step-12 and sideways<=MAX_DRIFT


def prepare(r,packet,phase,context):
    from native_mount_flight import prepare_motion as prepare_mount_flight
    mount_flight=prepare_mount_flight(r,packet,phase,context)
    if mount_flight is not None:return mount_flight
    from native_shenbing_active_dispatch import prepare as prepare_shenbing
    shenbing=prepare_shenbing(r,packet,phase,context)
    if shenbing is not None:return shenbing
    from native_dungeon_jiuchi_motion import constrain_native
    from fashion_feihua import ROOT as feihua_root, native_events as feihua_events
    if phase['root']==feihua_root and phase['kind']=='default':
        e=controller(r)
        if not e.handles(feihua_root) or e.authorize(packet) is not phase:
            raise ValueError('Exact paid Feihua phase required')
        return constrain_native(r,packet,dict(pending=False,packet=append_events(packet,feihua_events(e,phase)),
            issued_motion=True,air_seconds=0.,fashion_feihua_native=True))
    from native_first_jump import STAGES, prepare as prepare_jump
    if phase['root'] in STAGES:
        return constrain_native(r,packet,prepare_jump(r,packet,phase,context))
    from native_career_flight import HOP,HOP_BODY
    if phase['root']==HOP and phase['kind']=='default' and phase['skill']==HOP_BODY:
        from native_first_jump import soar_packet
        move=next((op for op in phase['common_motion_operations'] if op['operation']=='Soar'),None)
        if not move or controller(r).authorize(packet) is not phase or move['arguments']!=['50','60','0','1']:
            raise ValueError('Exact original short hop phase required')
        return constrain_native(r,packet,dict(pending=False,packet=soar_packet(packet,60),issued_motion=False,
            air_seconds=0.,first_jump_native45=True))
    e=controller(r)
    geometry=common_geometry(phase,career=e.profile['id'] if e is not None else None)
    if phase['kind']!='default':return None
    from native_career_described_motion import LIYUAN,liyuan_backstep
    from fashion_star_stack import LEAVE as STAR_LEAVE, EXIT_ROLL
    liyuan=(phase['root']==phase['skill']==LIYUAN and phase['ordinal']==1
        and e is not None and e.profile['id']==0 and e.profile.get('_description_semantics_enabled')is True)
    star_exit=(phase['root'],phase['skill'])==(STAR_LEAVE,EXIT_ROLL)
    roll_spell=EXIT_ROLL if star_exit else phase['root']
    if phase['root'] not in IDS and roll_spell not in ROLLS and geometry is None and not liyuan:return None
    preserve_behavior=roll_spell in ROLLS or liyuan
    k=key(phase);scope=context['scope']
    # 原离开动作先消耗临时权限。已提交的子阶段仍用当前代次授权结算。
    if e is None or not (star_exit or e.handles(phase['root']))or e.authorize(packet)is not phase:
        raise ValueError('Unowned career motion phase')
    if geometry and geometry['kind']=='career_export_path':
        from common_motion_protocol import build_export_path_event
        cast=r.casts[(phase['root'],phase['flow'])]
        direction=cast['request']['caster_direction']
        return constrain_native(r,packet,dict(pending=False,packet=append_events(packet,[build_export_path_event(geometry['path_id'],geometry['flag'])]),
            native_export_path=True,job_key=k,points=[],reason=None,issued_motion=True,policy=geometry['policy'],
            air_seconds=geometry['air_seconds'],distance=0.,peak_height=0.,
            landing_job=dict(scope=scope,geometry=geometry,direction=direction,packet=packet)))
    pending=jobs(r);job=pending.get(k)
    if job is None:
        s=sample(r,scope);cast=r.casts.get((phase['root'],phase['flow']))
        if cast is None:raise ValueError('motion_entry_cast_missing')
        direction=cast['request']['caster_direction']
        if type(direction)not in(int,float)or not math.isfinite(direction):raise ValueError('motion_direction_invalid')
        if len(pending)>=MAX_JOBS:raise ValueError('motion_query_bound')
        behavior,offset=ROLLS.get(roll_spell,(FORWARD_BEHAVIOR,0.))
        distance_total=geometry['distance']if geometry else ROLL_DISTANCE if roll_spell in ROLLS else DISTANCE
        policy=ROLL_POLICY if roll_spell in ROLLS else POLICY
        if liyuan:
            behavior,distance_total,rotation=liyuan_backstep()
            if e.stage_row(LIYUAN,LIYUAN)['behaviorID']!=behavior:raise ValueError('Original Liyuan behavior changed')
            offset=math.radians(rotation)
            policy='original Liyuan 181060 backstep 400cm at 180 degrees; existing measured ground path'
        current_xueyi=e.profile.get('_description_semantics_enabled')is True and e.profile['id']==11 and phase['root']==11141034
        if current_xueyi:
            from world_mob_targeting import decode_geometry
            distance_total=decode_geometry(e.row(11141034)['raw_hex'])['range']
        if not math.isfinite(distance_total)or not 0<=distance_total<=3000:raise ValueError('bounded_common_motion_distance')
        if geometry and(not math.isfinite(geometry['height'])or not 0<=geometry['height']<=3000):raise ValueError('bounded_common_motion_height')
        wire=s['position'];points=[]
        for i in range(4):
            distance=distance_total*i/3
            points.append(dict(key=f'entry-motion:{phase["generation"]}:{phase["flow"]}:{i}',
                x=round(wire[0]+math.cos(direction+offset)*distance),y=round(wire[1]+math.sin(direction+offset)*distance),layer=wire[3]))
        fast_local=(os.environ.get('TD_FAST_MOVEMENT')=='1' and geometry is None and not s.get('airborne'))
        error=None;instant_answer=None;ticket=None
        if fast_local:
            phys_z=s['physical_position'][2]
            instant_answer=dict(scene=scope[2],points=[
                dict(key=pt['key'],ok=True,x=pt['x'],y=pt['y'],layer=pt['layer'],wire_z=wire[2],physical_z=phys_z)
                for pt in points])
        else:
            try:ticket=r.terrain.request(scope[2],scope[0],scope[1],points,wire[2])
            except (ValueError,OSError)as exc:ticket=None;error=str(exc)
        job=dict(packet=packet,phase=phase,owner=e,scope=scope,begin=s,points=points,ticket=ticket,
            deadline=r.clock()+QUERY_SECONDS,direction=direction,answer=instant_answer,failed=None,retry_at=0,
            attempts=0,commit_deadline=r.clock()+COMMIT_SECONDS,behavior=behavior,geometry=geometry,
            distance_total=distance_total,policy=policy)
        pending[k]=job
        if current_xueyi:job['policy']='LOCAL缚枯荣前冲距离沿原选敌长1700cm；四点地形通过后才伤害，不声明原生位移回调'
        if not fast_local and not ticket:job['failed']='motion_ground_query_unavailable'+(':'+error if error else '')
        if not fast_local:
            emit(r,'career_motion_ground_requested',root=phase['root'],flow=phase['flow'],policy=job['policy'],
                distance=distance_total,points=len(points),native_position_verified=False,common_geometry=geometry)
    if job['owner']is not e or job['scope']!=scope:raise ValueError('motion_scope_changed')
    if job['answer']is None and job['failed']is None:
        try:job['answer']=r.terrain.take(job['ticket'])
        except (ValueError,OSError)as exc:job['failed']='motion_ground_result_unavailable:'+str(exc)
        if job['answer']is None and r.clock()>=job['deadline']:job['failed']='motion_ground_query_timeout'
    if job['answer']is None and job['failed']is None:return dict(pending=True)
    from native_roll_ground import requery
    if requery(r,phase,context):return dict(pending=True)
    points=[];reason=job['failed']
    if reason is None:
        try:
            s=sample(r,scope);answer=job['answer'];old=job['begin'];wire=s['position']
            drift=math.dist(s['physical_position'][:2],old['physical_position'][:2])
            airborne_path=job['geometry'] and job['geometry']['kind'] in ('air_rush','career_flight')
            smash_path=bool(job['geometry'] and job['geometry']['kind']=='smash')
            if wire[3]!=old['position'][3] or (drift>MAX_DRIFT and not smash_path and not (airborne_path and rush_origin_fits(job,s))):
                raise ValueError('motion_start_changed_during_query')
            if answer.get('scene')!=scope[2]or len(answer.get('points',()))!=len(job['points']):raise ValueError('motion_ground_scope_or_count')
            rows={p['key']:p for p in answer['points']}
            if len(rows)!=4:raise ValueError('motion_ground_key_collision')
            previous=None;geometry=job['geometry'];factor=s.get('z_factor');physical_path=[]
            if geometry and factor not in(1,2):
                ratio=s['physical_position'][2]/wire[2]if wire[2]else None
                factor=next((f for f in(1,2)if ratio is not None and abs(ratio-f)<.01),None)
                if factor is None:raise ValueError('motion_native_z_factor_missing')
            for i,q in enumerate(job['points']):
                p=rows.get(q['key'])
                if (p is None or p.get('ok')is not True or p.get('x')!=q['x']or p.get('y')!=q['y']or
                    p.get('layer',q['layer'])!=q['layer']or
                    any(type(p.get(f))not in(int,float)or not math.isfinite(p[f])for f in('wire_z','physical_z'))):
                    raise ValueError('motion_untrusted_ground_point')
                if geometry is None:
                    if i==0 and abs(p['physical_z']-s['physical_position'][2])>MAX_STEP:raise ValueError('motion_not_grounded')
                    if previous is not None and abs(p['physical_z']-previous)>MAX_STEP:raise ValueError('motion_ground_step_too_high')
                    physical_z=p['physical_z']
                    z=round(p['wire_z'])
                else:
                    start_z=s['physical_position'][2]
                    progress=i/3
                    if geometry['kind']=='smash':physical_z=start_z+(p['physical_z']-start_z)*progress
                    elif geometry['kind']=='air_rush':
                        if geometry.get('keep_altitude'):
                            desired_z=start_z+geometry['height']*progress+geometry.get('arc',0.)*math.sin(math.pi*progress)
                            # Stop before steep walls/cliffs taller than current jump height instead of vaulting up them.
                            if i>0 and p['physical_z']>desired_z+150:
                                break
                            physical_z=max(desired_z,p['physical_z']+24)
                        else:
                            physical_z=(1-progress)*start_z+progress*(p['physical_z']+24)+geometry['height']*math.sin(math.pi*progress)
                    else:physical_z=start_z+geometry['height']*progress
                    if physical_z+MAX_STEP<p['physical_z']:raise ValueError('motion_path_below_native_ground')
                    z=round(physical_z/factor)
                previous=p['physical_z'];points.append(MovePoint(q['x'],q['y'],z,q['layer']))
                physical_path.append((q['x'],q['y'],physical_z,q['layer']))
            # Start from the latest actual client sample, never an issued
            # endpoint. Intermediate heights remain original query results.
            points[0]=MovePoint(round(wire[0]),round(wire[1]),round(wire[2]),wire[3])
            physical_path[0]=tuple(s['physical_position'])+(wire[3],)
            from native_dungeon_tangxuanling_motion import constrain
            physical_path,clipped_wire=constrain(r,physical_path,[(p.x,p.y,p.z,p.layer)for p in points])
            from native_dungeon_jiuchi_motion import constrain as jiuchi_constrain
            _,clipped_wire=jiuchi_constrain(r,physical_path,clipped_wire)
            points=[MovePoint(*(round(v)for v in p))for p in clipped_wire]
            if len(points)==1:
                points=[];reply=packet if geometry or preserve_behavior else build(packet,[],job['direction'],job['behavior'])
            elif geometry:
                events=([build_smash_event()]if geometry['kind']=='smash'
                        else [build_ascend_event()] if geometry.get('keep_altitude')
                        else [] if geometry['kind']=='air_rush'
                        else [build_ascend_event()])
                reply=append_events(packet,[*events,build_move_event(points,job['direction'])])
            elif preserve_behavior:
                wire_points=[points[0],points[-1]] if liyuan else points
                move_heading=job['direction']
                pkt=packet
                if os.environ.get('TD_FAST_MOVEMENT')=='1' and roll_spell in (1107001,1107006,1107003,1107007):
                    move_heading=(move_heading+math.pi)%(2*math.pi)
                    if move_heading>math.pi:move_heading-=2*math.pi
                    if len(pkt)==53 and pkt[37]==1 and pkt[38:40]==b'\x24\x00':
                        buf=bytearray(pkt)
                        struct.pack_into('>f',buf,40,float(move_heading))
                        pkt=bytes(buf)
                reply=append_events(pkt,[build_move_event(wire_points,move_heading)])
            else:reply=build(packet,points,job['direction'],job['behavior'])
        except ValueError as error:reason=str(error)
    if reason is not None:
        points=[];reply=packet if geometry or preserve_behavior else build(packet,[],job['direction'],job['behavior'])
    result=dict(pending=False,packet=reply,job_key=k,points=points,reason=reason,
                issued_motion=bool(points),native_position_verified=False,policy=geometry['policy']if geometry else job['policy'],
                air_seconds=geometry['air_seconds']if geometry else 0.,distance=job['distance_total'],
                peak_height=geometry['height']if geometry else 0.,behavior=job['behavior'])
    if phase['root']==1103200 and points:
        result['physical_origin']=tuple(s['physical_position'])+(s['position'][3],)
    if e.profile.get('_description_semantics_enabled')is True and e.profile['id']==11 and phase['root']==11141034:
        job['xueyi_ready_path']=dict(issued_motion=bool(points),points=tuple(points),origin=tuple(job['begin']['physical_position']),direction=job['direction'])
    return result

def clear_failed_air_state(r,phase,result,state,packets):
    """Quote marker cleanup on the caller's clone; never revoke an active lift.

    A terrain-rejected Common path did not create air geometry. Its original
    phase may still add charge markers; letting them survive blocks recovery
    and the next grounded cast. Costs and durable state stay with the caller.
    """
    e=controller(r)
    if (not result or result.get('pending')or result.get('issued_motion')
        or result.get('air_seconds',0)<=0 or not e or phase['root']not in e.common_entries):return
    lease=getattr(r,'_air_landing',None)
    if lease and lease.get('owner')is e and lease.get('scope')==e.scope and r.clock()<lease['deadline']:return
    from native_buff_protocol import build_buff_remove
    for bid in(11007,11008,11053,19019):
        old=state['buffs'].get(str(e.actor),{}).pop(str(bid),None)
        if old and old.get('native'):packets.append(build_buff_remove(e.actor,bid,old['serial']))
    state['combos'].pop('1101700',None);state['air_until']=0.
    state['status'].pop('owned_air_geometry',None)
    state['status'].pop('career_flight_launch_until',None)

def committed(r,phase,result,*,accepted=True):
    if result and result.get('mount_flight_native'):return
    if result and result.get('fashion_feihua_native'):
        e=controller(r)
        if not accepted:
            e.cancel('feihua_motion_interrupted')
        elif e.pending and not phase['last']:
            from fashion_feihua import hold
            e.pending['next_at']=e.clock()+hold(phase['skill'])
        return
    from native_shenbing_active_dispatch import committed as committed_shenbing
    if committed_shenbing(r,phase,result,accepted=accepted):return
    if not result or result.get('pending'):return
    if result.get('first_jump_native45'):
        if accepted and not result.get('document_motion_blocked') and phase.get('done') is True:phase['native45_committed_at']=r.clock()
        return
    job=result.get('landing_job')or jobs(r).get(result['job_key'])
    if accepted and job and result.get('issued_motion')and phase['root']in ROLLS and phase.get('done')is True:
        phase.update(ground_roll_committed_at=r.clock(),ground_roll_scope=job['scope'])
    if accepted and job and result.get('issued_motion')and result.get('air_seconds',0)>0:
        from native_entry_landing import arm
        arm(r,phase,job)
        if phase['root']==1103200 and phase.get('done')is True:
            phase.update(motion_committed_at=r._air_landing['armed_at'],motion_origin=result['physical_origin'],
                         motion_scope=job['scope'],motion_direction=job['direction'])
    jobs(r).pop(result['job_key'],None)
    emit(r,'career_motion_issued',root=phase['root'],flow=phase['flow'],policy=result['policy'],
        distance=result['distance'],behavior=result.get('behavior',FORWARD_BEHAVIOR),issued_motion=result['issued_motion'],reason=result['reason'],
        peak_height=result['peak_height'],
        points=[[p.x,p.y,p.z,p.layer]for p in result['points']],native_position_verified=False)

def poll(r):
    from native_entry_landing import poll as poll_landing
    pending=jobs(r);packets=poll_landing(r);e=controller(r)
    from native_shenbing_active_dispatch import poll as poll_shenbing
    packets.extend(poll_shenbing(r))
    for k,job in list(pending.items()):
        phase=job['phase'];packet=job['packet']
        if (e is not job['owner']or e.authorize(packet)is not phase or phase.get('done')):
            pending.pop(k,None);continue
        try:sample(r,job['scope'])
        except ValueError:pending.pop(k,None);e.cancel('motion_scene_unavailable');continue
        if job['attempts']>=MAX_COMMIT_RETRIES or r.clock()>=job['commit_deadline']:
            pending.pop(k,None);e.cancel('motion_commit_deadline')
            from skill_support import build_cast_failure
            packets.append(build_cast_failure(phase['root'],phase['flow']));continue
        if r.clock()<job['retry_at']:continue
        if job['answer']is None and job['failed']is None:
            try:job['answer']=r.terrain.take(job['ticket'])
            except (ValueError,OSError)as exc:job['failed']='motion_ground_result_unavailable:'+str(exc)
            if job['answer']is None and r.clock()<job['deadline']:continue
            if job['answer']is None:job['failed']='motion_ground_query_timeout'
        job['attempts']+=1
        try:packets.extend(r.accepted([packet]))
        except OSError as error:
            # The auto-poll does not disconnect the player on a transient
            # phase-receipt save failure. New input/scope still revokes it.
            job['retry_at']=r.clock()+.5
            try:r.emit('career_motion_io_retry',root=phase['root'],flow=phase['flow'],error=str(error)[:256])
            except OSError:pass
    return packets
