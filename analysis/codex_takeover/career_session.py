"""Per-connection native role selection and isolated career gameplay handlers."""
from pathlib import Path
from collections import deque
from contextlib import contextmanager,nullcontext
from functools import lru_cache
from time import perf_counter,thread_time,time
import copy
import os
import uuid
from career_profiles import available_careers,load_profiles
from career_transfer_protocol import DUAL_CAREER_REQUESTS, START_REQ as CONFIRM_CAREER_TRANSFER
from native_roles import Roles
from native_role_face import CHANGE_GENDER, RESET as RESET_FACE
import native_face_plan
import native_body_type_switch
import native_jubaopen
import native_jingui
from native_appearance_unlock import QUERY as APPEARANCE_UNLOCK_QUERY, UNLOCK as APPEARANCE_UNLOCK
from native_role_protocol import DELETE_ROLE,RESTORE_ROLE,RENAME_PRELOCK,RENAME_CONFIRM,role_used_name
from role_scene import build_role_scene
from native_movement_state import MovementState
from native_map_exploration import initial as map_exploration_initial
from native_sailing_quests import chart_ports
from native_tongxin_protocol import QUERY as TONGXIN_QUERY, handle_query as tongxin_query
from native_jinlan_protocol import data_sync as jinlan_data_sync
import housing_legacy_protocol
import housing_legacy_scene
import housing_legacy_permissions
import housing_legacy_bookshelf
from housing_legacy_bath import REQUESTS as LEGACY_BATH_REQUESTS
from housing_placement_protocol import LEGACY_EDIT
import housing_construction
import qinglong_activity_protocol
import tianji_activity_protocol
import native_flower_gifts
import native_gongli_ranking
import native_ranking_effigy
import native_ranking_query_source
import native_ranking_rewards
import social_actor_protocol

GROUP_NOTICE_INTERVAL = 5 * 60
GROUP_NOTICE_TEXT = '游戏群t.me/tdjlq2 ,联系群主crazylock'
LIVE_FREE_NOTICE_TEXT = '【免费开源声明】本离线端由二狗在 GitHub 免费维护更新，绝无闲鱼/淘宝收费代理！如花钱购买说明遇倒卖，请直接申请退款。免费更新：https://github.com/fortuneCookieGO/idaodao'

def create_career_handlers(candidate,emit,*,terrain=None,autoselect_actor=None,team_registry=None,youyu_casts=None,player_combat=None,partner_record_projection=None):
    from native_gameplay import Skills,Items,HERE
    from native_shenbing_ground import GroundCast
    from native_shenbing_dabei import DabeifuCast
    from native_fashion_summons import FashionSummons
    from native_wenxin_tree import WenxinTrees
    from native_starlight_summons import StarlightSummons
    from native_white_egret_summons import WhiteEgretSummons
    from native_fashion_spatial_cast import SpatialCast
    careers=available_careers()
    @lru_cache(maxsize=8)
    def profile_for_level(career,level):
        return load_profiles(level,career_id=career)[career]
    def base_profile_for(role):
        return dict(profile_for_level(role['career'],role['level']),
                    _role_gender=int.from_bytes(bytes.fromhex(role['model'])[:4],'big'),
                    _story_initial_map=13950 if role['career']==11 and role['map_id'] in (10001,13950) else role['map_id'])
    class Coordinator:
        def __init__(self):
            self.connection=None;self.puppet_runtime=None;self.sister_runtime=None
            self.shared_npc=None;self._shared_npc_requests=deque()
            self.fashion_youyu=None
            self._reply_batch_depth=0;self._pending_youyu_close=None;self._reply_batch_owner=None
            self.player_combat=None;self._player_requests=deque()
            self._gender_requests=deque()
            self._youyu_requests=deque()
            self._next_response=None;self._next_received_response=None
            self._request_source=None;self._request_boundary=None
            self._request_observation=None;self._request_observations={}
            self._azhu_actions=None;self._azhu_scheduler=None
            from native_dungeon_runtime import expanded_enabled
            self.expanded=expanded_enabled(HERE)
            self.clear_role()
            self.roles=Roles(candidate,HERE/'offline_roles.json',emit,self._activate_owned,lambda c:c in careers,self.decorate,
                             appearance=self.role_appearance,social=self.role_social_fields,
                             autoselect_actor=autoselect_actor,recover=self.recover_role_levels,ownership=self.role_ownership)
        def role_social_fields(self,role):
            from native_social import role_fields
            return role_fields(HERE,role)
        def confirm_career_transfer(self,inner):
            from actor_experience_rewards import recovery_policies
            from career_transfer_protocol import decode_request,start_result
            from career_transfer_rules import TRANSFER_REJECTED,confirmation_issue
            from career_transfer_store import commit_confirmed
            from native_purchase_store import PurchaseStore,transaction_lock
            from native_role_store import load_roles
            from native_system_chat import build_system_chat
            from role_appearance_protocol import EMPTY_AVATAR
            from role_appearance_store import store_path

            try:command=decode_request(CONFIRM_CAREER_TRANSFER,inner)
            except ValueError:return []
            owner=int.from_bytes(inner[16:24],'big')
            if (command.uid!=self.roles.uid or owner not in (0,command.actor_id)
                or self.role is not None and self.role['actor_id']!=command.actor_id):
                return []
            now=int(time());store=None
            activation=(team_registry.activation(command.actor_id,self.session_nonce,self.connection)
                        if team_registry is not None else nullcontext())
            try:
                with activation:
                    role=next((row for row in load_roles(self.roles.store) or () if row['actor_id']==command.actor_id),None)
                    if role is None:return []
                    displayed=next((row for row in self.roles.roles if row['actor_id']==command.actor_id),None)
                    if displayed is None:return []
                    if displayed['career']!=role['career']:
                        raise ValueError('转职角色资料已经更改，请重新登录。')
                    if self.role is None:
                        path=store_path(HERE,command.actor_id)
                        if path.is_file():
                            store=PurchaseStore(path,command.actor_id,recovery_policies(self.expanded),wall_clock=time)
                    else:
                        store=self.active[2].store
                    with transaction_lock(store) if store else nullcontext():
                        if store:
                            store.assert_current_save()
                            now=int(store.wall_clock())
                        issue=confirmation_issue(role,store.state if store else None,command,now)
                        if not issue:
                            avatar=commit_confirmed(store,role,command,now,base_profile_for)
                            displayed.update(store.state.career_transfer['after'])
                if issue:result,message=issue
            except OSError:
                result,message=TRANSFER_REJECTED,'暂时无法读写转职角色存档，丹药未消耗。'
            except ValueError as error:
                result,message=TRANSFER_REJECTED,str(error)
            else:
                if not issue:
                    reply=start_result(command.actor_id,command.career,avatar,0)
                    return [reply,*self._leave_for_role_list()] if self.role else [reply]
            if store and store.state.career_transfer.get('pending'):
                message='转职已登记，请重新登录恢复，无需再次用丹。'
            return [start_result(command.actor_id,command.career,EMPTY_AVATAR,result),
                    build_system_chat(message,server_time=now)]
        def recover_role_levels(self,roles):
            from actor_experience_rewards import recover_roles,recovery_policies
            policies=recovery_policies(self.expanded)
            if team_registry is None:
                return recover_roles(HERE,roles,policies)
            from contextlib import ExitStack
            from native_raid_team import TeamRejected
            for role in roles:
                with ExitStack() as stack:
                    with team_registry.lock:
                        if role['actor_id'] in team_registry.actors:continue
                        try:
                            stack.enter_context(team_registry.activation(
                                role['actor_id'],self.session_nonce,self.connection))
                        except TeamRejected:
                            continue
                    recover_roles(HERE,[role],policies)
        def clear_role(self):
            self._close_shared_npc('role_cleared')
            self._close_youyu('role_cleared')
            self.active=[];self.role=None;self.uid=None;self.power4_paused=True
            self.next_group_notice=None
            self._gender_requests.clear()
            self.calendar=None;self.welfare=None;self.membership=None;self.monthly_welfare=None;self.festival=None
            self.partners=None
            self.children=None
            self.family=None;self.alliance=None;self.social=None;self.social_names=None;self.family_wine=None;self.family_brewing=None;self.family_drunk=None
            self.experience=None
            self.world_experience=None
            self.session_nonce=uuid.uuid4().hex
            self.sister_owner=None;self.profile=None;self.base_profile=None
            self.puppet_bridge=None;self.puppet_owner=None;self._career_puppet_owner=None
            self.instance_id=0;self.instances=None;self.yanwu=None;self.tianbofu=None;self.yulingong=None;self.hunyuan=None;self.dungeon=None;self.world_mobs=None;self.identity=None
            self.yulingong_team_poll_at=0;self.yulingong_team_profile_instance=0
            self.mana_restore=None;self.custom_resource_restore=None;self.skill_facts=None
            self.portal=None;self.fybattle=None
            self.team=None;self.team_cleanup=[]
            self.scene_cleanup=[]
            self.fashion=None
            self.timed_appearance=None
            self.consumable_buffs=None
            self.social_item_effects=None
            self.xinfa_combat=None
            self.flower_gifts=None
            self.housing=None
            self.shenbing_ground=GroundCast(self,terrain,emit)
            self.shenbing_dabei=DabeifuCast(self,terrain,emit)
            self.fashion_summons=FashionSummons(self,terrain,emit)
            from native_partner_summons import PartnerSummons
            self.partner_summons=PartnerSummons(self,terrain,emit)
            self.wenxin_trees=WenxinTrees(self,terrain,emit)
            self.starlight_summons=StarlightSummons(self,terrain,emit)
            self.white_egret_summons=WhiteEgretSummons(self,terrain,emit)
            self.fashion_spatial=SpatialCast(self,terrain,emit)
            from native_b2_showcase import B2Showcase
            self.b2_showcase=B2Showcase(self)
            self.movement=None;self.shadow=None;self.scene_ready=False;self.gm=None;self.npcs=None;self.npc_shops=None;self.gifts=None;self.key_boxes=None;self.bag_expansion=None;self.discard=None;self.market=None;self.shenbing=None;self.cultivation=None;self.travel=None;self.skill_books=None;self.fitting_lottery=None;self.fashion_encore=None
        def return_to_role_list(self,inner):
            from native_role_protocol import decode_logout_request
            try:request=decode_logout_request(inner)
            except ValueError:return []
            if (not self.role or request['reason']!=2 or request['actor_id']!=self.role['actor_id']
                or request['uid']!=self.uid or request['uid']!=self.roles.uid):return []
            return self._leave_for_role_list()
        def _leave_for_role_list(self):
            actor=self.role['actor_id']
            reply=self.roles.role_list(returning=True)
            battle_cleanup=self.instances.close_family_battle_event() if self.instances else []
            furniture_cleanup=self.housing.interaction.clear() if self.housing else []
            self._clear_for_role_list()
            emit('local_role_returned',actor=actor)
            return [*battle_cleanup,*furniture_cleanup,reply]
        def _clear_for_role_list(self):
            connection=self.connection
            self._close_youyu('logout')
            if self.world_mobs:self.world_mobs.reset()
            self.close(release_connection=False)
            self.puppet_runtime=None;self.sister_runtime=None
            if terrain:terrain.deactivate()
            self.clear_role()
            if connection is not None:self.bind_connection(connection)
        def bind_connection(self,connection):
            self.partner_summons.reset()
            self.fashion_summons.child_delivery.reset()
            self.connection=connection
            terrain_binder=getattr(terrain,'bind_connection',None)
            if terrain_binder is not None:terrain_binder(connection)
            if self.puppet_runtime:self.puppet_runtime.close()
            from native_career_puppet_runtime import PuppetRuntime
            self.puppet_runtime=PuppetRuntime(self,connection,emit)
            if self.sister_runtime:self.sister_runtime.close()
            from native_career_sister_runtime import SisterRuntime
            self.sister_owner=None;self.sister_runtime=SisterRuntime(self,connection,emit)
        def send_owned_response(self,connection,packet):
            from fashion_child_delivery import Packet as ChildPacket
            if type(packet) is ChildPacket:
                return self.fashion_summons.child_delivery.send(connection,packet)
            from native_partner_summons import Packet as PartnerPacket
            if type(packet) is PartnerPacket:
                return self.partner_summons.send(connection,packet)
            from native_longshou_party import send_owned_response as shared_npc_send
            if shared_npc_send(self,connection,packet):return True
            from native_player_combat_transfer import Packet as PlayerTransferPacket
            from native_player_combat_relation import Packet as PlayerRelationPacket
            if type(packet)in(PlayerTransferPacket,PlayerRelationPacket):
                if self.player_combat is not None:self.player_combat.send(connection,packet)
                return True
            from fashion_youyu_delivery import Packet as YouyuPacket
            from fashion_youyu_peers import Packet as YouyuPeerPacket
            from fashion_youyu_group_cleanup import Packet as YouyuCleanupPacket
            from fashion_follow_motion import Packet as FashionFollowPacket
            if type(packet)is YouyuCleanupPacket:
                if self.fashion_youyu is not None:self.fashion_youyu.send_owned_response(connection,packet)
                return True
            if type(packet)in(YouyuPacket,YouyuPeerPacket,FashionFollowPacket):
                if self.fashion_youyu is not None:self.fashion_youyu.send_owned_response(connection,packet)
                return True
            from fashion_mahjong import TilePacket
            if type(packet)is TilePacket:
                team=self.fashion_summons._online_team()
                if team is not None and packet.lease is team.lease:
                    team.registry.mahjong_tiles.send(team.lease,connection,packet)
                return True
            from fashion_ruxi import AudiencePacket
            if type(packet)is AudiencePacket:
                team=self.fashion_summons._online_team()
                if (team is not None and packet.lease is team.lease
                        and self.fashion_summons._scope()==packet.view.scope):
                    team.registry.ruxi_audience.send(team.lease,connection,packet)
                return True
            from fashion_zhuoji import ChickenPacket
            if type(packet)is ChickenPacket:
                team=self.fashion_summons._online_team()
                if team is not None and self.fashion_summons._scope()==packet.view.scope:
                    team.registry.zhuoji.send(team.lease,connection,packet)
                return True
            from fashion_xiangsi_trees import Packet as SummonViewPacket
            if type(packet)is SummonViewPacket:
                team=self.fashion_summons._online_team()
                if (team is not None and team.lease is packet.lease
                        and self.fashion_summons._scope()==packet.view.scope
                        and packet.delivery in (team.registry.xiangsi,team.registry.star_stacks,team.registry.peanuts,
                                                team.registry.rest_summons,team.registry.cannon_views,team.registry.wenxin_views,
                                                team.registry.fish_views,team.registry.couch_views,
                                                team.registry.couch_dancers)):
                    packet.delivery.send(team.lease,connection,packet)
                return True
            from native_career_image_transfer import send_owned_response as remote_image_send
            if remote_image_send(self,connection,packet):return True
            from native_career_image_team import send_owned_response as image_team_send
            if image_team_send(self,connection,packet):return True
            from native_yihua_return_owner import send_owned_response as yihua_return_send
            if yihua_return_send(self,connection,packet):return True
            from native_changsheng_shadow_owner import send_owned_response as cs_shadow_send
            if cs_shadow_send(self,connection,packet):return True
            from native_taibai_return_owner import send_owned_response as taibai_return_send
            if taibai_return_send(self,connection,packet):return True
            from native_career_image_profile import send_owned_response as image_profile_send
            if image_profile_send(self,connection,packet):return True
            from native_career_image_transport import send_owned_response as image_history_send
            if image_history_send(self,connection,packet):return True
            from native_career_sister_transport import send_owned as sister_send_owned
            if sister_send_owned(self,connection,packet):return True
            from native_tangmen_scheduler import queue_owned_send
            if queue_owned_send(self,connection,packet):return True
            from native_sister_scheduler import queue_owned_send as queue_sister_send
            if queue_sister_send(self,connection,packet):return True
            if self.puppet_runtime and self.puppet_runtime.send_owned_response(connection,packet):return True
            if self.sister_runtime and self.sister_runtime.send_owned_response(connection,packet):return True
            from native_career_entity_runtime import send_owned_response
            return send_owned_response(self,connection,packet)
        def response_sent(self,connection,packet):
            owner=self.fashion_youyu if self.fashion_youyu is not None else self._reply_batch_owner
            if owner is not None and not getattr(owner,'closed',False):owner.response_sent(connection,packet)
        def bind_request_source(self,source):
            if self._request_source is not None and self._request_source is not source:
                raise ValueError('Coordinator already belongs to another request source')
            self._request_source=source
        def bind_next_received_response(self,callback):
            self._next_received_response=callback
        def capture_received_request(self,mid,inner,boundary):
            boundary.validate_request(self,mid,inner)
            from native_dungeon_azhu import Azhu
            from native_azhu_party_receiver import is_mechanic
            mechanic=self.dungeon.document_mechanics if self.dungeon is not None else None
            if is_mechanic(mechanic) and (mechanic.active() or mechanic._initializing is not None):
                from native_action_observation import capture
                self._request_observations[boundary.receive_sequence]=capture(self.dungeon,boundary)
        def _at_request_boundary(self,boundary,callback,mid,inner):
            if boundary is not None:boundary.validate_request(self,mid,inner)
            previous=self._request_boundary;observation=self._request_observation
            self._request_boundary=boundary
            self._request_observation=None if boundary is None else self._request_observations.get(boundary.receive_sequence)
            try:
                from native_story_quick_buffs import handle_request as story_buff_request
                controlled=story_buff_request(self,mid,inner)
                if controlled is None:
                    controlled=self.social_item_effects.guard_request(mid,inner)if self.social_item_effects else None
                if controlled is None:
                    from native_fybattle_combat import guard_request as fybattle_buff_request
                    controlled=fybattle_buff_request(self,mid,inner)
                return controlled if controlled is not None else callback(mid,inner)
            finally:
                self._request_boundary=previous;self._request_observation=observation
                if boundary is not None and not any(row[2]is boundary for queue in
                        (self._shared_npc_requests,self._player_requests,self._youyu_requests,self._gender_requests)for row in queue):
                    self._request_observations.pop(boundary.receive_sequence,None)
        def handle_received_request(self,mid,inner,boundary):
            from native_dungeon_azhu import Azhu
            from native_azhu_party_receiver import is_mechanic
            mechanic=self.dungeon.document_mechanics if self.dungeon is not None else None
            initializing=mechanic._initializing if is_mechanic(mechanic) else None
            if is_mechanic(mechanic) and mechanic.active():
                if self._azhu_actions is None or self._azhu_actions.mechanic is not mechanic:
                    from native_azhu_actions import Actions
                    self._azhu_actions=Actions(mechanic)
                return self._azhu_actions.receive(mid,inner,boundary,self._request_observations.get(boundary.receive_sequence))
            if initializing is not None:
                return mechanic.initializing_request(self._at_request_boundary,boundary,self.handle_request,mid,inner)
            return self._at_request_boundary(boundary,self.handle_request,mid,inner)
        def bind_next_response(self,callback):
            self._next_response=callback
        def _puppet_enabled(self):
            return bool(self.role and self.role.get('career')==4 and self.profile.get('_description_semantics_enabled')is True)
        def power4_scope(self):
            if (self.power4_paused or not self.scene_ready or not self.role or not self.npcs or
                len(self.active)<3 or terrain is None):return None
            state=self.active[2].store.state
            if state.powers[0][0]<=0 or state.travel.get('pending')is not None:return None
            actor=self.role['actor_id'];scene=self.npcs.scene;mid=self.npcs.map_id
            from native_career_action_read import active as current_action
            action=current_action(self.dungeon)if self.dungeon is not None else None
            if action is not None:
                if action.scope[:3]!=(actor,mid,scene):return None
            elif not terrain.player_sample(scene,actor,mid):return None
            ctx=state.travel.get('instance')
            if ctx and (ctx.get('map_id')!=mid or ctx.get('phase')not in('active','complete')):return None
            return dict(actor=actor,scene=scene,map_id=mid,instance=ctx['id']if ctx else 0)
        def role_appearance(self,role):
            from role_appearance_store import load_state
            from role_fashion_projection import project_role_appearance,encode_role_avatar
            try:
                state=load_state(HERE,role)
                projection=project_role_appearance(role,state)
                if projection is None:return None
                avatar=encode_role_avatar(projection)
                emit('role_appearance_synced',actor=role['actor_id'],active_set=projection['active_set'],
                     fashions=projection['selected'],caveats=projection['render_caveats'])
                return avatar
            except ValueError as error:
                # One invalid/expired outfit must not hide every other role.
                # Preserve the wardrobe and identity/model; use its base view.
                emit('role_appearance_unavailable',actor=role['actor_id'],error=str(error))
                return None
        def role_ownership(self,actor):
            if team_registry is not None and self.connection is not None:
                return team_registry.activation(actor,self.session_nonce,self.connection)
            return nullcontext()
        def _activate_owned(self,role,uid):
            self._gender_requests.clear()
            self.login_notices_pending=True
            self.next_group_notice=None
            self._close_youyu('role_selection')
            if self.housing:self.scene_cleanup.extend(self.housing.interaction.clear())
            if self.family_drunk:self.scene_cleanup.extend(self.family_drunk.sync_free_war_ward(leaving=True))
            self.recover_role_levels([role])
            self.partner_summons.reset()
            self.scene_cleanup.extend(self.fashion_summons.clear())
            self.scene_cleanup.extend(self.wenxin_trees.clear())
            self.scene_cleanup.extend(self.starlight_summons.clear())
            self.scene_cleanup.extend(self.white_egret_summons.clear())
            self.fashion_spatial.clear()
            from native_raid_team import RaidTeam
            if type(self.team)is RaidTeam:self.team.clear_effects()
            if self.sister_runtime:self.sister_runtime.close()
            self.sister_owner=None
            if self.connection is not None:
                from native_career_sister_runtime import SisterRuntime
                self.sister_runtime=SisterRuntime(self,self.connection,emit)
            from native_career_entity_runtime import reset as reset_entities
            reset_entities(self)
            if self.puppet_runtime:self.puppet_runtime.invalidate('role_selection')
            from native_buff_extra_categories import ExtraCategories
            from native_shared_buff_resources import bind_extra_categories
            category_capture=HERE/'static/combat/extra_buff_categories_bound.json'
            if category_capture.exists():bind_extra_categories(ExtraCategories(category_capture))
            self.power4_paused=True
            if self.mana_restore:self.mana_restore.reset()
            if self.custom_resource_restore:self.custom_resource_restore.reset()
            if len(self.active)>1:self.active[1].reset_power4()
            if self.identity:self.team_cleanup.extend(self.identity.close())
            if self.instances:self.team_cleanup.extend(self.instances.close_family_battle_event())
            if self.travel:self.travel.pause_instance()
            if self.dungeon:self._dungeon_runtime().cancel_intro('role_change')
            if self.world_mobs:self.world_mobs.reset()
            if terrain and hasattr(terrain,'clear_instance_ui'):terrain.clear_instance_ui()
            if (self.role==role and self.uid==uid and self.profile['level']==role['level']
                and not (self.travel and self.active[2].store.state.travel.get('instance'))):
                self.scene_ready=False
                self.scene_cleanup.extend(self.timed_appearance.leave_scene())
                self.scene_cleanup.extend(self.consumable_buffs.leave_scene())
                self.scene_cleanup.extend(self.social_item_effects.leave_scene())
                if self.calendar:self.scene_cleanup.extend(self.calendar.story.quick_buffs.leave_scene())
                if self.shadow:self.shadow.reset()
                if self.cultivation:
                    self.cultivation.begin_client_login()
                    self.achievements.begin_client_login()
                self.social.recover_combat_achievements()
                loc=self.travel.location if self.travel else dict(x=role['map_x'],y=role['map_y'],z=0,layer=0)
                self.movement=MovementState(role['actor_id'],(loc['x'],loc['y'],loc['z'],loc['layer']))
                self.active[0].movement=self.movement
                if self.active[0].entry_skills:self.scene_cleanup.extend(self.active[0].entry_skills.clear())
                self.active[0].clear_wudu_state()
                self.active[0].seen.clear();self.active[0].pending=[]
                if self.dungeon:self._dungeon_runtime().reset()
                if self.npcs:self.npcs.reset()
                return
            if self.portal:self.portal.close();self.portal=None
            self.instance_id=0;self.yulingong=None;self.hunyuan=None
            self.base_profile=base_profile_for(role)
            profile=self.base_profile;self.profile=profile
            self.movement=MovementState(role['actor_id'],(role['map_x'],role['map_y'],0,0))
            from native_zhenwu_shadow import CareerPuppet,PRESENTATION_SLOTS
            self.shadow=CareerPuppet(role,emit) if role['career'] in PRESENTATION_SLOTS else None
            self.scene_ready=False
            from native_world_npcs import WorldNpcs
            self.npcs=WorldNpcs(role,terrain,emit,expanded=self.expanded)
            self.active=[Skills(candidate,emit,profile=profile,actor=role['actor_id'],movement=self.movement),
                         Items(role['actor_id'],emit,profile=profile)]
            self.active[0].bind_power_effect(self.active[1].bag.effect_handler)
            from native_mall import attach_mall
            if self.expanded:
                from native_mall import Mall
                from native_mall_catalog import MallCatalog
                from native_all_dungeon_rewards import item_policies
                mall_catalog=MallCatalog();mall_catalog.policies=item_policies(mall_catalog.policies)
                self.active.append(Mall(self.active[1],self.session_nonce,emit,catalog=mall_catalog,role=role))
            else:self.active.append(attach_mall(self.active[1],self.session_nonce,emit,role=role))
            self.active[2].gender_change_check=self.gender_change_issue
            self.active[2].gender_change_guard=self.gender_change_guard
            self.active[2].purchase_context=self.mall_purchase_context
            store = self.active[2].store
            if store.new_save:
                from jingmai_catalog import initial_gem_unlocked_locks
                from native_langwen import preset_open
                from native_longzhu import normalize as normalize_longzhu
                from native_purchase_store import purchase_save_guard, transaction_lock
                with transaction_lock(store), purchase_save_guard:
                    store.assert_current_save()
                    proposed = copy.deepcopy(store.state)
                    proposed.cultivation['jingmai']['unlocked_locks'] = list(initial_gem_unlocked_locks())
                    proposed.cultivation['longzhu'] = preset_open(
                        normalize_longzhu(proposed.cultivation['longzhu'], role['career']))
                    store._commit(proposed)
            from career_transfer_skills import bind_skillbar
            bind_skillbar(self.active[0].skillbar, store.state)
            def compose_wardrobe_profile(state):
                from native_career_action_read import active
                action=active(self.dungeon)if self.dungeon is not None else None
                from native_cultivation_expiry_action import wall_at
                now=store.wall_clock()if action is None else wall_at(action)
                return self.compose_live_profile(state, role=role, fashion_now=now)
            profile=compose_wardrobe_profile(store.state)
            self.profile=profile;self.active[0].update_profile(profile)
            # 新角色会话的定力沿最终属性初始化，包含已学铁血征尘。
            self.active[1].bag.effect_handler.powers[3]=(profile['powers'][3],profile['powers'][3])
            from progression_state import align_powers
            align_powers(self.active[2],profile,emit)
            self.active[1].bind_power4(self.active[2].store,self.power4_scope,
                                      profile_provider=lambda:self.profile)
            from native_shenbing import Shenbing
            self.shenbing=Shenbing(self.active[2],role,self.session_nonce,emit,
                                  prepare_profile=self.prepare_shenbing_profile,
                                  post_commit=self.sync_shenbing_profile)
            from native_cultivation import Cultivation
            from native_fashion_mount import prepare_equipment as prepare_equipment_effects
            from cultivation_adapters import adapters
            from native_growth_profile import lingshi_power,lingshi_item_power
            from native_fusion import adapter as fusion_adapter
            systems=adapters(role)
            systems['fusion']=fusion_adapter(role,profile_provider=lambda:self.profile,
                                             hotbar_provider=self.fusion_hotbar_payload)
            self.cultivation=Cultivation(self.active[2],role,self.session_nonce,emit,
                adapters=systems,prepare_profile=self.prepare_cultivation_profile,
                post_commit=self.sync_shenbing_profile,
                prepare_effects=lambda state:prepare_equipment_effects(self,state),
                lingshi_power=lambda ids:lingshi_power(self.base_profile,ids),
                lingshi_item_power=lambda tid,ext:lingshi_item_power(self.base_profile,tid,ext))
            from native_fashion import Fashion
            from native_fashion_mount import prepare as prepare_mount_change
            def sync_wardrobe_profile():
                if not(self.profile.get('_literal_book_skills')or self.profile.get('_title_wear_buffs')or self.profile.get('_title_primary_refs')):return []
                profile=compose_wardrobe_profile(store.state)
                from native_career_action_read import active
                action=active(self.dungeon)if self.dungeon is not None else None
                if action is not None and getattr(action,'_fashion_expiry',None)is not None:
                    from native_fashion_expiry_action import install_profile
                    return install_profile(self,profile)
                return self.sync_shenbing_profile(profile)
            self.fashion=Fashion(self.active[2],role,emit,
                prepare_effects=lambda state:prepare_mount_change(self,state),
                gongli_provider=lambda:self.profile['_ratings']['gongli'],
                title_profile_hooks=(compose_wardrobe_profile,self.sync_shenbing_profile,lambda:self.profile),
                post_commit=sync_wardrobe_profile)
            self.active.append(self.fashion)
            from native_achievements import Achievements
            self.achievements=Achievements(self,emit)
            self.npcs.achievement_talk=self.achievements.observe_talk
            from achievement_entities import ExplorationEntities
            self.achievements.entities=ExplorationEntities(self,emit)
            from native_charm import Charm
            self.charm=Charm(self,emit)
            from native_npc_shops import NpcShops
            self.npc_shops=NpcShops(self.npcs,self.active[2],self.session_nonce,emit,role=role)
            from housing_furniture import HousingFurniture,SUMERU_ROOM_MAP
            self.housing=HousingFurniture(self.active[2],self.session_nonce,emit,
                is_sumeru=lambda:self.travel.location['map_id']==SUMERU_ROOM_MAP,team_provider=lambda:self.team)
            from gift_power_history import local_inputs as local_power_inputs,observe_store as observe_power
            observe_power(self.active[2].store,self.profile['_ratings'])
            from native_gifts import Gifts
            from native_timed_appearance import TimedAppearance
            self.timed_appearance=TimedAppearance(self)
            from native_consumable_buffs import ConsumableBuffs
            self.consumable_buffs=ConsumableBuffs(self)
            from native_social_item_effects import SocialItemEffects
            self.social_item_effects=SocialItemEffects(self)
            self.flower_gifts=native_flower_gifts.FlowerGifts(self,self.active[2])
            self.gifts=Gifts(self.active[2],role,self.session_nonce,emit,
                island_profit_limit=lambda:self.profile['fight'][117]//1000,
                child_profile_hooks=(self.prepare_identity_profile,self.sync_shenbing_profile),
                timed_appearance=self.timed_appearance,housing=self.housing,consumable_buffs=self.consumable_buffs,
                lingshi_item_power=self.cultivation.lingshi_item_power,family_item_context=self,region_context=self,
                achievement_context=self,title_notice_context=self,shared_cooldown_context=self.fashion_summons,
                power_inputs=lambda:local_power_inputs(self,Items,base_profile_for),
                charm_power_inputs=lambda:local_power_inputs(self,Items,base_profile_for,with_charm=True))
            self.gifts.repair_legacy_lingshi_rewards()
            from native_key_boxes import KeyBoxes
            self.key_boxes=KeyBoxes(self.active[2],role,self.session_nonce,emit)
            from native_skill_books import SkillBooks
            self.skill_books=SkillBooks(self.active[2],role,self.session_nonce,emit,
                prepare_profile=compose_wardrobe_profile,
                post_commit=self.sync_shenbing_profile,profile_provider=lambda:self.profile)
            from native_bag_expansion import BagExpansion
            self.bag_expansion=BagExpansion(self.active[2],role,self.session_nonce,emit)
            from native_inventory_discard import Discard
            self.discard=Discard(self.active[2],self.session_nonce,emit,
                prepare_profile=lambda draft:self.yulingong.prepare_inventory_commit(draft),
                post_commit=self.install_yulingong_profile)
            from native_market import Market
            self.market=Market(self.active[2],self.session_nonce,emit,role=role,npcs=self.npcs)
            from native_fitting_lottery import FittingLottery
            self.fitting_lottery=FittingLottery(self.active[2],self.session_nonce,emit,
                                                lingshi_item_power=self.cultivation.lingshi_item_power)
            from native_welfare import Welfare
            from actor_experience_rewards import ExperienceRewards
            self.experience=ExperienceRewards(self,emit)
            from native_world_experience import WorldExperience
            self.world_experience=WorldExperience(self,emit)
            self.welfare=Welfare(self.active[2],role,self.session_nonce,emit,experience=self.experience)
            from native_membership import Membership
            self.membership=Membership(self.active[2],self.session_nonce,emit,coordinator=self)
            from native_monthly_welfare import MonthlyWelfare
            self.monthly_welfare=MonthlyWelfare(self.active[2],self.session_nonce,emit)
            from native_festival_welfare import Festival
            self.festival=Festival(self.active[2],emit)
            from native_fashion_encore import FashionEncore
            self.fashion_encore=FashionEncore(self.active[2],self.session_nonce,emit,lingshi=self.fitting_lottery)
            from native_activity_calendar import ActivityCalendar
            from native_weekly_calendar import WeeklyCalendar
            from native_daily_calendar import DailyCalendar
            from native_force_calendar import ForceCalendar
            from native_actor_activity import ActorActivity
            from native_force_quick import ForceQuick
            from native_renown import Renown
            from native_force_ordinary import ForceOrdinary
            self.calendar=ActivityCalendar(HERE,role['actor_id'],emit,
                weekly=WeeklyCalendar(self.active[2],role,self.session_nonce,emit,experience=self.experience),
                daily=DailyCalendar(self,self.active[2],role,self.session_nonce,emit,experience=self.experience),
                force=ForceCalendar(self.active[2],role,emit),
                activity=ActorActivity(self.active[2],role,emit),
                force_quick=ForceQuick(self,self.active[2],role,self.session_nonce,emit),
                renown=Renown(self.active[2]))
            self.calendar.force_ordinary=ForceOrdinary(self,self.calendar.force_quick,emit)
            from story_opening import StoryOpening, SNOW_START, quest_status
            self.calendar.story=self.calendar.force_quick.story=StoryOpening(self.calendar.force_quick)
            if role['career']==9:
                from story_yihua import remedy_option
                self.npcs.deer_remedy_option=lambda:remedy_option(self.active[2].store.state)
            from career_transfer_story import story_career
            state = self.active[2].store.state
            route = story_career(state.story_opening, state.dual_career.get('main', role['career']))
            self.npcs.bind_story(route,lambda: self.active[2].store.state.story_opening.get('quest'),
                                 lambda: self.active[2].store.state.story_opening['bits'],
                                 lambda: self.active[2].store.state.story_opening.get('wanxiang'),
                                 lambda: quest_status(
                                     self.active[2].store.state.story_opening, role['level'],
                                     int(self.calendar.force_quick.clock()),
                                     xinfa=self.active[2].store.state.cultivation['xinfa']),
                                 modern_progress=lambda: self.active[2].store.state.story_opening.get('modern'),
                                 school_state=lambda: self.active[2].store.state)
            from native_alliance import NativeAlliance
            from native_family import FamilyService
            from native_social import NativeSocial
            self.social=NativeSocial(self.active[2],role,emit,team_registry=team_registry)
            from native_ranking_snapshots import snapshots_for
            self.ranking=snapshots_for(self.roles.store.parent)
            self.alliance=NativeAlliance(role['actor_id'],role,self.social,emit)
            from native_social_names import NativeSocialNames
            self.social_names=NativeSocialNames(role['actor_id'],role,HERE,emit)
            self.role,self.uid=role,uid
            from native_children import NativeChildren
            self.children=NativeChildren(self.active[2],role,emit,prepare_profile=self.prepare_identity_profile,
                                         post_commit=self.sync_shenbing_profile,world=self.npcs)
            self.npcs.child_adoption_available=self.children.adoption_available
            from native_partners import NativePartners
            project_record=(lambda partner_id,progression:
                partner_record_projection(self,partner_id,progression)) if partner_record_projection else None
            self.partners=NativePartners(self.active[2],role,emit,project_record,
                prepare_profile=self.prepare_identity_profile,post_commit=self.sync_shenbing_profile)
            from native_shenbing_combat import bind as bind_shenbing_combat
            from native_shenbing_passive_entry import bind as bind_shenbing_passives
            bind_shenbing_combat(self)
            bind_shenbing_passives(self.active[0].entry_skills,self.active[2].store,session_nonce=self.session_nonce)
            from native_xinfa_combat import XinfaCombatRuntime
            self.xinfa_combat=XinfaCombatRuntime(self)
            if self.active and getattr(self.active[0],'entry_skills',None) is not None:
                self.active[0].entry_skills.xinfa_combat=self.xinfa_combat
            from native_identity import Identity,enabled as identity_enabled
            self.identity=Identity(self,emit,terrain=terrain) if identity_enabled(HERE) else None
            if self.identity:
                self.npc_shops.extra_stocks=self.identity.supplies.stocks
                from identity_contract_services import merge_world_catalog
                self.npcs.catalog=merge_world_catalog(self.npcs.catalog)
                from identity_assassination_services import merge_world_catalog as merge_assassination
                self.npcs.catalog=merge_assassination(self.npcs.catalog)
                from identity_merchant_services import merge_world_catalog as merge_merchants
                self.npcs.catalog=merge_merchants(self.npcs.catalog)
            from native_travel import Travel
            from build_scene_probe import decode_scene
            template=next(p for p in self.roles.scene_packets if int.from_bytes(p[4:8],'big')==0x3fd)
            old=decode_scene(template)
            initial=dict(map_id=role['map_id'],x=role['map_x'],y=role['map_y'],z=old['z'],layer=old['layer'],direction=old['direction'])
            if role['career']==11 and role['map_id'] in (10001,13950):
                initial=SNOW_START.copy()
            self.travel=Travel(self.active[2],role,self.session_nonce,emit,self.transfer_scene,initial,terrain=terrain,
                               encounter_profile_hooks=(self.prepare_inner_profile,self.install_inner_profile))
            self.instance_id=self.travel.restored_instance_id
            from native_instances import Instances
            from native_dungeon_runtime import enabled as dungeon_enabled
            from tianbofu_dungeon import TianbofuDungeon as DungeonRuntime
            gameplay=dungeon_enabled(HERE)
            admission=None
            if self.expanded:
                from native_all_instance_admission import AllInstanceAdmission
                admission=AllInstanceAdmission()
            self.instances=Instances(self.active[2],role,self.travel,self.npcs,self.session_nonce,emit,
                inspection=(HERE/'instance_entry_probe.flag').exists(),team_provider=lambda:self.team,gameplay=gameplay,
                admission_catalog=admission,expanded=self.expanded,social=self.social,
                manor_profile_refresh=self.refresh_manor_profile,farm_rating=lambda:self.profile['_ratings']['zhanli'])
            from native_fybattle_service import Service as FybattleService
            self.fybattle=FybattleService(self,emit,profile_hooks=(self.prepare_fybattle_profile,self.install_fybattle_profile))
            self.family=FamilyService(role['actor_id'],emit,self.social,enter_home=self.instances.enter_family_home,
                                      enter_activity=self.instances.enter_haihe,team_provider=lambda:self.team,
                                      manor_imprint_prepare=self.prepare_manor_imprint_profile,
                                      manor_imprint_install=self.install_manor_imprint_profile,
                                      resource_npc=self.npcs.family_resource_npc,
                                      current_map=lambda: self.npcs.map_id if self.scene_ready else None)
            self.npcs.bind_family_warehouse()
            self.npcs.bind_family_resource_donation()
            self.npcs.bind_family_foresters()
            self.npcs.bind_family_union_official()
            self.npcs.bind_feitian_guides()
            self.npcs.bind_haihe_boat(lambda: self.world_mobs is not None and self.world_mobs.haihe_cleared())
            self.npcs.bind_league_coaches()
            from native_family import active_home, formal_home_member
            self.npcs.bind_family_transport(lambda: active_home(self), lambda: formal_home_member(self))
            from native_ship_refit import haihe_access
            self.npcs.haihe_shipyard_access=lambda:haihe_access(self)
            from native_family_field import FamilyFieldWork, ManorFieldWork
            self.family.field_work=FamilyFieldWork(self,self.social,self.calendar.force_quick)
            self.family.manor_work=ManorFieldWork(self,self.social,self.calendar.force_quick)
            from native_family_wine import FamilyWine
            self.family_wine=FamilyWine(self,self.active[2],role,self.session_nonce,emit)
            self.npcs.bind_family_wine(self.family_wine)
            from native_family_brewing import FamilyBrewing
            self.family_brewing=FamilyBrewing(self,self.active[2],role,emit)
            from native_family_drunk import FamilyDrunk
            self.family_drunk=FamilyDrunk(self,self.active[2],role,emit,lingshi=self.fitting_lottery)
            self.family_drunk.recover_login()
            from native_yanwu import Yanwu
            self.yanwu=Yanwu(self,emit)
            from native_tianbofu import Tianbofu
            self.tianbofu=Tianbofu(self,emit)
            if self.expanded:
                from native_all_dungeon_content import content,playable_maps
                from heart_sword_content import panel_maps
                from native_all_dungeon_rewards import reward_quote
                import native_all_dungeon_attacks
                from native_dungeon_intros import enabled as intros_enabled
                self.dungeon=DungeonRuntime(self,terrain,emit,content_provider=content,reward_provider=reward_quote,
                    supported_maps=playable_maps() | panel_maps().keys(),attack_provider=native_all_dungeon_attacks,introductions=intros_enabled(HERE))
            else:self.dungeon=DungeonRuntime(self,terrain,emit) if gameplay else None
            if self.dungeon is None:
                from tianbofu_dungeon import TianbofuDungeon
                self.dungeon=TianbofuDungeon(self,terrain,emit,supported_maps={43001})
            from tianbofu_dungeon import TianbofuDungeon
            self.yulingong_dungeon=(self.dungeon if type(self.dungeon) is TianbofuDungeon
                                    else TianbofuDungeon(self,terrain,emit,supported_maps={43001}))
            from native_yulingong import Yulingong
            self.yulingong=Yulingong(self,emit,prepare_profile=self.prepare_yulingong_profile,
                                    post_commit=self.install_yulingong_profile)
            self.yulingong_dungeon.yulingong_transaction=(self.yulingong.prepare_runtime_commit,
                                                        self.install_yulingong_profile)
            from native_yulingong_hunyuan import Hunyuan
            self.hunyuan=Hunyuan(self,terrain,emit)
            from native_dungeon_healing import received
            def received_item_heal(amount):
                from native_fybattle_imprints import received_heal_amount
                val=received_heal_amount(self,received(self._dungeon_runtime(),amount),consumable=True)
                return self.xinfa_combat.scale_received_heal(val) if self.xinfa_combat is not None else val
            self.active[1].bag.effect_handler.received_heal=received_item_heal
            from native_world_mob_runtime import WorldMobRuntime,enabled as world_mobs_enabled
            self.world_mobs=WorldMobRuntime(self,terrain,emit) if world_mobs_enabled(HERE) else None
            if (self.world_mobs or self.identity) and self.dungeon is None:
                self.active[0].entry_skills.bind_authority(self.public_entry_authority)
            from native_skill_facts import SkillFacts
            from native_mana_restore import ManaRestore,CustomResourceRestore
            import time
            self.skill_facts=SkillFacts(self,terrain,emit,clock=time.monotonic)
            def mana_blocked(scope,now):
                e=self.active[0].entry_skills
                from native_common_skills import mana_restore_blocked
                powers=dict(self.active[1].bag.effect_handler.powers);powers.update(self.active[2].store.state.powers)
                return mana_restore_blocked(e,e.fresh_state(scope),dict(scope=scope,powers=powers,battle=False),now)
            self.mana_restore=ManaRestore(self.active[2].store,self.active[1].bag.effect_handler,
                lambda:self.profile,self.power4_scope,mana_blocked,emit,clock=time.monotonic)
            def _custom_resource_in_combat():
                e=self.active[0].entry_skills if self.active else None
                if e is not None and getattr(e,'_battle_sync_state',None) is True:
                    return True
                d=self._dungeon_runtime() if self.dungeon else None
                if d is not None and d.active() and d.boss and d.boss.get('aggro'):
                    return True
                return False
            self.custom_resource_restore=CustomResourceRestore(self.active[2].store,self.active[1].bag.effect_handler,
                lambda:self.profile,self.power4_scope,lambda:self.active[0].entry_skills if self.active else None,
                _custom_resource_in_combat,emit,clock=time.monotonic)
            if self.dungeon:
                self.dungeon.recover_disconnected_death()
                self.yulingong_dungeon.recover_disconnected_death()
                self.instances.before_leave=lambda:self._dungeon_runtime().before_leave()
            from native_raid_team import RaidTeam
            from native_solo_team import SoloTeam
            if self.team is not None and self.team.actor!=role['actor_id']:
                self.team_cleanup.extend(self.team.detach());self.team=None
            if self.team is None:
                if team_registry is not None and self.connection is not None:
                    from native_career_team_effects import snapshot as team_effect_snapshot
                    self.team=RaidTeam(team_registry,self,emit,effects=lambda:team_effect_snapshot(self,terrain))
                else:self.team=SoloTeam(role,self.session_nonce,self.team_member,emit)
            if self.identity:self.identity.tx.team=self.team
            self.social.recover_combat_achievements()
            self.active[2].rally_available=type(self.team)is RaidTeam
            if self.active[2].rally_available:
                self.team.registry.bind_social_store(self.team.lease,self.active[2].store)
                self.npcs.tongxin_entry=lambda:self.team.registry.tongxin_ceremony.can_enter(self.team)
            if self.expanded:
                from native_fybattle_portal import Portal
                self.portal=Portal(self,self.instances.catalog,content,self.fybattle.enter,
                    self.instances.leave_offline,emit,
                    native_ready=lambda scene,actor,mid:bool(terrain and terrain.player_sample(scene,actor,mid)),
                    defeat_callback=self.dungeon.debug_defeat,preview_callback=self.dungeon.debug_preview,
                    cast_callback=self.dungeon.debug_cast,fybattle=self.fybattle)
                emit('offline_dungeon_portal_started',actor=role['actor_id'],url=self.portal.url,maps=len(self.portal.maps),
                    attributes='original_hp_attack_defense_no_scaling')
            loc=self.travel.location
            self.movement=MovementState(role['actor_id'],(loc['x'],loc['y'],loc['z'],loc['layer']))
            self.active[0].movement=self.movement
            from gm_core import LiveGM
            try:self.gm=LiveGM(self.active[2],role,profile,emit,coordinator=self)
            except Exception as error:
                self.gm=None;emit('gm_bridge_error',error=str(error))
            self.scene_cleanup.extend(self.cultivation.expire_items())
            emit('career_initialized',career=role['career'],actor=role['actor_id'],
                 skills=profile['skills'],main_slots=profile['main_slots'],equipment=profile['equipment'])
        def public_entry_authority(self,action,proposal):
            if action in('snapshot','commit'):
                from native_entry_owned_authority import dispatch_owned_entry_authority,NOT_OWNED
                owned=dispatch_owned_entry_authority(self,action,proposal)
                if owned is not NOT_OWNED:return owned
            if self.world_mobs and self.world_mobs.active():
                from native_entry_world import authority
                return authority(self.world_mobs,action,proposal)
            raise ValueError('当前野外技能场景尚未就绪')
        def _dungeon_runtime(self):
            runtime=(self.hunyuan.dungeon if self.hunyuan and self.hunyuan.dungeon.active()
                     else self.yulingong_dungeon if self.yulingong_dungeon.active() else self.dungeon)
            entry=self.active[0].entry_skills
            if entry and entry._dungeon_control_owner is not runtime:
                from native_entry_runtime import authority
                entry._dungeon_control_owner=runtime
                entry.bind_authority(lambda action,proposal:authority(runtime,action,proposal))
            gaibang=self.active[0].gaibang_xp
            if gaibang is not None:
                if runtime.active() or not (self.world_mobs and self.world_mobs.active()):
                    gaibang.bind_authority(runtime._gaibang_entry)
                else:
                    gaibang.bind_authority(self.world_mobs._gaibang_entry)
            return runtime
        def team_member(self):
            role=self.role;state=self.active[2].store.state;location=dict(self.travel.location)
            reader=getattr(terrain,'player_sample',None)
            sample=reader(self.npcs.scene,role['actor_id'],location['map_id']) if reader else None
            if sample:location.update(zip(('x','y','z','layer'),sample['position']))
            hp,max_hp=state.powers[0];mp,max_mp=state.powers[1]
            dingli,max_dingli=self.active[1].bag.effect_handler.powers.get(3,(0,0))
            ratings=self.profile['_ratings'];context=self.instances.context
            relation=state.social['tongxin']
            return dict(actor=role['actor_id'],name=role['name'],level=role['level'],career=role['career'],
                gender=int.from_bytes(bytes.fromhex(role['model'])[:4],'big'),map_id=location['map_id'],
                family_id=state.social['family_id'],
                tongxin=(relation['partner'],relation['id']) if relation is not None else None,
                jinlan=tuple((gid,tuple(sorted(group['members']))) for gid,group in state.social['jinlan'].items()),
                x=location['x'],y=location['y'],layer=location['layer'],instance=context['id'] if context else 0,
                instance_opened_at=context['created'] if context and context['phase']=='active' else 0,
                hp=hp,max_hp=max_hp,mp=mp,max_mp=max_mp,dingli=dingli,max_dingli=max_dingli,
                gongli=ratings['gongli'],zhanli=ratings['zhanli'])
        @contextmanager
        def gender_change_guard(self):
            from native_raid_team import RaidTeam
            guard=self.team.registry.lock if type(self.team)is RaidTeam else nullcontext()
            with guard,self.social.lock:
                yield
        def gender_change_issue(self):
            from gender_session_rules import unavailable_reason
            with self.gender_change_guard():
                return unavailable_reason(self,terrain)
        def mall_purchase_context(self):
            if (terrain is None or self.role is None or not self.scene_ready
                or self.npcs is None or self.travel is None):return {}
            sample=terrain.player_sample(self.npcs.scene,self.role['actor_id'],self.travel.location['map_id'])
            if sample is None:return {}
            vip=(sample.get('native_status')or{}).get('vip')
            if vip is None or vip['known']is not True or vip['actor']!=str(self.role['actor_id']):return {}
            context={'native_vip_0':vip['value']}
            if vip['value']:context['native_vip_0_valid_until_host']=vip['valid_until_host']
            return context
        def refresh_gender_profile(self,previous_gender):
            if self.role['model'][:8]==previous_gender:return []
            self.base_profile=base_profile_for(self.role)
            store=self.active[2].store
            profile=self.compose_live_profile(store.state,fashion_now=store.wall_clock())
            packets=self.sync_shenbing_profile(profile)
            self.active[1].profile=profile
            entry=self.active[0].entry_skills
            cleanup=[]
            if entry is not None:
                cleanup,entry._career_cleanup=entry._career_cleanup,[]
            for role in self.roles.roles:
                if role['actor_id']==self.role['actor_id'] and role is not self.role:
                    role.update(model=self.role['model'],face_request=self.role['face_request'])
            return [*cleanup,*packets,*self.team.initial()]
        def poll_role_face(self):
            previous=self.role['model'][:8]
            packets=self.roles.face.poll(self.role,self.active[2])
            return [*packets,*self.refresh_gender_profile(previous)]
        def compose_live_profile(self,state,*,role=None,**options):
            if role is None:role=self.role
            from native_growth_profile import compose_profile
            from family_manor_imprints import active_selection
            from family_tech import active_command_battle
            now=self.active[2].store.wall_clock()
            from native_career_action_read import active
            action=active(self.dungeon)if self.dungeon is not None else None
            if action is not None:
                mono,wall=action.clock_pair
                now=wall+action.at-mono
                options.setdefault('fashion_now',now)
                options.setdefault('music_now_ms',int(now*1000))
            selected=active_selection(state,now)
            ranks=self.profile.get('_manor_commander_ranks',()) if active_command_battle(state,now) else ()
            if options.get('fashion_now')is None:options['fashion_now']=now
            profile=compose_profile(self.base_profile,state,manor_imprints=selected,manor_commander=ranks,title_primary=False,**options)
            context=state.travel.get('instance')
            if context and 'yulingong' in context and context['phase'] in ('active','complete'):
                from native_growth_profile import apply_sources
                from yulingong_plans import sources as plan_sources
                from yulingong_gear import apply_multipliers as gear_multipliers
                from yulingong_state import local_progress
                from yulingong_imprints import combat_bonuses
                from yulingong_growth import sources as growth_sources,combat_bonuses as growth_combat_bonuses
                loadout=plan_sources(state,context)
                sources=[*growth_sources(state,context),*loadout['sources']]
                fight_before=profile['fight']
                profile=apply_sources(profile,sources)
                profile=gear_multipliers(profile,loadout['multipliers'])
                raw_fight=profile['fight'][:]
                challenge=context['yulingong']
                bonus=combat_bonuses(state.travel,challenge['level'],challenge['camp_pos']-1)
                growth_bonus=growth_combat_bonuses(state,context)
                maximum=int(profile['powers'][0]*bonus['max_hp_multiplier']*growth_bonus['max_hp_multiplier'])
                if not 1<=maximum<2**31:raise ValueError('羽林宫本地生命上限超出协议范围')
                profile['powers'][0]=profile['fight'][0]=maximum
                # 羽林宫来源不加入全局_rating_basis/_ratings；raw_fight在生命倍率前，delta已含主属性派生。
                profile['_yulingong_local']=dict(instance=context['id'],imprints=bonus,growth=growth_bonus,
                    smelter_guids=[int(guid) for guid in loadout['card_guids']
                        if guid in local_progress(state.travel)['forge']['items']],
                    loadout=loadout,sources=sources,raw_fight=raw_fight,
                    fight_delta=[value-base for value,base in zip(raw_fight,fight_before)],
                    multipliers={key:bonus[key]*growth_bonus[key] for key in bonus})
            from native_title_attributes import primary_references,project_primary
            from native_fybattle_equipment import project as fybattle_profile
            gender=int.from_bytes(bytes.fromhex(role['model'])[:4],'big')
            profile=fybattle_profile(profile,state,now=now,sex={0:1,1:2,2:3}[gender])
            from native_consumable_buffs import project as project_consumable_buffs
            profile=project_consumable_buffs(profile,state,now)
            profile=project_primary(profile,primary_references(state,options['fashion_now']))
            from native_dungeon_yaoyue import project_inner_profile
            return project_inner_profile(profile,state)
        def prepare_fybattle_profile(self,state):
            from progression_state import clamped_powers
            from build_full_attr_cache_probe import build_cache_sync
            from native_item_effects import build_power_sync
            profile=self.compose_live_profile(state)
            state.powers=clamped_powers(state.powers,profile)
            packets=[build_cache_sync(profile.get('primary_cache',profile['primary']),profile['fight']),
                     build_power_sync(self.role['actor_id'],state.powers)]
            return profile,packets
        def install_fybattle_profile(self,profile):
            self.profile=profile
            self.active[0].update_profile(profile)
            self.active[1].profile=profile
            if self.gm:self.gm.profile=profile
        def prepare_inner_profile(self,state):
            from native_dungeon_yaoyue import prepare_inner_profile
            return prepare_inner_profile(self.profile,state)
        def install_inner_profile(self,profile):
            from native_dungeon_yaoyue import inner_profile_packets
            self.install_fybattle_profile(profile)
            hp=self.active[2].store.state.powers[0]
            self.active[1].bag.effect_handler.powers[0]=hp
            return inner_profile_packets(self.role['actor_id'],profile,hp)
        def prepare_yulingong_profile(self,state):
            from progression_state import clamped_powers
            profile=self.compose_live_profile(state)
            return profile,clamped_powers(state.powers,profile)
        def install_yulingong_profile(self,profile):
            self.active[2]._restore()
            packets=self.sync_shenbing_profile(profile)
            self.active[1].profile=profile
            return packets
        def updated_manor_profile(self,state,*,actors=None):
            from family_manor_imprints import active_selection
            from native_growth_profile import compose_profile
            from native_social import manor_commander_ranks

            mall=self.active[2]
            now=mall.store.wall_clock()
            selected=active_selection(state,now)
            ranks=manor_commander_ranks(mall.store.path.parent,mall.role,state,now,actors=actors)
            if (selected==self.profile.get('_manor_imprint_selection',())
                    and ranks==self.profile.get('_manor_commander_ranks',())):
                return None
            return compose_profile(self.base_profile,state,manor_imprints=selected,
                                   manor_commander=ranks,fashion_now=now)
        def prepare_manor_imprint_profile(self,draft):
            from progression_state import clamped_powers

            profile=self.updated_manor_profile(draft)
            if profile is not None:
                draft.powers=clamped_powers(draft.powers,profile)
            return profile
        def refresh_manor_profile(self,actors):
            from progression_state import clamped_powers

            store=self.active[2].store
            profile=self.updated_manor_profile(store.state,actors=actors)
            if profile is None:
                return []
            powers=clamped_powers(store.state.powers,profile)
            if powers!=store.state.powers:
                draft=copy.deepcopy(store.state)
                draft.powers=powers
                store._commit(draft)
            return self.install_manor_imprint_profile(profile)
        def manor_speed_packet(self,profile):
            from native_career_speed_owner import manor_baseline

            baseline=next(packet for packet in self.roles.scene_packets
                          if len(packet)>22 and packet[4:8]==b'\x00\x00\x0d\xa3' and packet[22]==11)
            return manor_baseline(baseline,profile,self.role['actor_id'])
        def install_manor_imprint_profile(self,profile):
            self.active[2]._restore()
            packets=self.sync_shenbing_profile(profile)
            self.active[1].profile=profile
            entry=self.active[0].entry_skills
            cleanup=[]
            if entry is not None:
                cleanup,entry._career_cleanup=entry._career_cleanup,[]
            return [*cleanup,*packets,self.manor_speed_packet(profile)]
        def prepare_shenbing_profile(self,progress):
            from progression_state import scaled_powers
            profile=self.compose_live_profile(self.active[2].store.state,shenbing=progress)
            return profile,scaled_powers(self.active[2].store.state.powers,profile)
        def prepare_cultivation_profile(self,progress,*,equipped=None,xinfa_fragments=None):
            from progression_state import scaled_powers
            profile=self.compose_live_profile(self.active[2].store.state,cultivation=progress,equipped=equipped,xinfa_fragments=xinfa_fragments)
            return profile,scaled_powers(self.active[2].store.state.powers,profile)
        def prepare_identity_profile(self,state):
            from progression_state import scaled_powers
            profile=self.compose_live_profile(state)
            return profile,scaled_powers(self.active[2].store.state.powers,profile)
        def prepare_music_profile(self,state,*,now_ms):
            from progression_state import clamped_powers
            profile=self.compose_live_profile(state,music_now_ms=now_ms)
            return profile,clamped_powers(self.active[2].store.state.powers,profile)
        def sync_shenbing_profile(self,profile):
            from build_full_attr_cache_probe import build_cache_sync
            changed=(self.profile.get('_fusion',{}).get('effective_serial',0)!=
                     profile.get('_fusion',{}).get('effective_serial',0))
            cleanup=[]
            if changed:
                self._close_youyu('fusion_selection')
                skills=self.active[0];skills._cancel_pending();skills.seen.clear()
                cleanup.extend(skills.clear_wudu_state())
                if skills.entry_skills:skills.entry_skills.reset()
                if skills.gaibang_xp:skills.gaibang_xp.cancel('fusion_selection')
                if skills.zhenwu_window:
                    cleanup.extend(skills.zhenwu_window.clear_window());skills.zhenwu_window.driver_tail=None
                if self.dungeon:self.dungeon._cancel_followups('fusion_selection')
                if self.world_mobs:self.world_mobs.landings.clear()
            self.profile=profile;self.active[0].update_profile(profile)
            from gift_power_history import observe_store as observe_power
            observe_power(self.active[2].store,profile['_ratings'])
            # 在线属性变更只同步上限并截断超额，保留当前定力及破定状态。
            effect=self.active[1].bag.effect_handler;maximum=profile['powers'][3]
            effect.powers[3]=(min(effect.powers[3][0],maximum),maximum)
            if self.gm:self.gm.profile=profile
            from native_ratings import sync
            from deco_protocol import build_deco_sync
            from native_career_description_wire import ids_for_sync
            result=[*cleanup,build_cache_sync(profile.get('primary_cache',profile['primary']),profile['fight']),
                    self.active[0].learn_packet,self.active[1].bag.effect_handler.sync(),*sync(profile),
                    build_deco_sync(self.role['actor_id'],ids_for_sync(profile))]
            if self.scene_ready:
                from gongli_achievements import refresh_packets as gongli_refresh
                result.extend(gongli_refresh(self.active[2].store.state.gongli_achievements,profile['_ratings']['gongli']))
            if changed:
                payload=self.fusion_hotbar_payload()
                if payload is not None:
                    from skill_protocol import response
                    result.append(response(0x343,payload))
            result.extend(self.shenbing_ground.sync_cooldown())
            result.extend(self.fashion_summons.sync_cooldown())
            result.extend(self.starlight_summons.sync_cooldown())
            result.extend(self.white_egret_summons.sync_cooldown())
            result.extend(self.shenbing_dabei.sync_cooldown())
            return result
        def fusion_hotbar_payload(self):
            if not self.role or len(self.active)<3:return None
            template=HERE/'skills_bar_candidate.343.bin'
            if not template.exists():return None
            packet,_=self.active[0].skillbar.restore(template.read_bytes(),self.profile['main_slots'])
            return self.fusion_shortcuts([packet])[0][12:]
        def fusion_shortcuts(self,packets):
            if not self.role or len(self.active)<3:return packets
            from native_fusion import project_hotbar
            from skill_protocol import response
            state=self.active[2].store.state.cultivation['fusion']
            return [response(0x343,project_hotbar(p[12:],state,career=self.role['career'],level=self.role['level']))
                    if int.from_bytes(p[4:8],'big')==0x343 else p for p in packets]
        def sync_yulingong_team_scene(self,force=False):
            from time import monotonic
            from native_raid_team import RaidTeam
            if not self.role or not self.travel or type(self.team)is not RaidTeam:return []
            now=monotonic()
            if not force and now<self.yulingong_team_poll_at:return []
            self.yulingong_team_poll_at=now+.3
            registry=self.team.registry
            registry.yulingong_host.expire()
            runs=registry.yulingong_runs
            runs.expire()
            for token in runs.binding(self):runs.poll(self,token)
            store=self.active[2].store
            from native_yulingong_team_run import saved_team_entry
            team_entry=saved_team_entry(store)
            context=store.state.travel['instance']
            instance_id=context['id'] if context else 0
            packets=[]
            if team_entry and context and context['phase'] in ('active','complete'):
                draft=copy.deepcopy(store.state)
                profile=self.yulingong.prepare_arrival(draft)
                if draft!=store.state:
                    runs.commit_member_update(self,team_entry[0],draft)
                if profile!=self.profile or self.yulingong_team_profile_instance!=instance_id:
                    packets.extend(self.install_yulingong_profile(profile))
                self.yulingong_team_profile_instance=instance_id
            if self.instance_id==instance_id:return packets
            location=context['location'] if context else store.state.travel['location']
            scene_packets=self.transfer_scene(location,prepare=True,instance_id=instance_id)
            self.travel.location=copy.deepcopy(location)
            pending=store.state.travel['pending']
            self.travel.deadline=(self.travel.clock()+60 if team_entry and context
                                  and context['phase']=='loading' and pending else None)
            self.transfer_scene(location,prepare=False,instance_id=instance_id)
            return [*packets,*scene_packets]
        def transfer_scene(self,location,*,prepare,instance_id=0):
            if prepare:
                packets=self.decorate(0x320,list(self.roles.scene_packets),location_override=location,instance_override=instance_id,prepare=True)
                return [p for p in packets if int.from_bytes(p[4:8],'big')!=0x32b]
            if self.housing:
                self.scene_cleanup.extend(self.housing.interaction.clear())
                self.housing.bath.clear()
            if self.dungeon:self.scene_cleanup.extend(self._dungeon_runtime().cancel_intro('transfer'))
            if self.calendar:self.scene_cleanup.extend(self.calendar.story.swamp_wake.cancel())
            if self.calendar:self.scene_cleanup.extend(self.calendar.story.cloud_village.cancel())
            if self.calendar:self.scene_cleanup.extend(self.calendar.story.cloud_glass.cancel())
            if self.family_brewing:self.scene_cleanup.extend(self.family_brewing.close_scene())
            if self.family:
                for work in self.family.field_runtimes():self.scene_cleanup.extend(work.close_scene())
            if self.family_drunk:
                self.scene_cleanup.extend(self.family_drunk.close_scene())
                self.scene_cleanup.extend(self.family_drunk.sync_free_war_ward(leaving=True))
            self.scene_cleanup.extend(self.team_cleanup);self.team_cleanup=[]
            if self.shared_npc is not None and self.shared_npc.instance!=instance_id:self._close_shared_npc('scene_transfer')
            self._close_youyu('scene_transfer')
            self.partner_summons.reset()
            self.scene_cleanup.extend(self.fashion_summons.clear())
            self.scene_cleanup.extend(self.wenxin_trees.clear())
            self.scene_ready=False
            self.scene_cleanup.extend(self.timed_appearance.leave_scene())
            self.scene_cleanup.extend(self.consumable_buffs.leave_scene())
            self.scene_cleanup.extend(self.social_item_effects.leave_scene())
            if self.calendar:self.scene_cleanup.extend(self.calendar.story.quick_buffs.leave_scene())
            self.scene_cleanup.extend(self.starlight_summons.clear())
            self.scene_cleanup.extend(self.white_egret_summons.clear())
            self.fashion_spatial.clear()
            from native_raid_team import RaidTeam
            if type(self.team)is RaidTeam:self.team.clear_effects(location=location,instance=instance_id)
            if self.shadow:self.shadow.reset()
            if self.active[0].entry_skills:
                self.scene_cleanup.extend(self.active[0].entry_skills.clear())
            if self.puppet_runtime:self.puppet_runtime.invalidate('world_transfer')
            from native_career_entity_runtime import reset as reset_entities
            reset_entities(self)
            self.instance_id=instance_id
            if self.identity:self.scene_cleanup.extend(self.identity.close())
            self.movement=MovementState(self.role['actor_id'],(location['x'],location['y'],location['z'],location['layer']))
            self.active[0].movement=self.movement;self.active[0].pending=[];self.active[0].seen.clear()
            self.active[0].clear_wudu_state()
            if self.dungeon:
                from native_dungeon_shewang import Shewang
                if type(self.dungeon.document_mechanics)is Shewang:
                    self.scene_cleanup.extend(self.dungeon.document_mechanics.cleanup())
                self.scene_cleanup.extend(self.dungeon.barrier.clear('transfer'))
                self.dungeon.reset()
                if self.yulingong_dungeon is not self.dungeon:self.yulingong_dungeon.reset()
            if self.hunyuan:self.hunyuan.dungeon.reset()
            if self.world_mobs:self.scene_cleanup.extend(self.world_mobs.reset())
            if self.npcs:self.npcs.reset()
            if terrain:terrain.deactivate()
            return []
        def decorate(self,mid,packets,*,location_override=None,instance_override=None,prepare=False):
            if self.role is None:raise ValueError('role was not selected')
            lessons=[*self.children.poll_care(), *self.children.poll_lessons()]if mid==0x320 and not prepare else []
            role=self.role;profile=self.profile
            packets=[build_role_scene(p,uid=self.uid,actor=role['actor_id'],name=role['name'],
                    model=bytes.fromhex(role['model']),career=role['career'],primary=profile['primary'],
                    fight=profile['fight'],powers=profile['powers'],level=role['level'],
                    location=location_override or (self.travel.location if self.travel else None),
                    instance_id=self.instance_id if instance_override is None else instance_override,
                    used_name=role_used_name(role)) if int.from_bytes(p[4:8],'big')==0x3fd else p for p in packets]
            from native_career_speed_owner import manor_baseline
            packets=[manor_baseline(p,{} if prepare else profile,role['actor_id'])
                     if int.from_bytes(p[4:8],'big')==0xda3 and len(p)==32
                     and p[20]==1 and p[22]==11 else p for p in packets]
            for h in self.active:
                packets=h.decorate_replies(mid,packets,prepare=True)if prepare and h is self.active[1]else h.decorate_replies(mid,packets)
            packets=self.fusion_shortcuts(packets)
            if mid==0x320 and not prepare and self.partners is not None:
                partner_sync=self.partners.initial()
                if partner_sync is not None:packets.append(partner_sync)
            if mid==0x320 and not prepare:
                packets.extend(lessons)
                packets.append(self.children.initial())
                packets.append(self.housing.snapshot())
                from native_medals import claim_expired_rewards
                packets.extend(claim_expired_rewards(self.active[2]))
                from native_medal_challenges import initial as medal_challenge_sync
                packets.append(medal_challenge_sync(self.active[2].store))
                packets.append(native_face_plan.sync_packet(role, self.roles.face.path))
                if os.environ.get('TD_FAST_MOVEMENT') == '1':
                    packets.append(native_body_type_switch.sync_packet(role, self.roles.face.path))
                    packets.append(native_jingui.sync_packet(self.roles.face.path, int(self.active[2].store.wall_clock())))
            if mid==0x320 and 'primary_cache' in profile:
                from build_full_attr_cache_probe import build_cache_sync
                cache=build_cache_sync(profile['primary_cache'],profile['fight'])
                packets=[cache if int.from_bytes(p[4:8],'big')==0x515 else p for p in packets]
                from native_ratings import sync
                packets.extend(sync(profile))
                from deco_protocol import build_deco_sync
                from native_career_description_wire import ids_for_sync
                packets.append(build_deco_sync(role['actor_id'],ids_for_sync(profile)))
            if mid==0x320 and not prepare:
                from dual_career_rules import rules as dual_rules
                if role['level']>=dual_rules().level:
                    from native_dual_career import snapshot
                    store=self.active[2].store
                    packets.append(snapshot(role,store.state,int(store.wall_clock())))
            if mid==0x320 and self.team_cleanup and not prepare:
                packets=[*self.team_cleanup,*packets];self.team_cleanup=[]
            return packets
        def _with_scene_cleanup(self,packets):
            cleanup=self.scene_cleanup;self.scene_cleanup=[]
            return [*cleanup,*packets]
        def _sync_partner_quests(self,previous_partners,current_state):
            if not self.calendar or not self.role or previous_partners==current_state.partners:
                return []
            import types
            import partner_promotion_quests
            import quest_protocol
            mall=self.active[2]
            level=self.role['level']
            now=int(mall.store.wall_clock())
            prev_acc,prev_done=partner_promotion_quests.snapshot_rows(
                mall,types.SimpleNamespace(partners=previous_partners),level,now)
            cur_acc,cur_done=partner_promotion_quests.snapshot_rows(
                mall,current_state,level,now)
            if prev_done!=cur_done or [r.quest_id for r in prev_acc]!=[r.quest_id for r in cur_acc]:
                return [self.calendar.force_quick.snapshot(current_state)]
            events=[]
            for old_row,new_row in zip(prev_acc,cur_acc):
                if old_row.counters!=new_row.counters:
                    for idx,(ov,nv) in enumerate(zip(old_row.counters,new_row.counters)):
                        if ov!=nv:
                            events.append((1,(new_row.quest_id,idx,nv,None)))
            if not events:
                return []
            return [quest_protocol.build_events(events[i:i+10]) for i in range(0,len(events),10)]
        def handle_request(self,mid,inner):
            if mid == 0x172 and len(inner) >= 39:
                from native_career_max_ranks import normalize_cast_frame, remap_failure_packets
                norm_inner, raw_spell, root_spell = normalize_cast_frame(inner, self.active[0].spells if self.active else None)
                if raw_spell != root_spell:
                    return remap_failure_packets(self.handle_request(mid, norm_inner), root_spell, raw_spell)
            if mid == 0x172 and len(inner) >= 38:
                from native_dungeon_yaoyue import current as yaoyue_current
                yaoyue = yaoyue_current(self.dungeon)
                if yaoyue is not None and yaoyue.rush.expired():
                    from skill_support import build_cast_failure
                    packets = yaoyue.rush.expire()
                    packets.append(build_cast_failure(int.from_bytes(inner[32:36], 'big'),
                                                      int.from_bytes(inner[36:38], 'big')))
                    return self._with_scene_cleanup(packets)
            from native_dungeon_weiwuya import current as wei_current
            wei=wei_current(self.dungeon)
            if wei is not None and wei.pending is not None:
                self.scene_cleanup.extend(wei.retry())
            from native_story_quick_buffs import handle_request as story_buff_request
            controlled=story_buff_request(self,mid,inner)
            if controlled is not None:return controlled
            controlled=self.social_item_effects.guard_request(mid,inner)if self.social_item_effects else None
            if controlled is not None:return controlled
            from native_fybattle_combat import guard_request as fybattle_buff_request
            controlled=fybattle_buff_request(self,mid,inner)
            if controlled is not None:return controlled
            from native_dungeon_hanyingying_input import current as hyy_current
            hyy=hyy_current(self.dungeon)
            if mid in (0x4,0xc,0x172) and hyy is not None and hyy.native_input.pending is not None:
                self.scene_cleanup.extend(hyy.native_input.retry())
            if mid in (0x4,0xc):
                from native_dungeon_tujiaojiao import current as tu_current
                tu=tu_current(self.dungeon) if self.dungeon is not None else None
                if tu is not None and tu.pending is not None and tu.pending['hit'] is not None:
                    self.scene_cleanup.extend(tu.retry())
            from native_dungeon_jiangxiaoyu import JiangXiaoYu
            from native_dungeon_zhangjing import ZhangJing
            mechanic=self.dungeon.document_mechanics if self.dungeon is not None else None
            if (mid in (0x4,0xc) and type(mechanic) in (JiangXiaoYu, ZhangJing)
                    and mechanic.pending is not None and mechanic.pending['incoming'] is not None):
                self.scene_cleanup.extend(mechanic.retry())
            if mid in (0x4,0xc) and self.dungeon is not None:
                from native_dungeon_wanchunliu import current as wan_current
                from native_dungeon_yannantian import current as yan_current
                mechanic = wan_current(self.dungeon) or yan_current(self.dungeon)
                if mechanic is not None and mechanic.pending is not None and mechanic.pending['hit'] is not None:
                    self.scene_cleanup.extend(mechanic.retry())
            if mid in (0x4,0xc):
                from native_dungeon_suyelai import current as su_current
                su=su_current(self.dungeon) if self.dungeon is not None else None
                if su is not None and su.pending is not None and su.pending['hit'] is not None:
                    self.scene_cleanup.extend(su.poll_deadline() if su.expired() else su.retry())
            if mid in (0x4,0xc):
                from native_dungeon_liqinglian import current as li_current
                li=li_current(self.dungeon) if self.dungeon is not None else None
                if li is not None and li.pending is not None and li.pending['hit'] is not None:
                    self.scene_cleanup.extend(li.poll_deadline() if li.expired() else li.retry())
            if mid in (0x4,0xc):
                from native_dungeon_zhuque import current as zhu_current
                from native_dungeon_gongsunling import current as gsl_current
                mechanic=zhu_current(self.dungeon) or gsl_current(self.dungeon)
                if mechanic is not None and mechanic.pending is not None and mechanic.pending['hit'] is not None:
                    self.scene_cleanup.extend(mechanic.retry())
            if self.role and (self.roles.face.gender_delivery is not None or self._gender_requests):
                from native_raid_team import MAX_OUTBOX
                if len(self._gender_requests)>=MAX_OUTBOX:raise ValueError('Gender change deferred request queue full')
                self._gender_requests.append((mid,inner,self._request_boundary))
                return []
            return self._handle_gender_ready_request(mid,inner)
        def _handle_gender_ready_request(self,mid,inner):
            self.advance_ranking()
            if mid==CONFIRM_CAREER_TRANSFER:return self.confirm_career_transfer(inner)
            if self.shared_npc is not None and self.shared_npc.blocked:
                return self._defer_shared_npc_request(mid,inner)
            if self.player_combat is not None and self.player_combat.blocked:
                if mid==0x2dd:return self.return_to_role_list(inner)
                return self._defer_player_request(mid,inner)
            if youyu_casts is not None:youyu_casts.bind_session(self)
            if player_combat is not None:player_combat.bind_session(self)
            if self.player_combat is not None:
                if self._player_requests:return self._defer_player_request(mid,inner)
                claimed=self.player_combat.request(mid,inner)
                if claimed is not None:return claimed
            return self._handle_youyu_request(mid,inner)
        def advance_ranking(self,*,now=None):
            if self.role is None or not self.active:
                return
            from native_ranking_snapshots import advance_session
            with self.social.lock:
                advance_session(self,Items,base_profile_for,now=now)
        def _resume_player_request(self,mid,inner):
            claimed=self.player_combat.request(mid,inner)if self.player_combat is not None else None
            return claimed if claimed is not None else self._handle_youyu_request(mid,inner)
        def _defer_player_request(self,mid,inner):
            from native_raid_team import MAX_OUTBOX
            if len(self._player_requests)>=MAX_OUTBOX:raise ValueError('Player combat deferred request queue full')
            self._player_requests.append((mid,inner,self._request_boundary))
            return []
        def _handle_youyu_request(self,mid,inner):
            owner=self.fashion_youyu
            if owner is None:return self._dispatch_request(mid,inner)
            with owner.tx.manager.registry.lock:
                claimed=owner.handle_request(mid,inner)
                if claimed is not None:return claimed
                if mid!=0x2dd:
                    if self._youyu_requests or not owner.can_dispatch:
                        from native_raid_team import MAX_OUTBOX
                        if len(self._youyu_requests)>=MAX_OUTBOX:raise ValueError('Youyu deferred request queue full')
                        self._youyu_requests.append((mid,inner,self._request_boundary))
                        return []
                    owner.tx._begin_gameplay()
            if mid==0x2dd:return self.return_to_role_list(inner)
            try:return owner.dispatch(self._complete_request,mid,inner)
            finally:
                with owner.tx.manager.registry.lock:owner.tx._end_gameplay()
        def _complete_request(self,mid,inner):
            from native_azhu_shared_damage import owner_action
            if self.shared_npc is not None and self.shared_npc.blocked and not owner_action(self):
                return self._defer_shared_npc_request(mid,inner)
            packets=self._dispatch_request(mid,inner)
            if packets is None and self._request_boundary is not None and self._next_received_response is not None:
                return self._next_received_response(inner,self._request_boundary)
            if packets is None and self._next_response is not None:return self._next_response(inner)
            return packets
        def _defer_shared_npc_request(self,mid,inner):
            from native_raid_team import MAX_OUTBOX
            if len(self._shared_npc_requests)>=MAX_OUTBOX:raise ValueError('共享谢晋请求队列已满')
            self._shared_npc_requests.append((mid,inner,self._request_boundary));return []
        def _dispatch_request(self,mid,inner):
            if self.active:
                from achievement_events import observe_request
                store=self.active[2].store
                previous=dict(store.state.medal_challenges)
                with observe_request(store,mid,inner):
                    packets=self._dispatch_observed_request(mid,inner)
                if packets is None:
                    return None
                from native_medal_challenges import status_updates
                return [*packets,*status_updates(previous,store.state.medal_challenges,packets)]
            return self._dispatch_observed_request(mid,inner)
        def _dispatch_observed_request(self,mid,inner):
            from native_career_daquying_request import dispatch as dispatch_daquying_recast
            from native_player_combat_heguang import dispatch as dispatch_native_heguang
            from native_player_combat_weiming import dispatch as dispatch_native_weiming
            def zhenwu_native(mid,raw):
                return dispatch_native_heguang(self,mid,raw,
                    lambda mid,raw:dispatch_native_weiming(self,mid,raw,self._dispatch_resolved_request))
            return dispatch_daquying_recast(self,mid,inner,zhenwu_native)
        def _dispatch_resolved_request(self,mid,inner):
            from native_dungeon_heart_sword_guide import handle_request as heart_guide_request
            guide_packets=heart_guide_request(self,mid,inner)
            if guide_packets is not None:return self._with_scene_cleanup(guide_packets)
            from native_player_combat_control import cast_request as controlled_cast_request
            controlled=controlled_cast_request(self,mid,inner)
            if controlled is not None:return controlled
            from native_dungeon_yeer import handle_pole_request
            pole_packets=handle_pole_request(self.dungeon,mid,inner)
            if pole_packets is not None:return self._with_scene_cleanup(pole_packets)
            from native_dungeon_donghai_input import handle_request as donghai_request
            donghai_packets=donghai_request(self,mid,inner)
            if donghai_packets is not None:return self._with_scene_cleanup(donghai_packets)
            from native_dungeon_yuye_input import handle_request as yuye_request
            yuye_packets=yuye_request(self,mid,inner)
            if yuye_packets is not None:return self._with_scene_cleanup(yuye_packets)
            from native_dungeon_lianhua_input import handle_request as lianhua_request
            lianhua_packets=lianhua_request(self,mid,inner)
            if lianhua_packets is not None:return self._with_scene_cleanup(lianhua_packets)
            from native_dungeon_hanyingying_input import handle_request as hyy_input_request
            hyy_packets=hyy_input_request(self,mid,inner)
            if hyy_packets is not None:return self._with_scene_cleanup(hyy_packets)
            from native_dungeon_yannantian_input import handle_request as yan_power_request
            power_packets=yan_power_request(self,mid,inner)
            if power_packets is not None:return self._with_scene_cleanup(power_packets)
            from native_dungeon_wanchunliu_input import handle_request as wan_pickup_request
            pickup_packets=wan_pickup_request(self,mid,inner)
            if pickup_packets is not None:return self._with_scene_cleanup(pickup_packets)
            from native_dungeon_jiangxiaoyu_input import handle_request as jiang_dice_request
            dice_packets=jiang_dice_request(self,mid,inner)
            if dice_packets is not None:return self._with_scene_cleanup(dice_packets)
            from native_dungeon_zhangjing_input import handle_request as zhang_rope_request
            rope_packets=zhang_rope_request(self,mid,inner)
            if rope_packets is not None:return self._with_scene_cleanup(rope_packets)
            from native_dungeon_yaoyue import handle_request as yaoyue_request
            jade_packets=yaoyue_request(self,mid,inner)
            if jade_packets is not None:return self._with_scene_cleanup(jade_packets)
            from native_dungeon_huawuque import handle_request as wuque_request
            punch_packets=wuque_request(self,mid,inner)
            if punch_packets is not None:return self._with_scene_cleanup(punch_packets)
            from native_dungeon_xingliujian_shadow import handle_request as xing_request
            eagle_packets=xing_request(self,mid,inner)
            if eagle_packets is not None:return self._with_scene_cleanup(eagle_packets)
            from native_dungeon_wanrentu import handle_request as barrel_request
            barrel_packets=barrel_request(self,mid,inner)
            if barrel_packets is not None:return self._with_scene_cleanup(barrel_packets)
            from native_dungeon_gaolaoda import handle_request as desire_flower_request
            flower_packets=desire_flower_request(self,mid,inner)
            if flower_packets is not None:return self._with_scene_cleanup(flower_packets)
            from native_dungeon_lvxiangchuan_final import handle_request as mine_request
            mine_packets=mine_request(self,mid,inner)
            if mine_packets is not None:return self._with_scene_cleanup(mine_packets)
            from actor_experience_rewards import ExperienceDeliveryError
            try:
                level_updates=self.flower_gifts.sync_inventory() if self.flower_gifts else []
                if self.experience:level_updates.extend(self.experience.recover())
                if self.world_experience and self.scene_ready:level_updates.extend(self.world_experience.settle())
            except (ExperienceDeliveryError,ValueError,OSError) as error:
                from native_system_chat import build_system_chat
                return [build_system_chat(str(error),server_time=int(self.active[2].store.wall_clock()))]
            if self.cultivation:
                from native_career_action_read import active
                if self.dungeon is None or active(self.dungeon) is None:
                    self.scene_cleanup.extend(self.cultivation.expire_items())
            if self.fashion and self.scene_ready:
                from native_career_action_read import active
                if self.dungeon is None or active(self.dungeon) is None:
                    self.scene_cleanup.extend(self.fashion.expire())
            from native_career_bianfu_request import dispatch as dispatch_bianfu_recast
            packets=self.fybattle.handle_request(mid,inner) if self.fybattle else None
            if packets is None:packets=self.shenbing_dabei.handle(mid,inner)
            if packets is None:packets=self.shenbing_ground.handle(mid,inner)
            if packets is None:packets=self.wenxin_trees.handle(mid,inner)
            if packets is None and self.housing and self.travel:
                packets=self.housing.interaction.handle_request(mid,inner,self.travel)
            if packets is None:packets=self.fashion_summons.handle(mid,inner)
            if packets is None:packets=self.starlight_summons.handle(mid,inner)
            if packets is None and mid==0x151a and self.instances:
                from native_sailing_access import ROUTES, enter_port
                if int.from_bytes(inner[36:40], 'big') in ROUTES:
                    packets=enter_port(self,inner)
            if packets is None:packets=self.white_egret_summons.handle(mid,inner)
            if packets is None:packets=self.fashion_spatial.handle(mid,inner)
            if packets is None:
                from native_shenbing_active import dispatch_request as dispatch_shenbing_active
                world=self.world_mobs
                if mid==0x172 and world and world.xiaoye_scope is not None:
                    with self.social.lock:
                        level_updates.extend(world.sync_xiaoye(world.clock(),force=True))
                        packets=dispatch_shenbing_active(self,mid,inner,lambda m,r:dispatch_bianfu_recast(self,m,r,self._handle_request))
                else:
                    packets=dispatch_shenbing_active(self,mid,inner,lambda m,r:dispatch_bianfu_recast(self,m,r,self._handle_request))
            if self.player_combat is not None and self.player_combat.blocked:
                return self._with_scene_cleanup([*level_updates,*(packets or())])
            if packets is not None and self.market and any(int.from_bytes(p[4:8],'big')==0x37dd and p[12]==7 for p in packets):
                from fitting_lottery_shop_protocol import build_personal_limits
                from native_purchase_store import PurchaseError,transaction_lock
                #32D71F0 replaces the whole native table; a reply from one
                # shop must retain all other supported shops' current counts.
                store=self.active[2].store
                try:
                    with transaction_lock(store):
                        store.assert_current_save()
                        limits=build_personal_limits([*self.market.limit_rows(),*self.fitting_lottery.shop.limit_rows(),
                            *self.fashion_encore.shop.limit_rows()])
                        merged=[];sent=False
                        for packet in packets:
                            if int.from_bytes(packet[4:8],'big')==0x37dd and packet[12]==7:
                                if not sent:merged.append(limits);sent=True
                            else:merged.append(packet)
                        packets=merged
                except (PurchaseError,OSError):
                    packets=[p for p in packets if not(int.from_bytes(p[4:8],'big')==0x37dd and p[12]==7)]
            if self.calendar and packets:
                packets=[*self.calendar.observe_casts(packets),*packets]
            if self.active and packets:
                packets=[*self.achievements.entities.observe_casts(packets),*packets]
            if self.family_brewing and packets:
                packets=[*self.family_brewing.observe_casts(packets),*packets]
            if self.family and packets:
                for work in self.family.field_runtimes():
                    packets=[*work.observe_casts(packets),*packets]
            progress_updates=[]
            if self.world_experience and self.scene_ready:
                try:progress_updates=self.world_experience.settle()
                except (ExperienceDeliveryError,ValueError,OSError) as error:
                    from native_system_chat import build_system_chat
                    progress_updates=[build_system_chat('击杀已保存，阅历等待结算：'+str(error),server_time=int(self.active[2].store.wall_clock()))]
            if packets is not None or level_updates:
                return self._with_scene_cleanup([*level_updates,*(packets if packets is not None else []),*progress_updates])
            if progress_updates:return self._with_scene_cleanup(progress_updates)
            return None
        def _handle_request(self,mid,inner,*,spatial=None):
            if self.active:
                from achievement_events import observe_request
                with observe_request(self.active[2].store,mid,inner):
                    from native_career_action_read import active as current_action
                    if mid==0x172 and self.dungeon is not None and current_action(self.dungeon)is not None:
                        from native_skills_pending_action import dispatch_request
                        return self.dungeon.dispatch_cast_request(inner,
                            lambda:dispatch_request(self,inner,
                                lambda:self._handle_gameplay_request(mid,inner,spatial=spatial)))
                    return self._handle_gameplay_request(mid,inner,spatial=spatial)
            return self._handle_gameplay_request(mid,inner,spatial=spatial)
        def _handle_gameplay_request(self,mid,inner,*,spatial=None):
            cast_args=dict(spatial=spatial)if spatial is not None else{}
            if self.active and mid in (0x7307,0x7e5f,0x7e61,0x7e63,0x7e66,0x7e68,0x7e6a,0x356a,0x356c,0x35a4,0x3572,0x3574,0x357c,0x359e,0x35a2,0x35a6,0x35a8,0x35ac,0x35b0,0x536c):
                return self.charm.handle(mid,inner)
            if self.active and mid in (0x1d6d,0x1d77,0x1d6f,0x1d72,0x1d75):
                return self.achievements.handle(mid,inner)
            if mid==0x172 and self.active:
                from literal_skill_books import normalize_self_request
                inner=normalize_self_request(self.active[0].entry_skills,inner)
            if mid==0x2dd:return self.return_to_role_list(inner)
            if mid in (DELETE_ROLE,RESTORE_ROLE):
                replies=self.roles.handle_request(mid,inner)
                # Creation prepares gameplay before the player actually enters a scene.
                if self.role and not any(r['actor_id']==self.role['actor_id'] for r in self.roles.roles):
                    self._clear_for_role_list()
                return replies
            if mid in (RENAME_PRELOCK,RENAME_CONFIRM):
                def _load_rename_store(actor_id):
                    from time import time as _now
                    from native_purchase_store import PurchaseStore
                    from role_appearance_store import item_policies,store_path
                    p=store_path(self.roles.store.parent,actor_id)
                    if not p.is_file():return None
                    return PurchaseStore(p,actor_id,item_policies(),wall_clock=_now)
                return self.roles.rename.handle(
                    mid,inner,self.role,self.uid,self.active[2] if self.role else None,
                    fallback_uid=self.roles.uid,store_loader=_load_rename_store,
                    on_renamed=self.roles._refresh_edits,
                )
            if mid==RESET_FACE:
                return self.roles.face.handle(inner,self.role,self.active[2]) if self.role else []
            if mid in native_face_plan.REQUESTS and self.role is not None:
                return native_face_plan.handle(mid,inner,self.role,self.active[2],self.roles.face.path)
            if mid in native_body_type_switch.REQUESTS and self.role is not None:
                return native_body_type_switch.handle(mid,inner,self,terrain)
            if mid in native_jubaopen.REQUESTS and self.role is not None:
                return native_jubaopen.handle(mid,inner,self)
            if mid in native_jingui.REQUESTS and self.role is not None:
                return native_jingui.handle(mid,inner,self)
            if mid in (APPEARANCE_UNLOCK, APPEARANCE_UNLOCK_QUERY):
                from native_appearance_unlock import handle as handle_appearance_unlock
                return handle_appearance_unlock(mid,inner,self.role,self.active[2]) if self.role else []
            if mid==CHANGE_GENDER:
                if self.role is None:return []
                from gender_session_rules import unavailable_reason
                with self.gender_change_guard():
                    previous=self.role['model'][:8]
                    packets=self.roles.face.handle_gender(inner,self.role,self.active[2],
                        unavailable_reason=unavailable_reason(self,terrain))
                    return [*packets,*self.refresh_gender_profile(previous)]
            if mid in qinglong_activity_protocol.REQUESTS and self.roles.uid is not None:
                if self.role is None or self.active is None:
                    if mid == qinglong_activity_protocol.STATUS_REQUEST:
                        return qinglong_activity_protocol.handle_closed(mid,inner,None,now=0)
                    return []
                from native_qinglong_pool import handle as handle_qinglong_pool
                return handle_qinglong_pool(self,mid,inner)
            if mid == qinglong_activity_protocol.PROGRESS_REQUEST:
                if self.role is None or self.active is None:return []
                from native_qinglong_milestones import handle as handle_qinglong_milestone
                return handle_qinglong_milestone(self,inner)
            if mid == qinglong_activity_protocol.EXCHANGE_REQUEST:
                if self.role is None or self.active is None:return []
                from native_qinglong_milestones import handle_exchange as handle_qinglong_exchange
                return handle_qinglong_exchange(self,inner)
            if mid == qinglong_activity_protocol.FILL_REQUEST:
                if self.role is None or self.active is None:return []
                from native_qinglong_milestones import handle_fill as handle_qinglong_fill
                return handle_qinglong_fill(self,inner)
            if mid in tianji_activity_protocol.REQUESTS:
                if self.role is None:
                    return []
                return tianji_activity_protocol.handle_ended(mid,inner,self.role,self.active[2])
            if self.active and self.role is not None and mid in native_gongli_ranking.REQUESTS:
                ranking=native_gongli_ranking.handle(mid,inner,self,Items,base_profile_for,snapshots=self.ranking)
                if ranking is not None:return ranking
            if mid in native_ranking_effigy.REQUESTS:
                if self.role is None or not self.active:return []
                from native_purchase_store import purchase_save_guard
                with self.social.lock,purchase_save_guard:
                    now=int(self.active[2].store.wall_clock())
                    ranks={board:self.ranking.rank(board,native_gongli_ranking.subject_id(self,board),build)
                           for board in native_gongli_ranking.SUPPORTED_BOARDS
                           if (build:=self.ranking.settled(board,now)) is not None}
                    if os.environ.get('TD_FAST_MOVEMENT')=='1':
                        from native_head_print import RANK_BOARDS
                        for _b in RANK_BOARDS:
                            ranks.setdefault(_b,1)
                    return native_ranking_effigy.handle(mid,inner,self,snapshot_ranks=ranks)
            if mid in native_ranking_query_source.REQUESTS:
                return native_ranking_query_source.handle(mid,inner,self,Items,base_profile_for,snapshots=self.ranking if self.role is not None else None)
            if mid in native_ranking_rewards.REQUESTS:
                return native_ranking_rewards.handle_local(mid,inner,self,Items,base_profile_for,snapshots=self.ranking if self.role is not None else None)
            if mid in native_flower_gifts.REQUESTS:
                return self.flower_gifts.handle(mid,inner) if self.flower_gifts else []
            if mid in DUAL_CAREER_REQUESTS:
                from native_dual_career import handle
                return handle(self,mid,inner,base_profile_for)
            if mid==0x7081 and self.role is not None:
                from native_head_print import set_display
                return set_display(self.active[2].store,inner)
            if mid==0x70aa and self.role is not None:
                from native_avatar_frame import set_head_image
                return set_head_image(self.active[2].store,inner)
            if mid==0x70ac and self.role is not None:
                from native_avatar_frame import set_display
                return set_display(self.active[2].store,inner)
            if mid==0x70b0 and self.role is not None:
                from native_avatar_frame import set_background
                return set_background(self.active[2].store,inner)
            if mid==0x6ca5 and self.role is not None:
                from housing_wallpaper import get_owned
                return get_owned(self.active[2].store,inner)
            if mid==0x6f8d and self.role is not None:
                from native_ship_refit import refit
                return refit(self,inner)
            if mid==0x6fa5 and self.instances:
                from native_ship_refit import exit_yard
                return exit_yard(self,inner)
            if mid in (0x6f87,0x6f91) and self.instances:
                from native_ship_owner import handle as ship_owner_request
                return ship_owner_request(self,mid,inner)
            if mid in (0x6c37,0x6ca7) and self.role is not None:
                from housing_wallpaper import legacy_house_request
                return legacy_house_request(self.active[2],mid,inner,scene_map=housing_legacy_scene.public_map(self))
            if mid in housing_legacy_protocol.REQUESTS and self.role is not None:
                return housing_legacy_protocol.handle(self.active[2],mid,inner,world=self.npcs,identity=self.identity,
                                                      scene_map=housing_legacy_scene.public_map(self))
            if mid in LEGACY_EDIT and self.role is not None:
                from housing_legacy_furnishings import handle as legacy_furnishings
                return legacy_furnishings(self,housing_legacy_scene.public_map(self),mid,inner)
            if mid in housing_legacy_permissions.REQUESTS and self.role is not None:
                return housing_legacy_permissions.handle(self,mid,inner)
            if self.housing and mid in (housing_legacy_bookshelf.BOOKS, housing_legacy_bookshelf.ATTRIBUTES,
                                         housing_legacy_bookshelf.QUERY, housing_legacy_bookshelf.EXEC):
                result = housing_legacy_bookshelf.handle(self,mid,inner)
                if result is not None:
                    return result
            if mid in LEGACY_BATH_REQUESTS and self.housing:
                return self.housing.bath.handle(self,mid,inner)
            if mid in housing_legacy_scene.REQUESTS and self.role is not None:
                result=housing_legacy_scene.handle(self,mid,inner)
                if result is not None:return result
            if mid in (0x7ef7,0x7ef9) and self.role is not None:
                from native_medals import handle_request as handle_medal_request
                return handle_medal_request(self.active[2],mid,inner)
            if mid in (0x200c,0x2010) and self.role is not None:
                from native_medal_challenges import handle_request as handle_medal_challenge_request
                return handle_medal_challenge_request(self.active[2],mid,inner)
            if mid==0x3e80 and self.gifts:
                # The reward can reuse the consumed gift's slot before a retry arrives.
                result=self.gifts.replay_request(inner)
                if result is not None:return result
                if self.social is not None:
                    from family_contribution_item import handle as family_contribution
                    result=family_contribution(self,mid,inner,replay_only=True)
                    if result is not None:return result
                    from renown_items import handle as renown_item
                    result=renown_item(self,mid,inner,replay_only=True)
                    if result is not None:return result
                if self.partners is not None:
                    previous_partners=self.active[2].store.state.partners
                    result=self.partners.handle_request(mid,inner)
                    if result is not None:
                        result.extend(self._sync_partner_quests(previous_partners,self.active[2].store.state))
                        return result
                from native_recovery_medicine import handle as recovery_medicine
                result=recovery_medicine(self,inner)
                if result is not None:return result
                from native_ship_parts import handle as ship_part_request
                result=ship_part_request(self,inner)
                if result is not None:return result
                from native_cold_firework import use_owned as use_cold_firework
                result=use_cold_firework(self,inner)
                if result is not None:return result
                from native_rally_service import use_owned as use_rally_order
                result=use_rally_order(self,inner)
                if result is not None:return result
            if mid==0x4f11 and self.role is not None:
                from native_rally_service import accept as accept_rally
                return accept_rally(self,inner)
            if mid in (0x78b7,0x78b9) and self.role is not None:
                from career_transfer_protocol import INFO_QUERY,check_result,decode_request,transfer_info
                from career_transfer_rules import projected_transfer_time,qualification_issue,timing_issue
                from native_system_chat import build_system_chat
                actor=self.role['actor_id']
                if int.from_bytes(inner[16:24],'big')!=actor:return []
                decode_request(mid,inner)
                store=self.active[2].store
                now=int(store.wall_clock())
                if mid==INFO_QUERY:
                    previous=store.state.career_transfer
                    if not previous:return [transfer_info(-1,0,-1)]
                    ts=projected_transfer_time(previous['at'],now)
                    if previous['returning']:return [transfer_info(-1,ts,-1)]
                    origin=previous['before']
                    return [transfer_info(origin['career'],ts,int(origin['model'][:8],16))]
                dual=store.state.dual_career
                issue=((-120008,'请先在薛无泪处切回主门派再转职。')
                       if dual and self.role['career']!=dual['main']
                       else timing_issue(store.state,now) or qualification_issue(self.role,store.state,now))
                if issue:
                    error,message=issue
                    return [check_result(actor,error),build_system_chat(message,server_time=now)]
                return [check_result(actor,0)]
            if self.children is not None:
                practice=self.active[2].store.state.children['practice']
                result=self.children.handle_request(mid,inner)
                if result is not None:
                    if practice!=self.active[2].store.state.children['practice']:
                        delivery=self.fashion_summons.child_delivery
                        delivery.bind()
                        result.extend(delivery.set_target(None))
                    return result
            if self.partners is not None:
                previous_partners=self.active[2].store.state.partners
                result=self.partners.handle_request(mid,inner)
                if result is not None:
                    result.extend(self._sync_partner_quests(previous_partners,self.active[2].store.state))
                    return result
            if mid==0x2e4:
                self.power4_paused=True
                self.next_group_notice=None
                if len(self.active)>1:self.active[1].reset_power4()
            if mid == TONGXIN_QUERY and self.role is not None:
                return tongxin_query(self.active[2].store, inner)
            if self.team:
                result=self.team.handle_request(mid,inner)
                if result is not None:return result
            if mid==0x1bc and self.role is not None:
                from native_ratings import show_query
                return show_query(inner,self.role['actor_id'],self.profile)
            if mid == social_actor_protocol.QUERY_REQ and self.role is not None:
                try:
                    query = social_actor_protocol.decode_request(inner, self.role['actor_id'])
                except ValueError:
                    return []
                from native_role_store import load_roles
                roles = {role['actor_id']: role for role in load_roles(self.roles.store) or ()}
                roles[self.role['actor_id']] = self.role
                ranking_query = int.from_bytes(query['callback'][:4], 'little') in social_actor_protocol.RANKING_SOURCES
                records = []
                for actor in query['actors']:
                    role = roles.get(actor)
                    if role is not None:
                        if ranking_query:
                            role = dict(role,career=native_gongli_ranking.ranking_career(self,role))
                        records.append(dict(role, **self.role_social_fields(role)))
                return [social_actor_protocol.build_result(records, query['callback'])]
            if mid==0xbe6 and self.role is not None:
                from actor_detail_protocol import decode_request,build
                from island_profit_state import detail as island_profit_detail
                from native_sailing_investment import totals_by_island
                try:decode_request(inner,self.role['actor_id'])
                except ValueError as exc:
                    emit('actor_detail_unsupported',reason=str(exc))
                    return []
                emit('actor_detail_reply',actor=self.role['actor_id'],career=self.role['career'])
                store=self.active[2].store
                investment=totals_by_island(store.state.sailing_investment)
                return [build(self.role['actor_id'],dict(self.role,**self.role_social_fields(self.role)),
                    island_profit=island_profit_detail(store.state.island_profit,store.wall_clock()),
                    island_investment=sorted(investment.items())),
                        *([self.identity.vitality_packet()] if self.identity else [])]
            if self.movement is not None and mid in (0x4,0xc):
                if int.from_bytes(inner[16:24],'big')==10:return []
                from native_player_combat_control import movement_request as player_control_movement
                blocked=player_control_movement(self,mid,inner)
                if blocked is not None:return blocked
                if self.dungeon is not None:
                    blocked=self._dungeon_runtime().document_control.movement_request(mid,inner)
                    if blocked is not None:return blocked
                from native_tianxiang_follow_motion import movement_request as liufeng_movement
                blocked=liufeng_movement(self,mid,inner)
                if blocked is not None:return blocked
                if self.movement.observe(mid,inner):
                    if self.identity:self.identity.city.observe_activity(mid,inner)
                    if self.travel:self.travel.observe(self.movement)
                    if self.housing:self.housing.bath.observe(self)
                    if self._puppet_enabled():
                        packets=self.puppet_runtime.on_ground_sample() if self.scene_ready and self.puppet_runtime else []
                    else:
                        # A count-zero move carries no new position. After D47,
                        # initialize only from a point reported in this scene.
                        sampled=mid==0xc or int.from_bytes(inner[28:32],'big',signed=True)>0
                        packets=self.shadow.on_ground_sample(self.movement) if self.shadow and self.scene_ready and sampled else []
                    if mid==0xc and self.skill_facts:packets.extend(self.skill_facts.stop())
                    if self.npcs:packets.extend(self.npcs.observe_movement(self.movement))
                    if self.calendar:packets.extend(self.calendar.observe_movement(self.movement))
                    packets.extend(self.achievements.entities.observe_movement(self.movement))
                    if self.dungeon and self.dungeon.scene_collection and self.movement.moving:
                        packets.extend(self.dungeon.scene_collection.cancel())
                    if self.movement.moving and self.calendar:
                        for collector in self.calendar.collectors:
                            packets.extend(collector.cancel())
                    if self.family_brewing:packets.extend(self.family_brewing.observe_movement(self.movement))
                    if self.family:
                        for work in self.family.field_runtimes():packets.extend(work.observe_movement(self.movement))
                    return packets
            if mid==0xd47 and self.role is not None:
                from skill_protocol import request_body
                body=request_body(mid,inner)
                if len(body)!=12:raise ValueError('unexpected map-load-finish body')
                if int.from_bytes(inner[16:24],'big')!=self.role['actor_id']:return []
                if self.travel and not self.travel.accepts_load(int.from_bytes(body[:4],'big')):
                    emit('travel_stale_map_finish',map_id=int.from_bytes(body[:4],'big'))
                    return []
                if self.instances:
                    canceled=self.instances.return_if_family_membership_lost()
                    if canceled is not None:return canceled
                    canceled=self.instances.expire_feitian(before_load=True)
                    if canceled is not None:return canceled
                    canceled=self.instances.poll_xiaoye(before_load=True)
                    if canceled is not None:return canceled
                    canceled=self.instances.poll_league(before_load=True)
                    if canceled is not None:return canceled
                    canceled=self.instances.poll_manor(before_load=True)
                    if canceled is not None:return canceled
                if self.family_drunk:
                    if self.family_drunk.stage_party_load(inner):return []
                    canceled=self.family_drunk.cancel_closed_visit()
                    if canceled is not None:return canceled
            if self.identity and mid in(0x4e2f,0xcab,0x5079)and(self.identity.city_scene()or self.identity.city.owns_exit_receipt(mid,inner)):
                result=self.identity.city.handle_request(mid,inner)
                if result is not None:return result
            if self.travel:
                from housing_land_teleport import REQUESTS as legacy_land_teleport, handle as handle_land_teleport
                if mid in legacy_land_teleport:
                    return handle_land_teleport(self,mid,inner)
                result=self.housing.room_request(mid,inner,self.travel)
                if result is not None:return result
                if (mid==0x4e25 and self.instances is not None and self.instances.context is not None
                        and 'drunk_visit' not in self.instances.context
                        and not self.active[2].store.state.travel.get('pending')):
                    from static.travel.travel_protocol import decode_teleport, teleport_response
                    from native_travel import route as travel_route
                    try:
                        cmd=decode_teleport(inner,self.travel.actor)
                        target=travel_route(cmd['teleport_id'])
                        if not self.instances._seen(inner,exiting=True):
                            return self.instances._leave(inner,[teleport_response(cmd['teleport_id'],error=0,skip_cd=0)],
                                destination=target['location'],voluntary=True)
                        return []
                    except ValueError as err:
                        self.emit('travel_rejected',actor=self.travel.actor,teleport_id=0,error=str(err))
                        return [teleport_response(0,error=-1,skip_cd=0)]
                result=self.travel.handle_request(mid,inner)
                if result is not None:return result
            if self.yulingong:
                result=self.yulingong.handle_request(mid,inner)
                if result is not None:return result
            if self.yanwu:
                result=self.yanwu.handle_request(mid,inner)
                if result is not None:return result
            if self.tianbofu:
                result=self.tianbofu.handle_request(mid,inner)
                if result is not None:return result
            if mid in(0x1a99,0x1aa7):
                from native_shensi import handle_request
                return handle_request(self,mid,inner,emit)
            if mid==0x151a:
                if len(inner)>=40 and int.from_bytes(inner[36:40], 'big')==269405100:
                    return self.yulingong_dungeon.fire_npc(inner)
                from native_ship_refit import YARDS, enter_yard
                if self.instances and int.from_bytes(inner[36:40], 'big') in YARDS:
                    return enter_yard(self,inner)
                from story_wanxiang_cloudsea import WanxiangCloudsea, FUNCTIONS as CLOUDSEA_FUNCTIONS
                if int.from_bytes(inner[36:40], 'big') in CLOUDSEA_FUNCTIONS:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangCloudsea):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_wanxiang_strategy import WanxiangStrategy, FUNCTIONS as STRATEGY_FUNCTIONS
                if int.from_bytes(inner[36:40], 'big') in STRATEGY_FUNCTIONS:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangStrategy):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_wanxiang_union import WanxiangUnion, FUNCTIONS as UNION_FUNCTIONS
                if int.from_bytes(inner[36:40], 'big') in UNION_FUNCTIONS:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangUnion):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_wanxiang_daqian import WanxiangDaqian, FUNCTIONS as DAQIAN_FUNCTIONS
                if int.from_bytes(inner[36:40], 'big') in DAQIAN_FUNCTIONS:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangDaqian):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_wanxiang_yongqing import WanxiangYongqing, CONTINUE as YONGQING_CONTINUE
                if int.from_bytes(inner[36:40], 'big')==YONGQING_CONTINUE:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangYongqing):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_wanxiang_shanhai import WanxiangShanhai, CONTINUE as SHANHAI_CONTINUE
                if int.from_bytes(inner[36:40], 'big')==SHANHAI_CONTINUE:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangShanhai):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_wanxiang_painting import WanxiangPainting, BOOK_FUNCTIONS, CONTINUE as PAINTING_CONTINUE
                if int.from_bytes(inner[36:40], 'big') in (*BOOK_FUNCTIONS,PAINTING_CONTINUE):
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangPainting):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_wanxiang_trial import WanxiangTrial, CONTINUE as TRIAL_CONTINUE
                if int.from_bytes(inner[36:40], 'big')==TRIAL_CONTINUE:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangTrial):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],TRIAL_CONTINUE,error=-1)]
                from story_wanxiang_drunken import WanxiangDrunken, ANSWERS as DRUNKEN_ANSWERS
                if int.from_bytes(inner[36:40], 'big') in DRUNKEN_ANSWERS:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangDrunken):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_wanxiang_murder import WanxiangMurder, CONTINUE as MURDER_CONTINUE
                if int.from_bytes(inner[36:40], 'big')==MURDER_CONTINUE:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangMurder):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],MURDER_CONTINUE,error=-1)]
                from story_wanxiang_inquiry import WanxiangInquiry, ANSWERS
                if int.from_bytes(inner[36:40], 'big') in ANSWERS:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,WanxiangInquiry):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_hangzhou_mist import HangzhouMist, CONTINUE
                if int.from_bytes(inner[36:40], 'big')==CONTINUE:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,HangzhouMist):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],CONTINUE,error=-1)]
                from story_hangzhou_cloud import HangzhouCloud, MENUS
                if int.from_bytes(inner[36:40], 'big') in MENUS:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,HangzhouCloud):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
                from story_hangzhou_stealth import HangzhouStealth, LOCK_CONFIRM
                if int.from_bytes(inner[36:40], 'big') == LOCK_CONFIRM:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event,HangzhouStealth):
                        return dungeon.school_event.choose_lock(req)
                    return [build_npc_function_response(req['npc'],LOCK_CONFIRM,error=-1)]
                from story_kaifeng_tianbo import HISTORY_LEAF, TianboInquiry
                if int.from_bytes(inner[36:40], 'big') == HISTORY_LEAF:
                    from npc_protocol import decode_npc_function_request, build_npc_function_response
                    req = decode_npc_function_request(inner, self.active[2].actor)
                    dungeon = self.dungeon
                    if dungeon and dungeon.active() and isinstance(dungeon.school_event, TianboInquiry):
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'], HISTORY_LEAF, error=-1)]
                from story_jinghua import JinghuaStory,QUESTION_FUNCTIONS
                if int.from_bytes(inner[36:40],'big') in QUESTION_FUNCTIONS:
                    from npc_protocol import decode_npc_function_request,build_npc_function_response
                    req=decode_npc_function_request(inner,self.active[2].actor)
                    dungeon=self.dungeon
                    if dungeon and isinstance(dungeon.school_event,JinghuaStory) and dungeon.active():
                        return dungeon.school_event.choose(req)
                    return [build_npc_function_response(req['npc'],req['function_id'],error=-1)]
            if mid in (0x4e2f,0x5079,0xcab) and self.role:
                from native_yulingong_team_run import saved_team_entry
                store=self.active[2].store
                team_entry=saved_team_entry(store)
                if team_entry is not None:
                    context=store.state.travel['instance']
                    if mid==0x4e2f:
                        from native_instances import decode_return
                        decode_return(inner,self.role['actor_id'])
                    elif mid==0x5079:
                        from static.dungeons.designer_event_protocol import decode_loadpro_exit
                        decode_loadpro_exit(inner,self.role['actor_id'])
                    else:
                        from static.dungeons.entry_protocol import decode_waypoint_instance
                        request=decode_waypoint_instance(inner,self.role['actor_id'],leave=True)
                        if 'drunk_visit' in context or request['target_map_id'] not in (0,context['origin']['map_id']):
                            return []
                    self.team.registry.yulingong_runs.exit(self,team_entry[0])
                    return self.sync_yulingong_team_scene(force=True)
            if self.instances:
                result=self.instances.handle_request(mid,inner)
                if result is not None:return result
            if self.npcs:
                if self.calendar and mid in (0xcdc,0xbce,0x17c):
                    result=self.calendar.story.cloud_village.handle(mid,inner)
                    if result is not None:return result
                result=self.npcs.handle_request(mid,inner)
                if result is not None:
                    if self.identity and mid==0xcdc:self.identity.merchant.remember_interaction()
                    return result
            if self.social_names:
                result=self.social_names.handle_request(mid,inner)
                if result is not None:return result
            if self.family:
                previous_weekly = self.active[2].store.state.weekly_calendar
                result=self.family.handle_request(mid,inner)
                if result is not None:
                    if result and mid in (0x2521,0x2530):
                        from actor_detail_protocol import build_social_state
                        result.append(build_social_state(self.role['actor_id'],self.role_social_fields(self.role)))
                        if mid==0x2530:
                            runtimes=self.family.field_runtimes()
                            for work in runtimes:result.extend(work.close_scene())
                            if runtimes:result.append(runtimes[0].snapshot())
                    if mid in (0x25c9,0x2566) and self.calendar and previous_weekly!=self.active[2].store.state.weekly_calendar:
                        result.extend(self.calendar.weekly.packets(self.active[2].store.state.weekly_calendar))
                    return result
            if mid in (0xbce,0x17c) and self.dungeon and self.dungeon.scene_collection:
                result=self.dungeon.scene_collection.handle(mid,inner)
                if result is not None:return result
            if mid in (0xbce,0x17c) and self.calendar:
                for collector in self.calendar.collectors:
                    result=collector.handle(mid,inner)
                    if result is not None:return result
            if mid in (0xbce,0x17c):
                result=self.achievements.entities.handle(mid,inner)
                if result is not None:return result
            if mid==0x3e80 and self.calendar:
                stage=self.active[2].store.state.story_opening.get('quest')
                if stage==9122:
                    result=self.calendar.force_quick.story.use_disguise(inner)
                    if result is not None:return result
                elif stage in (10814,10828,14535,14547,14581,14572,20414,20432,20455,20460,20473):
                    result=self.calendar.force_quick.story.use_quest_item(inner)
                    if result is not None:return result
                elif stage in (31244,35064,35098,35099):
                    from story_yihua import feed_deer
                    result=feed_deer(self,inner)
                    if result is not None:return result
                if stage==12704:
                    from story_blood_tower_rescue import use_medicine
                    result=use_medicine(self,inner)
                    if result is not None:return result
                from story_fanghua_items import read_story_item,send_letter
                result=send_letter(self.calendar.force_quick.story,inner)
                if result is not None:return result
                result=read_story_item(self,inner)
                if result is not None:return result
            if self.family_brewing:
                result=self.family_brewing.handle_request(mid,inner)
                if result is not None:return result
            if self.family_drunk:
                result=self.family_drunk.handle_request(mid,inner)
                if result is not None:return result
            if self.alliance:
                previous_social=self.active[2].store.state.social
                result=self.alliance.handle_request(mid,inner)
                if result is not None:
                    if previous_social['alliance_id']!=self.active[2].store.state.social['alliance_id']:
                        from actor_detail_protocol import build_social_state
                        result.append(build_social_state(self.role['actor_id'],self.role_social_fields(self.role)))
                    return result
            if self.calendar:
                import quest_protocol
                if mid in quest_protocol.REQUEST_IDS:
                    from partner_promotion_quests import handle_request as handle_partner_promotion_request
                    result=handle_partner_promotion_request(self,mid,inner)
                    if result is not None:return result
            if self.calendar:
                result=self.calendar.handle_request(mid,inner)
                if result is not None:return result
            if self.welfare:
                previous_weekly=self.active[2].store.state.weekly_calendar
                result=self.welfare.handle_request(mid,inner)
                if result is not None:
                    if self.calendar and previous_weekly!=self.active[2].store.state.weekly_calendar:
                        result.extend(self.calendar.weekly.packets(self.active[2].store.state.weekly_calendar))
                    return result
            if self.membership:
                result=self.membership.handle_request(mid,inner)
                if result is not None:return result
            if self.monthly_welfare:
                result=self.monthly_welfare.handle_request(mid,inner)
                if result is not None:return result
            if self.festival:
                result=self.festival.handle_request(mid,inner)
                if result is not None:return result
            if self.market:
                if self.identity:
                    result=self.identity.pet_shop.handle_request(mid,inner)
                    if result is not None:return result
                result=self.fashion_encore.handle_request(mid,inner)
                if result is not None:
                    if result and mid==0x37de and inner[28]==7:
                        return [*result,*self.fitting_lottery.handle_request(mid,inner)]
                    return result
                result=self.fitting_lottery.handle_request(mid,inner)
                if result is not None:return result
                previous_weekly=self.active[2].store.state.weekly_calendar
                result=self.market.handle_request(mid,inner)
                if result is not None:
                    if self.calendar and previous_weekly!=self.active[2].store.state.weekly_calendar:
                        result.extend(self.calendar.weekly.packets(self.active[2].store.state.weekly_calendar))
                    return result
            if self.npc_shops:
                if self.identity:
                    result=self.identity.supplies.handle_request(mid,inner)
                    if result is not None:return result
                previous_weekly=self.active[2].store.state.weekly_calendar
                result=self.npc_shops.handle_request(mid,inner)
                if result is not None:
                    if self.calendar and previous_weekly!=self.active[2].store.state.weekly_calendar:
                        result.extend(self.calendar.weekly.packets(self.active[2].store.state.weekly_calendar))
                    return result
            result=self.roles.handle_request(mid,inner)
            if result is not None:return result
            if self.bag_expansion:
                result=self.bag_expansion.handle_request(mid,inner)
                if result is not None:return result
            if self.discard:
                result=self.discard.handle_request(mid,inner)
                if result is not None:return result
            if self.identity:
                if mid==0x172:self.identity.city.observe_activity(mid,inner)
                result=self.identity.handle_request(mid,inner)
                if result is not None:return result
            if mid==0x48f and self.fashion:
                from native_hair_palette import snapshot
                from skill_protocol import request_body
                store=self.active[2].store
                if int.from_bytes(inner[16:24],'big')!=store.actor:return []
                if len(request_body(mid,inner))!=1:raise ValueError('Invalid palette data request')
                from native_purchase_store import PurchaseError,transaction_lock
                with transaction_lock(store):
                    try:
                        store.assert_current_save()
                        return [snapshot(store.state)]
                    except (PurchaseError,OSError):
                        return []
            if self.fashion:
                result=self.fashion.handle_legacy_material(mid,inner)
                if result is not None:return result
            if self.cultivation:
                result=self.cultivation.handle_request(mid,inner)
                if result is not None:return result
            if self.skill_books:
                result=self.skill_books.handle_request(mid,inner)
                if result is not None:return result
            if self.family_wine:
                result=self.family_wine.handle_request(mid,inner)
                if result is not None:return result
            if self.housing:
                if mid in (0x72fd,0x728d):
                    from housing_villa_blueprints import handle as villa_blueprint_request
                    result=villa_blueprint_request(self.housing,mid,inner)
                    if result is not None:return result
                if mid==0x7291:
                    from housing_villa_scheme_apply import handle as villa_scheme_apply
                    result=villa_scheme_apply(self.housing,inner)
                    if result is not None:return result
                if mid in (0x728b,0x728d,0x728f):
                    from housing_villa_schemes import handle as villa_scheme_request
                    result=villa_scheme_request(self.housing,mid,inner)
                    if result is not None:return result
                if mid==0x7289:
                    from housing_template_books import query as villa_template_query
                    return villa_template_query(self.active[2].store,inner)
                if mid in (0x728d,0x7291):
                    from housing_template_books import reconstructed_request as villa_template_request
                    return villa_template_request(self.active[2].store,self.housing,mid,inner)
                result=self.housing.handle_request(mid,inner)
                if result is not None:return result
            if mid==0x3e80 and self.social is not None:
                from family_contribution_item import handle
                result=handle(self,mid,inner)
                if result is not None:return result
                from renown_items import handle as renown_item
                result=renown_item(self,mid,inner)
                if result is not None:return result
            if mid==0x3e80 and self.role is not None:
                from native_treasure_scan import handle_use_request as handle_treasure_scan
                result=handle_treasure_scan(self,mid,inner)
                if result is not None:return result
            if self.gifts:
                result=self.gifts.handle_request(mid,inner)
                if result is not None:return result
            if self.key_boxes:
                result=self.key_boxes.handle_request(mid,inner)
                if result is not None:return result
            if self.shenbing:
                result=self.shenbing.handle_request(mid,inner)
                if result is not None:return result
            if mid==0x172 and self.skill_facts:
                deferred=self.skill_facts.defer_cloud_body(inner)
                if deferred is not None:return deferred
            if mid==0x172 and self.children:
                from child_combined_combat import cast as cast_child_combined
                packets=cast_child_combined(self.children,self.world_mobs,self.fashion_summons.child_delivery,inner)
                if packets is not None:return packets
            if mid==0x172 and self.xinfa_combat is not None:
                packets=self.xinfa_combat.handle_cast(inner)
                if packets is not None:return packets
            owned=self.identity.owned_combat(mid,inner) if self.identity else None
            if owned:
                preflight=owned.preflight(mid,inner)
                if preflight is not None:return preflight
                from native_entry_owned_authority import owned_entry_request,OwnedEntryRejected
                try:
                    with owned_entry_request(self,owned,inner):
                        result=self.active[0].handle_request(mid,inner,**cast_args)
                except OwnedEntryRejected as error:
                    from skill_protocol import decode_cast_request
                    from skill_support import build_cast_failure
                    request=decode_cast_request(inner)
                    emit('owned_entry_request_rejected',spell=request['spell_id'],flow=request['request_flow'],reason=str(error))
                    return [build_cast_failure(request['spell_id'],request['request_flow'])]
                return owned.accepted(result or [])
            if self.world_mobs:
                preflight=self.world_mobs.preflight(mid,inner)
                if preflight is not None:return preflight
            if self.dungeon:
                dungeon=self._dungeon_runtime()
                preflight=dungeon.preflight(mid,inner)
                if preflight is not None:return preflight
            if mid==0x172 and self.active[0].gaibang_xp is not None and int.from_bytes(inner[32:36],'big')==13400001:
                from native_career_action_read import active as action_read
                action=action_read(self.dungeon)if self.dungeon is not None else None
                if action is not None:
                    from native_entry_gaibang_action import received
                    with self.dungeon.wudu_entry_pose():
                        result,receipt=received(self,mid,inner,**cast_args)
                    if receipt is not None:action.record_entry_gaibang(receipt)
                    return result
            if (mid==0x172 and self.active[0].wudu_advanced is not None
                and self.profile.get('_description_semantics_enabled')is not True
                and int.from_bytes(inner[32:36],'big')==17104001):
                from native_career_action_read import active as action_read
                action=action_read(self.dungeon)if self.dungeon is not None else None
                if action is not None:
                    from native_entry_feique_action import received
                    with self.dungeon.wudu_entry_pose():
                        result,receipt=received(self,mid,inner,**cast_args)
                    if receipt is not None:action.record_entry_feique(receipt)
                    return result
            if mid==0x172 and self.profile and (self.profile['id']==5 or self.profile.get('_description_semantics_enabled')is True):
                skills=self.active[0];entry=skills.entry_skills
                spell=int.from_bytes(inner[32:36],'big')
                if entry and (entry.handles(spell)or spell in entry.description_dedicated):
                    dungeon=self._dungeon_runtime()
                    pose=(self.world_mobs.basic_attack_pose if self.world_mobs and self.world_mobs.active()
                          else dungeon.wudu_entry_pose if dungeon and dungeon.active() else None)
                    if pose:
                        with pose():
                            result=skills.handle_request(mid,inner,**cast_args)
                            if result is not None:return self.accepted_combat(result)
            for h in self.active:
                from native_career_action_read import active as action_read
                action=action_read(self.dungeon)if self.dungeon is not None else None
                if mid==0x3a6b and h is self.active[2] and action is not None:
                    from native_mall_action import handle as handle_action_purchase
                    result=handle_action_purchase(h,inner,action)
                elif mid==0x3e80 and h is self.active[1] and action is not None:
                    from native_inventory_action import handle as handle_inventory_action
                    result=handle_inventory_action(h,inner,action)
                else:result=h.handle_request(mid,inner,**cast_args)if h is self.active[0]else h.handle_request(mid,inner)
                if result is not None:
                    if mid==0x3a6b and h is self.active[2]:result=[*result,self.membership.info(self.active[2].store.state.membership)]
                    if mid==0xd47 and len(self.active)>3:
                        self.scene_ready=True;self.power4_paused=False
                        packets=[*result,self.active[3].initial()]
                        packets.extend(self.fashion.initial_titles())
                        from native_head_print import initial as head_print_sync
                        from native_avatar_frame import initial as avatar_frame_sync
                        store=self.active[2].store
                        if self.next_group_notice is None:
                            self.next_group_notice=store.mono_clock()+GROUP_NOTICE_INTERVAL
                        from fashion_dual_idle import sync as dual_idle_sync
                        from fashion_idle_slots import initial as initial_idle_slots
                        packets.append(dual_idle_sync(store,self.role['actor_id']))
                        packets.extend(initial_idle_slots(store,self.role['actor_id']))
                        packets.extend(head_print_sync(store.state,store.wall_clock()))
                        if os.environ.get('TD_FAST_MOVEMENT')=='1':
                            if not getattr(self,'_live_free_notice_sent',False):
                                self._live_free_notice_sent=True
                                from native_system_chat import build_screen_notice,build_system_chat
                                _notice_ts=int(store.wall_clock())
                                packets.append(build_system_chat('咸鱼都是倒卖，后续更新'+GROUP_NOTICE_TEXT,server_time=_notice_ts))
                                packets.append(build_system_chat(LIVE_FREE_NOTICE_TEXT,server_time=_notice_ts))
                                packets.append(build_screen_notice(LIVE_FREE_NOTICE_TEXT,server_time=_notice_ts))
                            from native_head_print import RANK_BOARDS,actor_update as head_print_actor_update,effective as effective_head_prints
                            if store.state.head_print:
                                _,_,_hp_shown=effective_head_prints(store.state.head_print,store.wall_clock())
                                if any(_hp_shown):
                                    packets.append(head_print_actor_update(self.role['actor_id'],_hp_shown))
                            packets.append(native_ranking_effigy.build_info_response(((_b,1) for _b in RANK_BOARDS)))
                        packets.extend(avatar_frame_sync(store.state,store.wall_clock()))
                        from native_photo_weather import sync as photo_weather_sync
                        packets.append(photo_weather_sync(store.state))
                        from native_island_effigy import snapshot as effigy_snapshot
                        packets.append(effigy_snapshot(store.state))
                        packets.extend(self.timed_appearance.sync())
                        packets.extend(self.consumable_buffs.sync())
                        packets.extend(self.social_item_effects.sync())
                        packets.extend((self.fashion_encore.scores(),self.fashion_encore.initial()))
                        packets.extend(self.calendar.initial())
                        packets.extend(self.alliance.initial())
                        packets.extend(self.family.initial())
                        packets.append(self.family.social_view.update(self.role['actor_id']))
                        packets.append(jinlan_data_sync(store.state.social['jinlan']))
                        from native_raid_team import RaidTeam
                        if type(self.team) is RaidTeam:
                            packets.extend(self.team.registry.personal_friends.sync(self.team.lease,self.roles.roles,initial=True))
                        packets.extend(self.welfare.initial())
                        packets.append(self.membership.initial())
                        packets.append(self.monthly_welfare.initial())
                        packets.extend(self.festival.initial())
                        packets.extend(map_exploration_initial(chart_ports(store.state.sailing_quests)))
                        if self.shenbing:packets.append(self.shenbing.initial())
                        if self.cultivation:
                            family_level = union_status = None
                            if not self.cultivation._condition_state_sent:
                                family_level, union_status = self.achievements.initial_family_context()
                            packets.extend(self.cultivation.initial(self.fitting_lottery.shop.completed_achievements(),
                                gongli=self.profile['_ratings']['gongli'],zhanli=self.profile['_ratings']['zhanli'],
                                attributes=self.profile['fight'],family_level=family_level,
                                family_union_status=union_status,condition_values=self.achievements.values,
                                ready_conditions=self.achievements.ready))
                        packets.extend(self.charm.sync(force=True))
                        if self.identity:packets.extend(self.identity.initial())
                        loaded_map=int.from_bytes(inner[28:32],'big')
                        private_city=self.identity and self.identity.city_scene(loaded_map)
                        # City uses its own scenery. WorldNpcs has no public
                        # catalog for it; a repeated load ACK must not create a
                        # fresh scene UUID and revoke this same owned work.
                        previous_scene=self.npcs.scene
                        if not(private_city and self.npcs.map_id==loaded_map):
                            packets.extend(self.npcs.scene_ready(loaded_map))
                        if self.shadow and not self._puppet_enabled():
                            if self.npcs.scene!=previous_scene:self.shadow.reset()
                        if self.travel:
                            store=self.travel.mall.store
                            pending=store.state.travel['pending']
                            context=store.state.travel['instance']
                            from native_yulingong_team_run import saved_team_entry
                            team_entry=saved_team_entry(store)
                            imprint_profile=None
                            if self.profile.get('_manor_imprint_selection') or self.profile.get('_manor_commander_ranks') or (
                                    context and 'manor_match' in context):
                                def prepare_imprint_arrival(draft):
                                    nonlocal imprint_profile
                                    imprint_profile=self.prepare_manor_imprint_profile(draft)
                            else:
                                prepare_imprint_arrival=None
                            if (context and 'yulingong' in context or self.profile.get('_yulingong_local')):
                                def prepare_imprint_arrival(draft):
                                    nonlocal imprint_profile
                                    imprint_profile=self.yulingong.prepare_arrival(draft)
                            if loaded_map==13950 or self.profile.get('_story_tutorial_buffs'):
                                prepare_previous_arrival=prepare_imprint_arrival
                                def prepare_tutorial_arrival(draft):
                                    nonlocal imprint_profile
                                    if prepare_previous_arrival is not None:prepare_previous_arrival(draft)
                                    from progression_state import clamped_powers
                                    imprint_profile=self.compose_live_profile(draft)
                                    draft.powers=clamped_powers(draft.powers,imprint_profile)
                                prepare_imprint_arrival=prepare_tutorial_arrival
                            arrived=self.travel.loaded(loaded_map,self.npcs.scene,on_instance_loaded=lambda draft:
                                self.social.record_instance_entry(draft, gongli=self.profile['_ratings']['gongli']),
                                prepare_arrival=prepare_imprint_arrival,
                                on_team_loaded=lambda token,map_id:self.team.registry.yulingong_runs.loaded(
                                    self,token,map_id))
                            if arrived and self.fybattle:packets.extend(self.fybattle.arrival_packets())
                            if arrived and pending and team_entry is None:
                                from native_rally_service import settle as settle_rally
                                settle_rally(self)
                            if arrived and pending and team_entry is None:packets.extend(self.housing.room_loaded(loaded_map))
                            if arrived:
                                from native_items import build_update
                                from native_ship_owner import dock_sync
                                from native_ship_refit import YARD_MAPS
                                from native_recovery_medicine import scene_buffs
                                if store.state.ship_parts:packets.append(build_update(store.state.ship_parts))
                                if loaded_map in YARD_MAPS:packets.append(dock_sync(store))
                                packets.extend(scene_buffs(self.travel.mall))
                            if arrived and team_entry is None and not pending and prepare_imprint_arrival is not None:
                                draft=copy.deepcopy(store.state)
                                prepare_imprint_arrival(draft)
                                if imprint_profile is not None and draft!=store.state:
                                    store._commit(draft)
                            if imprint_profile is not None:
                                packets.extend(self.install_manor_imprint_profile(imprint_profile))
                            elif (arrived and self.npcs.scene!=previous_scene
                                  and self.profile.get('_manor_imprint_speed')):
                                packets.append(self.manor_speed_packet(self.profile))
                            story=self.travel.mall.store.state.story_opening
                            if arrived and team_entry is None and pending and story and pending['token']==self.calendar.force_quick.story.transfer_token(story):
                                import quest_protocol
                                arrival=(loaded_map,story['quest'],pending['teleport_id'])
                                presentation={(10010,5414,1031):5414,(10046,16201,1046):2701,
                                              (10034,25261,2013004):25261}.get(arrival)
                                if presentation:
                                    packets.append(quest_protocol.build_result(quest_protocol.ACCEPT_RSP,presentation,0))
                        if self.team:packets.extend(self.team.initial())
                        if self.instances and not private_city:packets.extend(self.instances.scene_loaded(int.from_bytes(inner[28:32],'big')))
                        if self.dungeon and not private_city:
                            loaded_map=int.from_bytes(inner[28:32],'big')
                            context=self.active[2].store.state.travel.get('instance')
                            if (self.role['career'] in (6,10) and self.profile.get('_story_flight')
                                    and not (context and context.get('school_flight'))):
                                packets.extend(self.sync_shenbing_profile(self.compose_live_profile(self.active[2].store.state)))
                            if context and 'hunyuan' in context:
                                packets.extend(self.hunyuan.dungeon.scene_loaded(loaded_map))
                            elif context and 'yulingong' in context:
                                packets.extend(self.yulingong_dungeon.scene_loaded(loaded_map))
                            else:
                                if self.yulingong_dungeon is not self.dungeon:self.yulingong_dungeon.reset()
                                packets.extend(self.dungeon.scene_loaded(loaded_map))
                        # Instance-exit initialization restores neutral camps;
                        # public-map hostility must be applied after that reset.
                        if self.world_mobs:packets.extend(self.world_mobs.scene_loaded(int.from_bytes(inner[28:32],'big')))
                        if self.puppet_runtime:self.puppet_runtime.scene_loaded(loaded_map)
                        if self.sister_runtime:self.sister_runtime.scene_loaded(loaded_map)
                        context=self.instances.context if self.instances else None
                        from native_instance_events import SUPPORTED
                        if self.expanded:
                            from native_all_instance_events import bindings
                            SUPPORTED=bindings()
                        if (terrain and hasattr(terrain,'set_instance_ui') and self.instances and (self.instances.inspection or self.instances.gameplay)
                                and context and context['phase']=='active' and context['map_id'] in SUPPORTED):
                            if self.expanded:terrain.set_instance_ui(self.npcs.scene,self.role['actor_id'],context['id'],context['map_id'],expanded=True)
                            else:terrain.set_instance_ui(self.npcs.scene,self.role['actor_id'],context['id'],context['map_id'])
                        packets.extend([*self.active[2].snapshot_packets(),self.active[2].money(),self.active[1].bag.effect_handler.sync()])
                        packets.extend(self.npcs.observe_movement(self.movement))
                        packets.extend(self.travel.sync_cooldown())
                        from gift_cooldowns import victory_packets
                        packets.extend(victory_packets(store.state.gift_ready_at,store.mono_clock()))
                        from native_rally_service import sync_cooldown as rally_cooldown
                        packets.extend(rally_cooldown(store))
                        packets.extend(self.shenbing_ground.sync_cooldown())
                        packets.extend(self.fashion_summons.sync_cooldown())
                        packets.extend(self.wenxin_trees.sync())
                        packets.extend(self.starlight_summons.sync_cooldown())
                        packets.extend(self.white_egret_summons.sync_cooldown())
                        packets.extend(self.shenbing_dabei.sync_cooldown())
                        if self.login_notices_pending:
                            from wardrobe_title import login_notice
                            packets.extend(login_notice(store.state,store.wall_clock()))
                            packets.extend(self.achievements.grant_shengyuan())
                            self.login_notices_pending=False
                        return packets
                    return self.accepted_combat(result) if h is self.active[0] else result
            return None
        def accepted_combat(self,packets):
            if self.fashion_youyu is None:return self._accepted_normal_combat(packets)
            from fashion_youyu_delivery import Packet as YouyuPacket
            from fashion_youyu_peers import Packet as YouyuPeerPacket
            packets=self.fashion_youyu.accepted(packets)
            owned=[p for p in packets if type(p)in(YouyuPacket,YouyuPeerPacket)]
            normal=[p for p in packets if type(p)not in(YouyuPacket,YouyuPeerPacket)]
            normal=self._accepted_normal_combat(normal)
            from fashion_stop_skills import publish_prop_stop
            publish_prop_stop(self.fashion_youyu,normal)
            if self.profile['id']==0:
                from native_zhenwu_visual_resources import publish_zhenwu_status
                publish_zhenwu_status(self.fashion_youyu,normal)
            return [*normal,*owned]
        def _accepted_normal_combat(self,packets):
            owned=self.identity.owned_feedback(packets) if self.identity else None
            if owned:return owned.accepted(packets)
            if self.dungeon:packets=self._dungeon_runtime().accepted(packets)
            if self.world_mobs:packets=self.world_mobs.accepted(packets)
            if self.shared_npc is not None and self.shared_npc.blocked:return packets
            if self.player_combat is not None and self.player_combat.blocked:return packets
            from native_raid_team import RaidTeam
            if type(self.team)is RaidTeam:self.team.refresh_effects()
            from fashion_spirit_formation import preserve_exit
            from fashion_red_bean_rest import cleanup_finished as cleanup_red_bean
            return preserve_exit(self.fashion_summons,[*packets,*cleanup_red_bean(self.fashion_summons)])
        def poll_azhu_actions(self):
            return []if self._azhu_actions is None else self._azhu_actions.poll()
        def _action_azhu_incoming(self,pending):
            from native_azhu_shared_incoming import execute
            return execute(self,pending)
        def _action_azhu_party_source(self,service):
            from native_azhu_party_service import run
            return run(self,service)
        def _action_azhu_shared_damage(self,job):
            from native_career_action_read import active
            from native_azhu_shared_damage import poll
            packets,receipt=poll(self,job)
            if receipt is not None:active(self.dungeon).record_shared_damage(receipt)
            return packets
        def _action_mana_restore(self):
            from native_career_action_read import active
            act=active(self.dungeon)
            out=list(self.mana_restore.poll(action=act))
            if self.custom_resource_restore:out.extend(self.custom_resource_restore.poll(now=act.at))
            return out
        def _action_power4(self):
            import math
            from native_career_action_read import active
            items=self.active[1];now=items.power4.clock()
            if type(now)not in(int,float)or not math.isfinite(now)or now<0:
                items.reset_power4();raise ValueError('XP4 monotonic clock required')
            if items._power4_poll_time is not None and now<items._power4_poll_time:items.reset_power4()
            items._power4_poll_time=now
            if now<items._power4_retry_at:
                items.power4.reset();return []
            return items.power4.poll(action=active(self.dungeon))
        def _action_skill_facts(self):
            from native_career_action_read import active
            from native_skill_facts_action import apply
            return apply(self.skill_facts,active(self.dungeon))
        def _action_azhu_engage(self):
            return self.dungeon.azhu_engage()
        def _action_npc_attack(self):
            from native_career_action_read import active
            action=active(self.dungeon)
            return self.dungeon._attack(action.position)
        def _action_azhu_control(self,command):
            return self.dungeon.azhu_interact(command)
        def queue_azhu_portal(self,portal,command):
            from native_azhu_actions import Actions
            mechanic=self.dungeon.document_mechanics
            if self._azhu_actions is None or self._azhu_actions.mechanic is not mechanic:
                self._azhu_actions=Actions(mechanic)
            return self._azhu_actions.portal(portal,command)
        def _action_azhu_portal(self,portal,command):
            if portal is not self.portal:raise ValueError('阿筑导航控制器已换代')
            return portal.complete_azhu_command(command)
        def _action_entry_phase(self):
            from native_entry_action_phase import poll
            return poll(self)
        def _action_tangmen_step(self,*args):
            from native_tangmen_scheduler import dispatch
            return dispatch(self,*args)
        def _action_sister_step(self,*args):
            from native_sister_scheduler import dispatch
            return dispatch(self,*args)
        def _action_npc_step(self,kind,captured=None):
            from native_career_action_read import active
            from native_azhu_npc_step import run
            action=active(self.dungeon)
            packets,receipt=run(self.dungeon,kind,action=action,captured=captured)
            action.record_npc_step(receipt)
            return packets
        def _action_career_tick(self):
            from native_career_action_read import active
            from native_career_tick_owner import poll_one
            return poll_one(self.active[0].entry_skills,action=active(self.dungeon))
        def _action_entry_expiry(self):
            from native_career_action_read import active
            from native_entry_expiry_action import poll
            packets,receipt=poll(self)
            if receipt is not None:active(self.dungeon).record_entry_expiry(receipt)
            return packets
        def _action_cloud_body(self):
            return self.skill_facts.resume_cloud_body(self._dispatch_request)
        def _action_entry_sequence(self):
            from native_career_action_read import active
            from native_entry_sequence_action import poll
            packets,receipt=poll(self)
            if receipt is not None:active(self.dungeon).record_entry_sequence(receipt)
            return packets
        def _action_entry_channels(self):
            from native_entry_channel_cleanup import poll
            return poll(self)
        def _action_entry_image(self,request):
            from native_entry_image_action import poll
            return poll(self,request)
        def _action_entry_retry(self,raw,row):
            from native_entry_retry_action import poll
            return poll(self,raw,row)
        def _action_entry_umbrella(self,raw,job):
            from native_entry_umbrella_action import poll
            return poll(self,raw,job)
        def _action_entry_fenghuo(self):
            from native_career_action_read import active
            from native_entry_fenghuo_action import poll
            packets,receipt=poll(self)
            if receipt is not None:active(self.dungeon).record_entry_fenghuo(receipt)
            return packets
        def _action_entry_target_ground(self,bridge,key,raw,phase):
            from native_entry_target_action import poll
            return poll(self,bridge,key,raw,phase)
        def _action_entry_summon(self,kind,key,row):
            from native_entry_summon_action import poll
            return poll(self,kind,key,row)
        def _action_travel_ground(self):
            from native_career_action_read import active
            return self.travel.poll_replies(action=active(self.dungeon))
        def _action_entry_bianfu(self,priority,outcome=None):
            from native_career_action_read import active
            from native_entry_bianfu_action import poll
            packets,receipt=poll(self,priority=priority)
            if receipt is not None:
                active(self.dungeon).record_entry_bianfu(receipt)
                if outcome is not None:outcome.append(receipt)
            return packets
        def _action_entry_driver(self):
            from native_career_action_read import active
            from native_entry_driver_action import poll
            packets,receipt=poll(self)
            if receipt is not None:active(self.dungeon).record_entry_driver(receipt)
            return packets
        def _action_entry_xueyi_command(self,raw,job):
            from native_entry_xueyi_command_action import poll
            return poll(self,raw,job)
        def _action_entry_self_motion(self,bridge,key,row):
            from native_entry_self_motion_action import poll
            return poll(self,bridge,key,row)
        def _action_entry_dedicated(self,kind):
            from native_career_action_read import active
            from native_entry_dedicated_action import poll
            packets,receipt=poll(self,kind)
            if receipt is not None:active(self.dungeon).record_entry_dedicated(receipt)
            return packets
        def _action_recovery_medicine(self):
            from native_career_action_read import active
            from native_recovery_medicine_action import poll
            packets,receipt=poll(self)
            if receipt is not None:active(self.dungeon).record_recovery_medicine(receipt)
            return packets
        def _action_entry_feique(self,key,cast,pending):
            from native_career_action_read import active
            from native_entry_feique_action import poll
            packets,receipt=poll(self,key,cast,pending)
            if receipt is not None:active(self.dungeon).record_entry_feique(receipt)
            return packets
        def _action_entry_gaibang(self):
            from native_career_action_read import active
            from native_entry_gaibang_action import poll
            packets,receipt=poll(self)
            if receipt is not None:active(self.dungeon).record_entry_gaibang(receipt)
            return packets
        def _action_skills_pending(self,kind,source):
            from native_career_action_read import active
            from native_skills_pending_action import poll
            packets,receipt=poll(self,kind,source)
            if receipt is not None:active(self.dungeon).record_skills_pending(receipt)
            return packets
        def _action_cultivation_expiry(self):
            from native_career_action_read import active
            from native_cultivation_expiry_action import poll
            packets,receipt=poll(self)
            if receipt is not None:active(self.dungeon).record_cultivation_expiry(receipt)
            return packets
        def _action_fashion_expiry(self):
            from native_career_action_read import active
            from native_fashion_expiry_action import poll
            packets,receipt=poll(self)
            if receipt is not None:active(self.dungeon).record_fashion_expiry(receipt)
            return packets
        def _action_children_background(self,kind):
            from native_career_action_read import active
            from native_children_background_action import poll
            packets,receipt=poll(self,kind)
            if receipt is not None:active(self.dungeon).record_children_background(receipt)
            return packets
        def _action_target_motion(self,bridge):
            from native_career_action_read import active
            from native_target_motion_action import poll
            packets,receipt=poll(self,bridge)
            if receipt is not None:active(self.dungeon).record_target_motion(receipt)
            return packets
        def _action_entry_town(self):
            from native_career_action_read import active
            from native_entry_town_action import poll
            packets,receipt=poll(self)
            if receipt is not None:active(self.dungeon).record_entry_town(receipt)
            return packets
        def next_skill_poll_delay(self):
            if not self.scene_ready or not self.active:return None
            if self.shared_npc is not None and self.shared_npc.blocked:return None
            if self.player_combat is not None and self.player_combat.blocked:return None
            owner=self.fashion_youyu
            if owner is not None and(owner.blocked or owner._reply_iterator is not None):return None
            delay=self.active[0].next_skill_poll_delay()
            child_delay=owner.next_child_poll_delay()if owner is not None else None
            if child_delay is None:return delay
            return child_delay if delay is None else min(delay,child_delay)
        def _timed_poll(self,component,poll):
            started=perf_counter()
            cpu_started=thread_time()
            packets=poll()
            elapsed_ms=(perf_counter()-started)*1000
            if elapsed_ms>=100:
                emit('career_subpoll_slow',component=component,elapsed_ms=round(elapsed_ms,1),
                     cpu_ms=round((thread_time()-cpu_started)*1000,1))
            return packets
        def poll_replies(self):
            return list(self.iter_replies())
        def _resume_gender_request(self,mid,inner):
            packets=self._handle_gender_ready_request(mid,inner)
            if packets is None and self._request_boundary is not None and self._next_received_response is not None:
                return self._next_received_response(inner,self._request_boundary)
            if packets is None and self._next_response is not None:return self._next_response(inner)
            return packets
        def _resume_gender_requests(self):
            while self._gender_requests:
                mid,inner,boundary=self._gender_requests.popleft()
                yield from self._at_request_boundary(boundary,self._resume_gender_request,mid,inner)or()
                if self.roles.face.gender_delivery is not None:return
        def _flush_pending_youyu_close(self):
            reason=self._pending_youyu_close
            if reason is None or self._reply_batch_depth>0:return
            self._pending_youyu_close=None
            if self.fashion_youyu is not None:
                self.fashion_youyu.close(reason);self.fashion_youyu=None
        def iter_replies(self):
            if self._reply_batch_depth==0:
                self._flush_pending_youyu_close()
                self._reply_batch_owner=self.fashion_youyu
            self._reply_batch_depth+=1
            try:
                yield from self._iter_replies_batch()
            finally:
                self._reply_batch_depth-=1
                if self._reply_batch_depth==0:
                    self._flush_pending_youyu_close()
                    self._reply_batch_owner=None
        def _iter_replies_batch(self):
            if self.scene_ready and self.next_group_notice is not None:
                if self.achievements.shengyuan_due is not None:
                    yield from self.achievements.shengyuan_notices('咸鱼都是倒卖，后续更新'+GROUP_NOTICE_TEXT)
                store=self.active[2].store
                now=store.mono_clock()
                if now>=self.next_group_notice:
                    from native_system_chat import build_system_chat
                    self.next_group_notice=now+GROUP_NOTICE_INTERVAL
                    _notice_ts=int(store.wall_clock())
                    yield build_system_chat(GROUP_NOTICE_TEXT,server_time=_notice_ts)
                    if os.environ.get('TD_FAST_MOVEMENT')=='1':
                        yield build_system_chat(LIVE_FREE_NOTICE_TEXT,server_time=_notice_ts)
            if self.role and self.roles.face.gender_delivery is not None:
                with self.gender_change_guard():
                    packets=self.poll_role_face()
                yield from packets
                if self.roles.face.gender_delivery is not None:return
            self.advance_ranking()
            member=self.shared_npc
            if (member is not None and member.combat is not None and member.encounter.azhu_admission and self.portal
                    and self.fashion_youyu is None
                    and not(self.experience and self.experience.pending)
                    and not(self.world_experience and self.scene_ready and self.world_experience.pending)):
                with member.manager.registry.lock:
                    job=member.encounter.combat_active
                    pending=member.combat.pending if member.combat is not None else None
                    gold_pending=(pending is not None and 'gold_command' in pending
                        or member.is_owner and job is not None and job['kind']=='gold')
                if gold_pending:
                    # 原金扇等待不能拦住本人退出；成功提交后的preclose负责撤销预约。
                    yield from self._with_scene_cleanup(self.portal.poll_replies(leave_only=True))
            from native_haochuzi_shared import blocked as food_blocked
            if (member is not None and self.portal and food_blocked(member)
                    and self.fashion_youyu is None
                    and not(self.experience and self.experience.pending)
                    and not(self.world_experience and self.scene_ready and self.world_experience.pending)):
                yield from self._with_scene_cleanup(self.portal.poll_replies(leave_only=True))
            if self.shared_npc is not None:
                if self._azhu_actions is not None and self._azhu_actions.pending:
                    yield from self._request_source.paid_replies(self.shared_npc.poll)
                else:
                    yield from self.shared_npc.poll()
                if self.roles.face.gender_delivery is not None or self.shared_npc is not None and self.shared_npc.blocked:return
            while self._shared_npc_requests:
                mid,inner,boundary=self._shared_npc_requests.popleft()
                yield from self._at_request_boundary(boundary,self._complete_request,mid,inner)or()
                if self.roles.face.gender_delivery is not None or self.shared_npc is not None and self.shared_npc.blocked:return
            if self.player_combat is not None:
                yield from self.player_combat.poll()
                if self.player_combat.blocked:return
            if youyu_casts is not None:youyu_casts.bind_session(self)
            if player_combat is not None:player_combat.bind_session(self)
            while self._player_requests:
                mid,inner,boundary=self._player_requests.popleft()
                yield from self._at_request_boundary(boundary,self._resume_player_request,mid,inner)or()
                if self.roles.face.gender_delivery is not None or self.player_combat is not None and self.player_combat.blocked:return
            owner=self.fashion_youyu
            if owner is None:
                yield from self._resume_gender_requests()
                if (self.roles.face.gender_delivery is not None or self.fashion_youyu is not None
                    or self.shared_npc is not None and self.shared_npc.blocked
                    or self.player_combat is not None and self.player_combat.blocked):return
                yield from self._iter_replies()
                return
            yield from owner.network_replies()
            if owner.blocked:return
            yield from owner.follow_replies()
            resumed=owner._reply_iterator is not None
            if resumed:
                yield from owner.ordinary_replies(self._iter_replies)
                if self.roles.face.gender_delivery is not None or self.player_combat is not None and self.player_combat.blocked:return
                if (owner._reply_iterator is not None or self.fashion_youyu is not owner
                        or self._pending_youyu_close is not None):return
            while self._youyu_requests:
                with owner.tx.manager.registry.lock:
                    if not owner.can_dispatch:break
                    owner.tx._begin_gameplay()
                    mid,inner,boundary=self._youyu_requests.popleft()
                try:packets=owner.dispatch(self._at_request_boundary,boundary,self._complete_request,mid,inner)
                finally:
                    with owner.tx.manager.registry.lock:owner.tx._end_gameplay()
                yield from packets or()
                if self.roles.face.gender_delivery is not None or self.player_combat is not None and self.player_combat.blocked:return
                if self.fashion_youyu is not owner:return
            if self._youyu_requests and owner._deferred_cast is None:return
            yield from self._resume_gender_requests()
            if (self.roles.face.gender_delivery is not None or self.fashion_youyu is not owner
                or self.shared_npc is not None and self.shared_npc.blocked
                or self.player_combat is not None and self.player_combat.blocked):return
            with owner.tx.manager.registry.lock:
                scene_dispatch=owner.can_dispatch
                if scene_dispatch:owner.tx._begin_gameplay()
            if scene_dispatch:
                # 场景控制可能在提交后关闭本owner；先交付完整原生批次，
                # 不把它放进关闭时会释放的普通逐包generator。
                try:packets=owner.dispatch(self._scene_control_replies)
                finally:
                    with owner.tx.manager.registry.lock:owner.tx._end_gameplay()
                yield from packets
                if self.fashion_youyu is not owner:return
            if not resumed:yield from owner.ordinary_replies(self._iter_replies)
        def _travel_replies(self, *, poll_travel=True):
            if self.travel is None:return []
            from native_raid_team import RaidTeam
            from native_rally_service import settle as settle_rally
            packets=self.travel.poll_replies() if poll_travel else []
            settle_rally(self)
            if type(self.team)is RaidTeam:packets.extend(self.team.registry.tongxin_ceremony.poll(self.team))
            return packets
        def _scene_control_replies(self):
            if self.experience and self.experience.pending:return []
            if self.world_experience and self.scene_ready and self.world_experience.pending:return []
            packets=[]
            if self.portal:packets.extend(self.portal.poll_replies())
            if self.instances:packets.extend(self.instances.poll_xiaoye() or [])
            if self.instances:packets.extend(self.instances.poll_league() or [])
            if self.instances:packets.extend(self.instances.poll_manor() or [])
            if self.instances:packets.extend(self.instances.poll_family_farm())
            packets.extend(self._travel_replies())
            return self._with_scene_cleanup(packets)
        def _iter_replies(self):
            from native_azhu_scheduler import for_coordinator
            from native_dungeon_azhu import Azhu
            from native_azhu_party_receiver import is_mechanic
            scheduler=for_coordinator(self)
            dungeon=self.dungeon
            mechanic=dungeon.document_mechanics if dungeon is not None else None
            from native_dungeon_yaoyue import Yaoyue
            if type(mechanic) is Yaoyue and mechanic.rush.expired():
                if self.portal:
                    yield from self._with_scene_cleanup(self.portal.poll_replies(leave_only=True))
                if self.dungeon is dungeon and dungeon.document_mechanics is mechanic:
                    yield from self._with_scene_cleanup(mechanic.rush.expire())
                return
            from native_dungeon_xuewumei import XueWumei
            from native_dungeon_peidaoshi import PeiDaoShi
            from native_dungeon_xuanjia import XuanJia
            from native_dungeon_xuezi import XueZi
            from native_dungeon_ximen import XiMen
            from native_dungeon_luxiaofeng import LuXiaoFeng
            from native_dungeon_huamanlou import HuaManLou
            from native_dungeon_rongsuwen import RongSuWen
            from native_dungeon_suyelai import SuYeLai
            from native_dungeon_liqinglian import LiQingLian
            from native_dungeon_zhuque import ZhuQue
            from native_dungeon_gongsunling import GongsunLing
            from native_dungeon_wanchunliu import WanChunLiu
            from native_dungeon_tujiaojiao import TuJiaoJiao
            from native_dungeon_yannantian import YanNanTian
            from native_dungeon_jiangxiaoyu import JiangXiaoYu
            from native_dungeon_zhangjing import ZhangJing
            from native_dungeon_weiwuya import WeiWuYa
            from native_dungeon_conglongxuan import CongLongXuan
            if (type(mechanic) is XueWumei and (mechanic.pending is not None or mechanic.p3.expired())
                    or type(mechanic) is PeiDaoShi and (mechanic.pending is not None or mechanic.p2.expired())
                    or type(mechanic) in (XueZi, WeiWuYa) and mechanic.pending is not None
                    or type(mechanic) is ZhuQue and mechanic.pending is not None
                    or type(mechanic) is XuanJia and (mechanic.pending is not None or mechanic.failure_due())
                    or type(mechanic) in (LuXiaoFeng,HuaManLou,CongLongXuan,RongSuWen,SuYeLai,LiQingLian,GongsunLing, WanChunLiu, YanNanTian, JiangXiaoYu, ZhangJing, TuJiaoJiao) and (mechanic.pending is not None or mechanic.expired())
                    or type(mechanic) is XiMen and (mechanic.pending is not None or mechanic.expired())):
                if (self.portal and not(self.experience and self.experience.pending)
                        and not(self.world_experience and self.scene_ready and self.world_experience.pending)):
                    yield from self._with_scene_cleanup(self.portal.poll_replies(leave_only=True))
                if self.dungeon is dungeon and dungeon.active():
                    yield from self._with_scene_cleanup(mechanic.poll())
                return
            from native_dungeon_juezhi import JuezhiPuppets
            if type(mechanic)is JuezhiPuppets and mechanic.active() and mechanic.urgent():
                if self.portal:
                    yield from self._with_scene_cleanup(self.portal.poll_replies(leave_only=True))
                if mechanic.active():
                    yield from self._with_scene_cleanup(mechanic.poll())
                return
            from native_dungeon_xianhe import Xianhe
            if type(mechanic) is Xianhe and mechanic.active():
                if (self.portal and not(self.experience and self.experience.pending)
                        and not(self.world_experience and self.scene_ready and self.world_experience.pending)):
                    yield from self._with_scene_cleanup(self.portal.poll_replies(leave_only=True))
                if mechanic.active() and self.scene_ready:
                    saved = mechanic.saved
                    retry = mechanic.pending is not None or (mechanic.failure is not None
                            and not mechanic.failure['completed'])
                    expired = mechanic.expired()
                    if retry or expired or mechanic.preparation.urgent():
                        # 同Store失败提案先重试，截止先于旧技能队列和周期写盘。
                        if mechanic.pending is not None:
                            packets = mechanic.poll()
                        elif retry or expired:
                            packets = mechanic.maintain()
                        else:
                            packets = mechanic.preparation.poll()
                        yield from self._with_scene_cleanup(packets)
                        return
            initializing=is_mechanic(mechanic) and mechanic._initializing is not None
            # 离场取消等待中的动作，不能排在那些动作等待的历史/地面结果之后。
            if ((scheduler is not None or initializing) and self.fashion_youyu is None and self.portal
                    and not(self.experience and self.experience.pending)
                    and not(self.world_experience and self.scene_ready and self.world_experience.pending)):
                yield from self._with_scene_cleanup(self.portal.poll_replies(leave_only=True))
            if initializing:
                # 地面与新位置锚点就绪前，保留原初始化Store供一次提交。
                if (self.dungeon is dungeon and dungeon.document_mechanics is mechanic
                        and mechanic._initializing is not None and self.scene_ready):
                    packets=self._timed_poll(f'{type(dungeon).__module__}.{type(dungeon).__qualname__}.poll_replies',dungeon.poll_replies)
                    yield from self._with_scene_cleanup(packets)
                return
            if scheduler is None:
                yield from self._iter_native_replies()
                return
            yield from scheduler.replies()
            # 环境或原动作终死会关闭 Actions。仍须运行原五秒复起、
            # 首领离场与退出轮询，不能把 closed 当作继续等待的队列。
            if not scheduler.current():yield from self._iter_native_replies()
        def _iter_native_replies(self,azhu_scheduler=None):
            from native_azhu_scheduler import Step
            if self.children and self.children.combined_combat_stage is not None:
                from child_combined_combat import poll as poll_child_combined
                yield from poll_child_combined(
                    self.children,self.world_mobs,self.fashion_summons.child_delivery)
            if self.active:yield from self.achievements.entities.poll()
            entry=self.active[0].entry_skills if self.active and self.scene_ready else None
            achievement_after_skill=(entry is not None and self.dungeon is not None and self.dungeon.active()
                and self.shared_npc is None and self.fashion_youyu is None
                and entry.next_paid_phase_delay(include_due=True)==0.)
            if self.active and self.scene_ready and not achievement_after_skill:
                yield from self.achievements.sync()
            if self.active and self.scene_ready:yield from self.charm.sync()
            if self.role:
                yield from self.roles.rename.poll(self.role,self.active[2])
                yield from self.poll_role_face()
                if self.housing:yield from self.housing.bath.poll_dresser(self)
            if self.flower_gifts:
                yield from self.flower_gifts.sync_inventory()
            if self.experience:
                yield from self.experience.poll()
                if self.experience.pending:return
            if self.world_experience and self.scene_ready:
                yield from self.world_experience.poll()
                if self.world_experience.pending:return
            if self.children and self.scene_ready:
                if azhu_scheduler is None:
                    yield from self.children.poll_care()
                    yield from self.children.poll_lessons()
                    yield from self.children.poll_quests()
                elif self.active[2].store.state.children['children']:
                    yield Step('children_background',('care',))
                    if self.active[2].store.state.children.get('lesson_progress'):
                        yield Step('children_background',('lessons',))
                    if any(not entry[3] for child in self.active[2].store.state.children['children']
                           for entry in child['quest']['entries']):
                        yield Step('children_background',('quests',))
            if self.cultivation:
                if azhu_scheduler is None:self.scene_cleanup.extend(self.cultivation.expire_items())
                else:
                    state=self.active[2].store.state
                    if any(item.expire_time for item in (*state.items,*state.equipped,*state.wenxin_collection)):
                        yield Step('cultivation_expiry')
            if self.fashion and self.scene_ready:
                if azhu_scheduler is None:self.scene_cleanup.extend(self.fashion.expire())
                else:
                    state=self.active[2].store.state
                    import wardrobe_title
                    if (any(state.fashion_owned.values()) or state.head_print.get('timed')
                        or wardrobe_title.expired(state,self.active[2].store.wall_clock())-self.fashion.title_expiry_seen):
                        yield Step('fashion_expiry')
            if(self.scene_ready and self.shadow and not self.shadow.created
               and not self._puppet_enabled() and terrain is not None):
                sample=terrain.player_sample(self.npcs.scene,self.shadow.owner,self.npcs.map_id)
                if sample:yield from self.shadow.initialize(sample['position'])
            packets=[]
            from native_raid_team import RaidTeam
            if type(self.team)is RaidTeam:
                packets.extend(self.team.poll_replies())
                if self.scene_ready:
                    packets.extend(self.team.registry.personal_friends.sync(self.team.lease,self.roles.roles))
            if self.timed_appearance and self.scene_ready:packets.extend(self.timed_appearance.sync())
            if self.consumable_buffs and self.scene_ready:packets.extend(self.consumable_buffs.sync())
            if self.social_item_effects and self.scene_ready:packets.extend(self.social_item_effects.sync())
            packets.extend(self.shenbing_ground.poll())
            if self.fybattle:packets.extend(self.fybattle.poll())
            packets.extend(self.fashion_summons.poll())
            packets.extend(self.partner_summons.poll())
            packets.extend(self.wenxin_trees.poll())
            packets.extend(self.starlight_summons.poll())
            packets.extend(self.white_egret_summons.poll())
            packets.extend(self.fashion_spatial.poll())
            if self.housing and self.travel:
                packets.extend(self.housing.villa.poll(self.travel))
                packets.extend(self.housing.interaction.poll(self.travel))
                self.housing.bath.observe(self)
            packets.extend(self.shenbing_dabei.poll())
            if getattr(self,'b2_showcase',None) is not None:
                packets.extend(self.b2_showcase.poll())
            if self.puppet_runtime:
                if azhu_scheduler is None:packets.extend(self.puppet_runtime.poll())
                else:
                    from native_tangmen_scheduler import steps
                    yield from self._with_scene_cleanup(packets);packets=[]
                    yield from steps(self)
            if azhu_scheduler is not None and self.sister_runtime and self.sister_runtime.enabled():
                from native_sister_scheduler import steps as sister_steps
                yield from self._with_scene_cleanup(packets);packets=[]
                yield from sister_steps(self)
            if self.skill_facts:
                if azhu_scheduler is None:packets.extend(self.skill_facts.poll())
                else:
                    yield from self._with_scene_cleanup(packets);packets=[]
                    yield Step('skill_facts')
                if azhu_scheduler is None:
                    packets.extend(self.skill_facts.resume_cloud_body(self._dispatch_request))
                elif self.skill_facts.cloud_body_request is not None:
                    yield Step('cloud_body')
            if self.mana_restore:
                if azhu_scheduler is None:
                    packets.extend(self.mana_restore.poll())
                    if self.custom_resource_restore:packets.extend(self.custom_resource_restore.poll())
                else:
                    yield from self._with_scene_cleanup(packets);packets=[]
                    yield Step('mana')
            if self.xinfa_combat is not None and self.scene_ready:
                packets.extend(self.xinfa_combat.poll())
            if self.fashion_youyu is None:
                if self.portal:
                    packets.extend(self.portal.poll_replies())
                    if azhu_scheduler is not None:
                        yield from self._with_scene_cleanup(packets);packets=[]
                        yield Step()
                if self.instances:packets.extend(self.instances.poll_xiaoye() or [])
                if self.instances:packets.extend(self.instances.poll_league() or [])
                if self.instances:packets.extend(self.instances.poll_manor() or [])
                if azhu_scheduler is not None and self.travel is not None:
                    yield from self._with_scene_cleanup(packets);packets=[]
                    yield Step('travel_ground')
                    packets.extend(self._travel_replies(poll_travel=False))
                else:packets.extend(self._travel_replies())
            if self.gm and self.scene_ready:packets.extend(self.gm.poll())
            packets.extend(self.sync_yulingong_team_scene())
            if self.family and self.scene_ready:packets.extend(self.family.poll_replies())
            if self.instances:packets.extend(self.instances.return_if_family_membership_lost() or [])
            if self.instances and self.scene_ready:packets.extend(self.instances.expire_haihe())
            if self.instances:packets.extend(self.instances.expire_feitian() or [])
            if self.family:
                for work in self.family.field_runtimes():packets.extend(work.poll())
            if self.role and self.scene_ready:
                from native_recovery_medicine import poll as poll_recovery_medicine
                if azhu_scheduler is None:packets.extend(poll_recovery_medicine(self))
                elif self.active[2].store.state.medicine_recoveries:
                    yield from self._with_scene_cleanup(packets);packets=[]
                    yield Step('recovery_medicine')
                packets.extend(housing_construction.poll(self.active[2], scene_map=housing_legacy_scene.public_map(self),
                                                        world=self.npcs))
            if self.family_drunk:
                packets.extend(self.family_drunk.poll())
                if self.scene_ready:packets.extend(self.family_drunk.mailbox.poll_gift_mail())
            if self.family_brewing:packets.extend(self.family_brewing.poll())
            if self.calendar and self.scene_ready:packets.extend(self.calendar.poll_replies())
            if self.identity and self.scene_ready:packets.extend(self.identity.poll_replies())
            for h in self.active:
                if hasattr(h,'poll_replies'):
                    if azhu_scheduler is not None and h is self.active[0]:
                        from native_tangmen_scheduler import owned_steps
                        from native_entry_retry_action import steps as retry_steps
                        from native_entry_image_action import steps as image_steps
                        from native_entry_umbrella_action import steps as umbrella_steps
                        from native_career_umbrella_source import waiting as umbrella_waiting
                        from native_entry_target_action import steps as target_steps
                        from native_entry_summon_action import steps as summon_steps
                        from native_entry_xueyi_command_action import steps as xueyi_command_steps
                        from native_entry_self_motion_action import steps as self_motion_steps
                        from native_skills_pending_action import steps as skills_pending_steps
                        yield from self._with_scene_cleanup(packets);packets=[]
                        yield from skills_pending_steps(self)
                        if h.zhenwu_window is not None:yield Step('entry_dedicated',args=('zhenwu_window',))
                        if h.wudu_advanced is not None:yield Step('entry_dedicated',args=('wudu_advanced',))
                        if h.gaibang_xp is not None:yield Step('entry_gaibang')
                        bianfu_bound=getattr(h.entry_skills,'_bianfu_local_owner',None)is not None
                        proceed=True
                        if bianfu_bound:
                            bianfu_priority=[]
                            yield Step('entry_bianfu',args=(True,bianfu_priority))
                            proceed=not bianfu_priority
                        if proceed:proceed=yield from image_steps(self)
                        if proceed:
                            yield from owned_steps(self)
                            if getattr(h.entry_skills,'_shendao_fenghuo_owner',None)is not None:
                                yield Step('entry_fenghuo')
                            proceed=not (yield from xueyi_command_steps(self))
                        if proceed:proceed=not (yield from umbrella_steps(self))
                        if proceed:proceed=yield from summon_steps(self)
                        if proceed:proceed=yield from retry_steps(self)
                        if proceed:proceed=yield from target_steps(self)
                        if proceed:proceed=yield from self_motion_steps(self)
                        if proceed and not umbrella_waiting(h.entry_skills):
                            cleanup=list(getattr(h.entry_skills,'_bianfu_cleanup',[]))
                            cleanup.extend(getattr(h.entry_skills,'_career_cleanup',[]))
                            h.entry_skills._bianfu_cleanup=[]
                            h.entry_skills._career_cleanup=[]
                            if cleanup:yield from self._with_scene_cleanup(self.accepted_combat(cleanup))
                            if bianfu_bound:yield Step('entry_bianfu',args=(False,))
                            yield Step('career_tick')
                            yield Step('entry_sequence')
                            yield Step('entry_expiry')
                            yield Step('entry_channels')
                            yield Step('entry')
                        yield Step('entry_town')
                        from native_career_driver_parent import _service as driver_service
                        if driver_service(h.entry_skills)is not None:yield Step('entry_driver')
                        if h.wudu_advanced is not None:yield Step('entry_dedicated',args=('wudu_marker',))
                        continue
                    if azhu_scheduler is not None and h is self.active[1]:
                        if h.power4 is not None:
                            yield from self._with_scene_cleanup(packets);packets=[]
                            yield Step('power4')
                        continue
                    world=self.world_mobs
                    if h is self.active[0] and world and world.xiaoye_scope is not None:
                        with self.social.lock:
                            entry=h.entry_skills
                            timed=h.pending or (entry is not None and (entry.pending is not None
                                                or getattr(entry,'_career_phase_retries',None)))
                            packets.extend(self._timed_poll('world_mobs.sync_xiaoye',lambda:world.sync_xiaoye(world.clock(),force=bool(timed))))
                            due=self._timed_poll(f'{type(h).__module__}.{type(h).__qualname__}.poll_replies',h.poll_replies)
                            packets.extend(self._timed_poll('Coordinator.accepted_combat',lambda:self.accepted_combat(due)))
                    else:
                        due=self._timed_poll(f'{type(h).__module__}.{type(h).__qualname__}.poll_replies',h.poll_replies)
                        packets.extend(self._timed_poll('Coordinator.accepted_combat',lambda:self.accepted_combat(due)) if h is self.active[0] else due)
                    from native_dungeon_juezhi import JuezhiPuppets
                    mechanic=self.dungeon.document_mechanics if self.dungeon is not None else None
                    from native_dungeon_xuewumei import XueWumei
                    from native_dungeon_peidaoshi import PeiDaoShi
                    from native_dungeon_xuanjia import XuanJia
                    from native_dungeon_xuezi import XueZi
                    from native_dungeon_ximen import XiMen
                    from native_dungeon_luxiaofeng import LuXiaoFeng
                    from native_dungeon_huamanlou import HuaManLou
                    from native_dungeon_rongsuwen import RongSuWen
                    from native_dungeon_suyelai import SuYeLai
                    from native_dungeon_liqinglian import LiQingLian
                    from native_dungeon_zhuque import ZhuQue
                    from native_dungeon_gongsunling import GongsunLing
                    from native_dungeon_wanchunliu import WanChunLiu
                    from native_dungeon_tujiaojiao import TuJiaoJiao
                    from native_dungeon_yannantian import YanNanTian
                    from native_dungeon_jiangxiaoyu import JiangXiaoYu
                    from native_dungeon_zhangjing import ZhangJing
                    from native_dungeon_weiwuya import WeiWuYa
                    from native_dungeon_conglongxuan import CongLongXuan
                    if (type(mechanic) in (XueWumei, PeiDaoShi, XueZi, XuanJia, LuXiaoFeng, XiMen, HuaManLou, CongLongXuan,RongSuWen,SuYeLai,LiQingLian,ZhuQue,GongsunLing, WanChunLiu, YanNanTian, JiangXiaoYu, ZhangJing, WeiWuYa, TuJiaoJiao) and mechanic.pending is not None
                            or type(mechanic) is XiMen and mechanic.expired()
                            or type(mechanic) in (LuXiaoFeng,HuaManLou,CongLongXuan,RongSuWen,SuYeLai,LiQingLian,GongsunLing, WanChunLiu, YanNanTian, JiangXiaoYu, ZhangJing, TuJiaoJiao) and mechanic.expired()
                            or type(mechanic)is JuezhiPuppets and (mechanic.pending_phase is not None or mechanic.combo.pending is not None)):
                        # 本轮刚产生的失败提案先重试，后续周期写盘留待提案结清。
                        yield from self._with_scene_cleanup(packets)
                        return
                    if(self.player_combat is not None and self.player_combat.blocked or
                       self.shared_npc is not None and self.shared_npc.blocked):
                        yield from self._with_scene_cleanup(packets)
                        return
                    if due and h is self.active[0]:
                        # The skill transaction is committed. Send its result
                        # before running the NPC and encounter ticks.
                        yield from self._with_scene_cleanup(packets)
                        packets=[]
            if achievement_after_skill and self.active and self.scene_ready:
                yield from self.achievements.sync()
            if self.npcs:packets.extend(self._timed_poll(f'{type(self.npcs).__module__}.{type(self.npcs).__qualname__}.poll_replies',self.npcs.poll_replies))
            if self.world_mobs:packets.extend(self._timed_poll(f'{type(self.world_mobs).__module__}.{type(self.world_mobs).__qualname__}.poll_replies',self.world_mobs.poll_replies))
            if self.dungeon:
                dungeon=self._dungeon_runtime()
                if azhu_scheduler is not None:
                    from native_azhu_npc_step import steps as npc_steps
                    yield from self._with_scene_cleanup(packets);packets=[]
                    yield from npc_steps(self)
                    due=[]
                else:
                    due=self._timed_poll(f'{type(dungeon).__module__}.{type(dungeon).__qualname__}.poll_replies',dungeon.poll_replies);packets.extend(due)
                from native_dungeon_juezhi import JuezhiPuppets
                from native_dungeon_xuewumei import XueWumei
                from native_dungeon_peidaoshi import PeiDaoShi
                from native_dungeon_xuanjia import XuanJia
                from native_dungeon_xuezi import XueZi
                from native_dungeon_ximen import XiMen
                from native_dungeon_luxiaofeng import LuXiaoFeng
                from native_dungeon_huamanlou import HuaManLou
                from native_dungeon_rongsuwen import RongSuWen
                from native_dungeon_suyelai import SuYeLai
                from native_dungeon_liqinglian import LiQingLian
                from native_dungeon_zhuque import ZhuQue
                from native_dungeon_gongsunling import GongsunLing
                from native_dungeon_wanchunliu import WanChunLiu
                from native_dungeon_tujiaojiao import TuJiaoJiao
                from native_dungeon_yannantian import YanNanTian
                from native_dungeon_jiangxiaoyu import JiangXiaoYu
                from native_dungeon_zhangjing import ZhangJing
                from native_dungeon_weiwuya import WeiWuYa
                from native_dungeon_conglongxuan import CongLongXuan
                if (type(dungeon.document_mechanics) in (XueWumei, PeiDaoShi, XueZi, XuanJia, LuXiaoFeng, XiMen, HuaManLou, CongLongXuan,RongSuWen,SuYeLai,LiQingLian,ZhuQue,GongsunLing, WanChunLiu, YanNanTian, JiangXiaoYu, ZhangJing, WeiWuYa, TuJiaoJiao) and dungeon.document_mechanics.pending is not None
                        or type(dungeon.document_mechanics) is XiMen and dungeon.document_mechanics.expired()
                        or type(dungeon.document_mechanics) in (LuXiaoFeng,HuaManLou,CongLongXuan,RongSuWen,SuYeLai,LiQingLian,GongsunLing, WanChunLiu, YanNanTian, JiangXiaoYu, ZhangJing, TuJiaoJiao) and dungeon.document_mechanics.expired()
                        or type(dungeon.document_mechanics)is JuezhiPuppets and dungeon.document_mechanics.combo.pending is not None):
                    yield from self._with_scene_cleanup(packets)
                    return
                if due:
                    # 话本回包已就绪，先交付本批次，再轮询其它自主单位。
                    yield from self._with_scene_cleanup(packets)
                    packets=[]
            from native_career_entity_runtime import poll_packets as entity_packets
            if self.scene_ready:
                from native_career_image_profile import poll_packets as image_profile_packets
                packets.extend(image_profile_packets(self))
                packets.extend(entity_packets(self))
                if self.sister_runtime:packets.extend(self.sister_runtime.poll())
            if type(self.team)is RaidTeam:self.team.refresh_effects()
            if self.world_experience and self.scene_ready:packets.extend(self.world_experience.poll())
            yield from self._with_scene_cleanup(packets)
        def _close_youyu(self,reason):
            if self.player_combat is not None:
                self.player_combat.close(reason);self.player_combat=None
            self._player_requests.clear()
            if self.fashion_youyu is not None:
                if self._reply_batch_depth>0 and reason=='scene_transfer':
                    if self._pending_youyu_close is None:self._pending_youyu_close=reason
                else:
                    owner=self.fashion_youyu
                    owner.close(reason)
                    self.fashion_youyu=None
                    if self._reply_batch_owner is owner:self._reply_batch_owner=None
            self._youyu_requests.clear()
        def _close_shared_npc(self,reason):
            if self.shared_npc is not None:
                from native_longshou_party_incoming import preclose as preclose_shared_incoming
                preclose_shared_incoming(self.shared_npc)
                from native_haochuzi_shared import preclose as preclose_shared_food
                preclose_shared_food(self.shared_npc)
                from native_longshou_party_combat import preclose as preclose_shared_combat
                preclose_shared_combat(self.shared_npc)
                self.shared_npc.close(reason)
                if self.shared_npc.combat is not None:self.shared_npc.combat.poll()
                self.shared_npc=None
            self._shared_npc_requests.clear()
        def close(self,*,release_connection=True):
            connection=self.connection
            self._gender_requests.clear()
            self._close_youyu('disconnect')
            try:
                if release_connection:
                    self.roles.rename.clear()
                self.roles.face.delivery=None
                self.roles.face.gender_delivery=None
                self._close_shared_npc('disconnect')
                if self.housing:self.housing.interaction.clear()
                self.fashion_summons.clear()
                self.fashion_summons.child_delivery.reset()
                self.partner_summons.reset()
                self.wenxin_trees.clear()
                self.starlight_summons.clear()
                self.white_egret_summons.clear()
                self.fashion_spatial.clear()
                try:
                    if self.travel:self.travel.pause_instance()
                finally:
                    if self.team:self.team.detach();self.team=None
                    if self.sister_runtime:self.sister_runtime.close()
                    self.sister_owner=None
                    from native_career_entity_runtime import reset as reset_entities
                    reset_entities(self)
                    if self.puppet_runtime:self.puppet_runtime.close()
                    self.connection=None
                    self.power4_paused=True
                    if len(self.active)>1:self.active[1].reset_power4()
                    if self.identity:self.identity.close()
                    if self.dungeon:
                        runtime=self._dungeon_runtime()
                        runtime.cancel_intro('disconnect')
                        from native_dungeon_runtime import DungeonRuntime
                        if isinstance(runtime,DungeonRuntime):runtime.disconnect()
                    if self.world_mobs and self.world_mobs.league_cannons is not None:self.world_mobs.league_cannons.close()
                    if self.portal:self.portal.close();self.portal=None
            finally:
                if len(self.active)>2:
                    _flusher=getattr(self.active[2].store,'flush',None)
                    if callable(_flusher):
                        try:_flusher()
                        except Exception:pass
                self.connection=None
                self._request_observations.clear()
                if self._azhu_scheduler is not None:self._azhu_scheduler.close();self._azhu_scheduler=None
                if self._azhu_actions is not None:self._azhu_actions.close();self._azhu_actions=None
                terrain_closer=getattr(terrain,'close_connection',None)
                if release_connection and terrain_closer is not None:terrain_closer(connection)
    return [Coordinator()]
