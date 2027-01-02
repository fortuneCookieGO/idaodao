"""逐项链接天香原文、历史真实入口证据和仍未闭合的效果边界。"""
from pathlib import Path
import ast
import argparse
import hashlib
import json
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import native_tianxiang_mechanics as t
from native_zhenwu_mechanics import CLOUD_BODY_MAX_HEIGHT_CM as QIN_LOW_AIRBORNE_BOUNDARY_CM

CONTRACT='static/skill_semantics/tianxiang_current_description_contract.json'
REGRESSION='static/skill_semantics/tianxiang_current_regression.json'
MATRIX='static/skill_semantics/tianxiang_full_feature_matrix.json'
KNACK_DESCRIPTIONS='static/skill_semantics/knack_tail_material.json'
CURRENT_EXTRA_MODULES=(
 'static.skill_semantics.test_tianxiang_air_entry',
 'static.skill_semantics.test_tianxiang_blood_entry',
 'static.skill_semantics.test_tianxiang_jueming_wuqu_longtip_20261126',
 'static.skill_semantics.test_tianxiang_blood_qisha',
 'static.skill_semantics.test_tianxiang_qisha_damage',
 'static.skill_semantics.test_tianxiang_mark_cooldown',
 'static.skill_semantics.test_tianxiang_sushou_spring_entry',
 'static.skill_semantics.test_tianxiang_spin_count_entry',
 'static.skill_semantics.test_tianxiang_rain_refresh_entry',
 'static.skill_semantics.test_player_combat_tianxiang_threshold',
 'static.skill_semantics.test_tianxiang_fusion_contract',
 'static.skill_semantics.test_tianxiang_visual_coverage',
 'static.skill_semantics.player_chongying_heguang_20261117.test_tianxiang_control_consumer',
 'static.skill_semantics.player_chongying_heguang_20261117.test_tianxiang_public_route_contract')
CURRENT_DESCRIPTION_SOURCE_PATHS=(
 'native_skill_cooldowns.py','native_career_primary_batch.py','native_career_mechanic_dispatch.py',
 'native_career_mechanic_state.py','native_air_fact.py','native_skill_facts.py','native_zhenwu_mechanics.py',
 'native_player_combat_targets.py',
 'native_player_combat_phase.py','native_player_combat_zhenwu_area.py',
 'static/skill_semantics/test_player_combat_guixuan.py',
 'static/skill_semantics/test_player_combat_heguang_driver.py',
 'static/skill_semantics/player_wuji_20261117/test_area.py',
 'static/skill_semantics/player_daosheng_20261117/test_boundaries.py',
 'static/world_mobs/test_world_mob_runtime.py',
 'native_tianxiang_fusion.py','native_tianxiang_follow_motion.py','native_fusion.py','native_career_description_gate.py',
 'native_named_resources.py','native_raid_team.py','native_dungeon_damage.py',
 'static/combat/audit_normal_skill_routes.py','static/combat/named_resource_wire_evidence.json',
 'static/combat/5aa04bf06ca9409c98864b9e1849ac20_entry_buff_conditions.json',
 'static/skill_semantics/build_tianxiang_current_contract.py',
 'static/skill_semantics/career_contract_inventory.json',KNACK_DESCRIPTIONS,'static/knack/deco_groups.json',
 'static/knack/catalog.json','static/skills/description_lua_audit.json')
BLOOD_QISHA_ENTRY_TEST='static.skill_semantics.test_tianxiang_mark_cooldown.MarkCooldownTests.test_qisha_actual_npc_damage_increases_fifty_percent_without_shorter_cooldown'
BLOOD_QISHA_SCOPE='物理12104301长提示要求绝命伞对明确非玩家目标伤害×1.5、玩家目标保留原倍率，基础调息保持6000ms。真实Entry测试同时核对倍率和冷却；规则测试覆盖目标证明缺失、未选中、其它技能与原饮血阈值效果。'
BLOOD_RESULT='原绝命范围伤害与饮血20%阈值、双倍/必会心唯一owner；原目标中心350cm范围选择真实命中集合；每次真命中减香意痕1秒；七杀仅对明确非玩家伤害×1.5、玩家保留原倍率，基础调息6秒；破军两次LOCAL爆炸并按实际命中人数每额外目标+10%、封顶+50%（LOCAL）。'
BLOOD_QISHA_RULE_TESTS=tuple('static.skill_semantics.test_tianxiang_blood_qisha.BloodQishaTests.'+name for name in(
 'test_qisha_damage_requires_explicit_nonplayer_target',
 'test_qisha_does_not_change_unselected_damage_or_other_roots',
 'test_qisha_cast_does_not_reduce_blood_cooldown',
 'test_qisha_keeps_execute_double_damage_and_critical_for_both_target_kinds',
 'test_qisha_quote_is_pure_and_requote_does_not_compound_bonus'))
QISHA_DAMAGE_RULE_TESTS=tuple('static.skill_semantics.test_tianxiang_qisha_damage.QishaDamageTests.'+name for name in(
 'test_damage_bonus_requires_explicit_nonplayer_target',
 'test_unselected_other_forms_and_other_roots_keep_original_damage',
 'test_cast_preserves_original_range_cooldown_and_resources',
 'test_each_original_mark_phase_receives_one_bonus',
 'test_quotes_are_pure_and_requoting_does_not_compound_bonus'))
QISHA_DAMAGE_SHARED_ENTRY_TESTS=tuple('static.skill_semantics.test_tianxiang_current_description.CurrentDescriptionTests.'+name for name in(
 'test_actual_qisha_keeps_targets_outside_original_selector_unhit',
 'test_qisha_first_phase_store_failure_retries_same_damage_once'))
QISHA_DAMAGE_ENTRY_TESTS={
 46103:('static.skill_semantics.test_tianxiang_current_description.CurrentDescriptionTests.test_actual_burst_qisha_nonplayer_triple_damage_on_original_phase',*QISHA_DAMAGE_SHARED_ENTRY_TESTS),
 46903:('static.skill_semantics.test_tianxiang_current_description.CurrentDescriptionTests.test_actual_mark_qisha_nonplayer_thirty_percent_on_all_original_phases',
  'static.skill_semantics.test_tianxiang_current_description.CurrentDescriptionTests.test_empowered_mark_qisha_keeps_nonplayer_bonus_with_single_target_double',*QISHA_DAMAGE_SHARED_ENTRY_TESTS)}
QISHA_DAMAGE_SCOPES={
 46103:'物理12110301长提示：芳华七杀仅对明确非玩家伤害提升200%（×3）；玩家、目标类型缺失、未选诀要均不加成，保留原选区、冷却及资源。入口专项覆盖原伤害阶段、范围外不命中、Store失败重试与重放；玩家分流仅规则测试，不扩称PvP实测。',
 46903:'物理12114101长提示：香意痕七杀仅对明确非玩家伤害提升30%（×1.3）；玩家、目标类型缺失、未选诀要均不加成，保留原三个正伤阶段及选区，强化香痕沿已校验Registry目标类型叠乘七杀与单NPC×2。入口专项覆盖原三个阶段、强化单目标×2.6、范围外不命中、Store失败重试；玩家分流仅规则测试，不扩称PvP实测。'}
QISHA_DAMAGE_RESULTS={46103:'七杀仅对明确非玩家伤害×3；玩家保持原倍率，原选区不变。',
 46903:'七杀仅对明确非玩家伤害×1.3；玩家保持原倍率，原三个阶段与选区不变，强化单NPC叠乘为×2.6。'}
QISHA_ROOT_RESULTS={t.BURST:'原前方破定伤害、命中3秒移速+50%；武曲命中压制并已移除LOCAL蓄劲延迟（原蓄劲缩短未建模）；七杀仅非玩家伤害×3，原选区不变；破军瞬状态及结束12秒调息。',
 t.MARK:'原三个正伤阶段、命中恢复定力、多目标减少伞旋CD；武曲真气紊乱/禁轻功/资源回复×0.5并LOCAL移速-30%；破军按实际命中人数每额外目标+10%、封顶+50%（LOCAL）；七杀仅非玩家伤害×1.3，原选区不变，强化单NPC叠乘×2.6。'}
DESCRIPTION_REPAIRS={
 46704:'素手武曲已实际实现无香意、不回血、15秒调息、0.8秒反制免伤/自动反击、成功清除本次反制公共调息、1秒霸体及10秒窗口记录；但原服独立反制技能ID/客户端窗口技能与玩家受方入口未恢复，当前未把既有突进限制在10秒内，不能宣称长提示已完整还原。'}
JUEMING_WUQU_TESTS=tuple(
 'static.skill_semantics.test_tianxiang_jueming_wuqu_longtip_20261126.JuemingWuquLongtipTests.'+name
 for name in('test_single_duel_player_launches_with_same_store_and_replay_once',
  'test_two_actual_players_do_not_launch_either_player',
  'test_one_player_mixed_with_multiple_npcs_launches_only_player',
  'test_missed_second_player_is_excluded_from_actual_hit_set',
  'test_immune_hit_player_still_counts_in_two_player_group',
  'test_single_immune_player_counts_hit_and_reduces_mark_cooldown_without_launch',
  'test_zero_final_damage_hit_still_counts_in_two_player_group',
  'test_single_player_miss_never_applies_damage_or_control',
  'test_npcs_only_never_receive_wuqu_launch',
  'test_apply_store_failure_retries_same_contact_and_installs_control_once',
  'test_single_player_with_npcs_store_retry_preserves_hit_group_and_installs_once',
  'test_original_root_1600_boundary_and_target_center_350_excludes_outside_player',
  'test_two_player_group_keeps_both_hits_while_second_store_retries',
  'test_second_recipient_deadline_records_partial_group_without_reclassifying_first_hit',
  'test_source_phase_store_failure_does_not_repeat_receiver_damage_or_control',
  'test_target_center_350_includes_player_beyond_root_cast_distance',
  'test_original_root_rejects_selected_player_at_1601_before_charge'))
RAIN_REFRESH_TESTS=tuple('static.skill_semantics.test_tianxiang_rain_refresh_entry.RainRefreshEntryTests.'+name
 for name in('test_actual_rain_tick_refreshes_only_the_current_hot_target_ten_seconds',
  'test_recipient_store_failure_retries_rain_delivery_once_after_refresh'))
THRESHOLD_TESTS=tuple('static.skill_semantics.test_player_combat_tianxiang_threshold.ThresholdTests.'+name
 for name in('test_trigger_store_installs_immunity_xiang_and_attacker_knockup_once',
  'test_receiver_store_failure_has_no_immunity_or_pulse_then_retries_once',
  'test_attacker_outside_area_does_not_receive_threshold_control',
  'test_above_threshold_keeps_original_damage_without_passive_or_control',
  'test_committed_threshold_cannot_cross_finished_duel',
  'test_existing_superarmor_resists_knockup_without_consuming_target_immunity'))

def load_knack_descriptions():
 material=json.loads((ROOT/KNACK_DESCRIPTIONS).read_text('utf8'))
 if material['source_catalog_sha256']!=hashlib.sha256((ROOT/'static/knack/deco_groups.json').read_bytes()).hexdigest():
  raise ValueError('天香长提示与物理装饰器必须来自同一捕获')
 return material['rows']

def knack_description(option,descriptions):
 group=option['decorator_group_id'];physical=option['physical_decorator_ids']
 if group not in physical:raise ValueError('天香诀要主装饰器缺少物理绑定: '+str(group))
 tip=descriptions[str(group)]['tail']['tips']
 if not tip:raise ValueError('天香物理装饰器缺少长提示: '+str(group))
 return dict(description_original=tip,description_source=KNACK_DESCRIPTIONS+'#rows['+str(group)+'].tail.tips',
  short_description_original=option['description_original'],
  physical_description_evidence=[dict(physical_id=value,**descriptions[str(value)])for value in physical],
  description_review=DESCRIPTION_REPAIRS.get(option['knack_id']))

def historical_source_state(recorded):
 observed={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()for path in recorded}
 changed=[path for path in recorded if observed[path]!=recorded[path]]
 return dict(observed_source_sha256=observed,source_changes_since_run=changed,current_source_verified=not changed,
  evidence_status='historical_requires_current_source_revalidation'if changed else'historical_source_hashes_match',
  tests_executed_by_generator=False)
D='CurrentDescriptionTests.';T='TianxiangTeamTests.';L='TianxiangLayerOwnerTests.';B='BoundSelectorTests.';C='CurtainTests.'
CURRENT_MARK_TEST='static.skill_semantics.test_tianxiang_current_description.CurrentDescriptionTests.test_public_empowered_mark_uses_actual_hit_count_and_retries_store_once'
CURRENT_MARK_EVIDENCE='current_incremental_evidence#empowered_mark_actual_hit_count'
CURRENT_MARK_SOURCE_HASHES={
 'native_tianxiang_current_source.py':'b1c3e7258e84ee67786b87c0478eaf92f48fd24ae986feae49c5d2a19a59266a',
 'static/skill_semantics/test_tianxiang_current_description.py':'734023958e27af459fb0bfe7a3ad1a0cd96560afe64cb92c6819f7f4b65e13e9'}
SPIN_COOLDOWN_TESTS=(
 'static.skill_semantics.test_tianxiang_mark_cooldown.MarkCooldownTests.test_actual_mark_extra_target_cooldown_is_once_per_cast_with_six_second_cap',
 'static.skill_semantics.test_tianxiang_mark_cooldown.MarkCooldownTests.test_failed_phase_store_keeps_cooldown_and_retry_or_replay_reduces_only_once')
SPIN_COOLDOWN_EVIDENCE='spin_cd_incremental_evidence#actual_entry'
SPIN_COOLDOWN_SOURCE_HASHES={
 'native_tianxiang_mechanics.py':'e4d9919795e0f7ea25bbbd5193e231c0839fc1a6947e3c51cc9cf963ed7aa0c2',
 'native_skill_cooldowns.py':'0962a939bf8ef12baa0dc4d5366349c006262f35a16a25be59ad2a97cb57d712',
 'static/skill_semantics/test_tianxiang_mark_cooldown.py':'9b9a8055577a017f21097be083a983fc4c8957614c5671abad8de9c9a4bd2e01'}
BLOOD_MARK_COOLDOWN_TESTS=(
 'static.skill_semantics.test_tianxiang_mark_cooldown.MarkCooldownTests.test_actual_blood_hit_reduces_mark_cooldown_and_miss_does_not',
 'static.skill_semantics.test_tianxiang_mark_cooldown.MarkCooldownTests.test_blood_cooldown_failed_store_retries_then_replay_stays_once')
BLOOD_MARK_COOLDOWN_EVIDENCE='blood_mark_cd_incremental_evidence#actual_entry'
BLOOD_MARK_COOLDOWN_SOURCE_HASHES={
 'native_tianxiang_mechanics.py':'e4d9919795e0f7ea25bbbd5193e231c0839fc1a6947e3c51cc9cf963ed7aa0c2',
 'native_skill_cooldowns.py':'0962a939bf8ef12baa0dc4d5366349c006262f35a16a25be59ad2a97cb57d712',
 'native_tianxiang_current_source.py':'b1c3e7258e84ee67786b87c0478eaf92f48fd24ae986feae49c5d2a19a59266a',
 'static/skill_semantics/test_tianxiang_mark_cooldown.py':'9b9a8055577a017f21097be083a983fc4c8957614c5671abad8de9c9a4bd2e01'}
SUSHOU_SPRING_TESTS=(
 'static.skill_semantics.test_tianxiang_sushou_spring_entry.SushouSpringEntryTests.test_actual_entry_consumes_three_spring_stacks_caps_heal_and_refund_and_replay',
 'static.skill_semantics.test_tianxiang_sushou_spring_entry.SushouSpringEntryTests.test_sushou_store_failure_preserves_spring_heal_resource_and_same_flow_retries_once',
 'static.skill_semantics.test_tianxiang_sushou_spring_entry.SushouSpringEntryTests.test_remote_spring_bonus_waits_for_recipient_store_and_does_not_refund_twice')
SUSHOU_SPRING_EVIDENCE='sushou_spring_incremental_evidence#actual_rain_earned_three_stacks'
SUSHOU_SPRING_REMAINING_BOUNDARY='素手基础10%治疗及一/二层春光的线性插值仍为明确LOCAL规则；本专项实际Entry只覆盖沐雨取得的三层春光，客户端输入、治疗表现和动画尚未验收。'
SUSHOU_SPRING_SOURCE_HASHES={
 'native_tianxiang_mechanics.py':'e4d9919795e0f7ea25bbbd5193e231c0839fc1a6947e3c51cc9cf963ed7aa0c2',
 'native_tianxiang_current_source.py':'b1c3e7258e84ee67786b87c0478eaf92f48fd24ae986feae49c5d2a19a59266a',
 'native_tianxiang_team_source.py':'da7481887f298895479b982cb7d633a3953e6db8336c727a567f653c60efccec',
 'native_entry_skills.py':'fdbc47cc1faf7fd1c591f62dcf66bab4a94fcebde30e46c29e765c162d600d11',
 'native_career_mechanic_state.py':'3319f870bcf13fac6125c4fa030f928b1b6333cdd9e57fe36f767cd0371bb646',
 'native_career_cast_bridge.py':'fdc39168de6c549d0a5a7f7c16cb620bbcba90a9045684aaeca03e5c893457ef',
 'native_career_tick_owner.py':'aa2f8bf2eb4c46bfebcf993af8609f05ed69d94671badc81b733a067cf8f5e19',
 'native_raid_team.py':'600262aa22c918d36fa64a12e9772fc9cc72650b8cbf88fa57a90e738f63b75b',
 'native_named_resources.py':'3ff684fd4e85afd296cb0a61d4303f62b39fc97cfebe839abbab5e133e4c0970',
 'static/skill_semantics/test_tianxiang_sushou_spring_entry.py':'8af068982bc729a31b8221d316b7636513b2e62b4cf75952cbd2237f9cc65ef5',
 'static/skill_semantics/test_tianxiang_team_source.py':'58537b535c4adc122e9364dcce0688bd156fe7e6a371eea7058876a126335815',
 'static/skill_semantics/test_career_team_effects.py':'cd283fb53740f1cf79f048a990ddd7dcbab230f849043e0018850a7ee79f5552',
 'static/combat/audit_normal_skill_routes.py':'6c4f8c2cefb8ccf3329975d3876ba5ec7f43ceebc2d70dedb2937eef0c1631a8'}
SPIN_COUNT_TESTS=(
 'static.skill_semantics.test_tianxiang_spin_count_entry.SpinCountEntryTests.test_actual_first_phase_scales_with_hits_and_caps_without_dropping_targets',
 'static.skill_semantics.test_tianxiang_spin_count_entry.SpinCountEntryTests.test_missed_and_outside_targets_do_not_raise_actual_hit_multiplier',
 'static.skill_semantics.test_career_bound_selectors.BoundSelectorTests.test_spin_phase_store_failure_keeps_anchor_uncommitted_and_retries_original_raw_once')
SPIN_COUNT_EVIDENCE='spin_count_incremental_evidence#actual_hit_targets'
SPIN_COUNT_REMAINING_BOUNDARY='伞舞旋每个额外实际命中目标+10%、最多+50%是明确LOCAL数值规则；本地离线首段入口已覆盖1/2/6/8目标倍率及漏击、超出原范围不增计数，客户端伤害表现尚未验收。'
SPIN_COUNT_SOURCE_HASHES={
 'native_tianxiang_mechanics.py':'e4d9919795e0f7ea25bbbd5193e231c0839fc1a6947e3c51cc9cf963ed7aa0c2',
 'native_career_primary_batch.py':'3145a82b2fc791a4c17b9440cb8fda4a3dbcbca6a486c1e8f029372ea481e87e',
 'native_career_umbrella_source.py':'bb4a659bdaf4a32353660370b598defa7b5fa1c32f8957583f048c2bf3b2a022',
 'native_career_mechanic_dispatch.py':'a43e4a493d1137455839cc600194bce3d40c6798d338aa33f6d456fe8675d67b',
 'native_career_phase_bridge.py':'2c6b781b0b3a193b30eb8f3d75baaced13e6f09b5aaba61f8dc6780c2b1f22b1',
 'native_career_mechanic_state.py':'3319f870bcf13fac6125c4fa030f928b1b6333cdd9e57fe36f767cd0371bb646',
 'native_career_cast_bridge.py':'fdc39168de6c549d0a5a7f7c16cb620bbcba90a9045684aaeca03e5c893457ef',
 'native_career_target_registry.py':'39f4dc9d0e704145ac13ee803d516dd6dfc0092b01f3c7dfa675dcbfa69ecaa1',
 'native_entry_skills.py':'fdbc47cc1faf7fd1c591f62dcf66bab4a94fcebde30e46c29e765c162d600d11',
 'native_dungeon_damage.py':'c3fb9713f355773e4a02643b8e60f7124bcc07ee882d8edcecae06c15591ad54',
 'static/combat/audit_normal_skill_routes.py':'6c4f8c2cefb8ccf3329975d3876ba5ec7f43ceebc2d70dedb2937eef0c1631a8',
 'static/skill_semantics/test_tianxiang_mark_cooldown.py':'9b9a8055577a017f21097be083a983fc4c8957614c5671abad8de9c9a4bd2e01',
 'static/skill_semantics/test_career_bound_selectors.py':'037e674ff3122354a548cbfdfb642c047325f519f41b019158d55cfde1972f40',
 'static/skill_semantics/test_tianxiang_spin_count_entry.py':'fb273540ca1c510fc62375226b8b0f2b1eec51d65cf150cfbaf34de36da65247'}
QIN_AIR_TESTS=(
 'static.skill_semantics.test_tianxiang_air_entry.TianxiangAirEntryTests.test_first_air_sample_defers_until_proof_then_retries_same_flow_once',
 'static.skill_semantics.test_tianxiang_air_entry.TianxiangAirEntryTests.test_unproved_air_timeout_never_pays_or_dispatches',
 'static.skill_semantics.test_tianxiang_air_entry.TianxiangAirEntryTests.test_verified_low_air_commits_original_hit_control_and_replay_once',
 'static.skill_semantics.test_tianxiang_air_entry.TianxiangAirEntryTests.test_ground_high_unknown_air_and_unproved_height_never_grant_low_air')
QIN_AIR_EVIDENCE='qin_air_incremental_evidence#verified_low_air_entry'
QIN_AIR_REMAINING_BOUNDARY='低空服务端Entry按明确LOCAL 250cm边界及可信原Air/地形高度准入；客户端低空动作、动画和物理到达尚未验收。'
QIN_AIR_PREVIOUS_BOUNDARIES=(
 '低空云体仅规则事实覆盖；当前未进行客户端低空施放验收。',
 '低空Entry按可信Air/地形证明及LOCAL 250cm边界准入；客户端低空施放表现尚未验收。')
QIN_AIR_SOURCE_HASHES={
 'native_career_cast_bridge.py':'fdc39168de6c549d0a5a7f7c16cb620bbcba90a9045684aaeca03e5c893457ef',
 'native_career_mechanic_facts.py':'9884d1d983b7f1bec2409157bad3ac94fb8419464a89f9facac383a0011aa465',
 'native_skill_facts.py':'4a88abcdd397c48ed8f167f122a1471833b06aca5fd4a8dd41e4bc811f10c1c1',
 'native_air_fact.py':'72714cc1f78913f8d3f1b69df60455c6cc6285477e0757053c1c8a88e31dde6e',
 'native_tianxiang_mechanics.py':'e4d9919795e0f7ea25bbbd5193e231c0839fc1a6947e3c51cc9cf963ed7aa0c2',
 'native_zhenwu_mechanics.py':'1816e0c4aa04c71ffc57055499941d89801b589e16ba452f55cb8908c6203def',
 'static/skill_semantics/test_tianxiang_air_entry.py':'34ee67f17f39a5109bebbd12108d38e2eddfe83193ffe56f7674fe4146c952fb'}
CURTAIN_INCREMENTAL=(
 'static.skill_semantics.test_player_combat_tianxiang_curtain.CurtainTests.test_active_duel_lowers_defenses_then_binds_without_damage_or_resource_change',
 'static.skill_semantics.test_player_combat_tianxiang_curtain.CurtainTests.test_no_duel_rejects_before_payment_and_roll_interrupts_an_authorized_cast',
 'static.skill_semantics.test_player_combat_tianxiang_curtain.CurtainTests.test_named_target_resources_are_drained_once_only_after_bind_installs',
 'static.skill_semantics.test_player_combat_tianxiang_curtain.CurtainTests.test_unlisted_career_does_not_pay_named_resource_drain')
ENTRY_GROUPS=(
 (('spin.more',),'伞舞旋首段原始目标1/2/6/8个时实际倍率1.0/1.1/1.5/1.5且目标不丢；漏击及超出原范围目标不增加实际命中计数。每额外实际命中目标+10%、总增幅封顶50%为明确LOCAL数值规则。另引用已有通用首段Store失败测试覆盖原请求重试、伞锚Store成功后提交和重放幂等；该测试不是专门的多人倍率失败测试。',
  tuple(test.rsplit('.',1)[1] for test in SPIN_COUNT_TESTS)),
 (('sushou.spring','sushou.refund'),'真实沐雨吟六次治疗取得三层春光后，经素手Entry全部消费；在LOCAL基础10%治疗上落实原文最高+170%及返30香意。源Store失败时春光、HP、资源、CD和待处理状态不变，同flow可重试；远端增幅治疗须等接收者Store成功，接收者失败后重试，重复poll/flow不再治疗或返香。',
  tuple(test.rsplit('.',1)[1] for test in SUSHOU_SPRING_TESTS)),
 (('sushou.lowest','sushou.cost'),'实际素手治疗自身与真实队内最低气血成员，20香意仅扣一次；重复flow不重扣。',
  (L+'test_actual_entry_sushou_charges20_once_heals_grants_and_repeat_flow_does_not_charge',T+'test_real_sushou_lowest_peer_heals_only_on_recipient_store_once')),
 (('sushou.jianxiang',),'实际正治疗后发两层剑香；远端治疗须等接收者Store成功回执；发层失败不安装费用或serial。',
  (L+'test_actual_entry_sushou_charges20_once_heals_grants_and_repeat_flow_does_not_charge',L+'test_actual_entry_grant_io_failure_installs_neither_stack_resource_cost_nor_serial',T+'test_remote_sushou_actual_positive_ack_grants_two_layers_once')),
 (('blood.damage',),'实际绝命伞首击与两次0.5秒LOCAL原系数爆炸，公共真实目标中心选区及唯一Store；真实1/2/6/8目标首轮倍率与非玩家七杀倍率同时验证。',
   ('ExplosionTests.test_real_first_source_and_exact_half_second_two_positive_pulses_no_child_or_fee','ExplosionTests.test_public_actual_target_center_round350_two_targets_and_atomic_pulse_store')),
 (('knack.46304',),'破军真实命中集合1/2/6/8目标时首轮倍率1.0/1.1/1.5/1.5，两次0.5秒原范围爆炸及唯一Store保留；每额外目标+10%、封顶+50%为明确LOCAL规则。',
  ('ExplosionTests.test_real_first_source_and_exact_half_second_two_positive_pulses_no_child_or_fee',
   'ExplosionTests.test_public_actual_target_center_round350_two_targets_and_atomic_pulse_store',
   'MarkCooldownTests.test_actual_blood_area_and_pojun_damage_follow_real_target_count')),
 (('blood.execute',),'真实绝命伞NPC目标在20%阈值以上、恰20%和低于20%的入口报价：仅在阈值内双倍并必会心，Store与真实伤害一致。',
  ('BloodEntryTests.test_execute_threshold_at_twenty_percent_doubles_original_damage_and_forces_critical',)),
 (('blood.elite',),'真实精英终结恢复LOCAL30%气血与香意并刷新绝命伞调息；Store失败不安装，重试一次且重放不重复。',
  ('BloodEntryTests.test_elite_finisher_restores_local_thirty_percent_hp_and_xiang_and_resets_cooldown',
   'BloodEntryTests.test_failed_store_retries_elite_rewards_once_without_npc_wuqu_then_replay_does_not_commit')),
 (('blood.mark_cd',),'绝命伞真实Entry正伤命中使香意痕调息减少原文规定的1秒，未命中不减少；与伤害同批Store提交，失败不安装，成功重试及重放只结算一次。',
  tuple(test.rsplit('.',1)[1] for test in BLOOD_MARK_COOLDOWN_TESTS)),
 (('qin.control',),'琴心三叠实际命中后压制；原生Air为真时仅可信新鲜地形高度大于0且不超过250cm（LOCAL边界）可付款；首次缺少地形证明先等待，同flow重复请求不付款，证明到达后按原flow恢复，越界或超时仍在付款前拒绝；Air假/未知不获得低空修饰量。',
  (D+'test_actual_qin_three_inputs_preserve_three_original_stages',
   *(test.rsplit('.',1)[1] for test in QIN_AIR_TESTS))),
 (('curtain.channel',),'真实付费玉帘环绕，轻功中断撤销减防且不产生结束禁锢；未授权切磋施放在付款前拒绝。',
  (C+'test_no_duel_rejects_before_payment_and_roll_interrupts_an_authorized_cast',D+'test_curtain_interrupted_by_roll_has_no_end_bind')),
 (('curtain.player_defense',),'真实切磋目标在引导期内外防降低5%，引导结束撤销；原生客户端伞体未验。',
  (C+'test_active_duel_lowers_defenses_then_binds_without_damage_or_resource_change',)),
 (('curtain.npc_dot',),'真实已付费NPC引导周期伤害，结束只禁锢一次；明确LOCAL借用原寒林第一式正系数。',
  (D+'test_curtain_actual_periodic_damage_and_late_poll_binds_once',)),
 (('curtain.bind',),'真实切磋结束禁锢5秒；成功安装锁后职业2/7/6/10扣ceil(资源上限20%)，重放不重复，职业0不扣。',
  (C+'test_active_duel_lowers_defenses_then_binds_without_damage_or_resource_change',C+'test_named_target_resources_are_drained_once_only_after_bind_installs',C+'test_unlisted_career_does_not_pay_named_resource_drain')),
 (('empower.gate',),'五类真实引导/已命中伞旋来源均有实际意决调用；无引导拒绝，伞旋位移不重开意决CD。真实窗口向施法者下发原Category17就绪Buff121061，窗口结束或意决消费时移除；服务端准入不变。',
  (D+'test_empower_without_actual_channel_is_rejected',D+'test_empower_client_ready_category17_buff_follows_real_channel_and_is_removed_on_empower',D+'test_empower_client_ready_category17_buff_follows_real_spin_window',D+'test_empowered_mark_actual_unblockable_single_npc_double_and_pojun_crit',D+'test_curtain_empower_wuqu_six_seconds_and_real_target_facing_ground_path',T+'test_real_spring_empower_qisha_adds_fourteen_hundred_and_stops_channel',T+'test_real_rain_empower_costs_thirty_and_heals_original_target',B+'test_spin_hit_empowered_blink_uses_same_cap_original_ground_and_no_own_cooldown')),
 (('empower.spring','knack.47103'),'春风真实队友瞬疗LOCAL30%及选中七杀额外1400，在接收者Store提交，取消原引导。',
  (T+'test_real_spring_empower_qisha_adds_fourteen_hundred_and_stops_channel',)),
 (('empower.mark',),'真实香痕强化不可格挡、单NPC伤害倍率2，强化香痕真实命中后击飞；Store失败不安装HP/RNG/状态，重试一次。',
  (D+'test_empowered_mark_actual_unblockable_single_npc_double_and_pojun_crit',D+'test_empowered_mark_failed_store_keeps_channel_hp_rng_and_retries_once',D+'test_public_empowered_mark_two_targets_never_get_single_npc_double')),
 (('empower.mark_team',),'实际命中霸体NPC后真实队友报价外攻1.05，40秒到期；霸体目标不被击飞。',
  (T+'test_empowered_mark_superarmor_grants_real_party_five_percent',)),
 (('empower.curtain','knack.47102'),'真实NPC玉帘意决立即禁锢；武曲6秒并按目标朝向前150cm验证四点地面路径。',
  (D+'test_curtain_empower_wuqu_six_seconds_and_real_target_facing_ground_path',)),
 (('empower.rain',),'真实沐雨原目标瞬疗LOCAL30%，只扣30香意。',
  (T+'test_real_rain_empower_costs_thirty_and_heals_original_target',)),
 (('empower.spin','spin.blink'),'意决仅消费原伞旋真实命中后提交的地面伞锚，不检查或启动自身CD。',
  (B+'test_spin_true_first_phase_waits_native_four_points_then_same_store_anchor_and_gather',B+'test_spin_hit_empowered_blink_uses_same_cap_original_ground_and_no_own_cooldown')),
 (('qin.chain',),'三次真实输入分别结算原12107101/12107201/12107301并施加压制。',
  (D+'test_actual_qin_three_inputs_preserve_three_original_stages',)),
 (('spin.area',),'原七阶段六次正伤，公共原阶段目标集合及实际地面伞锚/聚怪只随Store成功安装；装备长辛特技26201时按原61201表下发121401客户端视觉Buff（LOCAL3秒）。',
  ('UmbrellaChannelTests.test_actual_all7native_phases_have_exact6positive_hits_no_additional_tick_quote_or_rng','UmbrellaChannelTests.test_public_original_six_phase_target_sets_and_no_tick_area_quote',B+'test_spin_true_first_phase_waits_native_four_points_then_same_store_anchor_and_gather',D+'test_longxin_teji_original_121401_visual_buff_requires_equipped_heart')),
 (('wall.block',),'实际NPC来袭在施放后4秒内免伤，4秒后恢复原伤害；装备长辛特技26201时按原61201表下发121401客户端视觉Buff（LOCAL4秒）。',
  (D+'test_wall_actual_incoming_block_four_seconds_and_expiry',D+'test_longxin_teji_original_121401_visual_buff_requires_equipped_heart')),
 (('wall.gust',),'三次真实寒林输入消费三次疾风，使用原第一式而非整套连段并对NPC吹飞；15秒期限仅规则覆盖。',
  (D+'test_actual_wall_three_gust_inputs_consume_only_three',)),
 (('burst.area','knack.46102'),'真实芳华命中原目标，原无读条字段，已删除LOCAL1000ms蓄劲延迟；武曲命中将控制改为压制，原蓄劲缩短未建模。',
  (D+'test_actual_burst_wuqu_no_artificial_windup_and_suppression',)),
 (('burst.longzhu',),'真实芳华命中后3秒1.5移速并发DA3，随后恢复实际Roles基准500。',
  (D+'test_actual_fanghua_hit_grants_current_three_second_speed_without_fabricated_gate',D+'test_actual_roles_speed_packets_burst_and_spring_qisha_restore_original_baseline')),
 (('retreat.return','retreat.wall'),'实际柳暗首发地面伞锚及原121112返回，第二次无额外伤害/费用/CD；返回1.5秒风墙保留较晚到期。',
  (B+'test_retreat_first_origin_damage_then_real_lease_native_return_child_is_utility_only',D+'test_wall_and_retreat_return_keep_the_later_expiry')),
 (('revive.party',),'真实RaidTeam倒地接收者Store恢复LOCAL30%HP并发原存活包；接收者Store失败后重试且不重复。',
  (T+'test_real_revive_requires_raid_and_restores_original_alive_packet',T+'test_real_revive_failed_recipient_store_retries_once')),
 (('mark.longzhu',),'实际三个香痕正伤命中各回6定力；单施放36上限另有纯规则测试。',
  (D+'test_actual_xiangyi_three_hits_restore_determination_without_fabricated_gate',)),
 (('mark.spin_cd',),'实际香意痕按每个额外命中目标减少1秒伞舞旋调息，单次最多6秒；冷却与伤害同批提交，Store失败可重试且重放不重复。',
  tuple(test.rsplit('.',1)[1] for test in SPIN_COOLDOWN_TESTS)),
 (('show.toggle',),'实际原121150开始和0x400 FINISH关闭，Store失败保持开关状态。',
  (D+'test_show_original_start_and_finish_toggle_store_failure_atomic',)),
 (('hot.tick','hot.cost'),'清心悬玉为群体持续治疗：对自身及原行5000cm范围内真实队伍成员施加HOT并各自每秒回血，5香意只扣一次，不要求选中单个敌人/队友，缺失接收者不补发历史周期。',
  (T+'test_real_hot_ten_ticks_costs_five_once_and_stops',T+'test_real_hot_group_heals_self_and_teammate_each_tick',D+'test_solo_sushou_spring_hot_rain_restore_self_hp_with_client_sync',T+'test_missing_periodic_receiver_never_collects_backlog')),
 (('rain.cost','rain.spring',),'实际6次半秒治疗各扣2香意并累计最高3层春光。',
   (T+'test_real_rain_six_costs_and_three_spring_stacks',)),
 (('rain.refresh',),'真实沐雨目标原有清心悬玉在首次刷新后保持原回执与来源，10秒绝对期限刷新；只刷新当前目标，重复轮询及Store失败重试不重复、不回溯历史周期。',
   tuple(RAIN_REFRESH_TESTS)),
 (('stance.toggle','stance.restore','recover.convert'),'实际治疗姿态每秒回1香意；有限回复引导每秒扣10内息换10香意，实际轻功中断后停止。',
  (D+'test_real_healing_stance_restores_one_and_recovery_converts_ten_each_tick',)),
 (('song.party',),'真实队友外攻外防1%租约，30分钟到期；离队保留已送达增益，施放时范围外或5秒后不补领。',
  (T+'test_real_song_applies_peer_attack_defense_and_persists_after_received_and_leave',T+'test_song_survives_bounded_cast_history_until_real_expiry',T+'test_song_does_not_grant_to_peer_that_was_outside_at_cast_or_receive_old_after_five_seconds')),
 (('rush.distance','rush.launch','rush.second'),'真实地面路径战斗10m/治疗15m、未格挡NPC击飞；第二次压制且不重开CD、不再次前冲；六秒期限仅规则覆盖。',
   (D+'test_actual_rush_ten_fifteen_meters_and_combat_second_press',)),
 (('rush.gate',),'实际战斗突进在未选素手武曲时付款前拒绝、不产生路径或资源变化；已选武曲的真实路径与命中由同组其它效果覆盖。',
   (D+'test_actual_rush_without_sushou_wuqu_is_rejected_before_payment',D+'test_actual_rush_ten_fifteen_meters_and_combat_second_press')),
 (('passive.lock','passive.longzhu'),'实际NPC来袭触发香意+10和90-25=65秒锁。',
   (D+'test_actual_junxu_trigger_restores_ten_and_locks_for_sixty_five_seconds',)),
 (('passive.threshold',),'实际来袭跌至20%阈值内免伤、返10香意并按授权敌对关系击飞；受方Store失败不安装、范围外/高阈值/已结束对局不控制、原霸体可抵抗。',
   (D+'test_actual_junxu_trigger_restores_ten_and_locks_for_sixty_five_seconds',*THRESHOLD_TESTS)),
 (('xp.damage',),'实际杀意只扣500，保留八个原正伤阶段及第七段1400cm可达中心。',
  (D+'test_xp_costs_five_hundred_once_and_runs_all_original_positive_stages',)),
 (('knack.46104','knack.47204'),'实际芳华瞬内重复免CD且结束绝对时刻+12秒；盾破军42秒。',
  (D+'test_actual_cooldown_reductions_and_shun_twelve_second_end',)),
 (('knack.46702',),'实际春风武曲Store成功安装有限霸体lease，失败不装、轻功中断撤销；真人控制免疫未专项验收。',
  (D+'test_spring_wuqu_commits_superarmor_and_actual_roll_revokes_only_it',)),
 (('knack.46703',),'实际春风七杀同步移速600并在到期恢复Roles基准500。',
  (D+'test_actual_roles_speed_packets_burst_and_spring_qisha_restore_original_baseline',)),
 (('knack.46302',),'真实同批玩家接触且仅包含一个玩家时由受方提交击飞；NPC不计、未命中/免疫/零伤仍按真实命中集合处理，两个玩家不击飞；Store失败保留接触与RNG，原根1600cm与中心350cm分别保留。',
   tuple(JUEMING_WUQU_TESTS)),
 (('knack.46704',),'实际素手武曲无香意、不回血、调息15秒，原行为125160生效；0.8秒反制免伤并自动伤害原攻击NPC，成功后清除本次公共调息、1秒霸体并记录10秒窗口；战斗10m突进可立即输入。',
   (D+'test_sushou_wuqu_actual_counter_blocks_and_damages_attacker',
    D+'test_sushou_wuqu_current_contract_no_cost_no_heal_original_visual_counter_armor_and_gcd',
    D+'test_actual_rush_ten_fifteen_meters_and_combat_second_press')),
 (('knack.46902',),'实际香痕武曲在真实NPC目标装禁轻功/资源回复0.5状态，读取真实target-condition消费者；跨连接玩家消费未验。',
   (D+'test_actual_mark_wuqu_installs_current_target_qinggong_and_recovery_restrictions',)),
 (('knack.46904',),'破军香意痕真实1/2/6/8目标时全部三个原正伤阶段倍率1.0/1.1/1.5/1.5，目标不丢，伞舞旋调息仍最多减6秒；每额外目标+10%、封顶+50%为LOCAL。',
   ('MarkCooldownTests.test_actual_mark_pojun_all_original_phases_use_real_target_count_and_keep_cd',
    'MarkCooldownTests.test_actual_mark_extra_target_cooldown_is_once_per_cast_with_six_second_cap')),
 (('knack.47104',),'强化香痕真实报价会心+35%；真实双连接队伍中伤害范围矩形内每名存活队友按LOCAL10%最大气血治疗，仅一名队友时+50%，范围外不收并仍保留在范围内单队友加成；接收者Store失败不安装。',
   (D+'test_empowered_mark_actual_unblockable_single_npc_double_and_pojun_crit',
    D+'test_empowered_mark_failed_store_keeps_channel_hp_rng_and_retries_once',
    D+'test_public_empowered_mark_two_targets_never_get_single_npc_double',
    T+'test_real_empowered_mark_pojun_single_ally_uses_local_fifty_percent_bonus',
    T+'test_real_empowered_mark_pojun_outside_teammate_does_not_receive_or_remove_bonus',
    T+'test_real_empowered_mark_pojun_two_in_range_teammates_each_receive_base_heal',
    T+'test_real_empowered_mark_pojun_receiver_store_failure_retries_once')),
 (('knack.47202','knack.47203'),'实际盾武曲发5层剑香，真实疾风报价1.23；七杀NPC疾风报价2。',
  (D+'test_actual_wall_wuqu_five_layers_and_qisha_gust_double',)),
)
PARTIAL_GROUPS=(
 (('knack.46103','knack.46903'),'芳华/香意痕七杀已按物理长提示实现非玩家×3/×1.3并删除无依据增距；新增专项尚未执行，历史增距测试不能作为当前证据。',()),
 (('knack.46303',),'物理12104301长提示要求仅确认非玩家伤害×1.5，玩家保持原倍率，原调息6秒；当前专项测试尚待重新执行，旧4秒调息证据不适用。',()),
 (('spring.channel',),'真实引导及轻功取消已有覆盖；持续春风群疗包含施法者自身与真实队伍成员，击飞/击倒/压制中断全分支未独立覆盖。',
  (D+'test_original_roll_acceptance_cancels_channel_and_old_default',T+'test_real_spring_empower_qisha_adds_fourteen_hundred_and_stops_channel',D+'test_solo_sushou_spring_hot_rain_restore_self_hp_with_client_sync','TeamEffectTests.test_tianxiang_actual_spring_party_tick_heals_self_with_or_without_membership')),
 (('retreat.cleanse',),'实际后退与伞锚已验；受压制/击飞玩家自身付费解控入口及客户端动作未独立覆盖。',
  (B+'test_retreat_first_origin_damage_then_real_lease_native_return_child_is_utility_only',)),
 (('basic.area',),'真实寒林/疾风伤害及剑香回调已验；普通寒林三式原范围逐目标比较未独立覆盖。',
  (D+'test_actual_wall_three_gust_inputs_consume_only_three',L+'test_actual_entry_original_attack_cost_hook_consumes_one_not_wholebuff',)),
 (('mark.channel',),'三个原正伤阶段及轻功取消已验；玩家击飞/击倒/压制打断全链未专项覆盖。',
  ('MarkChannelTests.test_all_four_forms_original3_positive_phases_no_extra_tick_damage',D+'test_original_roll_acceptance_cancels_channel_and_old_default',)),
 (('rain.channel',),'实际沐雨移动中断后不再治疗或扣费；服务端允许单人选中自身施放；控制中断的全部分支未独立覆盖。',
  (T+'test_real_rain_motion_stops_costs_and_heal',D+'test_solo_sushou_spring_hot_rain_restore_self_hp_with_client_sync')),
 (('jianxiang.consume',),'八种精确callback及层消费/+23% helper已验；真实琴心入口消费一层，不能扩称八种入口全验。',
  (L+'test_all_eight_real_callback_pairs_and_flags',L+'test_actual_entry_original_attack_cost_hook_consumes_one_not_wholebuff',)),
)
ENTRY_EVIDENCE={feature:(scope,names)for features,scope,names in ENTRY_GROUPS for feature in features}
PARTIAL_EVIDENCE={feature:(scope,names)for features,scope,names in PARTIAL_GROUPS for feature in features}

def validate_evidence(contract,run):
 if contract['career']!=7 or contract['root_count']!=22 or contract['knack_count']!=18:
  raise ValueError('天香合同须完整覆盖22根18诀要')
 if(not run['successful']or run['failures']or run['errors']or run['skipped']or run['changed_during_run']
  or run['source_sha256_before']!=run['source_sha256_after']):
  raise ValueError('天香历史回归须成功且运行期间源码稳定')
 recorded=set(run['tests'])
 if len(recorded)!=run['testsRun']or len(recorded)!=run['unique_tests']or len(recorded)!=len(run['tests']):
  raise ValueError('天香历史测试ID须完整唯一')
 if not contract['verification']['successful']or contract['verification']['testsRun']!=run['testsRun']:
  raise ValueError('天香合同与历史回归记录不一致')
 if 'incremental_verification'in contract:
  incremental=contract['incremental_verification']
  if not incremental['successful']or incremental['testsRun']!=len(CURTAIN_INCREMENTAL)or not incremental['command'].endswith('static.skill_semantics.test_player_combat_tianxiang_curtain'):
   raise ValueError('玉帘四项独立增量记录不完整，不能混入352项历史回归')
  recorded.update(CURTAIN_INCREMENTAL)
 current_spin_cd_incremental_evidence()
 recorded.update(SPIN_COOLDOWN_TESTS)
 current_blood_mark_cd_incremental_evidence()
 recorded.update(BLOOD_MARK_COOLDOWN_TESTS)
 current_qin_air_incremental_evidence()
 recorded.update(QIN_AIR_TESTS)
 current_sushou_spring_incremental_evidence()
 recorded.update(SUSHOU_SPRING_TESTS)
 current_spin_count_incremental_evidence()
 recorded.update(SPIN_COUNT_TESTS)
 linked={test for row in(*contract['roots'],*contract['knack_options'])for test in row['executed_tests']}
 if not linked<=recorded:raise ValueError('合同包含历史回归未执行的测试: '+repr(sorted(linked-recorded)))
 if {r['root']for r in contract['roots']}!={r for _,r,_,_ in t.FEATURES}:
  raise ValueError('合同根技能与当前效果目录不一致')
 features={f for f,_,_,_ in t.FEATURES}
 if set(ENTRY_EVIDENCE)&set(PARTIAL_EVIDENCE)or set(ENTRY_EVIDENCE)|set(PARTIAL_EVIDENCE)!=features:
  raise ValueError('每项天香效果必须且只能归入实际入口或部分证据')
 return recorded

def linked_tests(names,recorded):
 out=[]
 for name in names:
  found=[test for test in recorded if test==name or test.endswith('.'+name)]
  if len(found)!=1:raise ValueError('须有唯一已执行的天香测试: '+name)
  test=found[0];module,cls,method=test.rsplit('.',2)
  if module!='static.skill_semantics.test_tianxiang_mechanics':
   tree=ast.parse((ROOT/(module.replace('.','/')+'.py')).read_text('utf8'))
   classes=[n for n in tree.body if isinstance(n,ast.ClassDef)and n.name==cls]
   if len(classes)!=1 or not any(isinstance(n,ast.FunctionDef)and n.name==method for n in classes[0].body):
    raise ValueError('已记录的真实测试当前已删除或改名: '+test)
  out.append(test)
 return sorted(set(out))

def validate_current_mark_hashes(observed):
 for path,digest in CURRENT_MARK_SOURCE_HASHES.items():
  if observed[path]!=digest:raise ValueError('强化香痕增量测试源码已变化，须重跑该专项测试: '+path)

def current_mark_incremental_evidence():
 return dict(test_id=CURRENT_MARK_TEST,tests_run=1,successful_when_run=True,
  command='python -m unittest '+CURRENT_MARK_TEST,
  source_sha256_after=dict(CURRENT_MARK_SOURCE_HASHES),**historical_source_state(CURRENT_MARK_SOURCE_HASHES),
  scope='独立专项测试：公共强化香痕按真实命中人数处理，并在Store失败后仅重试一次；仅关联empower.mark，不属于352项历史回归或4项玉帘增量记录。')

def validate_spin_cooldown_hashes(observed):
 for path,digest in SPIN_COOLDOWN_SOURCE_HASHES.items():
  if observed[path]!=digest:raise ValueError('香意痕减调息增量测试源码已变化，须重跑该专项测试: '+path)

def current_spin_cd_incremental_evidence():
 return dict(test_ids=list(SPIN_COOLDOWN_TESTS),tests_run=len(SPIN_COOLDOWN_TESTS),successful_when_run=True,
  command='python -B -m unittest '+' '.join(SPIN_COOLDOWN_TESTS)+' -v',
  source_sha256_after=dict(SPIN_COOLDOWN_SOURCE_HASHES),**historical_source_state(SPIN_COOLDOWN_SOURCE_HASHES),
  scope='独立真实Entry增量测试：每个额外实际命中目标减少1秒、最多6秒，失败Store不提交，重试与重放只结算一次；不属于352项历史回归或4项玉帘增量记录。')

def validate_blood_mark_cooldown_hashes(observed):
 for path,digest in BLOOD_MARK_COOLDOWN_SOURCE_HASHES.items():
  if observed[path]!=digest:raise ValueError('绝命伞减香意痕调息增量测试源码已变化，须重跑该专项测试: '+path)

def current_blood_mark_cd_incremental_evidence():
 return dict(test_ids=list(BLOOD_MARK_COOLDOWN_TESTS),tests_run=len(BLOOD_MARK_COOLDOWN_TESTS),successful_when_run=True,
  command='python -B -m unittest '+' '.join(BLOOD_MARK_COOLDOWN_TESTS)+' -v',
  source_sha256_before=dict(BLOOD_MARK_COOLDOWN_SOURCE_HASHES),source_sha256_after=dict(BLOOD_MARK_COOLDOWN_SOURCE_HASHES),changed_during_run=[],
  **historical_source_state(BLOOD_MARK_COOLDOWN_SOURCE_HASHES),
  scope='独立绝命伞真实Entry增量测试：命中减香意痕调息1秒、未命中不减、失败Store不提交、重试及重放只结算一次；不使用反向香意痕减伞舞旋用例，也不属于352项历史回归或4项玉帘增量记录。')

def validate_qin_air_hashes(observed):
 for path,digest in QIN_AIR_SOURCE_HASHES.items():
  if observed[path]!=digest:raise ValueError('琴心低空Entry增量测试源码已变化，须重跑该专项测试: '+path)

def current_qin_air_incremental_evidence():
 return dict(test_ids=list(QIN_AIR_TESTS),tests_run=len(QIN_AIR_TESTS),successful_when_run=True,
  command='E:\\Python315\\python.exe -B -m unittest static.skill_semantics.test_tianxiang_air_entry -v',
  source_sha256_before=dict(QIN_AIR_SOURCE_HASHES),source_sha256_after=dict(QIN_AIR_SOURCE_HASHES),changed_during_run=[],
  **historical_source_state(QIN_AIR_SOURCE_HASHES),
  scope='独立4项离线服务端Entry策略测试：职业7、根12107001在原生Air为真时，只有新鲜可信地形高度1至250cm（LOCAL边界）才准入并投影allow_low_airborne；首次缺少地形证明先等待，同flow重复请求不付款，证明到达后按原flow恢复，100/250cm实命中压制，251cm恢复后在付款前拒绝；无证明超时仅返回原失败包0x17d，不分派且不付款。直接Entry中0/251cm、缺少或未证实高度均在付款前拒绝，Air假/未知按普通入口处理而不加修饰量。覆盖拒绝前后Store/资源/CD/状态不变及已接受重放幂等。在线客户端输入、低空动作、动画和物理到达尚未验收；不属于352项历史回归或既有增量记录。')

def validate_sushou_spring_hashes(observed):
 for path,digest in SUSHOU_SPRING_SOURCE_HASHES.items():
  if observed[path]!=digest:raise ValueError('素手春光Entry增量测试源码已变化，须重跑该专项测试: '+path)

def current_sushou_spring_incremental_evidence():
 return dict(test_ids=list(SUSHOU_SPRING_TESTS),tests_run=len(SUSHOU_SPRING_TESTS),successful_when_run=True,
  command='E:\\Python315\\python.exe -B -m unittest static.skill_semantics.test_tianxiang_sushou_spring_entry -v',
  source_sha256_before=dict(SUSHOU_SPRING_SOURCE_HASHES),source_sha256_after=dict(SUSHOU_SPRING_SOURCE_HASHES),changed_during_run=[],
  **historical_source_state(SUSHOU_SPRING_SOURCE_HASHES),
  scope='独立3项离线真实Entry增量测试，仅关联sushou.spring/refund：真实沐雨吟六次治疗取得三层春光，素手消费全部三层，在LOCAL基础10%治疗上验证原文最高+170%及返30香意；源Store失败不安装春光消费、治疗或资源变化，同flow重试成功且重放不重复；远端增幅治疗在接收者Store成功后提交，接收者Store失败后可重试，重复poll/flow不重复治疗或返香。源端成功时即返香，接收者Store不是源端返香的提交条件。一/二层插值仍为LOCAL且未由这三项Entry专项覆盖；客户端输入、治疗表现和动画尚未验收。不属于352项历史回归或4项玉帘增量记录。')

def validate_spin_count_hashes(observed):
 for path,digest in SPIN_COUNT_SOURCE_HASHES.items():
  if observed[path]!=digest:raise ValueError('伞舞旋命中人数增伤增量测试源码已变化，须重跑该专项测试: '+path)

def current_spin_count_incremental_evidence():
 return dict(test_ids=list(SPIN_COUNT_TESTS),tests_run=len(SPIN_COUNT_TESTS),successful_when_run=True,
  command='E:\\Python315\\python.exe -B -m unittest static.skill_semantics.test_tianxiang_spin_count_entry static.skill_semantics.test_career_bound_selectors.BoundSelectorTests.test_spin_phase_store_failure_keeps_anchor_uncommitted_and_retries_original_raw_once -v',
  source_sha256_before=dict(SPIN_COUNT_SOURCE_HASHES),source_sha256_after=dict(SPIN_COUNT_SOURCE_HASHES),changed_during_run=[],
  **historical_source_state(SPIN_COUNT_SOURCE_HASHES),
  scope='独立离线真实Entry证据，仅关联spin.more。新测试覆盖首段原始目标1/2/6/8个时实际倍率1.0/1.1/1.5/1.5且目标不丢，漏击及超出原范围目标不增加实际命中计数；每额外实际命中目标+10%、总增幅封顶50%明确为LOCAL数值规则。另引用已有通用伞舞旋首段Store失败测试，覆盖同一原始请求重试、伞锚仅在Store成功后提交及重放不重复；该用例不是专门的多人倍率失败测试。客户端伤害表现尚未验收；不属于352项历史回归或现有增量记录。')

def build(contract_path=None,regression_path=None):
 contract_path=CONTRACT if contract_path is None else contract_path
 regression_path=REGRESSION if regression_path is None else regression_path
 inv=json.loads((ROOT/'static/skill_semantics/career_contract_inventory.json').read_text('utf8'))
 c=next(x for x in inv['careers']if x['career_id']==7)
 contract=json.loads((ROOT/contract_path).read_text('utf8'));run=json.loads((ROOT/regression_path).read_text('utf8'))
 recorded=validate_evidence(contract,run);roots={r['root']:r for r in contract['roots']}
 descriptions=load_knack_descriptions()
 source_state=historical_source_state(run['source_sha256_after'])
 current_contract=bool(contract.get('executed_tests'))and source_state['current_source_verified']
 if current_contract:
  if not set(contract['executed_tests'])<=set(run['tests']):raise ValueError('当前天香合同测试必须包含在回归记录内')
  if contract['verification']['source_sha256_after']!=run['source_sha256_after']:
   raise ValueError('当前天香合同与回归源码指纹不一致')
  if not set(CURRENT_DESCRIPTION_SOURCE_PATHS)<=(set(run['source_sha256_after'])):
   raise ValueError('当前天香回归缺少长提示或当前消费者源码指纹')
 paths=['native_tianxiang_mechanics.py','native_career_mechanic_state.py','native_skill_buff_layers.py',
  'native_entry_skills.py','native_entry_buff_drivers.py','native_named_resources.py',
  'native_player_combat_tianxiang_curtain.py','native_dungeon_packets.py',
  'static/combat/named_resource_wire_evidence.json',
  'static/skill_semantics/test_player_combat_tianxiang_curtain.py',
  'static/skill_semantics/career_contract_inventory.json','static/knack/catalog.json',
  'static/combat/5aa04bf06ca9409c98864b9e1849ac20_entry_buff_conditions.json',
  'static/skill_semantics/test_tianxiang_mechanics.py',CONTRACT,REGRESSION,
  'static/skill_semantics/build_tianxiang_feature_matrix.py','static/skill_semantics/test_tianxiang_feature_matrix.py',
  'native_tianxiang_current_source.py','native_tianxiang_team_source.py','native_tianxiang_layer_owner.py',
  'native_career_cast_bridge.py','native_career_tianxiang_mark_channel.py','native_career_tianxiang_explosions.py',
  'native_career_umbrella_source.py','static/skill_semantics/test_tianxiang_current_description.py',
  'static/skill_semantics/test_tianxiang_team_source.py','static/skill_semantics/test_tianxiang_layer_owner.py',
  'native_skill_cooldowns.py','static/skill_semantics/test_tianxiang_mark_cooldown.py',KNACK_DESCRIPTIONS,
  'static/knack/deco_groups.json',contract_path,regression_path]
 paths.extend(QIN_AIR_SOURCE_HASHES)
 paths.extend(SUSHOU_SPRING_SOURCE_HASHES)
 paths.extend(SPIN_COUNT_SOURCE_HASHES)
 paths=sorted(set(paths)|{p for p in run['source_sha256_after']if p!='static/skill_semantics/tianxiang_full_feature_matrix.json'})
 sources={p:dict(bytes=len((ROOT/p).read_bytes()),sha256=hashlib.sha256((ROOT/p).read_bytes()).hexdigest())for p in paths}
 fs=t.feature_matrix()
 current_mark=current_mark_incremental_evidence()
 spin_cooldown=current_spin_cd_incremental_evidence()
 blood_mark_cooldown=current_blood_mark_cd_incremental_evidence()
 qin_air=current_qin_air_incremental_evidence()
 sushou_spring=current_sushou_spring_incremental_evidence()
 spin_count=current_spin_count_incremental_evidence()
 incremental_features={'qin.control':qin_air,'sushou.spring':sushou_spring,'sushou.refund':sushou_spring,'spin.more':spin_count}
 for row in fs:
  name=row['feature'];root=roots[row['root']]
  rules=linked_tests(('TianxiangTests.test_feature_'+name.replace('.','_'),),recorded)if row['owner']=='new'else[]
  complete=name in ENTRY_EVIDENCE;scope,names=(ENTRY_EVIDENCE if complete else PARTIAL_EVIDENCE)[name]
  if name.startswith('knack.')and int(name.split('.')[1])in DESCRIPTION_REPAIRS:
   complete=False;scope=DESCRIPTION_REPAIRS[int(name.split('.')[1])]
  if name=='knack.46303'and current_contract and {BLOOD_QISHA_ENTRY_TEST,*BLOOD_QISHA_RULE_TESTS}<=set(run['tests']):
   complete=True;scope=BLOOD_QISHA_SCOPE;names=(BLOOD_QISHA_ENTRY_TEST,)
  knack=int(name.split('.')[1])if name.startswith('knack.')else None
  if knack in QISHA_DAMAGE_SCOPES:
   required=[*QISHA_DAMAGE_RULE_TESTS,*QISHA_DAMAGE_ENTRY_TESTS[knack]]
   row['required_current_test_ids']=required
   if current_contract and set(required)<=set(run['tests']):
    complete=True;scope=QISHA_DAMAGE_SCOPES[knack];names=QISHA_DAMAGE_ENTRY_TESTS[knack]
  tests=linked_tests(names,recorded)
  if name=='knack.46303':row['required_current_test_ids']=[BLOOD_QISHA_ENTRY_TEST,*BLOOD_QISHA_RULE_TESTS]
  if name=='empower.mark':tests=sorted((*tests,CURRENT_MARK_TEST))
  if name=='mark.spin_cd':tests=sorted(set((*tests,*SPIN_COOLDOWN_TESTS)))
  if name=='qin.control':tests=sorted(set((*tests,*QIN_AIR_TESTS)))
  if name=='spin.more':tests=sorted(set((*tests,*SPIN_COUNT_TESTS)))
  row.update(status='offline_entry_path_verified'if complete else'partial_offline_evidence',
   runtime_verified=complete,current_source_verified=False,client_validated=False,
   evidence_status='recorded_actual_owner_assertions_requires_current_source_revalidation'if complete else
    'partial_or_rule_assertions_requires_actual_entry_coverage',
   test=rules[0]if rules else'现有owner；参见明确限定的production_tests及related_tests',
   rule_tests=rules,production_tests=tests if complete else[],related_tests=[]if complete else tests,
   verified_scope=scope if complete else'完整效果尚无实际入口验收',
   partial_evidence_scope=None if complete else scope,
   contract_root_reference=contract_path+'#roots[root='+str(row['root'])+']',
    contract_result=BLOOD_RESULT if row['root']==t.BLOOD else QISHA_ROOT_RESULTS.get(row['root'],root['result']),test_evidence={test:(SPIN_COUNT_EVIDENCE if test in SPIN_COUNT_TESTS else SUSHOU_SPRING_EVIDENCE if test in SUSHOU_SPRING_TESTS else QIN_AIR_EVIDENCE if test in QIN_AIR_TESTS else BLOOD_MARK_COOLDOWN_EVIDENCE if test in BLOOD_MARK_COOLDOWN_TESTS else SPIN_COOLDOWN_EVIDENCE if test in SPIN_COOLDOWN_TESTS else CONTRACT+'#incremental_verification'if test in CURTAIN_INCREMENTAL else REGRESSION if test in run['tests']else CURRENT_MARK_EVIDENCE)for test in(*rules,*tests)},
   remaining_boundaries=[*root['boundaries'],
    '只记录离线临时Store/真实Entry或socketpair证据；客户端输入、动画和物理到达尚未验收。',
    '未恢复原服系数使用已标注LOCAL规则，不能作为原服参数恢复声明。'])
  if name in incremental_features and incremental_features[name]['current_source_verified']:
   row.update(current_source_verified=True,evidence_status='current_hash_gated_incremental_actual_entry_verified')
  if current_contract and complete and set((*rules,*tests))<=set(run['tests']):
   row.update(current_source_verified=True,evidence_status='current_full_regression_actual_entry_verified',
    test_evidence={test:regression_path for test in(*rules,*tests)})
  if name=='qin.control':
    row['remaining_boundaries']=[QIN_AIR_REMAINING_BOUNDARY if boundary in QIN_AIR_PREVIOUS_BOUNDARIES else boundary for boundary in row['remaining_boundaries']]
  if name in('sushou.spring','sushou.refund'):
   row['remaining_boundaries'].append(SUSHOU_SPRING_REMAINING_BOUNDARY)
  if name=='spin.more':
   row['remaining_boundaries'].append(SPIN_COUNT_REMAINING_BOUNDARY)
  row['remaining_boundaries'].append('真人敌对入口仅玉帘专项有证据；该条不扩称其它PvP攻击、控制或自控已验。')
  if not complete:row['remaining_boundaries'].append(scope)
 actual_rules={test for row in fs for test in row['rule_tests']}
 expected_rules={test for test in recorded if test.startswith('static.skill_semantics.test_tianxiang_mechanics.TianxiangTests.test_feature_')}
 if actual_rules!=expected_rules or len(actual_rules)!=70:raise ValueError('70项纯规则必须准确链接，不可冒充真实入口')
 current_roots=[]
 for x in c['skills']:
  root={k:x[k]for k in('root_skill_id','name','symbol','description_original','description_source','is_runtime_learned_root')}
  evidence=roots[x['root_skill_id']]
  if root['description_original']!=evidence['original_description']:raise ValueError('当前根原文与合同不符: '+str(x['root_skill_id']))
  root.update(result=evidence['result'],contract_tests=evidence['executed_tests'],remaining_boundaries=evidence['boundaries'],
   client_validated=False,evidence_status='per_feature_scope_and_boundaries_authoritative')
  if x['root_skill_id']==t.BLOOD:root.update(result=BLOOD_RESULT,historical_contract_result=evidence['result'])
  if x['root_skill_id']in QISHA_ROOT_RESULTS:root.update(result=QISHA_ROOT_RESULTS[x['root_skill_id']],historical_contract_result=evidence['result'])
  if x['root_skill_id']==t.QIN:
    root['remaining_boundaries']=[QIN_AIR_REMAINING_BOUNDARY if boundary in QIN_AIR_PREVIOUS_BOUNDARIES else boundary for boundary in root['remaining_boundaries']]
  if x['root_skill_id']==t.SUSHOU:
   root['remaining_boundaries']=[*root['remaining_boundaries'],SUSHOU_SPRING_REMAINING_BOUNDARY]
  if x['root_skill_id']==t.SPIN:root['remaining_boundaries']=[*root['remaining_boundaries'],SPIN_COUNT_REMAINING_BOUNDARY]
  current_roots.append(root)
 current_forms=[];forms={r['knack_id']:r for r in contract['knack_options']}
 for x in c['all_knack_options']:
  row=dict(x);evidence=forms[x['knack_id']];feature=next(f for f in fs if f['feature']=='knack.'+str(x['knack_id']))
  row.update(knack_description(x,descriptions))
  if evidence['original_description']not in(row['description_original'],row['short_description_original']):
   raise ValueError('天香合同诀要原文与物理长提示或旧短文均不符: '+str(x['knack_id']))
  row.update(result=evidence['result'],status=feature['status'],runtime_verified=feature['runtime_verified'],
   current_source_verified=feature['current_source_verified'],client_validated=False,production_tests=feature['production_tests'],
   rule_tests=feature['rule_tests'],related_tests=feature['related_tests'],remaining_boundaries=feature['remaining_boundaries'])
  if x['knack_id']==46303:row['result']=feature['verified_scope']if feature['runtime_verified']else feature['partial_evidence_scope']
  if x['knack_id']in QISHA_DAMAGE_RESULTS:
   row.update(result=QISHA_DAMAGE_RESULTS[x['knack_id']],historical_contract_result=evidence['result'],
    implementation_status='implemented_pending_current_regression'if not feature['current_source_verified']else'current_regression_verified',
    required_current_test_ids=feature['required_current_test_ids'])
  current_forms.append(row)
 changed=source_state['source_changes_since_run']
 incremental=contract.get('incremental_verification')
 incremental_changed=historical_source_state(incremental['source_sha256_after'])['source_changes_since_run']if incremental else[]
 related={test for row in fs for field in('rule_tests','production_tests','related_tests')for test in row[field]}
 return dict(schema='tianxiang-full-description-feature-matrix-v1',career=7,name=c['name'],
  status='partial_offline_description_verified_with_open_boundaries',root_count=len(c['skills']),active_root_count=21,
  passive_root=t.PASSIVE,current_form_count=len(c['all_knack_options']),feature_count=len(fs),
  new_feature_count=sum(x['owner']=='new'for x in fs),new_pure_feature_count=sum(x['owner']=='new'and not x['runtime_verified']for x in fs),
  runtime_verified_feature_count=sum(x['runtime_verified']for x in fs),partial_feature_count=sum(not x['runtime_verified']for x in fs),
  current_source_verified=current_contract,client_validated=False,goal_complete=False,no_game_operations=True,no_real_store=True,
  roots=current_roots,forms=current_forms,features=fs,sources=sources,
   description_repairs_required={str(knack):scope for knack,scope in DESCRIPTION_REPAIRS.items()},
    description_implemented_requires_revalidation={str(knack):scope for knack,scope in QISHA_DAMAGE_SCOPES.items()},
  contract_reference=dict(path=contract_path,sha256=sources[contract_path]['sha256'],schema=contract['schema']),
  recorded_evidence=dict(path=regression_path,sha256=sources[regression_path]['sha256'],started_at=run['started_at'],
   tests=run['testsRun'],unique_tests=run['unique_tests'],successful_when_run=run['successful'],
   source_stable_when_run=not run['changed_during_run'],source_changes_since_run=changed,
   linked_test_count=len(related&set(run['tests'])),unlinked_historical_test_count=len(set(run['tests'])-related),
   scope='当前完整选择集已执行且源码未变化；描述缺口仍逐项保留。'if current_contract else'仅链接历史回归；生成器不执行战斗测试，当前源码已变化，不能当作本次全量或新验收。'),
  incremental_evidence=dict(path=contract_path+'#incremental_verification',date=incremental['date'],
   tests=incremental['testsRun'],successful_when_run=incremental['successful'],command=incremental['command'],
   test_ids=list(CURTAIN_INCREMENTAL),source_changes_since_run=incremental_changed,
   scope='独立4项玉帘socketpair证据，不属于352项历史回归；当前6项模块新增项不能倒填这份旧记录。')if incremental else None,
  current_incremental_evidence=current_mark,spin_cd_incremental_evidence=spin_cooldown,
  blood_mark_cd_incremental_evidence=blood_mark_cooldown,
  qin_air_incremental_evidence=qin_air,
  sushou_spring_incremental_evidence=sushou_spring,
  spin_count_incremental_evidence=spin_count,
   unrecorded_current_tests=sorted({test for test in(BLOOD_QISHA_ENTRY_TEST,*BLOOD_QISHA_RULE_TESTS,*QISHA_DAMAGE_RULE_TESTS,
    *(test for names in QISHA_DAMAGE_ENTRY_TESTS.values()for test in names))if test not in run['tests']}),
  local_policy=t.POLICY_VALUES|dict(curtain_named_resource='LOCAL maximum basis and ceiling rounding;career 2 Rage/霸气,7 XiangQi/香意,6 Zen/禅意,10 Dragon Mang/龙芒;native powers[9];drain only after movement-lock installation',
   qin_low_airborne_max_height_cm=QIN_LOW_AIRBORNE_BOUNDARY_CM,
   empower_client_ready='original Buff121061 Category17 only in real SPRING/CURTAIN/MARK/RAIN channel or settled SPIN hit window;removed at close/consumption;server five-source admission unchanged',
   longxin_teji_visual='original61201 mBuffsArray121401 client visual for equipped heart26201;LOCAL3000ms SPIN/4000ms WALL;no server stat;client playback unverified',
   healing_self_inclusion='SUSHOU self+lowest party;SPRING self+real party every tick;HOT self+real party within original selector.range5000cm;RAIN single self/party target;percentages LOCAL'),
  actions=['heal_target','revive_target','interrupt_channel','revoke_effect_lease','delegate','resource_owner_claim',
   'stance','debuff','entry_branch','movement','followup_damage','control',
   'team_aura','presentation_stance','stat_lease','periodic_area_damage',
   'attack_shape','counter_attack','control_area','cooldown','cooldown_set','revoke_owned_effects',
   'superarmor_request','reduce_public_cooldown','client_visual_buff'],
   modifiers=['allow_while_suppressed','allow_while_launched','reading_time_ms',
   'allow_low_airborne','damage_multiplier','force_crit','unblockable','crit_add',
   'immune_control','incoming_damage_multiplier','replace_builtin_heal'],
  description_literals=dict(sushou_cost=20,sushou_spring_heal_add_cap_percent=170,
   sushou_spring_xiang_refund_cap=30,jianxiang_base_uses=2,jianxiang_base_seconds=12,jianxiang_damage_add_percent=23,
   curtain_player_defense_down_percent=5,curtain_bind_seconds=5,curtain_control_success_named_resource_down_percent=20,
   empower_mark_team_attack_percent=5,empower_mark_team_seconds=40,empower_rain_xiang_cost=30,
   wall_seconds=4,gust_uses=3,gust_window_seconds=15,return_seconds=10,return_wall_seconds=1.5,
   fanghua_longzhu_speed_percent=50,fanghua_longzhu_seconds=3,hot_seconds=10,hot_cost=5,
   rain_seconds=3,rain_cost=2,rain_tick_seconds=.5,rain_spring_cap=3,song_percent=1,song_seconds=1800,
   rush_combat_cm=1000,rush_heal_cm=1500,rush_followup_seconds=6,passive_hp_threshold_percent=20,
   passive_longzhu_xiang=10,passive_longzhu_cooldown_reduction_seconds=25,
   shun_ending_cd_ms=12000,blood_qisha_nonplayer_damage_multiplier=1.5,blood_qisha_cd_reduction_ms=0,blood_base_cd_ms=6000,blood_mark_cd_reduction_ms=1000,mark_cd_reduction_cap_ms=6000,
   burst_qisha_nonplayer_damage_multiplier=3,mark_qisha_nonplayer_damage_multiplier=1.3,qisha_range_add_cm=0,
   mark_longzhu_dingli_cap=36,empower_wuqu_bind_add_seconds=1,empower_qisha_heal_flat=1400,
   empower_pojun_crit_add=.35,empower_pojun_heal_max_hp_percent=10,empower_pojun_single_ally_multiplier=1.5,
   blood_pojun_extra_target_add=.1,blood_pojun_extra_target_cap=.5,
   mark_pojun_extra_target_add=.1,mark_pojun_extra_target_cap=.5,
   qi_disorder_movement_speed_percent=-30,sushou_counter_ready_seconds=10,sushou_counter_armor_seconds=1,
   sushou_wuqu_cost=0,sushou_wuqu_cooldown_ms=15000,
   wall_wuqu_layers=5,wall_pojun_cd_reduction_ms=3000),
  exact_existing_evidence=[
   '121180 PersistFunc ModifyProperty XiangqiRestore Add1; cadence not captured,LOCAL1s.',
   '12102001 original CostExtra MulUponUplimit XiangQi0.3; current adapter does not add another spring fee.',
   '12117001 original>=2Percent resource gate,description2points/0.5s. Retain gate and charge description2 only once per actual tick.',
   '12119001 original Mana>=60 gate; current adapter retains this gate and LOCAL10Mana->10XiangQi per second,4seconds.',
   'native_skill_buff_layers binds125105 exactly through eight attack-pair callbacks;definition/producer/layer native update wire not captured.',
   'Old121060/121062/121063 BuffSkillOut->12106101/12106301/12106401 raw original child healing prefixes retained. Their3-step offline driver does not establish current five-channel empower contract.',
   'Original121060/121061/121062/121063 are the only four Category17 Buff rows in the bound extra-category overlay.121061 is the sole one without a skill-out CastSkill callback and is used only as the client readiness marker.',
   'Original EquipTeJiBehaviorDecoTable61201 (equipped heart26201, SPIN+WALL) declares mBuffsArray121401 and mBuffDecoBehaviorsArray12140101; no captured server Buff definition or duration exists,so LOCAL3s/4s client visual lease is explicit.'],
  sole_owner_delegation=[
   'Jianxiang125105: native_skill_buff_layers quote/materialize, source/instance/wholecast serial andscope CAS; no module layer write, no Custom0 exchange.',
   'Root original costs/MP/XP500, original combo/attack coefficient and all Shenbing ledgers stay with original owners.',
   'Only actual accepted attack pairs emit layer consume delegate; caster hit count/ticks do not create extra layer spending.'],
  target_contract=dict(party='party_authorized=True, trusted_party rows actor/hp/scope/alive/is_party/generation/distance_cm. Missing proof excluded.',
   team='Revive accepts team_authorized=True,trusted_team,is_team_member=True;can revive raid teammate outside five-person party. No group-heal across parties by default.',
   healing='heal_target expected_hp and target_generation;self uses owned currentHP. All recipient CAS,range,same scene andteam membership revalidate before one Store.',
   revive='only explicitly0HP+aliveFalse member;no deadself revive,unknown/living/outsider rejected.',
   hostile='Curtain requires targetalive+enemy+positive target_generation. At completion revalidate same actor+generation. Its real-player owner drains native powers[9] only after movement-lock installation and only for career 2 Rage/霸气,7 XiangQi/香意,6 Zen/禅意,10 Dragon Mang/龙芒. Maximum basis and ceiling rounding are explicit LOCAL rules; socket regression covers all four careers plus an unlisted Zhenwu target.'),
  implemented_scoped_owners=[
   'Real-player Curtain target drain is wired in native_player_combat_tianxiang_curtain.py after successful bind installation; it updates the session-owned effect handler and emits the native DA3 absolute-power packet. It does not write powers[9] into PurchaseStore, whose persisted schema is limited to inventory HP/MP/XP4.',
   'Career whitelist is 2/7/6/10 for Rage/霸气, XiangQi/香意, Zen/禅意, and Dragon Mang/龙芒. LOCAL basis/rounding and online client behavior are not recovered from the original client.'],
  owner_contracts=[
   'Apply prepare/evaluate on detached state before cost/entry selection. Same root accepted cast receipt prevents alternate-event-label replay. Consume second10s return/6s rush or gust-use before Store only in detached proposal;install after success.',
   'Honor replace_builtin_heal=1: replace old generic heal and3-step treatment scheduling. Never apply original negative damage selfheal andnew proposal twice. Original heal quote may be supplied asoriginal_heal_amount;otherwise clearlyLOCALpercentage fallback.',
   'Replace old Entry121180 stance toggling unconditional5s driver/category17 with only actual current5-channel lease. Preserve original marker121180 andnative coefficients/material;do not enable arbitrary repeated EMPOWER outside channels.',
   'paid_costs[index] is trusted same-cast original authority receipt. Sushou20/HOT5/empoweredRAIN30 only charge remainder;Spring original30% remains sole owner. ActualRAIN0.5s cost2 transactional with heal/stack refresh.',
   'Native_skill_buff_layers quote is sole125105 materializer. Merge its quote after actual positive heal; reserve actual original cast serial/instance andcommit sameStore. Do not charge/bonus125105 from everyhit event or turn it into香意9.',
   'Owner must preserve real channel actor target/generation. Movement only cancelsRain,lightfoot cancels listed channels,confirmed launch/down/suppress cancels. Immune control proposal may prevent application first;do not send control_applied=True for blocked control.',
   'All periodic_area_damage replace existing schedule rather than run parallel old Entrychannel ticks. Validate scope/generation/terrain per scheduled action andcancel after channel end. Extra Blood explosions are explicitLOCAL2x additional original-coefficient strikes,no recursion/newfees.',
   'Team actions need exact trusted party radius;no party means no invented recipient. Aggregate multiple heal_target actions per target once with shared HP CAS,clamp total at maxHP,single Store commit.',
   'force_crit=1 overrides legacy0.8 cap. force empowered mark/unblockable only for exact stored empower_receipt,not arbitraryclientflag.',
   'Wall/Return/Gust/Shun require pre-CD legal branch checking. Spin blink neither requiresEMPOWER ready nor startsitsCD. AfterShun end setBURST12sCD once;recasts cannot refreshShun window.',
   'Passive incoming sees final post-mitigation damage;wall-blocked incoming must not burn passive lock. Preserve God incoming/othercareer effects,reset onlyour owned leases.'],
  gaps=[
   '当前生产已接天香专用Cast/phase/tick/incoming与队伍接收者owner；完整选择集回归与合同/矩阵证据按源码哈希绑定，客户端实际播放仍未验收。',
   '绝命伞·破军与香意痕·破军的按人数增伤采用明确LOCAL每额外目标+10%、封顶+50%，不冒称原服公式；香意痕·武曲移速-30%及意决·破军治疗基数10%最大气血为LOCAL；素手·武曲10秒独立反制技能原ID与客户端窗口未恢复；PvP受方控制链与客户端动画仍为开放边界。',
   SUSHOU_SPRING_REMAINING_BOUNDARY,
   '全部主动根的原行为0x15f检查、琴心三叠三输入阶段、原121150关闭0x400、125160/121112 event59+58及各多阶段包已由visual覆盖；客户端实际特效播放、独立Buff图标与天香意决根原行行为0仍保留边界。',
   'Control/blowaway/pull/teleport native animation/buff mappings unproved;serveractionintent is not model/animation proof.',
   'Original healing magnitudes/channel missing rates/reflect behavior/invulnerability duration/passive lockout/shun lifetime/aoe scaling unknown;approvedLOCALvalues areinpolicy,not originalserverparameters.',
   '125105 native layer wire/producer definition absent;layer helper remains preciseLOCALbinding not originaldefinition claim.',
   'Passive revival is only explicitREVIVE actionfortrustedparty;ordinaryheal cannotresurrect.',
   'Name驱散Debuff hasactualrush description;this module doesnotinvent dispelallbuffs fromdisplayname.',
   'Custom0/powers[9] is outside PurchaseStore inventory HP/MP persistence. The Curtain target owner keeps its resource update in the session effect handler and sends DA3; do not add a speculative Store schema or transaction. The max basis and ceiling are LOCAL, not recovered original-client semantics; online client behavior is unverified.'])

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--contract',default=CONTRACT)
 parser.add_argument('--regression',default=REGRESSION)
 parser.add_argument('--output',type=Path,default=ROOT/MATRIX)
 args=parser.parse_args();data=build(args.contract,args.regression);path=args.output
 path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf8')
 print(json.dumps({k:data[k]for k in('root_count','active_root_count','current_form_count','feature_count','new_pure_feature_count','status')},ensure_ascii=False))
