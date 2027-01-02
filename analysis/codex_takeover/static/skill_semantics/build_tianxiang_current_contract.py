"""原门派技能文字、实际消费者与已执行测试逐项绑定。"""
from pathlib import Path
import argparse,datetime,hashlib,io,json,sys,time,unittest
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT))
import native_tianxiang_mechanics as tx

from static.skill_semantics.verify_tianxiang_current import MODULES,FILES,ids
from static.skill_semantics.build_tianxiang_feature_matrix import(
 CURRENT_EXTRA_MODULES,CURRENT_DESCRIPTION_SOURCE_PATHS,BLOOD_QISHA_ENTRY_TEST,BLOOD_QISHA_RULE_TESTS,
 QISHA_DAMAGE_RULE_TESTS,QISHA_DAMAGE_ENTRY_TESTS,QISHA_DAMAGE_SCOPES,QISHA_DAMAGE_RESULTS,
 QIN_AIR_TESTS,QIN_AIR_REMAINING_BOUNDARY,SUSHOU_SPRING_TESTS,SPIN_COUNT_TESTS,
 DESCRIPTION_REPAIRS,load_knack_descriptions,knack_description)
inventory=json.loads((HERE/'career_contract_inventory.json').read_text('utf8'))
career=next(row for row in inventory['careers']if row['career_id']==7)
matrix=dict(roots=career['skills'],forms=career['all_knack_options'])
descriptions=load_knack_descriptions()
DEDICATED_SCHEMA='tianxiang-current-description-regression-v1'

def current_regression(source,modules,expected_tests,source_paths):
 unified=source['schema']=='all-school-current-description-unique-regression-v1'
 if unified:
  assert set(modules)<=set(source['modules']),('Missing regression modules',sorted(set(modules)-set(source['modules'])))
  assert all(source[key]for key in('successful','source_stable','selection_reports_stable','real_character_unchanged'))
  assert not source['changed_sources']and source['source_before']==source['source_after']
  actual=source['test_ids'];count=source['tests'];before=source['source_before'];after=source['source_after']
 else:
  assert source['schema']==DEDICATED_SCHEMA,('Unsupported regression schema',source['schema'])
  assert source['successful']and not source['changed_during_run']
  actual=source['tests'];count=source['testsRun'];before=source['source_sha256_before'];after=source['source_sha256_after']
  assert count==source['unique_tests']
 assert not source['failures']and not source['errors']and not source['skipped']
 assert count==len(actual)==len(set(actual)), 'Regression test IDs must be complete and unique'
 assert set(expected_tests)<=set(actual),('Missing current verifier tests',sorted(set(expected_tests)-set(actual)))
 assert before==after, 'Regression source hashes changed during the run'
 assert set(source_paths)<=set(after),('Missing verifier source hashes',sorted(set(source_paths)-set(after)))
 for path,digest in after.items():assert hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==digest,('Source changed',path)
 selected=sorted(set(expected_tests))
 if not unified:
  if set(actual)==set(selected):return source
  return source|dict(modules=modules,tests=selected,testsRun=len(selected),unique_tests=len(selected))
 return dict(command=source.get('command','actual shared regression;literal command not recorded'),modules=modules,
  testsRun=len(selected),unique_tests=len(selected),tests=selected,successful=True,failures=[],errors=[],skipped=[],seconds=source['seconds'],
  changed_during_run=source['changed_sources'],source_sha256_before=before,source_sha256_after=after)

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--regression',type=Path,default=HERE/'tianxiang_current_regression.json',help='Dedicated career or full shared regression JSON')
parser.add_argument('--output',type=Path,default=HERE/'tianxiang_current_description_contract.json',help='主线程指定新合同路径以保留旧证据')
parser.add_argument('--run-regression',action='store_true',help='串行执行完整去重选择集并记录运行前后源码，仅主线程显式调用')
args=parser.parse_args();run_path=args.regression.resolve()
modules=sorted(set('static.skill_semantics.'+name for name in MODULES if name!='test_tianxiang_feature_matrix')|set(CURRENT_EXTRA_MODULES))
FILES=sorted(set(FILES)|set(CURRENT_DESCRIPTION_SOURCE_PATHS)|{name.replace('.','/')+'.py'for name in modules})
names=modules
loader=unittest.TestLoader();suite=loader.loadTestsFromNames(names);assert not loader.errors,loader.errors
suite=loader.loadTestsFromNames(sorted(set(ids(suite))));assert not loader.errors,loader.errors
expected_tests=ids(suite);assert expected_tests and len(expected_tests)==len(set(expected_tests))
if args.run_regression:
 if run_path.exists()or run_path.with_suffix('.log').exists():parser.error('保留已有回归证据；请用--regression指定新的报告和日志路径')
 before={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()for path in FILES}
 started=datetime.datetime.now(datetime.timezone.utc).isoformat();timer=time.monotonic();stream=io.StringIO()
 result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
 after={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()for path in FILES}
 report=dict(schema=DEDICATED_SCHEMA,started_at=started,seconds=time.monotonic()-timer,
  command=[sys.executable,'-B',*sys.argv],modules=modules,
  testsRun=result.testsRun,unique_tests=len(expected_tests),tests=expected_tests,successful=result.wasSuccessful(),
  failures=[dict(test=test.id(),traceback=trace)for test,trace in result.failures],
  errors=[dict(test=test.id(),traceback=trace)for test,trace in result.errors],
  skipped=[dict(test=test.id(),reason=reason)for test,reason in result.skipped],
  changed_during_run=[path for path in FILES if before[path]!=after[path]],
  source_sha256_before=before,source_sha256_after=after,
  environment='serial actual production owners;temporary Stores/socketpairs;no live game or real character save')
 run_path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 run_path.with_suffix('.log').write_text(stream.getvalue(),encoding='utf8')
 if not result.wasSuccessful()or report['changed_during_run']or result.skipped:
  print(stream.getvalue());raise SystemExit(1)
run_bytes=run_path.read_bytes();source_run=json.loads(run_bytes)
run=current_regression(source_run,modules,expected_tests,FILES);unified=source_run['schema']=='all-school-current-description-unique-regression-v1'
assert run['successful']and not run['changed_during_run']
for path,digest in run['source_sha256_after'].items():assert hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==digest,('Source changed',path)
tests=set(run['tests'])
def match(*parts):
 result=[]
 for part in parts:
  found=sorted(t for t in tests if part in t);assert found,('No executed test',part);result.extend(found)
 return sorted(set(result))

spec={
 tx.SUSHOU:('真实自身及队内最低气血治疗，20香意一次；春光全部消耗、最高返30与治疗+170%；非治疗正回血后唯一125105层owner发2层12秒。远端实际Store成功回执后才发层。武曲形态无香意、不回血、15秒调息，反制成功清除本次公共调息、1秒霸体和10秒窗口记录。',
  ['test_real_sushou_lowest','test_remote_sushou_actual_positive_ack','test_actual_entry_sushou',
   'test_sushou_wuqu_current_contract',*SUSHOU_SPRING_TESTS],
  ['基础10%治疗及一/二层春光插值仍为LOCAL，专项真实Entry覆盖沐雨取得的三层。',
   '武曲形态的原服独立反制技能ID与客户端10秒窗口技能未恢复；当前记录窗口且成功反制后可立即接既有突进，不声明新增隐藏技能或PvP受方控制验收。']),
  tx.SPRING:('真实队内周期治疗，自身始终属于原队内友方目标；真实轻功或其它施放取消引导、取消旧DEFAULT；七杀实际速度同步，武曲提交有限霸体状态并在中断撤销。',
   ['test_real_spring_empower','test_spring_wuqu_commits','test_actual_roles_speed','test_original_roll_acceptance','test_solo_sushou_spring_hot_rain','test_tianxiang_actual_spring_party_tick'],
   ['玩家受控原控制写入链尚未完整重建；霸体已进入真实effect lease，不能据此宣称PvP免控验收。',
    '自身与真实队友同按LOCAL每秒2%最大气血；旧资料中的自身额外倍率未在当前描述/行中确认，未实现。']),
 tx.BLOOD:('原绝命范围伤害与饮血20%阈值、双倍/必会心唯一owner；真实目标中心350cm范围选择命中集合；每次真命中减香痕1秒；七杀对确认非玩家伤害×1.5、玩家保持原倍率且自身调息保留6秒；破军两个0.5秒原范围爆炸并按实际命中人数每额外目标+10%、封顶+50%（LOCAL）。',
  ['test_real_first_source_and_exact_half_second','test_public_actual_target_center_round350','test_all_fourteen_roots',
   'test_execute_threshold_at_twenty_percent','test_elite_finisher_restores_local_thirty_percent',
   'test_actual_blood_area_and_pojun_damage_follow_real_target_count',
   'test_wuqu_npc_hit_never_launches_without_an_actual_player_hit',
   'test_failed_store_retries_elite_rewards_once_without_npc_wuqu_then_replay_does_not_commit',
   'JuemingWuquLongtipTests.',
   BLOOD_QISHA_ENTRY_TEST,'test_blood_cooldown_failed_store_retries_then_replay_stays_once'],
   ['精英奖励30%气血/香意和武曲击飞2秒为LOCAL既有规则；武曲按同批真实接触玩家集合判定，跨受方不保证原子提交，永久失败保留已提交伤害并记录partial，不能缩减为单玩家后补击飞；原生动画/碰撞及时序未验。',
    '破军每额外实际命中目标+10%、封顶+50%为LOCAL；真实入口覆盖1/2/6/8个NPC目标。非武曲形态只扩展已确认的NPC目标集合，玩家目标保留原武曲受方路径，不扩称多玩家PvP命中已验收。']),
 tx.CURTAIN:('真实付费引导周期伤害；真人切磋目标引导时内外防降低5%，完成后禁锢5秒；成功安装禁锢后指定职业扣除ceil(20%资源上限)，重放不重复；免控不扣；轻功或其它技能中断后撤销减防且无结束禁锢；意决立即5秒、武曲6秒。',
  ['test_curtain_actual_periodic','test_curtain_interrupted','test_curtain_empower_wuqu',
   'test_active_duel_lowers_defenses_then_binds','test_no_duel_rejects_before_payment',
   'test_named_target_resources_are_drained_once_only_after_bind_installs',
   'test_superarmor_resists_curtain_without_spending_resource',
   'test_career_resource_nine_is_runtime_only_and_purchase_store_rejects_it'],
  ['原玉帘全部数值叶为0；非玩家周期明确LOCAL采用原寒林第一式12112101正数值，每秒一次。',
   '职业2/7/6/10受方真实运行时powers[9]在禁锢安装后扣ceil(20%上限)，会话重放与后续轮询幂等；职业0不扣。',
   'powers[9]由运行时effect handler持有，不属于PurchaseStore持久化字段；PurchaseStore仅接受0/1及可选4，因此该规则不执行Store写入，也不存在此扣除的Store失败重试。']),
  tx.EMPOWER:('五类真实引导/已命中伞旋来源准入；春风群体瞬疗、沐雨单体瞬疗并扣30；香痕真实前方批次不可格挡、单NPC×2、破军会心+35%并对伤害范围内真实队友治疗、单一队友+50%，命中霸体后队伍+5%40秒；玉帘立即困住；伞旋移动不重开意决CD。真实引导/已命中伞旋窗口向施法者下发原Category17就绪Buff121061，窗口结束或意决消费时移除，使未修改客户端可按原条件发出12106001请求；服务端五源准入与效果不变。',
   ['test_empowered_mark_actual','test_public_empowered_mark_two','test_empowered_mark_failed_store','test_empower_without_actual','test_real_spring_empower','test_real_rain_empower','test_empowered_mark_superarmor','test_curtain_empower_wuqu','test_spin_hit_empowered_blink',
   'test_empower_client_ready_category17','test_real_empowered_mark_pojun_single_ally','test_real_empowered_mark_pojun_outside_teammate','test_real_empowered_mark_pojun_two_in_range_teammates',
   'test_real_empowered_mark_pojun_receiver_store_failure_retries_once'],
   ['香痕强化取原末段12114301系数，前方500cm/半宽300cm为LOCAL；不用原根零伤害字段冒充已恢复。',
   '破军强化香痕在真实伤害矩形内的存活队友治疗基数10%最大气血、单队友1.5倍为LOCAL；范围外队友不接收且不占单队友计数。',
   '天香意决根原行SkillBehavior=0；服务端发送真实0x15f根阶段包但不编造独立动作，被强化技能/伤害/治疗/控制表现与在线客户端实际播放未验收。',
   '121061仅作为客户端原NeedsStatusFunc Category17就绪标记，不提供任何属性、治疗或伤害；客户端收到后实际按键、施放和被强化技能表现仍需实机复测。']),
 tx.QIN:('三个真实输入保留原12107101/12107201/12107301，每个真实命中压制。',
  ['test_actual_qin_three_inputs',*QIN_AIR_TESTS],
   [QIN_AIR_REMAINING_BOUNDARY]),
  tx.SPIN:('七原阶段六正伤，原前方伞位置聚拢、同目标代次与地面证明；命中数增加伤害；意决只消费实际已结算伞锚。',
   ['test_actual_all7native_phases','test_public_original_six_phase','test_spin_true_first_phase','test_spin_hit_empowered_blink','test_longxin_teji_original_121401',*SPIN_COUNT_TESTS],
   ['每额外目标+10%最多50%为LOCAL；实际范围/地面来源不等同客户端物理到达ACK。',
    '已装备长辛特技26201时按原EquipTeJiBehaviorDecoTable61201的mBuffsArray下发客户端视觉Buff121401，LOCAL期限3秒；该Buff无服务端定义、不提供战斗属性，客户端实际特效仍未实机验收。']),
  tx.WALL:('4秒实际来袭免伤；15秒三次疾风替换寒林普通连招，固定原第一式伤害并吹飞；武曲5剑香、七杀NPC倍伤、破军CD-3。返回风墙与伞舞盾重叠时保留较晚的到期时刻。装备长辛特技26201时额外下发原121401客户端视觉Buff（LOCAL4秒）。',
   ['test_wall_actual_incoming','test_actual_wall_three_gust','test_actual_wall_wuqu','test_actual_cooldown_reductions','test_wall_and_retreat_return','test_longxin_teji_original_121401'],
   ['疾风15秒窗口当前从施放伞舞盾起算；原文“接下来15秒”的实际起算时刻尚无原时序证明。',
    '121401视觉Buff的LOCAL期限4秒及客户端实际风墙特效未验收；木桩不攻击，4秒来袭免伤仅由离线真实NPC来袭测试和玩家后续实机普通怪测试确认。']),
  tx.BURST:('原前方破定伤害；命中3秒移速+50%实际DA3；武曲命中控制改为压制（已移除LOCAL蓄劲延迟，原蓄劲缩短未建模），七杀仅确认非玩家伤害×3、原选区不变，破军瞬内免CD并以结束绝对时刻+12秒为CD终点。',
   ['test_actual_fanghua_hit','test_actual_roles_speed','test_actual_burst_wuqu',*QISHA_DAMAGE_ENTRY_TESTS[46103],
    'test_actual_cooldown_reductions','test_real_delayed_tianxiang_cd'],
   ['已删除将原121100 strikeTime1秒当作服务器蓄劲的LOCAL1000ms延迟，芳华按原无读条字段立即进入原阶段；武曲原“蓄劲时间缩短”动画未独立恢复。']),
 tx.RETREAT:('原后退和10秒真实伞锚返回；第二次原121112返回阶段无额外伤害、不重扣费/重启CD；返回1.5秒风墙。',
  ['test_retreat_first_origin_damage','test_public_retreat_excludes','test_feature_retreat_wall','test_feature_retreat_cleanse'],
  ['真实受压制/击飞的玩家自控写入链与客户端解控动作未验收。']),
 tx.BASIC:('保留原寒林范围伤害与原剑香callback，每次攻击消费一层；疾风替换三式时每次固定原第一式。',
  ['test_actual_wall_three_gust','test_actual_entry_original_attack_cost','test_all_eight_real_callback_pairs','test_feature_basic_area'],[]),
 tx.REVIVE:('真实RaidTeam团队倒地成员，治疗姿态限定；接收者自身Store恢复LOCAL30%气血，原DA3和0x53D存活包，失败可重试且不重复。',
  ['test_real_revive_requires','test_real_revive_failed'],[]),
 tx.MARK:('原三个正伤阶段唯一结算；真实命中每次+6定力、上限36；多目标伞旋CD减少最多6秒；武曲真实目标禁轻功、资源回复×0.5并LOCAL移速-30%；七杀仅确认非玩家伤害×1.3、原选区不变，强化单NPC叠乘×2.6；破军全部原正伤阶段按实际人数每额外目标+10%、封顶+50%（LOCAL）。',
  ['test_all_four_forms_original3','test_actual_xiangyi_three_hits','test_actual_mark_wuqu',*QISHA_DAMAGE_ENTRY_TESTS[46903],'test_feature_mark_spin_cd',
   'test_actual_mark_pojun_all_original_phases_use_real_target_count_and_keep_cd'],
  ['玩家资源回复时钟及玩家轻功入站没有本轮跨连接验收；实际NPC target condition消费者已验证。']),
 tx.SHOW:('开关使用原121150开始动作，关闭发送真实0x400 FINISH；Store失败保持旧开关。',
  ['test_show_original_start_and_finish'],['客户端伞行走动画未验收。']),
  tx.HOT:('清心悬玉按原文为队伍群体持续治疗：治疗姿态对自身及原行5000cm范围内存活真实队伍成员施加10秒HOT，扣5香意一次，每个目标按当前周期回复；不要求选中单个敌人或队友；旧周期不积累补发，源/目标场景与连接均绑定。',
   ['test_real_hot_ten_ticks','test_real_hot_group_heals','test_missing_periodic_receiver','test_real_delivery_rejects','test_solo_sushou_spring_hot_rain'],
   ['每秒1%最大气血、10秒和5000cm队员范围为明确LOCAL/原行选择值；客户端实际范围显示与大量队伍目标表现待实机。']),
  tx.RAIN:('真实自身或队伍内单体目标6次半秒治疗，各扣2香意；单人可选择自己；春光最多3层、刷新目标HOT原来源；实际移动中断并停止后续治疗/扣费。',
   ['test_real_rain_six_costs','test_real_rain_motion','test_actual_rain_tick_refreshes_only_the_current_hot_target_ten_seconds',
   'test_recipient_store_failure_retries_rain_delivery_once_after_refresh','test_real_rain_empower','test_solo_sushou_spring_hot_rain'],
   ['客户端单人选中自己施放沐雨含光的输入路径待实机；服务端已允许无队伍自身目标。']),
 tx.STANCE:('实际原121180姿态buff开关，治疗技能准入，LOCAL每秒回复1香意。',
  ['test_real_healing_stance_restores','test_feature_stance_toggle','test_feature_stance_restore'],[]),
 tx.RECOVER:('治疗姿态且至少60内息；有限引导每秒LOCAL10内息换10香意，轻功/新施放停止交换。',
  ['test_real_healing_stance_restores','test_feature_recover_convert'],[]),
 tx.SONG:('施放时附近队友获1%外攻/外防30分钟；接收者Store安装个人增益后离队/走远仍保留，后来靠近不补领旧增益；独立来源不依赖256条cast历史。',
  ['test_real_song_applies_peer','test_song_survives_bounded','test_song_does_not_grant'],
  ['附近半径30m及5秒传递期限是LOCAL；不通过真实team/scene/connection校验时不会授予。']),
 tx.RUSH:('战斗姿态需素手武曲且前进10m，治疗姿态15m；真实地面路径、命中未格挡击飞；第二次压制，不重开CD且服务器不再次前冲。',
  ['test_actual_rush_ten_fifteen','test_actual_rush_without_sushou_wuqu','test_sushou_wuqu_actual_counter'],
  ['原121211含900cm/ref1未恢复物理语义，当前用描述10/15m的LOCAL四点路径。第二次沿原动作的客户端表现未验收。']),
 tx.PASSIVE:('真实来袭将使气血跌破20%时触发免伤及+10香意；原来袭受方Store提交后，按授权敌对关系对500cm内真人发布击飞，失败可重试。按当前珑铸90-25=65秒锁，已有原owner避免重复。',
  ['test_actual_junxu_trigger','test_feature_passive_threshold','test_feature_passive_lock',
   'test_trigger_store_installs_immunity_xiang_and_attacker_knockup_once',
   'test_receiver_store_failure_has_no_immunity_or_pulse_then_retries_once',
   'test_attacker_outside_area_does_not_receive_threshold_control',
   'test_above_threshold_keeps_original_damage_without_passive_or_control',
   'test_committed_threshold_cannot_cross_finished_duel',
   'test_existing_superarmor_resists_knockup_without_consuming_target_immunity'],
   ['免伤持续3秒与默认击飞2秒为LOCAL；六项真实双连接回归覆盖受方Store提交后发布范围击飞、失败重试、20%阈值、范围外排除、对局结束和霸体抵抗。',
    '被动无主动施放0x15f；触发时的原控制/伤害包与客户端特效未独立验证。']),
 tx.XP:('500杀意扣一次；八原阶段各使用原形状/中心offset的可达距离，第七段原1400cm中心不再被继承根600cm范围截断。',
   ['test_xp_costs_five_hundred'],['服务端八段原行为0x15f已由阶段包测试覆盖；客户端~绑定和实际动画表现未验收。'])}

_VISUAL_TESTS={
 tx.SUSHOU:('test_visual_single_connection_active_roots','test_visual_wuqu_overrides'),
 tx.SPRING:('test_visual_single_connection_active_roots',),
 tx.BLOOD:('test_visual_single_connection_active_roots',),
 tx.CURTAIN:('test_visual_single_connection_active_roots',),
 tx.EMPOWER:('test_visual_single_connection_active_roots','test_visual_wuqu_overrides'),
 tx.QIN:('test_visual_qin_three_inputs',),
 tx.SPIN:('test_visual_single_connection_active_roots',),
 tx.WALL:('test_visual_single_connection_active_roots',),
 tx.BURST:('test_visual_single_connection_active_roots',),
 tx.RETREAT:('test_visual_single_connection_active_roots',),
 tx.BASIC:('test_visual_single_connection_active_roots',),
 tx.REVIVE:('test_visual_team_hot_rain_revive',),
 tx.MARK:('test_visual_single_connection_active_roots',),
 tx.SHOW:('test_visual_show_on_and_finish',),
 tx.HOT:('test_visual_team_hot_rain_revive',),
 tx.RAIN:('test_visual_team_hot_rain_revive',),
 tx.STANCE:('test_visual_single_connection_active_roots',),
 tx.RECOVER:('test_visual_single_connection_active_roots',),
 tx.SONG:('test_visual_single_connection_active_roots',),
 tx.RUSH:('test_visual_single_connection_active_roots',),
 tx.XP:('test_visual_single_connection_active_roots',)}
for _root,_visual_names in _VISUAL_TESTS.items():spec[_root][1].extend(_visual_names)

forms={
 46102:('命中控制改为压制；原武曲蓄劲缩短没有独立原时序/动作恢复，已移除LOCAL1000→700ms人为延迟。',['test_actual_burst_wuqu']),
46103:(QISHA_DAMAGE_RESULTS[46103],[*QISHA_DAMAGE_RULE_TESTS,*QISHA_DAMAGE_ENTRY_TESTS[46103]]),
46104:('LOCAL4秒瞬，重复实际根免CD，状态结束绝对时间+12秒。',['test_actual_cooldown_reductions','test_real_delayed_tianxiang_cd']),
46302:('同批真实接触且恰有一个玩家目标时由受方提交击飞；NPC不计，未命中玩家不计，免控及零伤害命中仍计入玩家集合；Store失败保留接触与RNG，原根1600cm和目标中心350cm来源分别保留。',['JuemingWuquLongtipTests.']),
46303:('长提示要求对确认非玩家伤害提升50%，玩家保持原倍率；调息保留原6秒，命中仍按根技能减少香意痕调息。',[BLOOD_QISHA_ENTRY_TEST,*BLOOD_QISHA_RULE_TESTS,'test_blood_cooldown_failed_store_retries_then_replay_stays_once']),
 46304:('真实命中集合1/2/6/8目标时首轮伤害按实际人数缩放；每额外目标+10%、封顶+50%（LOCAL），并保留两次0.5秒原范围爆炸及唯一Store。',
  ['test_real_first_source_and_exact_half_second','test_public_actual_target_center_round350',
   'test_actual_blood_area_and_pojun_damage_follow_real_target_count']),
46702:('实际引导提交3秒霸体lease，中断撤销；尚未宣称PvP自控免疫验收。',['test_spring_wuqu_commits','test_feature_knack_46702']),
46703:('实际Roles基准速度×LOCAL1.2，DA3同步600后恢复500。',['test_actual_roles_speed']),
 46704:('实际无香意、不回血、15秒调息；保留原行为125160；0.8秒实际来袭反制免伤/自动反击，成功清除本次公共调息、获得1秒霸体并记录10秒窗口，可立即输入既有战斗突进；独立反制技能ID未恢复。',
  ['test_sushou_wuqu_actual_counter','test_sushou_wuqu_current_contract','test_actual_rush_ten_fifteen']),
 46902:('真实命中目标真气紊乱LOCAL5秒、禁轻功、资源回复×0.5并移速-30%（LOCAL）；真实NPC条件消费者验证，PvP玩家消费未验。',['test_actual_mark_wuqu']),
46903:(QISHA_DAMAGE_RESULTS[46903],[*QISHA_DAMAGE_RULE_TESTS,*QISHA_DAMAGE_ENTRY_TESTS[46903]]),
 46904:('真实命中集合1/2/6/8目标时三个原正伤阶段均按实际人数缩放，每额外目标+10%、封顶+50%（LOCAL）；保留多目标伞旋CD每额外1秒、最多6秒。',
  ['test_actual_mark_pojun_all_original_phases_use_real_target_count_and_keep_cd',
   'test_actual_mark_extra_target_cooldown_is_once_per_cast_with_six_second_cap']),
47102:('实际玉帘控制6秒，真实NPC朝向前150cm四点路径，LOCAL复用已学柳暗121112动作。',['test_curtain_empower_wuqu']),
47103:('真实队友春风强化瞬疗额外1400，同接收者Store。',['test_real_spring_empower']),
 47104:('强化香痕实际伤害报价会心+35%；真实双连接伤害范围内队友按LOCAL10%最大气血治疗，仅一名队友时+50%；范围外队友不接收且不移除单队友加成。',
  ['test_empowered_mark_actual','test_real_empowered_mark_pojun_single_ally',
   'test_real_empowered_mark_pojun_outside_teammate','test_real_empowered_mark_pojun_two_in_range_teammates',
   'test_real_empowered_mark_pojun_receiver_store_failure_retries_once']),
47202:('原125105唯一owner发5层，每个实际攻击callback消1、伤害+23%。',['test_actual_wall_wuqu','test_all_eight_real_callback_pairs']),
47203:('实际疾风对非玩家LOCAL×2。',['test_actual_wall_wuqu']),
47204:('实际原45秒CD减3到42秒。',['test_actual_cooldown_reductions'])}

items=[]
for row in matrix['roots']:
 root=row['root_skill_id'];result,parts,boundaries=spec[root]
 rule_parts=['test_feature_'+f.replace('.','_')for f,r,_,owner in tx.FEATURES if r==root and owner=='new']
 items.append(dict(root=root,name=row['name'],original_description=row['description_original'],description_source=row['description_source'],
  result=result,executed_tests=match(*parts),rule_tests=match(*rule_parts)if rule_parts else[],boundaries=boundaries,client_validated=False))
options=[]
for row in matrix['forms']:
 result,parts=forms[row['knack_id']]
 description=knack_description(row,descriptions)
 options.append(dict(knack_id=row['knack_id'],name=row['name'],form=row['form'],group=row['decorator_group_id'],
  original_description=description['description_original'],description_source=description['description_source'],
  short_description_original=description['short_description_original'],physical_description_evidence=description['physical_description_evidence'],
  physical_ids=row['physical_decorator_ids'],target_skill_groups=row['target_skill_groups'],
  result=result,executed_tests=match(*parts),description_review=description['description_review'],
  description_complete=not description['description_review'],client_validated=False))
assert len(items)==22 and len(options)==18
out=dict(schema='tianxiang-current-description-contract-v1',generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),career=7,
  conclusion='22根18诀要按物理装饰器长提示审计；绝命七杀非玩家×1.5且基础调息6秒；芳华/香意痕七杀非玩家×3/×1.3，原选区不变且玩家原倍率。绝命/香意痕破军按人数增伤、香意痕武曲减速、意决破军会心与队伍治疗及素手武曲无消耗/15秒/反制链已实现并验证；回血补修将春风伞自身与清心悬玉自身/5000cm内真实队伍纳入治疗，并允许沐雨含光选择自身；素手回春、春风伞、清心悬玉、沐雨含光半血实际回血与客户端HP同步包已验证。仅素手武曲的原服独立反制技能ID与客户端10秒窗口技能仍保留边界。',
  description_repairs_required={str(knack):scope for knack,scope in DESCRIPTION_REPAIRS.items()},
  description_implemented_scopes={str(knack):scope for knack,scope in QISHA_DAMAGE_SCOPES.items()},
 root_count=22,knack_count=18,roots=items,knack_options=options,
 consumers=[p for p in run['source_sha256_after']if p.startswith('native_')],
 local_policies=tx.POLICY_VALUES|dict(empowered_mark='original12114301 coefficient;500cm front/300cm halfwidth;one per actual target;singleNPCx2',
  party_delivery='real authenticated Registry/RaidTeam/socketpair;fresh1s;same map/instance/layer;periodic one current interval;receiver owns Store',
  persistent_party_buffs='cast-time recipient lease/generation set;offer5s;receiver Store owns remaining fixed30min/40s,leaving party does not remove delivered buff',
  curtain_wuqu_motion='original learned return121112 body;actual server NPC facing;stop150cm;four-point terrain;LOCAL,not client arrival ACK',
   burst_windup='no artificial server delay;original121100 has no reading field;Wuqu suppression retained;original charge-shortening visual not modeled',
   empower_client_ready='original Buff121061 carries Category17 only while a real SPRING/CURTAIN/MARK/RAIN channel or settled SPIN hit window exists;removed at window close/EMPOWER consumption;server admission unchanged',
   longxin_teji_visual='original EquipTeJiBehaviorDecoTable61201 mBuffsArray121401 sent to client for SPIN/WALL only while heart26201 is active;LOCAL3000ms/4000ms;client playback unverified',
   healing_self_inclusion='SUSHOU heals self and lowest party;SPRING includes self in every tick and empowered spring;HOT applies to self and real party within original selector.range5000cm;RAIN is single-target but allows self when selected;percentages remain LOCAL',
  empower_pojun_team='LOCAL10% max HP per alive teammate in actual forward500/halfwidth300 damage rectangle;single teammate x1.5;real Registry receiver Store',
  sushou_wuqu_counter='0.8s LOCAL reaction, automatic NPC counter attack,1s LOCAL superarmor, clears only the current Sushou public0 group,10s window ledger;no fabricated hidden counter skill'),
 verification={k:run[k]for k in('command','testsRun','unique_tests','successful','seconds','changed_during_run','source_sha256_before','source_sha256_after')},
 executed_tests=run['tests'],
 regression=run_path.relative_to(ROOT).as_posix(),regression_log=run_path.with_suffix('.log').relative_to(ROOT).as_posix(),
 regression_evidence=dict(sha256=hashlib.sha256(run_bytes).hexdigest(),
  selection='complete current verifier test IDs from shared regression'if unified else'whole dedicated regression',
  total_run_tests=source_run['tests']if unified else source_run['testsRun'],
  seconds_scope='whole shared regression;not measured subset time'if unified else'whole dedicated run;not measured subset time'),
 live_game_or_real_save_touched=False,client_validated=False,
 boundaries=['真实生产Entry/phase/tick/incoming测试及临时Store/socketpair，不是在线客户端实测。',
  '没有把delegate、冷入口accepted或纯规则handled标记当作实际消费者的证明。',
  '原始矩阵只保留文字与来源；本合同记录当前实现与证据，未修改原始捕获。',
  '玉帘运行时资源扣除不写PurchaseStore：该Store契约仅允许持久化powers[0]/[1]和可选[4]，powers[9]由运行时effect handler持有。',
  '玉帘真人控制为离线玩家状态禁锢租约；在线客户端伞体、原生动画与物理到达ACK尚未验证。'])
path=args.output.resolve();path.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(path);print(json.dumps({k:out['verification'][k]for k in('testsRun','unique_tests','successful','changed_during_run')},ensure_ascii=False))
