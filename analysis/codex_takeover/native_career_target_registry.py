"""Actual combat-owner targets for description-bound effects.

Public mobs retain their existing spawn generation. Private bosses use the
current registered object identity as a local lifetime token, not a claimed
original native generation. Service NPCs never become attack targets. This
helper reads the existing owner; it creates no actor, damage or target grant.
"""
from dataclasses import dataclass,replace
import copy,math

_SEAL=object()
# 单精度施放朝向投影到厘米坐标时，边界允许千分之一厘米的舍入差。
HEADING_TOLERANCE_CM=.001


def point(value):
    if (type(value)not in(tuple,list)or len(value)!=4 or type(value[3])is not int
        or not 0<=value[3]<128 or any(type(x)not in(int,float)or not math.isfinite(x)for x in value[:3])):
        raise ValueError('Fresh physical target position/layer required')
    return tuple(value)


@dataclass(frozen=True)
class Registry:
    seal:object
    owner:object
    controller:object
    scope:tuple
    private:bool
    service_ids:frozenset
    remote_geometry:bool=False
    remote_mixed:bool=False
    remote_all:bool=False
    event_read:object=None
    action_read:object=None
    npc_position_at:float|None=None
    remote_image_token:str|None=None


@dataclass(frozen=True)
class Target:
    registry:object
    actor:int
    node:object
    generation:int
    before:dict
    physical:tuple
    wire:tuple


def bind(owner,controller,context):
    scope=context.get('scope')
    if (type(scope)is not tuple or len(scope)!=4 or scope[0]!=controller.actor
        or owner.mall.actor!=controller.actor or owner.c.active[0].entry_skills is not controller
        or not owner.c.scene_ready
        or owner.c.npcs.scene!=scope[2]):raise ValueError('Career target owner unavailable')
    if owner.c.profile is not controller.profile:
        from native_cultivation_expiry_profile import owns_profile_change
        if not owns_profile_change(owner,controller):raise ValueError('Career target profile owner changed')
    private=bool(scope[3])
    if private:
        ctx=getattr(owner,'context',None)
        if not owner.active()or not ctx or (ctx['map_id'],ctx['id'])!=(scope[1],scope[3]):
            raise ValueError('Career private scope changed')
    elif not owner.active()or (owner.map_id,owner.scene)!=(scope[1],scope[2]):
        raise ValueError('Career public scope changed')
    services=getattr(owner.c.npcs,'by_actor',{})if private else owner.c.npcs.by_actor
    from native_career_event_read import get as event_read
    view=event_read(controller,context)
    from native_career_action_read import get as action_read
    action=None if view is not None else action_read(controller,context)
    return Registry(_SEAL,owner,controller,scope,private,frozenset(services),context.get('_remote_image_geometry')is True,
                    context.get('_remote_image_include_local')is True,context.get('_remote_image_all')is True,view,action,
                    context.get('_npc_position_at'),context.get('remote_image_token'))


def _check_registry(registry):
    if type(registry)is not Registry or registry.seal is not _SEAL:raise ValueError('Sealed career registry required')
    current=bind(registry.owner,registry.controller,dict(scope=registry.scope))
    if registry.event_read is not None:registry.event_read.validate(registry.controller)
    if current.action_read is not registry.action_read:raise ValueError('Career target action boundary changed')
    if current.service_ids!=registry.service_ids:raise ValueError('Career service registry changed')


def _rows(registry):
    _check_registry(registry)
    if registry.private:
        from native_dungeon_units import rows
        return rows(registry.owner)
    return tuple(registry.owner.state['mobs'].items())


def _node(registry,actor):
    _check_registry(registry)
    if registry.private:
        from native_dungeon_units import target
        return target(registry.owner,actor)
    return registry.owner.state['mobs'].get(actor)


def _target(registry,actor,node,*,after_store=False):
    if(type(actor)is not int or actor==registry.scope[0]or actor in registry.service_ids
       or type(node)is not dict or node.get('actor')!=actor):return None
    if registry.private:
        boss=registry.owner.boss
        from native_dungeon_juezhi import unfinished as juezhi_unfinished
        if boss is not None and node is not boss and boss['hp'][0]<=0 and not juezhi_unfinished(registry.owner):return None
        if node.get('visible',True)is not True or node.get('service',False)is not False or node.get('enemy',True)is not True:return None
        from native_dungeon_units import position
        live=node
        if registry.event_read is not None:
            registry.event_read.window.target(actor,node)
            node=registry.event_read.targets[actor]
            if node.get('step')and registry.event_read.at<node['step']['begin']:
                raise ValueError('职业事件早于保留目标路径，不能用当前姿态补历史')
        if registry.action_read is not None:physical,wire=registry.action_read.target_position(node)
        else:
            at=registry.event_read.at if registry.event_read is not None else registry.npc_position_at
            physical,wire=position(node,registry.owner.clock() if at is None else at)
        physical=point(physical);wire=point(wire);generation=id(live)
    else:
        if (actor not in registry.owner.visible or node.get('visible')is not True
            or node.get('enemy')is not True or node.get('service')is not False
            or node.get('alive')is not True or node.get('map_id')!=registry.scope[1]
            or node.get('scene')!=registry.scope[2]):return None
        physical=point(node['physical_position']);wire=point(node['wire_position']);generation=node.get('generation')
    hp=node.get('hp')
    if type(hp)not in(tuple,list)or len(hp)!=2 or any(type(x)is not int for x in hp)or not 0<hp[0]<=hp[1]:return None
    if type(generation)is not int or generation<=0:raise ValueError('Career target lifetime token unavailable')
    if registry.private:
        from native_dungeon_quwuyi import Quwuyi
        mechanic=getattr(registry.owner,'document_mechanics',None)
        if type(mechanic)is Quwuyi and not mechanic.target_allowed(node):return None
        from native_dungeon_zhuque import ZhuQue
        if not after_store and type(mechanic)is ZhuQue and not mechanic.planes.target_allowed(actor):return None
    return Target(registry,actor,live if registry.private else node,generation,node,physical,wire)


def selected(registry,actor,*,snapshot=True,after_store=False):
    if type(actor)is not int or actor<=0:raise ValueError('Explicit owned target required')
    if type(registry)is not Registry or registry.seal is not _SEAL:raise ValueError('Sealed career registry required')
    from native_longshou_party_combat import selected as shared_target
    member=getattr(registry.owner,'shared_npc',None)if registry.private else None
    if member is not None and registry.event_read is None:
        if actor>>48==0x1f and registry.remote_image_token and member.encounter.azhu_admission:
            from native_career_image_remote import target as mirror,shared_subject
            image=mirror(registry,actor)
            if (image is not None and image.selection.token==registry.remote_image_token
                    and shared_subject(image,member.encounter)):
                return image
        return shared_target(registry,actor)
    if(actor>>48)&15==1:
        from native_player_combat_targets import selected as player_target
        player=player_target(registry,actor)
        if player is not None:return player
    node=_node(registry,actor)
    if actor>>48==0x1f:
        from native_career_image_self_area import target as own_image_target
        own=own_image_target(registry,actor)
        if own is not None:return own
        from native_career_image_remote import target as remote_image_target
        remote=remote_image_target(registry,actor)
        if remote is not None:return remote
    target=_target(registry,actor,node,after_store=after_store)
    if target is None:raise ValueError('Career target is not a current living hostile')
    if not snapshot:return target
    from native_career_state_patch import clone_plain
    return replace(target,before=clone_plain(target.before))


def living_npc(registry,actor):
    from native_longshou_party_combat import selected as shared_target
    member=getattr(registry.owner,'shared_npc',None) if registry.private else None
    if member is not None and registry.event_read is None:
        with member.manager.registry.lock:
            if member.encounter.bamen is not None:
                return member.encounter.bamen.living_target(member,registry,actor)
            npc=member.encounter.npc
            if (npc is None or npc['actor']!=actor or npc['hp'][0]<=0
                or not member.ready or member.delivered!=member.encounter.generation):
                return None
            return shared_target(registry,actor)
    target=_target(registry,actor,_node(registry,actor))
    if target is None:return None
    from native_career_state_patch import clone_plain
    return replace(target,before=clone_plain(target.before))


def inside_radius(origin,position,radius_cm,*,height_cm=None):
    if position[3]!=origin[3]:return False
    if height_cm is None:return math.dist(position[:3],origin[:3])<=radius_cm
    return abs(position[2]-origin[2])<=height_cm and math.dist(position[:2],origin[:2])<=radius_cm


def in_horizontal_rectangle(origin,position,direction,length,width,offset=0):
    dx=position[0]-origin[0];dy=position[1]-origin[1]
    cosine=math.cos(direction);sine=math.sin(direction)
    forward=dx*cosine+dy*sine
    side=-dx*sine+dy*cosine
    return (offset-HEADING_TOLERANCE_CM<=forward<=offset+length+HEADING_TOLERANCE_CM
            and abs(side)<=width/2+HEADING_TOLERANCE_CM)


def in_front_half_circle(origin,position,direction,radius_cm,*,height_cm=None):
    dx,dy=position[0]-origin[0],position[1]-origin[1]
    return (inside_radius(origin,position,radius_cm,height_cm=height_cm)
            and dx*math.cos(direction)+dy*math.sin(direction)>=-HEADING_TOLERANCE_CM)


def within(registry,origin,radius_cm,*,height_cm=None,snapshot=True):
    origin=point(origin)
    if type(radius_cm)not in(int,float)or not math.isfinite(radius_cm)or not 0<=radius_cm<=10000:
        raise ValueError('Bounded career effect radius required')
    if type(registry)is not Registry or registry.seal is not _SEAL:raise ValueError('Sealed career registry required')
    member=getattr(registry.owner,'shared_npc',None)if registry.private else None
    if member is not None and registry.event_read is None:
        if member.encounter.bamen is not None:
            return member.encounter.bamen.within(member,registry,origin,radius_cm,height_cm=height_cm)
        member=registry.owner.shared_npc;npc=member.encounter.npc
        if npc is None or npc['hp'][0]<=0:return ()
        target=selected(registry,npc['actor'])
        return(target,)if inside_radius(origin,target.physical,radius_cm,height_cm=height_cm) else()
    rows=_rows(registry);result=[]
    if registry.remote_geometry:
        from native_career_image_remote import geometry_target,geometry_targets
        candidates=geometry_targets(registry)if registry.remote_all else(geometry_target(registry),)
        result.extend(t for t in candidates if t and inside_radius(origin,t.physical,radius_cm,height_cm=height_cm))
        if not registry.remote_mixed:return tuple(result)
    from native_career_state_patch import clone_plain
    for actor,node in rows:
        target=_target(registry,actor,node)
        if target and inside_radius(origin,target.physical,radius_cm,height_cm=height_cm):
            # 立即读取事实的调用方不保留目标提案；战斗报价仍使用独立快照。
            result.append(replace(target,before=clone_plain(target.before))if snapshot else target)
    if snapshot and len(result)>255:raise ValueError('Career effect target bound exceeded')
    return tuple(result)


def same_walk(before,after,now):
    step=before.get('step');current=after.get('step')
    if step is None:return False
    if current==step:return 'wires'in step or after['wire']==before['wire']
    if current is not None or now<step['end_at']:return False
    from native_dungeon_units import position
    return (after['physical'],after['wire'])==position(before,step['end_at'])


def validate(target,*,allow_walk_progress=False):
    from native_longshou_party import SharedNpcTarget
    if type(target)is SharedNpcTarget:
        from native_longshou_party_combat import validate_target
        return validate_target(target)
    from native_player_combat_targets import PlayerTarget,validate as validate_player
    if type(target)is PlayerTarget:return validate_player(target)
    from native_career_image_self_area import OwnedTarget
    if type(target)is OwnedTarget:
        from native_career_image_damage import validate as validate_own
        _rows(target.registry);return validate_own(target.selection)
    from native_career_image_remote import RemoteTarget,validate as validate_remote
    if type(target)is RemoteTarget:
        _rows(target.registry)
        return validate_remote(target.selection)
    if type(target)is not Target:raise ValueError('Career target snapshot required')
    current=_target(target.registry,target.actor,_node(target.registry,target.actor))
    if current is None or current.node is not target.node or current.generation!=target.generation:
        raise ValueError('Career target HP/position/lifetime changed')
    if current.before!=target.before:
        if (allow_walk_progress and target.registry.private
            and same_walk(target.before,current.before,target.registry.owner.clock())):
            motion=('physical','wire','step')
            if ({k:v for k,v in current.before.items()if k not in motion}
                =={k:v for k,v in target.before.items()if k not in motion}):return True
        raise ValueError('Career target HP/position/lifetime changed')
    return True
