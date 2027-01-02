"""Atomic local bag + wallet purchase engine. No native packet assumptions.

Caller supplies audited item policies/offers and a real request identity.
It must use this store for subsequent inventory saves too, preserving receipts.
Unknown item kinds/effects are never guessed from template number ranges.
"""
from dataclasses import asdict,dataclass,replace,field,fields
from base64 import b64decode,b64encode
import copy,hashlib,json,math,os,pickle,re,tempfile,time,threading
from weakref import WeakSet
from pathlib import Path
from functools import lru_cache
from native_items import NormalItem,EquipmentItem
from native_role_store import MAX_ROLES
import native_inventory_store as legacy
from shenbing_state import default_progress,validate_progress,decode_progress,encode_progress,validate_history
import cultivation_state
import travel_state
import identity_state
import skill_book_state
import fitting_lottery_state
import fashion_encore_state
import weekly_calendar_state
import actor_experience_state
import daily_calendar_state
import welfare_state
import membership_state
import monthly_welfare_state
import gift_cooldowns
import world_experience_state
import force_calendar_state
import force_reputation
import actor_activity_state
import force_completion_state
import renown_state
import force_ordinary_state
import social_state
import partner_state
import child_state
import housing_construction
import native_ship_owner
import native_ship_parts
import native_recovery_medicine
import native_sailing_quests
from original_bag_layout import ORDINARY_SLOTS,MAX_TOTAL_SLOTS,total_slots,valid_item_position,allocation_slots
from wenxin_item import COLLECTION_CONTAINER,COLLECTION_SLOTS,plan_item_error

from heart_sword_content import SAVE_VERSION as HEART_SWORD_SAVE_VERSION
from native_dungeon_dingqiu_state import SAVE_VERSION as DINGQIU_SAVE_VERSION
import achievement_state
import charm_state
import native_island_effigy
from tianbofu_state import SAVE_VERSION as TIANBOFU_SAVE_VERSION
from shensi_state import SAVE_VERSION as SHENSI_SAVE_VERSION
from yulingong_state import (CAMPAIGN_SAVE_VERSION as YULINGONG_CAMPAIGN_SAVE_VERSION,
                             FORGE_SAVE_VERSION as YULINGONG_FORGE_SAVE_VERSION,
                             LOCAL_SAVE_VERSION as YULINGONG_LOCAL_SAVE_VERSION,
                             REWARD_SAVE_VERSION as YULINGONG_REWARD_SAVE_VERSION,
                             SAVE_VERSION as YULINGONG_SAVE_VERSION)
MEDAL_CHALLENGE_PROGRESS_SAVE_VERSION=217
from housing_villa_item import SAVE_VERSION as VILLA_ITEM_SAVE_VERSION
from housing_villa_scale import SAVE_VERSION as VILLA_SCALE_SAVE_VERSION
from housing_villa_status import SAVE_VERSION as VILLA_STATUS_SAVE_VERSION
from housing_villa_water import SAVE_VERSION as VILLA_WATER_SAVE_VERSION
from housing_villa_grass import SAVE_VERSION as VILLA_GRASS_SAVE_VERSION
from housing_villa_ground import SAVE_VERSION as VILLA_GROUND_SAVE_VERSION
from housing_villa_voxels import SAVE_VERSION as VILLA_VOXEL_SAVE_VERSION
from housing_villa_blueprints import SAVE_VERSION as VILLA_BLUEPRINT_SAVE_VERSION
from housing_villa_catalog import (MATERIAL_SAVE_VERSION as VILLA_MATERIAL_SAVE_VERSION,
                                  CRAFT_SAVE_VERSION as VILLA_CRAFT_SAVE_VERSION)
from housing_villa_schemes import (SAVE_VERSION as VILLA_SCHEME_SAVE_VERSION,
                                  APPLY_SAVE_VERSION as VILLA_SCHEME_APPLY_SAVE_VERSION,
                                  SURFACE_SAVE_VERSION as VILLA_SCHEME_SURFACE_SAVE_VERSION,
                                  MULTI_SAVE_VERSION as VILLA_SCHEME_MULTI_SAVE_VERSION,
                                  MERGE_SAVE_VERSION as VILLA_MERGE_SAVE_VERSION,
                                  CROSS_MERGE_SAVE_VERSION as VILLA_CROSS_MERGE_SAVE_VERSION,
                                  PUBLIC_TERRAIN_SAVE_VERSION as VILLA_PUBLIC_TERRAIN_SAVE_VERSION,
                                  PUBLIC_FURNITURE_SAVE_VERSION as VILLA_PUBLIC_FURNITURE_SAVE_VERSION)
SCHEMA='tianya-offline-purchases';VERSION=max(housing_construction.LAND_BUILD_SAVE_VERSION,HEART_SWORD_SAVE_VERSION,achievement_state.SAVE_VERSION,charm_state.SAVE_VERSION,TIANBOFU_SAVE_VERSION,MEDAL_CHALLENGE_PROGRESS_SAVE_VERSION,DINGQIU_SAVE_VERSION,SHENSI_SAVE_VERSION,YULINGONG_SAVE_VERSION,YULINGONG_REWARD_SAVE_VERSION,YULINGONG_FORGE_SAVE_VERSION,YULINGONG_LOCAL_SAVE_VERSION,YULINGONG_CAMPAIGN_SAVE_VERSION,partner_state.SAVE_VERSION,VILLA_ITEM_SAVE_VERSION,VILLA_SCALE_SAVE_VERSION,VILLA_STATUS_SAVE_VERSION,VILLA_WATER_SAVE_VERSION,VILLA_GRASS_SAVE_VERSION,VILLA_GROUND_SAVE_VERSION,VILLA_VOXEL_SAVE_VERSION,VILLA_MATERIAL_SAVE_VERSION,VILLA_CRAFT_SAVE_VERSION,VILLA_SCHEME_SAVE_VERSION,VILLA_SCHEME_APPLY_SAVE_VERSION,VILLA_SCHEME_SURFACE_SAVE_VERSION,VILLA_SCHEME_MULTI_SAVE_VERSION,VILLA_MERGE_SAVE_VERSION,VILLA_CROSS_MERGE_SAVE_VERSION,VILLA_PUBLIC_TERRAIN_SAVE_VERSION,VILLA_PUBLIC_FURNITURE_SAVE_VERSION,VILLA_BLUEPRINT_SAVE_VERSION,travel_state.XUEWUMEI_PROTECTION_SAVE_VERSION);MAX_MONEY=2**63-1
GENERIC_GIFT_SAVE_VERSION=279
VERSION=max(VERSION,GENERIC_GIFT_SAVE_VERSION)
VERSION=max(VERSION,native_island_effigy.SAVE_VERSION)
EQUIPMENT_AFFIX_SAVE_VERSION=280
VERSION=max(VERSION,EQUIPMENT_AFFIX_SAVE_VERSION)
from gift_local_control_rules import SAVE_VERSION as LOCAL_GIFT_CONTROL_SAVE_VERSION
VERSION=max(VERSION,LOCAL_GIFT_CONTROL_SAVE_VERSION)
from native_story_quick import SAVE_VERSION as STORY_QUICK_SAVE_VERSION
VERSION=max(VERSION,STORY_QUICK_SAVE_VERSION)
from legacy_longzhu import SAVE_VERSION as LEGACY_LONGZHU_SAVE_VERSION
VERSION=max(VERSION,LEGACY_LONGZHU_SAVE_VERSION)
from native_quick_events import SAVE_VERSION as QUICK_EVENT_SAVE_VERSION
VERSION=max(VERSION,QUICK_EVENT_SAVE_VERSION)
from native_rare_bag import SAVE_VERSION as RARE_BAG_SAVE_VERSION
VERSION=max(VERSION,RARE_BAG_SAVE_VERSION)
import rare_collection_state
VERSION=max(VERSION,rare_collection_state.SAVE_VERSION,rare_collection_state.THEME_SAVE_VERSION,rare_collection_state.BACKGROUND_SAVE_VERSION)
import rare_rewards
VERSION=max(VERSION,rare_rewards.SAVE_VERSION)
import rare_cond_rewards
VERSION=max(VERSION,rare_cond_rewards.SAVE_VERSION)
import rare_merchant_rules
VERSION=max(VERSION,rare_merchant_rules.SAVE_VERSION)
import rare_wish_state
VERSION=max(VERSION,rare_wish_state.SAVE_VERSION)
import rare_exchange_state
VERSION=max(VERSION,rare_exchange_state.SAVE_VERSION)
from gift_finite_use_rules import SAVE_VERSION as FINITE_USE_SAVE_VERSION,SOURCES as FINITE_USE_SOURCES
VERSION=max(VERSION,FINITE_USE_SAVE_VERSION)
import native_cloud_city_bag
VERSION=max(VERSION,native_cloud_city_bag.SAVE_VERSION)
DUAL_CAREER_SAVE_VERSION=296
VERSION=max(VERSION,DUAL_CAREER_SAVE_VERSION)
FASHION_SET_UPGRADE_SAVE_VERSION=297
VERSION=max(VERSION,FASHION_SET_UPGRADE_SAVE_VERSION)
HEAD_IMAGE_SAVE_VERSION=298
VERSION=max(VERSION,HEAD_IMAGE_SAVE_VERSION)
MAX_BYTES=16*1024*1024;MAX_RECEIPTS=4096
MAX_LINES=450  # Native cart50: up to7 main grants + first-price split + first bonus.
RANKING_MONEY={'MONEY_BANGYIN':'bound_silver','MONEY_BANGYUAN':'bound_points'}

_transaction_locks = {}
_transaction_locks_guard = threading.Lock()


def transaction_lock(store):
    """Return the process-wide transaction lock for one purchase save."""
    key = getattr(store, '_resolved_path', None)
    if key is None:
        try:
            key = str(store.path.resolve())
        except AttributeError:
            key = 'store:' + str(id(store))
    with _transaction_locks_guard:
        return _transaction_locks.setdefault(key, threading.RLock())

class PurchaseError(ValueError):pass


class FamilySavePending(OSError):
    pass


class RoleEditPending(OSError):
    pass


purchase_save_guard = threading.RLock()
_live_stores = {}
# Keep the existing filename so an interrupted leadership transfer can still be replayed.
_FAMILY_JOURNAL = 'offline_family_leadership.pending.json'
_MANOR_WORLD_ROW = -1
_ESTATE_WORLD_ROW = -2
_VILLA_WORLD_ROW = -3
_AUCTION_WORLD_ROW = -4


def _read_purchase_bytes(path):
    try:
        with path.open('rb') as stream:
            return stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return None


def _save_digest(raw):
    return None if raw is None else hashlib.sha256(raw).hexdigest()


_DISK_WRITE_SEQ = {}
_DISK_WRITE_SEQ_LOCK = threading.Lock()


def disk_write_seq(path):
    try:
        key = str(Path(path).resolve())
    except OSError:
        key = str(path)
    return _DISK_WRITE_SEQ.get(key, 0)


def _bump_disk_write_seq(path):
    try:
        key = str(Path(path).resolve())
    except OSError:
        key = str(path)
    with _DISK_WRITE_SEQ_LOCK:
        _DISK_WRITE_SEQ[key] = _DISK_WRITE_SEQ.get(key, 0) + 1


def _replace_purchase_bytes(path, data):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name+'.', suffix='.tmp', delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        legacy.atomic_replace(temp, path)
        _bump_disk_write_seq(path)
        temp = None
    finally:
        if temp is not None:
            try:
                temp.unlink()
            except OSError:
                pass


def _finish_family_save(journal, rows):
    from role_appearance_store import store_path

    role_edit = rows[0][0] == 0
    try:
        pending = []
        for actor, before, after, encoded in rows:
            if actor == _MANOR_WORLD_ROW:
                from family_manor import DISTRIBUTION_FILE, MAX_WORLD_BYTES
                path, limit = journal.parent / DISTRIBUTION_FILE, MAX_WORLD_BYTES
            elif actor == _ESTATE_WORLD_ROW:
                from housing_land_auction import WORLD_FILE, MAX_WORLD_BYTES
                path, limit = journal.parent / WORLD_FILE, MAX_WORLD_BYTES
            elif actor == _VILLA_WORLD_ROW:
                from housing_villa_auction import WORLD_FILE, MAX_WORLD_BYTES
                path, limit = journal.parent / WORLD_FILE, MAX_WORLD_BYTES
            elif actor == _AUCTION_WORLD_ROW:
                from native_auction import WORLD_FILE, MAX_WORLD_BYTES
                path, limit = journal.parent / WORLD_FILE, MAX_WORLD_BYTES
            else:
                path = store_path(journal.parent, actor) if actor else journal.parent/'offline_roles.json'
                limit = MAX_BYTES if actor else 65536
            data = b64decode(encoded, validate=True)
            if len(data) > limit or _save_digest(data) != after:
                raise PurchaseError('帮派成员变更存档校验失败')
            current = _save_digest(_read_purchase_bytes(path))
            if current != after:
                if current is None or current != before:
                    raise PurchaseError('帮派成员变更期间角色存档已被其他写入者修改')
                pending.append((path, data))
        for path, data in pending:
            _replace_purchase_bytes(path, data)
        journal.unlink()
    except OSError as error:
        if role_edit:
            raise RoleEditPending('角色修改已登记，存档恢复后将自动更新。') from error
        raise FamilySavePending('帮派成员变更已登记，角色存档恢复后将自动刷新。') from error


def _recover_family_save(root):
    from achievement_duel_store import recover
    recover(root)
    journal = root / _FAMILY_JOURNAL
    try:
        with journal.open('rb') as stream:
            raw = stream.read(2 * (MAX_ROLES + 1) * MAX_BYTES + 1)
    except FileNotFoundError:
        return
    rows = json.loads(raw, object_pairs_hook=legacy.no_duplicate_keys)
    if type(rows) is not list or not 1 <= len(rows) <= MAX_ROLES + 1 or any(
            type(row) is not list or len(row) != 4 or type(row[0]) is not int
            or not _AUCTION_WORLD_ROW <= row[0] < 2**64
            or any(type(digest) is not str or not re.fullmatch(r'[0-9a-f]{64}', digest) for digest in row[1:3])
            or type(row[3]) is not str for row in rows) or len({row[0] for row in rows}) != len(rows):
        raise PurchaseError('帮派成员变更事务记录无效')
    if any(row[0] == 0 for row in rows) and (len(rows) != 2 or rows[0][0] != 0 or rows[1][0] <= 0):
        raise PurchaseError('角色修改事务记录无效')
    if len(rows) > MAX_ROLES and all(row[0] >= 0 for row in rows):
        raise PurchaseError('帮派成员变更事务记录超出容量')
    _finish_family_save(journal, rows)


def commit_family_saves(root, changes, *, manor_state=None, estate_state=None, villa_state=None, auction_state=None):
    # The caller holds the save guard across validation and all proposals.
    rows = []
    updates = []
    achievement_backups = []
    journal_committed = False
    try:
        for store, state in changes:
            store.assert_current_save()
            if state is store.state:
                state = copy.deepcopy(state)
            from achievement_events import record_changes
            achievement_backups.append((state, state.achievements))
            state.achievements = copy.deepcopy(state.achievements)
            record_changes(store.state,state,store)
            data = store._serialize(state)
            after = _save_digest(data)
            rows.append([store.actor, store.persisted_sha256, after, b64encode(data).decode('ascii')])
            items = state.items if state.items != store.state.items else None
            # 签到可同时改福利、阅历、活力和等级恢复记录，在线副本须与落盘草稿一致。
            state_changes = {name: getattr(state, name) for name in (entry.name for entry in fields(state))
                             if name not in ('social', 'wallets', 'items', 'next_guid', '_social_revision')
                             if getattr(state, name) != getattr(store.state, name)}
            updates.append((store, store.path.resolve(), store.persisted_sha256, after, state.social, state.wallets,
                            items, state.next_guid, state_changes))
        if manor_state is not None:
            from family_manor import DISTRIBUTION_FILE, encode_world
            before = _save_digest(_read_purchase_bytes(root / DISTRIBUTION_FILE))
            if before is None:
                raise PurchaseError('领地结算缺少初始分配存档')
            data = encode_world(manor_state)
            rows.append([_MANOR_WORLD_ROW, before, _save_digest(data), b64encode(data).decode('ascii')])
        if estate_state is not None:
            from housing_land_auction import WORLD_FILE, encode_world
            before = _save_digest(_read_purchase_bytes(root / WORLD_FILE))
            if before is None:
                raise PurchaseError('旧地皮竞拍缺少初始存档')
            data = encode_world(estate_state)
            rows.append([_ESTATE_WORLD_ROW, before, _save_digest(data), b64encode(data).decode('ascii')])
        if villa_state is not None:
            from housing_villa_auction import WORLD_FILE, encode_world
            before = _save_digest(_read_purchase_bytes(root / WORLD_FILE))
            if before is None:
                raise PurchaseError('别业竞拍缺少初始存档')
            data = encode_world(villa_state)
            rows.append([_VILLA_WORLD_ROW, before, _save_digest(data), b64encode(data).decode('ascii')])
        if auction_state is not None:
            from native_auction import WORLD_FILE, encode_world
            before = _save_digest(_read_purchase_bytes(root / WORLD_FILE))
            if before is None:
                raise PurchaseError('商品拍卖缺少初始存档')
            data = encode_world(auction_state)
            rows.append([_AUCTION_WORLD_ROW, before, _save_digest(data), b64encode(data).decode('ascii')])
        journal = root / _FAMILY_JOURNAL
        _replace_purchase_bytes(journal, json.dumps(rows, separators=(',', ':')).encode('ascii'))
        journal_committed = True
    finally:
        if not journal_committed:
            for state, achievements in achievement_backups:
                state.achievements = achievements
    # The durable journal is the commit point. All files can be replayed after interruption.
    for source, path, before, after, social, wallets, items, next_guid, state_changes in updates:
        for store in _live_stores[path]:
            if estate_state is not None and items is not None and store is not source:
                # An older connection may still hold the deed in its in-memory bag.
                # Leave its digest stale so it cannot save that older inventory.
                continue
            store.social_revision += 1
            current_items = store.state.items
            current_next_guid = store.state.next_guid
            changes = {}
            if store.persisted_sha256 == before:
                store.persisted_sha256 = after
                revision = store.social_revision
                current_wallets = copy.deepcopy(wallets)
                current_next_guid = next_guid
                changes = copy.deepcopy(state_changes)
                if items is not None:
                    current_items = copy.deepcopy(items)
            else:
                revision = store.state._social_revision
                current_wallets = store.state.wallets
            store.state = replace(store.state, social=copy.deepcopy(social), wallets=current_wallets, items=current_items,
                                  next_guid=current_next_guid, _social_revision=revision, **changes)
    _finish_family_save(journal, rows)


def read_purchase_save(path):
    with purchase_save_guard:
        _recover_family_save(path.parent)
        return _read_purchase_bytes(path)


def commit_role_edit(store, proposed, roles_data):
    # The caller holds purchase_save_guard across validation and both proposals.
    from native_role_store import prepare_role_edit
    store.assert_current_save()
    if proposed._social_revision != store.social_revision:
        raise PurchaseError('角色存档已更新，请重新操作。')
    role_path = store.path.parent/'offline_roles.json'
    previous = _read_purchase_bytes(role_path)
    roles_before = _save_digest(previous)
    if roles_before is None or store.persisted_sha256 is None:
        raise PurchaseError('缺少已保存的角色或背包记录。')
    roles_data = prepare_role_edit(previous, roles_data)
    data = store._serialize(proposed)
    after = _save_digest(data)
    rows = [[0, roles_before, _save_digest(roles_data), b64encode(roles_data).decode('ascii')],
            [store.actor, store.persisted_sha256, after, b64encode(data).decode('ascii')]]
    journal = role_path.parent/_FAMILY_JOURNAL
    _replace_purchase_bytes(journal, json.dumps(rows, separators=(',', ':')).encode('ascii'))
    for live in _live_stores[store.path.resolve()]:
        live.social_revision += 1
    proposed._social_revision = store.social_revision
    store.state = proposed
    store.persisted_sha256 = after
    store._dirty = False
    store._last_flushed_state = proposed
    if getattr(store, '_flush_timer', None) is not None:
        store._flush_timer.cancel()
        store._flush_timer = None
    _finish_family_save(journal, rows)

@dataclass(frozen=True)
class ItemPolicy:
    kind:str
    stack_limit:int=1
    durability:int=0
    allowed_flags:tuple=(0,)
    use_count:int=0

@dataclass(frozen=True)
class Offer:
    product_id:str
    template_id:int
    pack_count:int
    currency:str
    unit_price:int
    flags:int=0
    purchase_limit:int|None=None

@dataclass
class State:
    items:list
    powers:dict
    ready_at:dict
    wallets:dict
    receipts:dict
    next_guid:int=0x7000000000100000
    equipped:list=field(default_factory=list)
    fashion_owned:dict=field(default_factory=dict)
    fashion_sets:dict=field(default_factory=dict)
    fashion_active:int=0
    gm_history:dict=field(default_factory=dict)
    shenbing:dict=field(default_factory=default_progress)
    shenbing_history:dict=field(default_factory=dict)
    cultivation:dict=field(default_factory=cultivation_state.default_progress)
    cultivation_history:dict=field(default_factory=dict)
    travel:dict=field(default_factory=travel_state.default_progress)
    identity:dict=field(default_factory=identity_state.default_progress)
    bag_slots:int=ORDINARY_SLOTS
    installed_bags:list=field(default_factory=list)
    bag_expansion_history:dict=field(default_factory=dict)
    skill_books:dict=field(default_factory=dict)
    shenbing_runtime:dict=field(default_factory=dict)
    xinfa_fragments:list=field(default_factory=list)
    fitting_lottery:dict=field(default_factory=fitting_lottery_state.initial)
    fashion_encore:dict=field(default_factory=fashion_encore_state.initial)
    weekly_calendar:dict=field(default_factory=weekly_calendar_state.initial)
    actor_experience:dict=field(default_factory=actor_experience_state.initial)
    daily_calendar:dict=field(default_factory=daily_calendar_state.initial)
    welfare:dict=field(default_factory=welfare_state.initial)
    fashion_dyes:dict=field(default_factory=dict)
    membership:dict=field(default_factory=membership_state.initial)
    monthly_welfare:dict=field(default_factory=monthly_welfare_state.initial)
    gift_ready_at:dict=field(default_factory=dict)
    world_experience:dict=field(default_factory=world_experience_state.initial)
    force_calendar:dict=field(default_factory=force_calendar_state.initial)
    actor_activity:dict=field(default_factory=actor_activity_state.initial)
    force_completion:dict=field(default_factory=force_completion_state.initial)
    renown:dict=field(default_factory=renown_state.initial)
    force_ordinary:dict=field(default_factory=force_ordinary_state.initial)
    social:dict=field(default_factory=social_state.initial)
    partners:dict=field(default_factory=partner_state.initial)
    children:dict=field(default_factory=child_state.initial)
    story_opening:dict=field(default_factory=dict)
    wardrobe_achievements:dict=field(default_factory=dict)
    island_profit:dict=field(default_factory=dict)
    gongli_achievements:dict=field(default_factory=dict)
    wardrobe_title_slot:int|None=None
    treasure_gift_draws:dict=field(default_factory=dict)
    wenxin_collection:list=field(default_factory=list)
    furniture:dict=field(default_factory=dict)
    sumeru_furniture:dict=field(default_factory=dict)
    career_transfer:dict=field(default_factory=dict)
    head_print:dict=field(default_factory=dict)
    wallpapers:list=field(default_factory=list)
    legacy_house:dict=field(default_factory=housing_construction.initial)
    ships:dict=field(default_factory=dict)
    ship_parts:list=field(default_factory=list)
    sailing_quests:dict=field(default_factory=dict)
    sailing_discoveries:dict=field(default_factory=dict)
    sailing_achievements:dict=field(default_factory=dict)
    sailing_investment:dict=field(default_factory=dict)
    medicine_recoveries:dict=field(default_factory=dict)
    appearance_unlocks:list=field(default_factory=list)
    medals:dict=field(default_factory=dict)
    medal_challenges:dict=field(default_factory=dict)
    medal_challenge_progress:dict=field(default_factory=dict)
    photo_weather:list=field(default_factory=list)
    footprints:dict=field(default_factory=dict)
    bliss_flower_started_at:int=0
    fashion_palettes:dict=field(default_factory=dict)
    villa_templates:list=field(default_factory=list)
    villa_furniture:dict=field(default_factory=dict)
    villa_schemes:dict=field(default_factory=dict)
    fashion_advance:dict=field(default_factory=dict)
    fashion_upgrades:dict=field(default_factory=dict)
    fashion_renews:dict=field(default_factory=dict)
    fashion_set_upgrades:dict=field(default_factory=dict)
    gift_pity:dict=field(default_factory=dict)
    firework_ashes:dict=field(default_factory=dict)
    fashion_tie_dyes:dict=field(default_factory=dict)
    fashion_tie_patterns:list=field(default_factory=list)
    fashion_lot:dict=field(default_factory=dict)
    avatar_frame:dict=field(default_factory=dict)
    card_background:dict=field(default_factory=dict)
    head_images:dict=field(default_factory=dict)
    activity_ticket_mail:list=field(default_factory=list)
    meridian_compensation_mail:list=field(default_factory=list)
    achievements:dict=field(default_factory=dict)
    charm:dict=field(default_factory=dict)
    gift_generic:dict=field(default_factory=dict)
    effigy:dict=field(default_factory=dict)
    _social_revision:int=field(default=0,repr=False,compare=False)
    gift_local_controls:dict=field(default_factory=dict)
    story_quick:dict=field(default_factory=dict)
    quick_events:dict=field(default_factory=dict)
    rare_items:list=field(default_factory=list)
    cloud_city_items:list=field(default_factory=list)
    rare_collection:dict=field(default_factory=dict)
    rare_collection_themes:dict=field(default_factory=dict)
    rare_rewards:list=field(default_factory=list)
    rare_cond_rewards:list=field(default_factory=list)
    rare_merchants:dict=field(default_factory=dict)
    rare_wishes:dict=field(default_factory=dict)
    rare_exchange:dict=field(default_factory=dict)
    dual_career:dict=field(default_factory=dict)
    rare_backgrounds:list=field(default_factory=list)

    def __deepcopy__(self,memo):
        cls=self.__class__
        result=cls.__new__(cls)
        memo[id(self)]=result
        shallow=('receipts','cultivation_history','gm_history','shenbing_history')
        item_lists=('items','equipped','installed_bags','xinfa_fragments','wenxin_collection')
        for k,v in self.__dict__.items():
            if k in shallow and type(v) is dict:
                setattr(result,k,dict(v))
            elif k in item_lists and type(v) is list:
                setattr(result,k,[x.__deepcopy__(memo) if type(x) in (NormalItem,EquipmentItem) else _clone_plain(x,memo) for x in v])
            else:
                setattr(result,k,_clone_plain(v,memo))
        return result

_ATOMIC=(int,float,str,bool,type(None),bytes)

try:
    from td_native_rs import clone_plain as _rs_clone_plain, fast_json_dumps_pretty_bytes as _rs_json_dumps_pretty_bytes
except ImportError:
    _rs_clone_plain = None
    _rs_json_dumps_pretty_bytes = None

def _clone_plain(value,memo):
    """State 字段的分离副本：不可变标量共享，容器逐层重建。"""
    if _rs_clone_plain is not None:
        return _rs_clone_plain(value)
    kind=type(value)
    if kind in _ATOMIC:return value
    if kind is dict:
        out={};memo[id(value)]=out
        for key,item in value.items():
            out[key]=item if type(item)in _ATOMIC else _clone_plain(item,memo)
        return out
    if kind is list:
        out=[];memo[id(value)]=out
        append=out.append
        for item in value:append(item if type(item)in _ATOMIC else _clone_plain(item,memo))
        return out
    if kind is tuple:
        items=tuple(item if type(item)in _ATOMIC else _clone_plain(item,memo)for item in value)
        return value if all(new is old for new,old in zip(items,value))else items
    return copy.deepcopy(value,memo)

_COMBAT_DRAFT_MUTABLE = frozenset(('powers', 'ready_at', 'travel', 'shenbing_runtime', 'story_opening', 'achievements', 'world_experience'))

def copy_store_draft(state):
    """Detach a combat transaction draft from its live in-memory Store state.

    State.__deepcopy__ 保留 _social_revision，并把只增的 receipts/cultivation/
    gm/shenbing 历史字典做成浅拷贝；其余字段逐层分离。这样不必对 1.5MB 存档
    图做 pickle 往返，也不读写任何文件。
    """
    if os.environ.get('TD_DEFERRED_SAVE') == '1' and type(state) is State:
        result = State.__new__(State)
        memo = {id(state): result}
        for k, v in state.__dict__.items():
            if k in _COMBAT_DRAFT_MUTABLE:
                setattr(result, k, _clone_plain(v, memo))
            else:
                setattr(result, k, v)
        return result
    return copy.deepcopy(state)


def resource_power_draft(store,index,pair):
    """Detach only powers for a periodic resource commit.

    Deferred writeback proves unchanged top-level fields by object identity.
    A full deepcopy destroys that identity and forces the whole multi-megabyte
    state through validation every active second. Keep every other field on
    its immutable Store snapshot and copy only the small powers mapping.
    """
    state=store.state
    pair=tuple(pair)
    if type(state) is State and getattr(store,'_deferred_writeback_interval',0)>0:
        proposed=State.__new__(State)
        for key,value in state.__dict__.items():
            setattr(proposed,key,value)
        proposed.powers=dict(state.powers)
        proposed.powers[index]=pair
        return proposed
    proposed=copy.deepcopy(state)
    proposed.powers[index]=pair
    return proposed


def integer(n,lo,hi,label):
    if type(n) is not int or not lo<=n<=hi:raise PurchaseError('Invalid '+label)
    return n

def token(s,label,limit=128):
    if type(s) is not str or not 1<=len(s)<=limit or not re.fullmatch(r'[A-Za-z0-9_.:-]+',s):raise PurchaseError('Invalid '+label)
    return s

@lru_cache(maxsize=1)
def fish_templates():
    from identity_fishing_catalog import catalog
    return frozenset(int(r['nItemId']) for r in catalog().rows('Data.Table.Fish.FishTable','nFishId').values())

def row(item):
    if type(item) not in (NormalItem,EquipmentItem,native_ship_parts.ShipPartItem):raise PurchaseError('Unsupported item kind')
    values=asdict(item)
    if isinstance(item,NormalItem):
        if not item.fish_weight:values.pop('fish_weight')
        if not item.furniture_fs:values.pop('furniture_fs')
        if item.pet_pro is None:values.pop('pet_pro')
        if item.xinfa_fragment is None:values.pop('xinfa_fragment')
        if item.affix_card is None:values.pop('affix_card')
        if item.house_deed is None:values.pop('house_deed')
        if item.villa_furniture is None:values.pop('villa_furniture')
    if type(item)is EquipmentItem:
        if item.wenxin is None:values.pop('wenxin')
        if item.affixes:values['affixes']=list(item.affixes)
        else:values.pop('affixes')
        if item.affix_additions:values['affix_additions']=list(item.affix_additions)
        else:values.pop('affix_additions')
        if not item.affix_reset_id:values.pop('affix_reset_id')
    if not item.use_count:values.pop('use_count')
    if not item.expire_time:values.pop('expire_time')
    if not item.expire_duration:values.pop('expire_duration')
    return dict(kind='normal' if isinstance(item,NormalItem) else 'equipment',**values)

_VALIDATED_ITEM_POLICIES = set()


class PurchaseStore:
    def __init__(self,path,actor,policies,*,initial_items=(),initial_equipped=(),initial_powers=None,initial_ready_at=None,
                 initial_wallets=None,wall_clock=time.time,mono_clock=time.monotonic):
        self.path=Path(path);self._resolved_path=str(self.path.resolve())
        self.actor=integer(actor,1,2**64-1,'actor');self.policies=dict(policies)
        self.wall_clock=wall_clock;self.mono_clock=mono_clock
        self.initial_equipped=list(initial_equipped)
        _valid_cache=_VALIDATED_ITEM_POLICIES
        for tid,p in self.policies.items():
            if type(tid) is not int or not 1<=tid<=0xffffffff:raise PurchaseError('Invalid template')
            if p not in _valid_cache:
                self._policy(p)
                if type(p) is ItemPolicy:
                    _valid_cache.add(p)
        with purchase_save_guard:
            raw=read_purchase_save(self.path)
            self.persisted_sha256=_save_digest(raw)
            try:
                _st=self.path.stat()
                self._persisted_stat=(_st.st_mtime_ns,_st.st_size,disk_write_seq(self.path)) if raw is not None else None
            except OSError:
                self._persisted_stat=None
            self._noop_commit_eligible=False
            self._duel_recovery_enabled=False
            self._dirty=False
            self._flush_timer=None
            self._flush_io_lock=threading.Lock()
            self._last_flushed_state=None
            self._deferred_writeback_interval=2.0 if os.environ.get('TD_DEFERRED_SAVE')=='1' else 0.0
            self.social_revision=0
            if raw is None:
                from achievement_duel_store import has_pending
                if has_pending(self.path.parent,self.actor,self.path.name):
                    raise PurchaseError('待恢复胜利事件对应的角色存档缺失')
                initial_items=[replace(item,use_count=FINITE_USE_SOURCES[item.template_id])
                    if type(item)is NormalItem and item.template_id in FINITE_USE_SOURCES and not item.use_count else item for item in initial_items]
                self.state=State(list(initial_items),copy.deepcopy(initial_powers or {0:(280,280),1:(500,500)}),
                    dict(initial_ready_at or {}),dict(initial_wallets or {}),{},equipped=list(self.initial_equipped))
            else:
                if len(raw)>MAX_BYTES:raise PurchaseError('Purchase save exceeds size bound')
                try:doc=json.loads(raw.decode('utf-8'),object_pairs_hook=legacy.no_duplicate_keys)
                except (ValueError,UnicodeError) as e:raise PurchaseError('Malformed purchase save') from e
                if type(doc) is not dict:raise PurchaseError('Purchase save must be an object')
                if doc.get('schema')==legacy.SCHEMA:
                    previous=legacy.decode(doc,self.actor,self.wall_clock(),self.mono_clock())
                    restored=[replace(item,use_count=FINITE_USE_SOURCES[item.template_id])
                        if type(item)is NormalItem and item.template_id in FINITE_USE_SOURCES and not item.use_count else item for item in previous.items]
                    self.state=State(restored,previous.powers,previous.ready_at,dict(initial_wallets or {}),{},equipped=list(self.initial_equipped))
                else:self.state=self._decode(doc)
            self._validate(self.state)
            _live_stores.setdefault(self.path.resolve(),WeakSet()).add(self)

    def recover_duel_victories(self, *, manor_kill_counts=None):
        from achievement_duel_store import has_pending
        with purchase_save_guard:
            _recover_family_save(self.path.parent)
            self._duel_recovery_enabled=True
            if manor_kill_counts:
                from achievement_catalog import historical_count_requirements
                requirements = historical_count_requirements(212)
                counters = self.state.achievements.get('counters', {})
                if any(count > counters.get(key, 0) for event, count in manor_kill_counts.items()
                       for _, key in requirements[event]):
                    self._commit(copy.deepcopy(self.state), manor_kill_counts=manor_kill_counts)
                    return
            if has_pending(self.path.parent,self.actor,self.path.name):
                self._commit(copy.deepcopy(self.state))

    def _policy(self,p):
        if type(p) is not ItemPolicy or p.kind not in ('normal','equipment'):raise PurchaseError('Unsupported policy')
        integer(p.stack_limit,1,65535,'stack limit');integer(p.durability,0,2**32-1,'durability')
        if p.kind=='equipment' and p.stack_limit!=1:raise PurchaseError('Equipment cannot stack')
        if type(p.allowed_flags) is not tuple or not p.allowed_flags:raise PurchaseError('Invalid flags policy')
        for f in p.allowed_flags:integer(f,0,255,'allowed flag')
        integer(p.use_count,0,32767,'initial use count')

    def _items(self,rows,*,equipped=False,legacy_bag=False,fragments=False,ship_parts=False,allow_fish_weight=True,allow_use_count=True,allow_pet_pro=True,allow_xinfa_fragment=True,allow_affix_card=True,allow_lifetime=True,allow_house_deed=True,allow_furniture_fs=True,allow_affixes=False,legacy_finite_uses=False):
        limit=native_ship_parts.CAPACITY if ship_parts else 65536 if fragments else 128 if equipped else ORDINARY_SLOTS if legacy_bag else MAX_TOTAL_SLOTS
        if type(rows) is not list or len(rows)>limit:raise PurchaseError('Invalid equipment/bag size')
        result=[]
        for r in rows:
            if type(r) is not dict:raise PurchaseError('Invalid item row')
            values=dict(r);kind=values.pop('kind',None)
            if not allow_affixes and any(k in values for k in ('affixes','affix_additions','affix_reset_id')):raise PurchaseError('Equipment affixes require purchase schema280')
            if allow_affixes and kind=='equipment':
                for field in ('affixes','affix_additions'):
                    if field in values:
                        if type(values[field]) is not list:raise PurchaseError('Malformed saved equipment affixes')
                        values[field]=tuple(values[field])
            if not allow_furniture_fs and 'furniture_fs' in values:raise PurchaseError('Furniture fs requires purchase schema259')
            if not allow_house_deed and 'house_deed' in values:raise PurchaseError('House deed extension requires purchase schema211')
            if not allow_lifetime and ('expire_time'in values or 'expire_duration'in values):raise PurchaseError('Item lifetime requires purchase schema39')
            if not allow_affix_card and 'affix_card' in values:raise PurchaseError('Affix card extension requires purchase schema37')
            if not allow_xinfa_fragment and 'xinfa_fragment' in values:raise PurchaseError('Xinfa fragment extension requires purchase schema23')
            if not allow_pet_pro and 'pet_pro' in values:raise PurchaseError('Pet cage extension requires purchase schema18')
            if not allow_fish_weight and 'fish_weight' in values:raise PurchaseError('Fish weight requires current purchase schema')
            if not allow_use_count:
                if 'use_count' in values:raise PurchaseError('Use counters require purchase schema16')
                # Older schemas had no way to shoot/use these finite tools:
                # their common native counter was unconditionally encoded0.
                # Seed only original IdentityEquip tool templates once during
                # migration; version16 zero counters always remain depleted.
                from identity_tools import rows as original_tools
                tid=values.get('template_id');policy=self.policies.get(tid)
                if kind=='equipment' and tid in original_tools() and policy and policy.use_count:
                    values['use_count']=policy.use_count
            if legacy_finite_uses and kind=='normal' and values.get('template_id')in FINITE_USE_SOURCES and 'use_count'not in values:
                values['use_count']=FINITE_USE_SOURCES[values['template_id']]
            try:result.append({'normal':native_ship_parts.ShipPartItem if ship_parts else NormalItem,'equipment':EquipmentItem}[kind](**values))
            except (TypeError,KeyError) as e:raise PurchaseError('Malformed item row') from e
        if legacy_bag and any(type(i.position) is not int or not 0<=i.position<ORDINARY_SLOTS for i in result):raise PurchaseError('Invalid legacy ordinary bag position')
        return result

    def _validate(self,s,prev=None):
        if not isinstance(s,State) or type(s.items) is not list or type(s.equipped) is not list or len(s.equipped)>128:raise PurchaseError('Invalid state')
        if prev is None or s.social!=prev.social:
            try:social_state.validate(s.social,actor=self.actor)
            except ValueError as error:raise PurchaseError(str(error))from error
        if prev is None or s.partners!=prev.partners:
            try:partner_state.validate(s.partners)
            except ValueError as error:raise PurchaseError(str(error))from error
        if prev is None or s.children!=prev.children:
            try:child_state.validate(s.children)
            except ValueError as error:raise PurchaseError(str(error))from error
        if type(s.xinfa_fragments)is not list or len(s.xinfa_fragments)>65536:raise PurchaseError('Invalid Dongjian container9 size')
        if type(s.wenxin_collection)is not list or len(s.wenxin_collection)>COLLECTION_SLOTS:raise PurchaseError('Invalid 文心武学收藏容量')
        if prev is None or s.furniture!=prev.furniture or s.villa_templates!=prev.villa_templates or s.villa_schemes!=prev.villa_schemes or s.villa_furniture!=prev.villa_furniture or s.sumeru_furniture!=prev.sumeru_furniture:
            from housing_furniture import BLUEPRINT_BY_FURNITURE,MAX_COUNT
            from housing_template_books import (AUTO_TEMPLATE_ONE_FURNITURE, assets as villa_book_assets,
                                                 validate_templates, unlock_books)
            from housing_villa_catalog import furniture as villa_catalog_furniture, variant_materials, level_materials
            villa_catalog = villa_catalog_furniture()
            if type(s.furniture) is not dict or any(type(tid) is not int or
                    (tid not in BLUEPRINT_BY_FURNITURE and tid not in villa_book_assets()[1]
                     and tid not in AUTO_TEMPLATE_ONE_FURNITURE
                     and tid not in variant_materials()
                     and tid not in level_materials()
                     and tid not in native_island_effigy.warehouse_ids()
                     and str(tid) not in unlock_books()['recipes']
                     and not (tid in villa_catalog and villa_catalog[tid].get('bVillaOnly') == 'TRUE'))
                    for tid in s.furniture):
                raise PurchaseError('Invalid housing furniture catalog')
            try:validate_templates(s.villa_templates)
            except ValueError as error:raise PurchaseError(str(error))from error
            from housing_villa_schemes import validate as validate_villa_schemes
            try:validate_villa_schemes(s.villa_schemes)
            except ValueError as error:raise PurchaseError(str(error))from error
            for amount in s.furniture.values():
                integer(amount,0,MAX_COUNT,'housing furniture count')
            if s.villa_furniture != {}:
                from housing_villa_placement import validate as validate_villa_furniture
                try:validate_villa_furniture(s.villa_furniture,s.furniture)
                except ValueError as error:raise PurchaseError(str(error))from error
            if s.sumeru_furniture != {}:
                from housing_sumeru_placement import validate as validate_sumeru_furniture
                try:validate_sumeru_furniture(s.sumeru_furniture,s.furniture,self.actor)
                except ValueError as error:raise PurchaseError(str(error))from error
        if prev is None or s.identity!=prev.identity or s.bag_slots!=prev.bag_slots or s.bag_expansion_history!=prev.bag_expansion_history or s.installed_bags!=prev.installed_bags or s.partners!=prev.partners:
            from native_bag_expansion import capacity,validate_history as validate_bag_history
            try:
                identity_state.validate_progress(s.identity)
                if type(s.bag_slots) is not int or s.bag_slots!=capacity(s):raise ValueError('Bag capacity differs from original bags and pet skills')
                validate_bag_history(s.bag_expansion_history)
            except ValueError as error:raise PurchaseError(str(error)) from error
        if len(s.items)>total_slots(s.bag_slots):raise PurchaseError('Invalid expanded bag size')
        _cached_guids=getattr(self,'_cached_bag_guids',None)
        _bags_unchanged=(prev is not None and _cached_guids is not None and s.bag_slots==prev.bag_slots and s.items==prev.items
            and s.equipped==prev.equipped and s.installed_bags==prev.installed_bags
            and s.xinfa_fragments==prev.xinfa_fragments and s.wenxin_collection==prev.wenxin_collection
            and s.rare_items==prev.rare_items and s.cloud_city_items==prev.cloud_city_items)
        if _bags_unchanged:
            guids=set(_cached_guids)
        else:
            from native_rare_bag import validate as validate_rare_items
            slots=set();guids=validate_rare_items(s.rare_items,self.policies)
            cloud_guids=native_cloud_city_bag.validate(s.cloud_city_items,self.policies)
            if guids & cloud_guids:raise PurchaseError('Duplicate GUID across special bags')
            guids.update(cloud_guids)
            for item,is_equipped,is_installed,is_fragment,in_collection in ([(i,False,False,False,False) for i in s.items]+
                    [(i,True,False,False,False) for i in s.equipped]+[(i,False,True,False,False) for i in s.installed_bags]+
                    [(i,False,False,True,False)for i in s.xinfa_fragments]+[(i,False,False,False,True)for i in s.wenxin_collection]):
                if is_equipped and type(item) is not EquipmentItem:raise PurchaseError('Only equipment may occupy equipment container')
                if is_fragment and (type(item)is not NormalItem or item.subtype!=13):raise PurchaseError('Only original Xinfa fragments may occupy container9')
                if in_collection and (type(item)is not EquipmentItem or item.wenxin is None):raise PurchaseError('武学收藏必须是已鉴定文心武学')
                r=row(item);p=self.policies.get(item.template_id)
                integer(item.template_id,1,2**32-1,'template')
                if p is None or r['kind']!=p.kind:raise PurchaseError('Unknown item template or kind')
                integer(item.guid,1,2**64-1,'GUID');integer(item.position,0,COLLECTION_SLOTS-1 if in_collection else 65535 if is_fragment else 7 if is_installed else 255 if is_equipped else total_slots(s.bag_slots)-1,'position')
                if not (is_equipped or is_installed or is_fragment or in_collection) and not valid_item_position(item,item.position,s.bag_slots):raise PurchaseError('Invalid original ordinary/special bag position')
                integer(item.flags,0,255,'flag')
                integer(item.use_count,0,p.use_count,'remaining item uses')
                integer(item.expire_time,0,2**32-1,'item expire time')
                integer(item.expire_duration,0,2**32-1,'item expire duration')
                containers=(COLLECTION_CONTAINER,) if in_collection else (9,) if is_fragment else (3,) if is_installed else (1,7,8,52) if is_equipped else (2,)
                if type(item.container) is not int or item.container not in containers or item.flags not in p.allowed_flags:raise PurchaseError('Container or binding policy')
                if type(item)is EquipmentItem and item.wenxin is not None:
                    if item.container not in (2,COLLECTION_CONTAINER) or item.lingshi is not None:raise PurchaseError('Invalid 文心武学 container or extension')
                    from wenxin_item import validate_item as validate_wenxin
                    try:validate_wenxin(item.template_id,item.wenxin)
                    except ValueError as error:raise PurchaseError(str(error)) from error
                if item.container in (1,8):
                    if item.lingshi is not None:raise PurchaseError('Invalid ordinary equipment slot/extension')
                    if item.position>=16:
                        from native_equipment_catalog import catalog as equipment_catalog
                        try:appearance=equipment_catalog().row(item.template_id)
                        except ValueError as error:raise PurchaseError('Unknown physical appearance')from error
                        if (not appearance.get('legacy_appearance')or item.position not in appearance['allowed_slots']or item.container not in appearance['allowed_containers']or
                            bool(item.expire_time)!=(appearance['expire_type'] in (2,3))or item.expire_duration or not(item.flags&1)):raise PurchaseError('Invalid original physical appearance/clock')
                if item.container==7:
                    from identity_tools import row as tool_row
                    try:
                        resource=tool_row(item.template_id)
                        if item.lingshi is not None or item.position not in resource['equipment']['positions']:raise ValueError('Identity tool slot mismatch')
                    except ValueError as error:raise PurchaseError('Invalid original identity equipment') from error
                if item.container==52:
                    if item.lingshi is None or item.position>=12:raise PurchaseError('Invalid Lingshi equipment slot')
                    from native_lingshi_catalog import tables,enum_slot,validate_template_item
                    try:
                        validate_template_item(item.template_id,item.lingshi)
                        template=next(r for r in tables()['LingshiTable'] if int(r['iItemId'])==item.template_id)
                        if enum_slot(template['eSlotType'])!=item.position:raise ValueError('Lingshi slot mismatch')
                    except (ValueError,StopIteration) as error:raise PurchaseError('Invalid original Lingshi slot/template') from error
                slot=(item.container,item.position)
                if slot in slots or item.guid in guids:raise PurchaseError('Duplicate GUID/slot')
                slots.add(slot);guids.add(item.guid)
                if p.kind=='normal':
                    integer(item.count,1,p.stack_limit,'stack count')
                    integer(item.furniture_fs,-2**31,2**31-1,'furniture fs')
                    if item.subtype not in (0,1,2,13,14,15,17) or type(item.subtype) is not int:raise PurchaseError('Unsupported normal extension')
                    if type(item) is not NormalItem:raise PurchaseError('Ship part extension requires the ship-part warehouse')
                    if item.subtype==2:
                        from housing_deed_item import validate_item
                        try:validate_item(item)
                        except ValueError as error:raise PurchaseError(str(error)) from error
                    elif item.house_deed is not None:raise PurchaseError('House deed data on unrelated normal extension')
                    if item.subtype==14:
                        from housing_villa_item import validate_item
                        try:validate_item(item)
                        except ValueError as error:raise PurchaseError(str(error))from error
                    elif item.villa_furniture is not None:raise PurchaseError('Villa furniture data on unrelated normal extension')
                    if item.subtype==15:
                        from affix_card_item import validate_item
                        try:validate_item(item.template_id,item.affix_card)
                        except ValueError as error:raise PurchaseError(str(error))from error
                    elif item.affix_card is not None:raise PurchaseError('Affix card data on unrelated normal extension')
                    if item.subtype==13:
                        from xinfa_fragment_item import validate_item
                        try:
                            validate_item(item.template_id,item.xinfa_fragment)
                            if item.count!=1 or item.fish_weight or item.use_count:raise ValueError('Xinfa fragment must be an independent original extended item')
                        except ValueError as error:raise PurchaseError(str(error))from error
                    elif item.xinfa_fragment is not None:raise PurchaseError('Xinfa fragment data on unrelated normal extension')
                    if item.subtype==17:
                        from identity_pet_cage_extension import validate_item
                        try:
                            validate_item(item.template_id,item.pet_pro)
                            if item.count!=1 or item.fish_weight or item.use_count:raise ValueError('Pet cage must be an independent original extended item')
                            if any(item.pet_pro[k]!=self.actor for k in ('invitor_actor','acceptor_actor')):raise ValueError('Foreign local pet cage owner')
                        except ValueError as error:raise PurchaseError(str(error)) from error
                    elif item.pet_pro is not None:raise PurchaseError('Pet data on non-pet normal extension')
                    integer(item.fish_weight,0,2**31-1,'fish weight')
                    if item.fish_weight:
                        if item.template_id not in fish_templates():raise PurchaseError('Weight on nonfish template')
                else:
                    integer(item.durability,0,p.durability,'item durability')
                    from identity_craft_affixes import validate_item_fields as validate_affixes
                    try:validate_affixes(item.affixes,item.affix_additions,item.affix_reset_id)
                    except ValueError as error:raise PurchaseError(str(error))from error
                    if item.lingshi is not None:
                        from lingshi_protocol import validate_item
                        try:validate_item(item.lingshi)
                        except ValueError as error:raise PurchaseError(str(error)) from error
            self._cached_bag_guids=frozenset(guids)
        if type(s.wallets) is not dict:raise PurchaseError('Invalid wallets')
        for k,v in s.wallets.items():token(k,'currency',64);integer(v,0,MAX_MONEY,'balance')
        if type(s.receipts) is not dict or len(s.receipts)>MAX_RECEIPTS:raise PurchaseError('Receipt bound')
        receipt_cache=getattr(self,'_validated_receipts',None)
        if receipt_cache is None:receipt_cache={};self._validated_receipts=receipt_cache
        for k,r in s.receipts.items():
            if receipt_cache.get(k) is r:continue
            token(k,'request token')
            lines=self._receipt_lines(r)
            if 'furniture_craft' in r and re.fullmatch(r'furniture[.]craft[.][0-9a-f]{64}',k) is None:
                raise PurchaseError('Invalid furniture craft request token')
            if 'ranking_credits' in r and re.fullmatch(r'ranking[.][1-9][0-9]*[.][1-9][0-9]*[.]'+str(self.actor),k) is None:
                raise PurchaseError('Invalid ranking credit request token')
            for line in lines:
                self._offer(Offer(**{a:line[a] for a in ('product_id','template_id','pack_count','currency','unit_price','flags','purchase_limit')}))
                integer(line['quantity'],1,65535,'receipt quantity')
        receipt_cache.clear();receipt_cache.update(s.receipts)
        if type(s.fashion_owned) is not dict or len(s.fashion_owned)>20000:raise PurchaseError('Invalid owned fashion count')
        for fashion,expiry in s.fashion_owned.items():
            integer(fashion,1,2**31-1,'fashion ID');integer(expiry,0,2**31-1,'fashion expiry')
        if type(s.fashion_sets) is not dict or len(s.fashion_sets)>30:raise PurchaseError('Invalid fashion set count')
        from fashion_protocol import validate_set_wire
        for index,encoded in s.fashion_sets.items():
            integer(index,1,30,'fashion set index')
            # Native names are variable-length C strings on the wire. Only a
            # broad allocation guard belongs here; the audited codec owns all
            # precise size/name/adjustment bounds.
            if type(encoded) is not str or not 1<=len(encoded)<=8192 or len(encoded)%2 or not re.fullmatch('[0-9a-f]+',encoded):
                raise PurchaseError('Fashion set must be canonical lowercase hex')
            try:validate_set_wire(bytes.fromhex(encoded))
            except ValueError as error:raise PurchaseError('Invalid native fashion set wire') from error
        integer(s.fashion_active,0,30,'active fashion set')
        if s.fashion_active and s.fashion_active not in s.fashion_sets:raise PurchaseError('Active fashion set is not saved')
        from fashion_dye_state import validate as validate_dyes,validate_tie_records
        try:
            validate_dyes(s.fashion_dyes)
            validate_tie_records(s.fashion_tie_dyes)
            if s.fashion_tie_patterns!=[]:
                from native_fashion_tie_dye import validate_unlocked
                validate_unlocked(s.fashion_tie_patterns)
        except ValueError as error:raise PurchaseError('Invalid wardrobe dyes: '+str(error))from error
        from fashion_advance_catalog import validate_progress as validate_fashion_advance
        try:validate_fashion_advance(s.fashion_advance)
        except ValueError as error:raise PurchaseError(str(error))from error
        from native_fashion_upgrade import validate as validate_mount_upgrades
        try:validate_mount_upgrades(s.fashion_upgrades)
        except ValueError as error:raise PurchaseError(str(error))from error
        from native_fashion_renew import validate as validate_fashion_renews
        try:validate_fashion_renews(s.fashion_renews)
        except ValueError as error:raise PurchaseError(str(error))from error
        from native_fashion_shenchi_upgrade import validate as validate_fashion_set_upgrades
        try:validate_fashion_set_upgrades(s.fashion_set_upgrades)
        except ValueError as error:raise PurchaseError(str(error))from error
        from gift_pity_rules import validate as validate_gift_pity
        try:validate_gift_pity(s.gift_pity)
        except ValueError as error:raise PurchaseError(str(error))from error
        from gift_generic_batch_rules import validate as validate_generic_gifts
        try:validate_generic_gifts(s.gift_generic)
        except ValueError as error:raise PurchaseError(str(error))from error
        from gift_local_control_rules import validate as validate_local_controls
        try:validate_local_controls(s.gift_local_controls)
        except ValueError as error:raise PurchaseError(str(error))from error
        integer(s.next_guid,1,2**64-1,'next GUID')
        if type(s.gm_history) is not dict or len(s.gm_history)>4096:raise PurchaseError('GM history capacity exceeded')
        gm_cache=getattr(self,'_validated_gm_history',None)
        if gm_cache is None:gm_cache={};self._validated_gm_history=gm_cache
        for key,entry in s.gm_history.items():
            if gm_cache.get(key) is entry:continue
            token(key,'GM request')
            if type(entry) is not dict or set(entry)!={'command','result'}:raise PurchaseError('Invalid GM history')
            if type(entry['command']) is not dict or type(entry['result']) is not dict:raise PurchaseError('Invalid GM record')
            if len(json.dumps(entry,allow_nan=False))>8192:raise PurchaseError('Oversized GM record')
        gm_cache.clear();gm_cache.update(s.gm_history)
        if native_cloud_city_bag.exchange_count(s.gm_history)>native_cloud_city_bag.LIMIT:
            raise PurchaseError('时光·云舒兑换次数超过角色上限')
        # 机制闭场与角色HP同事务校验；先验证实际资源结构。
        self._legacy_shell(s,self.wall_clock(),self.mono_clock())
        try:
            validate_progress(s.shenbing);validate_history(s.shenbing_history)
            if type(s.shenbing_runtime)is not dict:raise ValueError('Invalid ShenBing combat runtime')
            if s.shenbing_runtime:
                from native_shenbing_combat_runtime import validate_runtime
                validate_runtime(s.shenbing_runtime,actor=self.actor)
            cultivation_state.validate_progress(s.cultivation)
            cult_cache=getattr(self,'_validated_cult_history',None)
            if cult_cache is None:cult_cache={};self._validated_cult_history=cult_cache
            if type(s.cultivation_history) is not dict or len(s.cultivation_history)>4096:
                cultivation_state.validate_history(s.cultivation_history)
            else:
                changed_cult={k:v for k,v in s.cultivation_history.items() if cult_cache.get(k) is not v}
                if changed_cult:cultivation_state.validate_history(changed_cult)
                cult_cache.clear();cult_cache.update(s.cultivation_history)
            loadout=s.cultivation['fusion'].get('loadout')
            if loadout is not None and plan_item_error(loadout,{item.guid:item.template_id for item in s.wenxin_collection}):
                raise ValueError('文心方案包含不存在或心境不匹配的收藏武学')
            from native_canpian import validate_saved as validate_canpian
            validate_canpian(s.cultivation['xinfa'],s.xinfa_fragments)
            travel_state.validate(s.travel,actor=self.actor,player_hp=s.powers[0][0],source_version=VERSION)
            from family_drunk_state import validate_travel_receipts
            validate_travel_receipts(s.social['drunk_challenge'],s.travel)
            if 'portable_shop_buybacks' in s.identity['activities']:
                from native_pet_shop_sales import validate_saved_items
                validate_saved_items(self, s, guids)
            from personal_mail import validate_items as validate_mail_items
            validate_mail_items(self, s, guids)
            housing_construction.validate(s.legacy_house, guids)
            native_ship_owner.validate(s.ships)
            native_sailing_quests.validate(s.sailing_quests, s.sailing_discoveries, s.sailing_achievements,
                                           s.sailing_investment)
            native_ship_parts.validate_warehouse(s.ship_parts,self.policies,guids,s.ships,s.sailing_achievements)
            native_recovery_medicine.validate(s.medicine_recoveries)
            skill_book_state.validate(s.skill_books)
            fitting_lottery_state.validate(s.fitting_lottery)
            fashion_encore_state.validate(s.fashion_encore)
            from wardrobe_achievements import validate_completed
            validate_completed(s.wardrobe_achievements)
            from island_profit_state import validate as validate_island_profit
            validate_island_profit(s.island_profit)
            from gongli_achievements import validate_completed as validate_gongli
            validate_gongli(s.gongli_achievements)
            achievement_state.validate(s.achievements)
            native_island_effigy.validate(s.effigy)
            if (native_sailing_quests.RANK in native_sailing_quests.completed_quests(s.sailing_quests)
                    or s.sailing_quests.get('quest') == native_sailing_quests.RANK and s.sailing_quests['bits']):
                from achievement_progress import levels
                if levels(s)[3][0] < 3:
                    raise ValueError('航海等级不足，无法保存已完成的皇商要求')
            charm_state.validate(s)
            rare_collection_state.validate(s.rare_collection)
            rare_cond_rewards.validate(s)
            rare_collection_state.validate_themes(s)
            rare_collection_state.validate_backgrounds(s.rare_backgrounds)
            rare_rewards.validate(s)
            rare_merchant_rules.validate(s.rare_merchants)
            rare_wish_state.validate(s)
            rare_exchange_state.validate(s.rare_exchange,self.actor)
            if s.achievements:
                from achievement_progress import completed
                from wardrobe_title import TITLE,owns_title
                general={int(aid) for aid in s.achievements['completed']}
                if general & (s.wardrobe_achievements.keys() | s.gongli_achievements.keys() | s.sailing_achievements.keys()) or len(completed(s))>achievement_state.MAX_COMPLETIONS:
                    raise PurchaseError('成就完成记录重复或超过原协议容量')
                acquired={int(key)for key in s.achievements['titles']}
                if owns_title(s.fashion_owned):acquired.add(TITLE)
                if any(title and title not in acquired for title in s.achievements['selected_titles']):
                    raise PurchaseError('不能佩戴尚未获得的成就称号')
            from wardrobe_title import validate_slot
            validate_slot(s.wardrobe_title_slot,s.fashion_owned)
            weekly_calendar_state.validate(s.weekly_calendar)
            actor_experience_state.validate(s.actor_experience)
            daily_calendar_state.validate(s.daily_calendar)
            welfare_state.validate(s.welfare)
            world_experience_state.validate(s.world_experience)
            force_calendar_state.validate(s.force_calendar)
            force_reputation.validate_wallets(s.wallets)
            actor_activity_state.validate(s.actor_activity)
            force_completion_state.validate(s.force_completion)
            renown_state.validate(s.renown)
            force_ordinary_state.validate(s.force_ordinary)
            from story_opening import validate as validate_story
            from native_story_quick import validate as validate_story_quick, completed_ids as quick_completed
            validate_story_quick(s.story_quick)
            from native_quick_events import validate as validate_quick_events, completed_quests
            validate_quick_events(s.quick_events)
            validate_story(s.story_opening,quick_committed=quick_completed(s.story_quick)|completed_quests(s.quick_events))
            from actor_experience_rewards import validate_journals
            validate_journals(s,self.actor)
            if s.career_transfer!={}:
                from career_transfer_store import validate as validate_transfer
                validate_transfer(s.career_transfer)
            if s.dual_career!={}:
                from dual_career_state import validate as validate_dual
                validate_dual(s.dual_career,s.career_transfer)
            if s.head_print!={}:
                from native_head_print import validate as validate_head_print
                validate_head_print(s.head_print)
            if s.avatar_frame:
                from native_avatar_frame import validate_avatar_frame
                validate_avatar_frame(s.avatar_frame)
            if s.card_background:
                from native_avatar_frame import validate_background
                validate_background(s.card_background)
            if s.head_images!={}:
                from native_avatar_frame import validate_head_images
                validate_head_images(s.head_images)
            from activity_ticket_recycling import validate as validate_ticket_mail
            validate_ticket_mail(s.activity_ticket_mail)
            from meridian_item_compensation import validate as validate_meridian_compensation_mail
            validate_meridian_compensation_mail(s.meridian_compensation_mail)
            if s.wallpapers!=[]:
                from housing_wallpaper import validate as validate_wallpapers
                validate_wallpapers(s.wallpapers)
            if s.appearance_unlocks!=[]:
                from native_appearance_unlock import validate as validate_appearance_unlocks
                validate_appearance_unlocks(s.appearance_unlocks)
            if s.medals!={}:
                from native_medals import validate as validate_medals
                validate_medals(s.medals)
            if s.medal_challenges!={}:
                from native_medal_challenges import validate as validate_medal_challenges
                validate_medal_challenges(s.medal_challenges)
            if s.medal_challenge_progress!={}:
                from native_medal_challenges import validate_progress as validate_medal_challenge_progress
                validate_medal_challenge_progress(s.medal_challenge_progress,s.medal_challenges)
            if s.photo_weather!=[]:
                from native_photo_weather import validate as validate_photo_weather
                validate_photo_weather(s.photo_weather)
            if s.footprints!={}:
                from native_footprints import validate as validate_footprint
                validate_footprint(s.footprints)
            from native_bliss_flower import validate as validate_bliss_flower
            validate_bliss_flower(s.bliss_flower_started_at)
            from native_firework_ashes import validate as validate_firework_ashes
            validate_firework_ashes(s.firework_ashes)
            from native_hair_palette import validate as validate_palettes
            validate_palettes(s.fashion_palettes,s.next_guid)
            membership_state.validate(s.membership)
            monthly_welfare_state.validate(s.monthly_welfare)
            gift_cooldowns.validate(s.gift_ready_at,self.mono_clock())
            if s.treasure_gift_draws!={}:
                from gift_weighted_rules import validate_treasure_draws
                validate_treasure_draws(s.treasure_gift_draws)
            if s.fashion_lot!={}:
                from fashion_wenxin_reading import validate_saved as validate_fashion_lot
                validate_fashion_lot(s.fashion_lot)
            if 'music_local_gain' in s.identity['activities']:
                from identity_music_local_gain import validate_state as validate_music_gain
                validate_music_gain(s.identity['activities']['music_local_gain'],actor=self.actor)
            if 'pet_propagation' in s.identity['activities']:
                from native_identity_pet_propagation import validate_state as validate_pet_propagation
                validate_pet_propagation(s.identity['activities']['pet_propagation'],actor=self.actor)
            if 'escort_local_supply' in s.identity['activities']:
                from identity_escort_local_supply import validate_state as validate_escort_supply
                validate_escort_supply(s.identity['activities']['escort_local_supply'],actor=self.actor)
        except ValueError as error:raise PurchaseError(str(error)) from error

    def _legacy_shell(self,s,wall,mono):
        if type(s.powers) is not dict or set(s.powers)not in({0,1},{0,1,4}) or any(type(k) is not int for k in s.powers):raise PurchaseError('Expected HP/MP with optional XP4 powers')
        if not math.isfinite(wall) or not math.isfinite(mono) or min(wall,mono)<0:raise PurchaseError('Invalid clock')
        cooldowns={}
        for tid,deadline in s.ready_at.items():
            if type(tid) is not int or tid not in legacy.COOLDOWNS or type(deadline) not in (int,float) or not math.isfinite(deadline) or deadline<0:raise PurchaseError('Invalid cooldown')
            remaining=max(0,deadline-mono)
            if remaining>legacy.COOLDOWNS[tid]+.001:raise PurchaseError('Cooldown bound')
            if remaining:cooldowns[str(tid)]=wall+remaining
        shell=dict(schema=legacy.SCHEMA,version=1,actor_id=self.actor,bag_slots=ORDINARY_SLOTS,saved_at=wall,
            items=[],powers={str(k):list(s.powers[k]) for k in (0,1)},cooldowns=cooldowns)
        legacy.decode(shell,self.actor,wall,mono)
        if 4 in s.powers:
            from native_power4 import validated_pair
            try:shell['powers']['4']=list(validated_pair(s.powers[4]))
            except ValueError as error:raise PurchaseError(str(error))from error
        return shell

    def _decode(self,d):
        expected={'schema','version','actor_id','bag_slots','saved_at','items','powers','cooldowns','wallets','receipts','next_guid'}
        if type(d) is not dict or d.get('schema')!=SCHEMA or type(d.get('version')) is not int or not 2<=d['version']<=VERSION:
            raise PurchaseError('Unsupported purchase schema')
        if d['version']>=3:expected.add('equipped')
        if d['version']>=4:expected.add('fashion_owned')
        if d['version']>=5:expected.update(('fashion_sets','fashion_active'))
        if d['version']>=6:expected.add('gm_history')
        if d['version']>=7:expected.update(('shenbing','shenbing_history'))
        if d['version']>=8:expected.update(('cultivation','cultivation_history'))
        if d['version']>=9:expected.add('travel')
        if d['version']>=15:expected.add('identity')
        if d['version']>=17:expected.update(('installed_bags','bag_expansion_history'))
        if d['version']>=20:expected.add('skill_books')
        if d['version']>=21:expected.add('shenbing_runtime')
        if d['version']>=23:expected.add('xinfa_fragments')
        if d['version']>=26:expected.add('fitting_lottery')
        if d['version']>=27:expected.add('fashion_encore')
        if d['version']>=28:expected.add('weekly_calendar')
        if d['version']>=29:expected.add('actor_experience')
        if d['version']>=30:expected.add('daily_calendar')
        if d['version']>=31:expected.add('welfare')
        if d['version']>=32:expected.add('fashion_dyes')
        if d['version']>=33:expected.add('membership')
        if d['version']>=34:expected.add('monthly_welfare')
        if d['version']>=41:expected.add('gift_cooldowns')
        if d['version']>=42:expected.add('world_experience')
        if d['version']>=43:expected.add('force_calendar')
        if d['version']>=44:expected.add('actor_activity')
        if d['version']>=45:expected.add('force_completion')
        if d['version']>=46:expected.add('renown')
        if d['version']>=47:expected.add('force_ordinary')
        if d['version']>=50:expected.add('social')
        if d['version']>=51:expected.add('partners')
        if d['version']>=53:expected.add('children')
        if d['version']>=54:expected.add('story_opening')
        if d['version']>=57 and 'wardrobe_achievements' in d:expected.add('wardrobe_achievements')
        if d['version']>=58 and 'island_profit' in d:expected.add('island_profit')
        if d['version']>=59 and 'gongli_achievements' in d:expected.add('gongli_achievements')
        if d['version']>=achievement_state.SAVE_VERSION and 'achievements' in d:expected.add('achievements')
        if d['version']>=charm_state.SAVE_VERSION and 'charm' in d:expected.add('charm')
        if d['version']>=63 and 'wardrobe_title_slot' in d:expected.add('wardrobe_title_slot')
        if d['version']>=68 and 'treasure_gift_draws' in d:expected.add('treasure_gift_draws')
        if d['version']>=76 and 'wenxin_collection' in d:expected.add('wenxin_collection')
        if d['version']>=103 and 'furniture' in d:expected.add('furniture')
        if d['version']>=203 and 'sumeru_furniture' in d:expected.add('sumeru_furniture')
        if d['version']>=106 and 'career_transfer' in d:expected.add('career_transfer')
        if d['version']>=DUAL_CAREER_SAVE_VERSION and 'dual_career' in d:expected.add('dual_career')
        if d['version']>=109 and 'head_print' in d:expected.add('head_print')
        if d['version']>=113 and 'wallpapers' in d:expected.add('wallpapers')
        if d['version']>=housing_construction.SAVE_VERSION and 'legacy_house' in d:expected.add('legacy_house')
        if d['version']>=native_ship_owner.SAVE_VERSION and 'ships' in d:expected.add('ships')
        if d['version']>=native_ship_parts.SAVE_VERSION and 'ship_parts' in d:expected.add('ship_parts')
        if d['version']>=native_sailing_quests.SAVE_VERSION and 'sailing_quests' in d:expected.add('sailing_quests')
        if d['version']>=native_sailing_quests.QUANZHOU_SAVE_VERSION:
            expected.update({'sailing_discoveries', 'sailing_achievements'} & d.keys())
        if d['version']>=native_sailing_quests.INVESTMENT_SAVE_VERSION and 'sailing_investment' in d:expected.add('sailing_investment')
        if d['version']>=native_recovery_medicine.SAVE_VERSION and 'medicine_recoveries' in d:expected.add('medicine_recoveries')
        if d['version']>=212 and 'appearance_unlocks' in d:expected.add('appearance_unlocks')
        if d['version']>=116 and 'medals' in d:expected.add('medals')
        if d['version']>=117 and 'medal_challenges' in d:expected.add('medal_challenges')
        if d['version']>=MEDAL_CHALLENGE_PROGRESS_SAVE_VERSION and 'medal_challenge_progress' in d:expected.add('medal_challenge_progress')
        if d['version']>=122 and 'photo_weather' in d:expected.add('photo_weather')
        if 123<=d['version']<158 and 'footprint' in d:expected.add('footprint')
        if d['version']>=158 and 'footprints' in d:expected.add('footprints')
        if d['version']>=124 and 'bliss_flower_started_at' in d:expected.add('bliss_flower_started_at')
        if d['version']>=125 and 'fashion_palettes' in d:expected.add('fashion_palettes')
        if d['version']>=128 and 'villa_templates' in d:expected.add('villa_templates')
        if d['version']>=254 and 'villa_furniture' in d:expected.add('villa_furniture')
        if d['version']>=VILLA_SCHEME_SAVE_VERSION and 'villa_schemes' in d:expected.add('villa_schemes')
        if d['version']>=131 and 'fashion_advance' in d:expected.add('fashion_advance')
        if d['version']>=133 and 'gift_pity' in d:expected.add('gift_pity')
        if d['version']>=GENERIC_GIFT_SAVE_VERSION and 'gift_generic' in d:expected.add('gift_generic')
        if d['version']>=LOCAL_GIFT_CONTROL_SAVE_VERSION and 'gift_local_controls' in d:expected.add('gift_local_controls')
        if d['version']>=STORY_QUICK_SAVE_VERSION and 'story_quick' in d:expected.add('story_quick')
        if d['version']>=QUICK_EVENT_SAVE_VERSION and 'quick_events' in d:expected.add('quick_events')
        if d['version']>=RARE_BAG_SAVE_VERSION and 'rare_items' in d:expected.add('rare_items')
        if d['version']>=native_cloud_city_bag.SAVE_VERSION and 'cloud_city_items' in d:expected.add('cloud_city_items')
        if d['version']>=rare_collection_state.SAVE_VERSION and 'rare_collection' in d:expected.add('rare_collection')
        if d['version']>=rare_collection_state.THEME_SAVE_VERSION and 'rare_collection_themes' in d:expected.add('rare_collection_themes')
        if d['version']>=rare_collection_state.BACKGROUND_SAVE_VERSION and 'rare_backgrounds' in d:expected.add('rare_backgrounds')
        if d['version']>=rare_rewards.SAVE_VERSION and 'rare_rewards' in d:expected.add('rare_rewards')
        if d['version']>=rare_cond_rewards.SAVE_VERSION and 'rare_cond_rewards' in d:expected.add('rare_cond_rewards')
        if d['version']>=rare_merchant_rules.SAVE_VERSION and 'rare_merchants' in d:expected.add('rare_merchants')
        if d['version']>=rare_wish_state.SAVE_VERSION and 'rare_wishes' in d:expected.add('rare_wishes')
        if d['version']>=rare_exchange_state.SAVE_VERSION and 'rare_exchange' in d:expected.add('rare_exchange')
        if d['version']>=native_island_effigy.SAVE_VERSION and 'effigy' in d:expected.add('effigy')
        if d['version']>=135 and 'firework_ashes' in d:expected.add('firework_ashes')
        if d['version']>=148 and 'fashion_tie_dyes' in d:expected.add('fashion_tie_dyes')
        if d['version']>=148 and 'fashion_tie_patterns' in d:expected.add('fashion_tie_patterns')
        if d['version']>=151 and 'fashion_lot' in d:expected.add('fashion_lot')
        if d['version']>=152 and 'fashion_upgrades' in d:expected.add('fashion_upgrades')
        if d['version']>=152 and 'fashion_renews' in d:expected.add('fashion_renews')
        if d['version']>=FASHION_SET_UPGRADE_SAVE_VERSION and 'fashion_set_upgrades' in d:expected.add('fashion_set_upgrades')
        if d['version']>=155 and 'avatar_frame' in d:expected.add('avatar_frame')
        if d['version']>=168 and 'card_background' in d:expected.add('card_background')
        if d['version']>=HEAD_IMAGE_SAVE_VERSION and 'head_images' in d:expected.add('head_images')
        if d['version']>=176 and 'activity_ticket_mail' in d:expected.add('activity_ticket_mail')
        if d['version']>=206 and 'meridian_compensation_mail' in d:expected.add('meridian_compensation_mail')
        if set(d)!=expected:raise PurchaseError('Invalid purchase schema fields')
        if d['actor_id']!=self.actor or type(d['actor_id']) is not int:raise PurchaseError('Foreign actor save')
        shell={k:d[k] for k in ('actor_id','bag_slots','saved_at','powers','cooldowns')}
        if type(shell['powers'])is not dict or set(shell['powers'])not in({'0','1'},{'0','1','4'}):raise PurchaseError('Expected HP/MP with optional XP4 powers')
        has_xp4='4'in shell['powers'];xp4=shell['powers'].get('4');shell['powers']={k:shell['powers'][k]for k in('0','1')}
        if d['version']>=17:shell['bag_slots']=ORDINARY_SLOTS
        shell.update(schema=legacy.SCHEMA,version=1,items=[])
        previous=legacy.decode(shell,self.actor,self.wall_clock(),self.mono_clock())
        if has_xp4:
            from native_power4 import validated_pair
            if type(xp4)is not list:raise PurchaseError('Invalid saved XP4 pair')
            try:previous.powers[4]=validated_pair(xp4)
            except ValueError as error:raise PurchaseError(str(error))from error
        equipped=self._items(d['equipped'],equipped=True,allow_fish_weight=d['version']>=15,allow_use_count=d['version']>=16,allow_pet_pro=d['version']>=18,allow_xinfa_fragment=d['version']>=23,allow_affix_card=d['version']>=37,allow_lifetime=d['version']>=39,allow_affixes=d['version']>=EQUIPMENT_AFFIX_SAVE_VERSION) if d['version']>=3 else list(self.initial_equipped)
        if d['version']<40 and (len(equipped)>64 or any(item.container in(1,8)and item.position>=16 for item in equipped)):raise PurchaseError('Physical appearance equipment requires purchase schema40')
        if d['version']<15 and any(i.container==7 for i in equipped):raise PurchaseError('Identity tools require current purchase schema')
        owned=self._integer_map(d['fashion_owned'],'owned fashion') if d['version']>=4 else {}
        sets=self._integer_map(d['fashion_sets'],'fashion sets') if d['version']>=5 else {}
        active=d['fashion_active'] if d['version']>=5 else 0
        try:
            shenbing=decode_progress(d['shenbing']) if d['version']>=7 else default_progress()
            membership=membership_state.decode(d['membership'],d['version'])if d['version']>=33 else membership_state.initial()
            travel=travel_state.migrate_progress(d.get('travel',travel_state.default_progress()),d['version'],
                actor=self.actor,player_hp=previous.powers[0][0])
            gift_ready=gift_cooldowns.decode(d['gift_cooldowns'],d['saved_at'],self.wall_clock(),self.mono_clock())if d['version']>=41 else{}
            ordinary=force_ordinary_state.migrate(d['force_ordinary'],d['version'])if d['version']>=47 else force_ordinary_state.initial()
            social=social_state.load(d.get('social'),version=d['version'])
            partners=partner_state.migrate(d['partners'],d['version'])if d['version']>=51 else partner_state.initial()
            children=child_state.migrate(d['children'],d['version'])if d['version']>=53 else child_state.initial()
        except ValueError as error:raise PurchaseError(str(error)) from error
        story = d.get('story_opening',{})
        if story:
            from story_opening import restore_saved_story
            story = restore_saved_story(story)
        footprints=self._integer_map(d.get('footprints',{}),'footprints')
        if d.get('footprint') is not None:
            from native_footprints import from_legacy
            try:footprints=from_legacy(d['footprint'])
            except ValueError as error:raise PurchaseError(str(error))from error
        from native_avatar_frame import normalize_avatar_frame, normalize_background
        state = State(self._items(d['items'],legacy_bag=d['version']<14,allow_fish_weight=d['version']>=15,allow_use_count=d['version']>=16,allow_pet_pro=d['version']>=18,allow_xinfa_fragment=d['version']>=23,allow_affix_card=d['version']>=37,allow_lifetime=d['version']>=39,allow_house_deed=d['version']>=211,allow_furniture_fs=d['version']>=259,allow_affixes=d['version']>=EQUIPMENT_AFFIX_SAVE_VERSION,legacy_finite_uses=d['version']<FINITE_USE_SAVE_VERSION),previous.powers,previous.ready_at,d['wallets'],d['receipts'],d['next_guid'],equipped,owned,sets,active,d.get('gm_history',{}),shenbing,d.get('shenbing_history',{}),
                     cultivation_state.migrate_progress(d['cultivation'],d['version'])if d['version']>=8 else cultivation_state.default_progress(),d.get('cultivation_history',{}),
                     travel,
                     d.get('identity',identity_state.default_progress()),
                     d['bag_slots'] if d['version']>=17 else ORDINARY_SLOTS,
                     self._items(d['installed_bags'],allow_pet_pro=d['version']>=18,allow_xinfa_fragment=d['version']>=23,allow_affix_card=d['version']>=37,allow_lifetime=d['version']>=39) if d['version']>=17 else [],
                     d.get('bag_expansion_history',{}),d.get('skill_books',{}),d.get('shenbing_runtime',{}),
                     self._items(d['xinfa_fragments'],fragments=True,allow_affix_card=d['version']>=37,allow_lifetime=d['version']>=39)if d['version']>=23 else [],
                     d['fitting_lottery']if d['version']>=26 else fitting_lottery_state.initial(),
                     d['fashion_encore']if d['version']>=27 else fashion_encore_state.initial(),
                     d['weekly_calendar']if d['version']>=28 else weekly_calendar_state.initial(),
                     d['actor_experience']if d['version']>=29 else actor_experience_state.initial(),
                     d['daily_calendar']if d['version']>=30 else daily_calendar_state.initial(),
                     d['welfare']if d['version']>=31 else welfare_state.initial(),
                     self._integer_map(d['fashion_dyes'],'fashion dyes')if d['version']>=32 else {},
                     membership,
                     d['monthly_welfare']if d['version']>=34 else monthly_welfare_state.initial(),gift_ready,
                     d['world_experience']if d['version']>=42 else world_experience_state.initial(),
                     d['force_calendar']if d['version']>=43 else force_calendar_state.initial(),
                     d['actor_activity']if d['version']>=44 else actor_activity_state.initial(),
                     d['force_completion']if d['version']>=45 else force_completion_state.initial(),
                     d['renown']if d['version']>=46 else renown_state.initial(),
                     ordinary,social,
                     partners,children,story,
                     self._integer_map(d.get('wardrobe_achievements',{}),'wardrobe achievements'),
                     d.get('island_profit',{}),
                     self._integer_map(d.get('gongli_achievements',{}),'power achievements'),
                     d.get('wardrobe_title_slot'),d.get('treasure_gift_draws',{}),
                     wenxin_collection=self._items(d.get('wenxin_collection',[])),
                     furniture=self._integer_map(d['furniture'],'furniture') if 'furniture' in d else {},
                     sumeru_furniture=d.get('sumeru_furniture',{}),
                     career_transfer=d.get('career_transfer',{}),
                     dual_career=d.get('dual_career',{}),
                     head_print=d.get('head_print',{}),
                     wallpapers=d.get('wallpapers',[]),
                     legacy_house=d.get('legacy_house',housing_construction.initial()),
                     ships=d.get('ships',{}),
                     ship_parts=self._items(d.get('ship_parts',[]),ship_parts=True),
                     sailing_quests=d.get('sailing_quests',{}),
                     sailing_discoveries=d.get('sailing_discoveries',{}),
                     sailing_achievements=self._integer_map(d.get('sailing_achievements',{}),'sailing achievements'),
                     achievements=d.get('achievements',{}),
                     charm=d.get('charm',{}),
                     sailing_investment=d.get('sailing_investment',{}),
                     medicine_recoveries=self._integer_map(d.get('medicine_recoveries',{}),'medicine due times'),
                     appearance_unlocks=d.get('appearance_unlocks',[]),
                     medals=d.get('medals',{}),
                     medal_challenges=d.get('medal_challenges',{}),
                     medal_challenge_progress=d.get('medal_challenge_progress',{}),
                     photo_weather=d.get('photo_weather',[]),footprints=footprints,
                     bliss_flower_started_at=d.get('bliss_flower_started_at',0),
                     fashion_palettes=self._integer_map(d.get('fashion_palettes',{}),'hair palettes',max_digits=20),
                     villa_templates=d.get('villa_templates',[]),
                     villa_furniture=d.get('villa_furniture',{}),
                     villa_schemes=d.get('villa_schemes',{}),
                     fashion_advance=self._integer_map(d.get('fashion_advance',{}),'wardrobe growth'),
                     fashion_upgrades=self._integer_map(d.get('fashion_upgrades',{}),'mount upgrade'),
                     fashion_renews=self._integer_map(d.get('fashion_renews',{}),'wardrobe renewal'),
                     fashion_set_upgrades=self._integer_map(d.get('fashion_set_upgrades',{}),'wardrobe set upgrade'),
                     gift_pity=d.get('gift_pity',{}),
                     gift_generic=d.get('gift_generic',{}),
                     gift_local_controls=d.get('gift_local_controls',{}),
                     story_quick=d.get('story_quick',{}),
                     quick_events=d.get('quick_events',{}),
                     rare_items=self._items(d.get('rare_items',[])),
                     cloud_city_items=self._items(d.get('cloud_city_items',[])),
                     rare_collection=d.get('rare_collection',{}),
                     rare_collection_themes=d.get('rare_collection_themes',{}),
                     rare_backgrounds=d.get('rare_backgrounds',[]),
                     rare_rewards=d.get('rare_rewards',[]),
                     rare_cond_rewards=d.get('rare_cond_rewards',[]),
                     rare_merchants=rare_merchant_rules.decode(d.get('rare_merchants',{}),d['version']),
                     rare_wishes=d.get('rare_wishes',{}),
                     rare_exchange=d.get('rare_exchange',{}),
                     effigy=d.get('effigy',{}),
                     firework_ashes=self._integer_map(d.get('firework_ashes',{}),'firework effects'),
                     fashion_tie_dyes=self._integer_map(d.get('fashion_tie_dyes',{}),'pattern dyes'),
                     fashion_tie_patterns=d.get('fashion_tie_patterns',[]),fashion_lot=d.get('fashion_lot',{}),
                     avatar_frame=normalize_avatar_frame(d.get('avatar_frame')),
                     card_background=normalize_background(d.get('card_background',{})),
                     head_images=d.get('head_images',{}),
                     activity_ticket_mail=d.get('activity_ticket_mail',[]),
                     meridian_compensation_mail=d.get('meridian_compensation_mail',[]))
        if d['version'] < 221:
            from native_bag_expansion import installed_capacity, project_capacity
            try:
                identity_state.validate_progress(state.identity)
                if type(state.bag_slots) is not int or state.bag_slots != installed_capacity(state.installed_bags):
                    raise ValueError('旧存档背包容量与扩展包不一致')
                project_capacity(state)
            except ValueError as error:
                raise PurchaseError(str(error)) from error
        else:
            # 旧存档的 bag_slots 按「仅显式启用宠物」计算；无启用位时宠物技能回退
            # 会提供扩展背包加成，加载时一次性投影到新容量，避免角色列表校验失败。
            from native_bag_expansion import capacity, project_capacity
            try:
                if (type(state.bag_slots) is int
                        and state.bag_slots == capacity(state, enabled_only=True)
                        and state.bag_slots != capacity(state)):
                    project_capacity(state)
            except ValueError:
                pass
        return state

    def _integer_map(self,value,label,*,max_digits=10):
        if type(value) is not dict:raise PurchaseError('Invalid '+label+' map')
        result={}
        for key,v in value.items():
            if type(key) is not str or not 1<=len(key)<=max_digits or not key.isascii() or not key.isdecimal():raise PurchaseError('Invalid '+label+' key')
            k=int(key)
            if str(k)!=key:raise PurchaseError('Noncanonical '+label+' key')
            result[k]=v
        return result

    def assert_current_save(self):
        try:
            st = self.path.stat()
            stat_sig = (st.st_mtime_ns, st.st_size, disk_write_seq(self.path))
        except OSError:
            stat_sig = None
        cached_stat = getattr(self, '_persisted_stat', None)
        if stat_sig is not None and stat_sig == cached_stat and self.persisted_sha256 is not None:
            if not (self.path.parent / _FAMILY_JOURNAL).exists():
                return
        if stat_sig is None and cached_stat is None and self.persisted_sha256 is None:
            if not (self.path.parent / _FAMILY_JOURNAL).exists():
                return
        current = _save_digest(read_purchase_save(self.path))
        if current != self.persisted_sha256:
            raise PurchaseError('角色存档已在其他会话更新，请重新登录。')
        self._persisted_stat = stat_sig

    def _serialize(self,s,prev=None,*,validate=True):
        if validate:self._validate(s,prev=prev)
        wall=self.wall_clock();mono=self.mono_clock()
        doc=self._legacy_shell(s,wall,mono)
        rc=getattr(self,'_row_cache',None)
        if rc is None:rc={};self._row_cache=rc
        def _rows(key,lst):
            hit=rc.get(key)
            if hit is not None and hit[0]==lst:return hit[1]
            res=sorted(map(row,lst),key=lambda r:r['position'])
            rc[key]=(list(lst),res)
            return res
        doc.update(schema=SCHEMA,version=VERSION,items=_rows('items',s.items),
                   equipped=_rows('equipped',s.equipped),
                   fashion_owned={str(k):v for k,v in sorted(s.fashion_owned.items())},
                   fashion_sets={str(k):v for k,v in sorted(s.fashion_sets.items())},fashion_active=s.fashion_active,
                   wallets=s.wallets,receipts=s.receipts,next_guid=s.next_guid,gm_history=s.gm_history,
                   shenbing=encode_progress(s.shenbing),shenbing_history=s.shenbing_history,
                   cultivation=s.cultivation,cultivation_history=s.cultivation_history,travel=s.travel,identity=s.identity,
                   bag_slots=s.bag_slots,installed_bags=_rows('installed_bags',s.installed_bags),
                   bag_expansion_history=s.bag_expansion_history,skill_books=s.skill_books,shenbing_runtime=s.shenbing_runtime,
                   xinfa_fragments=_rows('xinfa_fragments',s.xinfa_fragments),
                   fitting_lottery=s.fitting_lottery,fashion_encore=s.fashion_encore,weekly_calendar=s.weekly_calendar,
                   actor_experience=s.actor_experience,daily_calendar=s.daily_calendar,welfare=s.welfare,
                   fashion_dyes={str(k):v for k,v in sorted(s.fashion_dyes.items())},membership=s.membership,monthly_welfare=s.monthly_welfare,
                   gift_cooldowns=gift_cooldowns.encode(s.gift_ready_at,doc['saved_at'],mono),world_experience=s.world_experience,
                   force_calendar=s.force_calendar,actor_activity=s.actor_activity,force_completion=s.force_completion,
                   renown=s.renown,force_ordinary=s.force_ordinary,social=s.social,partners=s.partners,
                   children=s.children,story_opening=s.story_opening)
        if s.treasure_gift_draws:doc['treasure_gift_draws']=s.treasure_gift_draws
        if s.furniture:
            doc['furniture']={str(tid):amount for tid,amount in sorted(s.furniture.items())}
        if s.sumeru_furniture:
            doc['sumeru_furniture']=s.sumeru_furniture
        if s.career_transfer:
            doc['career_transfer']=s.career_transfer
        if s.dual_career:
            doc['dual_career']=s.dual_career
        if s.head_print:
            doc['head_print']=s.head_print
        if s.avatar_frame:
            doc['avatar_frame']=s.avatar_frame
        if s.card_background:
            doc['card_background']=s.card_background
        if s.head_images:
            doc['head_images']=s.head_images
        if s.activity_ticket_mail:
            doc['activity_ticket_mail']=s.activity_ticket_mail
        if s.meridian_compensation_mail:
            doc['meridian_compensation_mail']=s.meridian_compensation_mail
        if s.wallpapers:
            doc['wallpapers']=s.wallpapers
        if s.legacy_house != housing_construction.initial():
            doc['legacy_house']=s.legacy_house
        if s.ships:
            doc['ships']=s.ships
        if s.ship_parts:
            doc['ship_parts']=sorted(map(row,s.ship_parts),key=lambda r:r['position'])
        if s.sailing_quests:
            doc['sailing_quests']=s.sailing_quests
        if s.sailing_discoveries:
            doc['sailing_discoveries']=s.sailing_discoveries
        if s.sailing_achievements:
            doc['sailing_achievements']={str(k):v for k,v in sorted(s.sailing_achievements.items())}
        if s.sailing_investment:
            doc['sailing_investment']=s.sailing_investment
        if s.medicine_recoveries:
            doc['medicine_recoveries']={str(tid):due for tid,due in s.medicine_recoveries.items()}
        if s.appearance_unlocks:
            doc['appearance_unlocks']=s.appearance_unlocks
        if s.medals:
            doc['medals']=s.medals
        if s.medal_challenges:
            doc['medal_challenges']=s.medal_challenges
        if s.medal_challenge_progress:
            doc['medal_challenge_progress']=s.medal_challenge_progress
        if s.photo_weather:
            doc['photo_weather']=s.photo_weather
        if s.footprints:
            doc['footprints']={str(buff):deadline for buff,deadline in sorted(s.footprints.items())}
        if s.bliss_flower_started_at:
            doc['bliss_flower_started_at']=s.bliss_flower_started_at
        if s.fashion_palettes:
            doc['fashion_palettes']={str(rid):board for rid,board in sorted(s.fashion_palettes.items())}
        if s.villa_templates:
            doc['villa_templates']=s.villa_templates
        if s.villa_furniture:
            doc['villa_furniture']=s.villa_furniture
        if s.villa_schemes:
            doc['villa_schemes']=s.villa_schemes
        if s.fashion_advance:
            doc['fashion_advance']={str(fid):uses for fid,uses in sorted(s.fashion_advance.items())}
        if s.fashion_upgrades:
            doc['fashion_upgrades']={str(fid):attempts for fid,attempts in sorted(s.fashion_upgrades.items())}
        if s.fashion_renews:
            doc['fashion_renews']={str(rid):key for rid,key in sorted(s.fashion_renews.items())}
        if s.fashion_set_upgrades:
            doc['fashion_set_upgrades']={str(fid):key for fid,key in sorted(s.fashion_set_upgrades.items())}
        if s.gift_pity:doc['gift_pity']=s.gift_pity
        if s.gift_generic:doc['gift_generic']=s.gift_generic
        if s.gift_local_controls:doc['gift_local_controls']=s.gift_local_controls
        if s.story_quick:doc['story_quick']=s.story_quick
        if s.quick_events:doc['quick_events']=s.quick_events
        if s.rare_items:doc['rare_items']=sorted(map(row,s.rare_items),key=lambda item:item['position'])
        if s.cloud_city_items:doc['cloud_city_items']=sorted(map(row,s.cloud_city_items),key=lambda item:item['position'])
        if s.rare_collection:doc['rare_collection']=s.rare_collection
        if s.rare_collection_themes:doc['rare_collection_themes']=s.rare_collection_themes
        if s.rare_backgrounds:doc['rare_backgrounds']=s.rare_backgrounds
        if s.rare_rewards:doc['rare_rewards']=s.rare_rewards
        if s.rare_cond_rewards:doc['rare_cond_rewards']=s.rare_cond_rewards
        if s.rare_merchants:doc['rare_merchants']=s.rare_merchants
        if s.rare_wishes:doc['rare_wishes']=s.rare_wishes
        if s.rare_exchange:doc['rare_exchange']=s.rare_exchange
        if s.effigy:doc['effigy']=s.effigy
        if s.firework_ashes:doc['firework_ashes']={str(buff):n for buff,n in sorted(s.firework_ashes.items())}
        if s.fashion_tie_dyes:doc['fashion_tie_dyes']={str(fid):record for fid,record in sorted(s.fashion_tie_dyes.items())}
        if s.fashion_tie_patterns:doc['fashion_tie_patterns']=s.fashion_tie_patterns
        if s.fashion_lot:doc['fashion_lot']=s.fashion_lot
        if s.wenxin_collection:
            doc['wenxin_collection']=sorted(map(row,s.wenxin_collection),key=lambda r:r['position'])
        challenge = s.social['drunk_challenge']
        doc['social'] = dict(s.social)
        if s.social['tongxin'] is None:
            del doc['social']['tongxin']
        if not s.social['jinlan']:
            del doc['social']['jinlan']
        if not s.social['personal_friends']:
            del doc['social']['personal_friends']
        if not s.social['flowers']:
            del doc['social']['flowers']
        if not any(s.social['personal_mail'].values()):
            del doc['social']['personal_mail']
        if challenge['summon'] is None and not challenge['damage'] and not challenge['revive_at'] and not challenge['visits']:
            del doc['social']['drunk_challenge']
        if not s.social['donation']['families']:
            del doc['social']['donation']
        if not any(s.social['family_economy'].values()):
            del doc['social']['family_economy']
        if not s.social['salary_day']:
            del doc['social']['salary_day']
            del doc['social']['salary_contributions']
        for key in ('health_income', 'salary_jade', 'item_contributions'):
            if not s.social[key]:
                del doc['social'][key]
        if s.social['commission']==social_state.commission.initial():
            del doc['social']['commission']
        if s.social['manor_quest']==social_state.manor_quest.initial():
            del doc['social']['manor_quest']
        if s.social['warehouse']==social_state.warehouse.initial():
            del doc['social']['warehouse']
        if s.social['gift_depot']==social_state.gift_depot.initial():
            del doc['social']['gift_depot']
        if s.social['haihe'] is None:
            del doc['social']['haihe']
        if not s.social['haihe_damage']:
            del doc['social']['haihe_damage']
        if not s.social['haihe_rewards']:
            del doc['social']['haihe_rewards']
        if not s.social['haihe_revive_at']:
            del doc['social']['haihe_revive_at']
        if s.social['feitian']==social_state.feitian_initial():
            del doc['social']['feitian']
        if not s.social['feitian_damage']:
            del doc['social']['feitian_damage']
        if not s.social['feitian_sales']:
            del doc['social']['feitian_sales']
        if not s.social['feitian_revive_at']:
            del doc['social']['feitian_revive_at']
        if not s.social['xiaoye_prior_open']:
            del doc['social']['xiaoye_prior_open']
        if not s.social['xiaoye_damage']:
            del doc['social']['xiaoye_damage']
        if not s.social['xiaoye_final_claims']:
            del doc['social']['xiaoye_final_claims']
        if not s.social['xiaoye_focus']:
            del doc['social']['xiaoye_focus']
        if not s.social['xiaoye_gifts']:
            del doc['social']['xiaoye_gifts']
        if not s.social['xiaoye_pvp']:
            del doc['social']['xiaoye_pvp']
        if not s.social['xiaoye_revive_at']:
            del doc['social']['xiaoye_revive_at']
        if not s.social['resource_donation']['families']:
            del doc['social']['resource_donation']
        for key in ('alliance_joined_at', 'xiaoye_rewards', 'xiaoye_sales', 'xiaoye_moon', 'xiaoye_dkp', 'family_dkp',
                    'family_league', 'league_hits', 'league_revive_at', 'league_towers', 'league_rewards',
                    'manor_combat', 'manor_revive_at', 'rebate_spending',
                    'free_war_revive_at', 'free_war_reports', 'free_war_ward', 'family_friend_results', 'badge_display'):
            if not s.social[key]:
                del doc['social'][key]
        if not s.social['family_elites']:
            del doc['social']['family_elites']
        if not s.social['family_commanders']:
            del doc['social']['family_commanders']
        if not s.social['family_duties']:
            del doc['social']['family_duties']
        if not any(s.social['family_invitations'].values()):
            del doc['social']['family_invitations']
        if not any(s.social['family_friendship'].values()):
            del doc['social']['family_friendship']
        if not any(s.social['free_war_aid'].values()):
            del doc['social']['free_war_aid']
        if not any(s.social['family_union'].values()):
            del doc['social']['family_union']
        if not s.social['family_free_war']['day'] and 'auto' not in s.social['family_free_war']:
            del doc['social']['family_free_war']
        if not any(s.social['free_war_stats'].values()):
            del doc['social']['free_war_stats']
        if s.wardrobe_achievements:
            doc['wardrobe_achievements']={str(k):v for k,v in sorted(s.wardrobe_achievements.items())}
        if s.island_profit:
            doc['island_profit']=s.island_profit
        if s.gongli_achievements:
            doc['gongli_achievements']={str(k):v for k,v in sorted(s.gongli_achievements.items())}
        if s.achievements:
            doc['achievements']=s.achievements
        if s.charm:
            doc['charm']=s.charm
        if s.wardrobe_title_slot is not None:
            doc['wardrobe_title_slot']=s.wardrobe_title_slot
        if _rs_json_dumps_pretty_bytes is not None:
            data=_rs_json_dumps_pretty_bytes(doc)
        else:
            data=(json.dumps(doc,ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode('utf-8')
        if len(data)>MAX_BYTES:raise PurchaseError('Purchase save exceeds size bound')
        return data

    def enable_deferred_writeback(self, interval=2.0):
        with purchase_save_guard:
            self._deferred_writeback_interval = float(interval)

    def _schedule_deferred_flush(self):
        if self._flush_timer is not None or self._deferred_writeback_interval <= 0:
            return
        timer = threading.Timer(self._deferred_writeback_interval, self._deferred_flush_cb)
        timer.daemon = True
        self._flush_timer = timer
        timer.start()

    def _deferred_flush_cb(self):
        try:
            self.flush(_background=True)
        except Exception:
            pass

    def flush(self, *, _background=False):
        io_lock = getattr(self, '_flush_io_lock', None)
        if io_lock is None:
            io_lock = threading.Lock()
            self._flush_io_lock = io_lock
        with io_lock:
            flushed_any = False
            while True:
                with purchase_save_guard:
                    timer = self._flush_timer
                    self._flush_timer = None
                    if timer is not None:
                        timer.cancel()
                    if not self._dirty:
                        return flushed_any
                    snap = self.state
                    prev = self._last_flushed_state if self.persisted_sha256 is not None else None
                    expected_sha = self.persisted_sha256
                # Serialize and fsync temp file OUTSIDE purchase_save_guard so combat
                # _commit() on the main loop is never stalled by 300ms+ JSON serialization.
                serialize = self._serialize
                if _background and getattr(serialize, '__func__', None) is PurchaseStore._serialize:
                    # Deferred commits were validated before becoming self.state.
                    # Background writeback serializes that exact snapshot; do not
                    # repeat a whole-store validation while combat shares the GIL.
                    data = serialize(snap, prev=prev, validate=False)
                else:
                    data = serialize(snap, prev=prev)
                digest = _save_digest(data)
                temp = None
                try:
                    if digest != expected_sha:
                        with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=self.path.name+'.', suffix='.tmp', delete=False) as stream:
                            temp = Path(stream.name)
                            stream.write(data)
                            stream.flush()
                            os.fsync(stream.fileno())
                    with purchase_save_guard:
                        if self.persisted_sha256 != expected_sha:
                            # A newer synchronous commit already replaced disk state.
                            return flushed_any
                        if temp is not None:
                            legacy.atomic_replace(temp, self.path)
                            _bump_disk_write_seq(self.path)
                            temp = None
                        self.persisted_sha256 = digest
                        self._last_flushed_state = snap
                        try:
                            st = self.path.stat()
                            self._persisted_stat = (st.st_mtime_ns, st.st_size, disk_write_seq(self.path))
                        except OSError:
                            self._persisted_stat = None
                        flushed_any = True
                        if self.state is snap:
                            self._dirty = False
                            return True
                        # Newer in-memory commits arrived during background serialization.
                        if _background:
                            self._schedule_deferred_flush()
                            return True
                finally:
                    if temp is not None:
                        try:
                            temp.unlink()
                        except OSError:
                            pass

    def _commit(self,s,*,duel_victory=None,manor_victory=None,manor_kill_counts=None,force_sync=False):
        with purchase_save_guard:
            _recover_family_save(self.path.parent)
            try:
                _st=self.path.stat()
                _stat_sig=(_st.st_mtime_ns,_st.st_size,disk_write_seq(self.path))
            except OSError:
                _stat_sig=None
            if _stat_sig is None or _stat_sig!=getattr(self,'_persisted_stat',None):
                if _save_digest(_read_purchase_bytes(self.path))!=self.persisted_sha256:
                    raise PurchaseError('角色存档已在其他会话更新，请重新登录。')
                self._persisted_stat=_stat_sig
            if s._social_revision!=self.social_revision:
                raise PurchaseError('帮派成员身份已更新，请重新发起当前操作。')
            if s is self.state:s=copy.deepcopy(s)
            s.children['skills'].setdefault('request_ids',[])
            from achievement_events import record_changes, restore_historical_counts
            achievements=s.achievements
            need_achv_copy = bool(duel_victory is not None or manor_victory is not None or manor_kill_counts
                or (self._duel_recovery_enabled and (self.path.parent / 'offline_achievement_duel.outbox.json').exists()))
            if need_achv_copy:
                s.achievements=copy.deepcopy(achievements)
            committed=False
            try:
                from achievement_duel_store import prepare,begin,finish
                outbox=prepare(self.path,self.actor,s,duel_victory,manor_victory=manor_victory,
                               consume=self._duel_recovery_enabled or duel_victory is not None,
                               consume_manor=self._duel_recovery_enabled)
                if manor_kill_counts:
                    # 新回执可能已包含在受方存档中，消费后再用历史记录补下限。
                    restore_historical_counts(s, 212, manor_kill_counts)
                _prev_valid=self.state if self._noop_commit_eligible and self.persisted_sha256 is not None else None
                if outbox is None and _prev_valid is not None and s==self.state:
                    self.state=s
                    committed=True
                    return
                _only_powers=(outbox is None and _prev_valid is not None
                    and s.travel==_prev_valid.travel and s.items==_prev_valid.items
                    and s.equipped==_prev_valid.equipped and s.wallets==_prev_valid.wallets
                    and s.cultivation==_prev_valid.cultivation and s.partners==_prev_valid.partners
                    and s.children==_prev_valid.children and s.social==_prev_valid.social
                    and s.identity==_prev_valid.identity and s.fashion_owned==_prev_valid.fashion_owned
                    and s.achievements==_prev_valid.achievements)
                if not _only_powers:
                    if not need_achv_copy:
                        s.achievements=copy.deepcopy(achievements)
                    record_changes(self.state,s,self)
                if outbox is None and not force_sync and self._deferred_writeback_interval > 0:
                    _non_combat_same = (_prev_valid is not None and all(
                        getattr(s, k) is getattr(_prev_valid, k)
                        for k in s.__dict__
                        if k not in _COMBAT_DRAFT_MUTABLE and k != '_social_revision'
                    ))
                    if _non_combat_same:
                        self._legacy_shell(s, self.wall_clock(), self.mono_clock())
                        if s.travel is not _prev_valid.travel:
                            travel_state.validate(s.travel, actor=self.actor, player_hp=s.powers[0][0], source_version=VERSION)
                        if s.shenbing_runtime is not _prev_valid.shenbing_runtime and s.shenbing_runtime:
                            from native_shenbing_combat_runtime import validate_runtime
                            validate_runtime(s.shenbing_runtime, actor=self.actor)
                    else:
                        self._validate(s, prev=_prev_valid)
                    self.state=s
                    self._noop_commit_eligible=True
                    self._dirty=True
                    committed=True
                    self._schedule_deferred_flush()
                    return
                if self._flush_timer is not None:
                    self._flush_timer.cancel()
                    self._flush_timer=None
                data=self._serialize(s,prev=_prev_valid)
                digest=_save_digest(data)
                if outbox is not None:
                    journal_rows=begin(self.path,self.persisted_sha256,data,outbox)
                elif digest!=self.persisted_sha256:_replace_purchase_bytes(self.path,data)
                self.state=s
                self.persisted_sha256=digest
                self._last_flushed_state=s
                self._dirty=False
                try:
                    _st2=self.path.stat()
                    self._persisted_stat=(_st2.st_mtime_ns,_st2.st_size,disk_write_seq(self.path))
                except OSError:
                    self._persisted_stat=None
                self._noop_commit_eligible=True
                committed=True
                if outbox is not None:
                    try:finish(self.path.parent,journal_rows)
                    except OSError:
                        # Journal已持久提交；保留准确草稿和回执，下次读写先恢复文件。
                        pass
            finally:
                if not committed:
                    s.achievements=achievements

    def inventory_proposal(self,items,powers,ready_at,*,equipped=None,fashion_owned=None,fashion_sets=None,fashion_active=None,
                         fashion_dyes=None,shenbing=None,shenbing_history=None):
        proposed=copy.deepcopy(self.state);proposed.items=list(items)
        if equipped is not None:proposed.equipped=list(equipped)
        if fashion_owned is not None:
            if type(fashion_owned) is not dict:raise PurchaseError('Owned fashion must be a dict')
            proposed.fashion_owned=dict(fashion_owned)
        if fashion_sets is not None:
            if type(fashion_sets) is not dict:raise PurchaseError('Fashion sets must be a dict')
            proposed.fashion_sets=dict(fashion_sets)
        if fashion_active is not None:proposed.fashion_active=fashion_active
        if fashion_dyes is not None:proposed.fashion_dyes=copy.deepcopy(fashion_dyes)
        if shenbing is not None:proposed.shenbing=copy.deepcopy(shenbing)
        if shenbing_history is not None:proposed.shenbing_history=copy.deepcopy(shenbing_history)
        if type(powers)is not dict:raise PurchaseError('Expected inventory powers map')
        proposed.powers=copy.deepcopy(powers)
        if 4 not in proposed.powers and 4 in self.state.powers:proposed.powers[4]=copy.deepcopy(self.state.powers[4])
        proposed.ready_at=dict(ready_at)
        return proposed

    def commit_inventory(self,items,powers,ready_at,**changes):
        with transaction_lock(self):
            self.assert_current_save()
            self._commit(self.inventory_proposal(items,powers,ready_at,**changes))

    def _offer(self,o):
        if type(o) is not Offer:raise PurchaseError('Invalid offer')
        token(o.product_id,'product',64);token(o.currency,'currency',64)
        integer(o.template_id,1,2**32-1,'template');integer(o.pack_count,1,65535,'pack count')
        integer(o.unit_price,0,MAX_MONEY,'unit price');integer(o.flags,0,255,'binding flag')
        if o.purchase_limit is not None:integer(o.purchase_limit,1,2**31-1,'purchase limit')
        p=self.policies.get(o.template_id)
        if p is None or o.flags not in p.allowed_flags:raise PurchaseError('Offer item is unsupported')

    def purchase(self,offer,quantity,request_token):
        """Single-line compatibility wrapper; the cart has one commit boundary."""
        return self.purchase_cart([(offer,quantity)],request_token)

    def _receipt_lines(self,receipt):
        if type(receipt) is not dict:raise PurchaseError('Invalid receipt')
        if set(receipt)=={'lines','furniture_craft','unbound_only'}:
            from housing_furniture import MAX_COUNT,RECIPES,book_recipes,rare_recipes,level_recipes

            rows=receipt['furniture_craft']
            if (type(receipt['lines']) is not list or receipt['lines'] or type(rows) is not list
                    or not 1<=len(rows)<=4000 or type(receipt['unbound_only']) is not bool):
                raise PurchaseError('Invalid furniture craft receipt')
            known=RECIPES.keys()|book_recipes().keys()|rare_recipes().keys()|level_recipes().keys()
            seen=set()
            for row in rows:
                if type(row) is not list or len(row)!=2:raise PurchaseError('Invalid furniture craft receipt row')
                tid,amount=row
                integer(tid,1,65535,'crafted furniture')
                integer(amount,1,MAX_COUNT,'crafted furniture quantity')
                if tid not in known or tid in seen:raise PurchaseError('Invalid furniture craft receipt catalog')
                seen.add(tid)
            return []
        barter=set(receipt)=={'lines','item_cost'}
        if barter:
            cost=receipt['item_cost']
            if type(cost) is not dict or set(cost)!={'template_id','count'}:
                raise PurchaseError('Invalid secondary exchange cost')
            tid=integer(cost['template_id'],1,2**32-1,'exchange template')
            self._item_currency(f'item.{tid}')
            integer(cost['count'],1,MAX_MONEY,'exchange count')
        ranking_credit=set(receipt)=={'lines','ranking_credits'}
        if ranking_credit:
            credits=receipt['ranking_credits']
            if type(credits) is not list or not 1<=len(credits)<=len(RANKING_MONEY):
                raise PurchaseError('Invalid ranking credits')
            seen=set()
            for credit in credits:
                if type(credit) is not dict or set(credit)!={'money_type','currency','amount'}:
                    raise PurchaseError('Invalid ranking credit')
                money_type=credit['money_type'];currency=credit['currency']
                if (type(money_type) is not str or money_type not in RANKING_MONEY
                        or type(currency) is not str or currency!=RANKING_MONEY[money_type]):
                    raise PurchaseError('Invalid ranking credit currency')
                if money_type in seen:raise PurchaseError('Duplicate ranking credit currency')
                seen.add(money_type)
                integer(credit['amount'],1,MAX_MONEY,'ranking credit amount')
        # Read old v2 single-line receipts without rewriting their identifiers.
        lines=receipt['lines'] if barter or ranking_credit or set(receipt)=={'lines'} else [receipt]
        if type(lines) is not list or not (0 if ranking_credit else 1)<=len(lines)<=MAX_LINES:
            raise PurchaseError('Invalid cart receipt')
        for line in lines:
            if type(line) is not dict or set(line)!={'product_id','template_id','quantity','pack_count','currency','unit_price','flags','purchase_limit'}:raise PurchaseError('Invalid receipt line')
        return lines

    def purchase_cart(self,entries,request_token,*,weekly_level=None,record_family_rebate=False,exchange_deeds=False,item_cost=None):
        """Return True for a new committed order; False for exact committed retry.

        Caller regenerates current bag/wallet sync for a duplicate. Never replay
        old item deltas: those slots may have changed since the original order.
        """
        entries=list(entries)
        if not 1<=len(entries)<=MAX_LINES:raise PurchaseError('Cart item-line bound exceeded')
        token(request_token,'request token')
        lines=[];quotes={};quantities={};costs={}
        for entry in entries:
            if not isinstance(entry,(list,tuple)) or len(entry)!=2:raise PurchaseError('Invalid cart row')
            offer,quantity=entry;self._offer(offer);integer(quantity,1,65535,'quantity')
            if offer.product_id in quotes and quotes[offer.product_id]!=offer:raise PurchaseError('Inconsistent offer for duplicate cart product')
            quotes[offer.product_id]=offer
            quantities[offer.product_id]=quantities.get(offer.product_id,0)+quantity
            costs[offer.currency]=costs.get(offer.currency,0)+offer.unit_price*quantity
            lines.append(dict(asdict(offer),quantity=quantity))
        receipt={'lines':lines}
        if item_cost is not None:
            tid,amount=item_cost
            integer(tid,1,2**32-1,'exchange template')
            integer(amount,1,MAX_MONEY,'exchange count')
            currency=f'item.{tid}'
            costs[currency]=costs.get(currency,0)+amount
            receipt['item_cost']=dict(template_id=tid,count=amount)
        with transaction_lock(self):
            before=self.state
            previous=before.receipts.get(request_token)
            if previous is not None:
                if ('ranking_credits' in previous or self._receipt_lines(previous)!=lines
                        or previous.get('item_cost')!=receipt.get('item_cost')):
                    raise PurchaseError('Request token reused for another order')
                return False
            if len(self.state.receipts)>=MAX_RECEIPTS:raise PurchaseError('Receipt capacity reached; cannot discard deduplication history')
            self.assert_current_save()
            for currency,spent in costs.items():
                item_id=self._item_currency(currency)
                if item_id is not None:
                    available=sum(i.count for i in self._exchange_candidates(self.state, item_id, exchange_deeds=exchange_deeds))
                    if spent>MAX_MONEY or spent>available:raise PurchaseError('Insufficient exchange items')
                else:
                    if currency not in self.state.wallets:raise PurchaseError('Currency is not initialized')
                    if spent>MAX_MONEY or spent>self.state.wallets[currency]:raise PurchaseError('Insufficient balance')
            history=[line for old in self.state.receipts.values() for line in self._receipt_lines(old)]
            for product,offer in quotes.items():
                if offer.purchase_limit is not None:
                    purchased=sum(r['quantity'] for r in history if r['product_id']==product)
                    if purchased+quantities[product]>offer.purchase_limit:raise PurchaseError('Purchase limit exceeded')
            proposed=copy.deepcopy(self.state)
            # Deduct barter before delivery, so a consumed material stack may free
            # the slot for the purchased item. The entire proposed state commits once.
            for currency,spent in costs.items():
                item_id=self._item_currency(currency)
                if item_id is None:proposed.wallets[currency]-=spent
                else:self._consume_exchange_items(proposed,item_id,spent,exchange_deeds=exchange_deeds)
            for offer,quantity in entries:self._deliver(proposed,offer,quantity)
            proposed.receipts[request_token]=receipt
            if costs.get('points',0):
                previous=sum(line['unit_price']*line['quantity']for line in history if line['currency']=='points')
                now = self.wall_clock()
                membership_state.record_purchase(proposed.membership,previous,costs['points'],now)
                if record_family_rebate:
                    from family_rebate import record as record_rebate
                    record_rebate(proposed.social, costs['points'], now)
            if weekly_level is not None:
                from weekly_calendar_events import record
                record(proposed,7094,1,weekly_level,self.wall_clock())
            if self.state is not before:raise PurchaseError('购买期间角色存档已更新。')
            self._commit(proposed)
        return True

    def _item_currency(self,currency):
        if not currency.startswith('item.'):return None
        suffix=currency[5:]
        if not suffix.isascii() or not suffix.isdecimal() or str(int(suffix))!=suffix:
            raise PurchaseError('Invalid item exchange currency')
        tid=integer(int(suffix),1,2**32-1,'exchange template')
        policy=self.policies.get(tid)
        if policy is None or policy.kind!='normal':raise PurchaseError('Unsupported exchange material')
        return tid

    def _exchange_candidates(self, state, template_id, *, unbound_only=False, exchange_deeds=False):
        from native_item_lifetime import expires_at
        now=self.wall_clock()
        return (item for item in state.items if type(item) is NormalItem and item.template_id==template_id
                and (item.subtype==0 or exchange_deeds and item.subtype==2 and item.house_deed['forbid_seconds']==0)
                and (not (deadline:=expires_at(item)) or deadline>now)
                and (not unbound_only or not item.flags&1))

    def _consume_exchange_items(self,state,template_id,count,*,unbound_only=False,exchange_deeds=False):
        remaining=count
        # Bound material first, then bag order. The deed shop also accepts
        # subtype 2 deeds with no pending restriction.
        candidates=sorted(self._exchange_candidates(state,template_id,unbound_only=unbound_only,exchange_deeds=exchange_deeds),
                          key=lambda i:(not bool(i.flags&1),i.position))
        for item in candidates:
            take=min(remaining,item.count);state.items.remove(item)
            if take<item.count:state.items.append(replace(item,count=item.count-take))
            remaining-=take
            if not remaining:break
        if remaining:raise PurchaseError('Insufficient exchange items')

    @staticmethod
    def inventory_guids(state):
        from personal_mail import attachment_guids

        return {item.guid for item in (*state.items,*state.equipped,*state.installed_bags,
                *state.xinfa_fragments,*state.wenxin_collection,*state.ship_parts,*state.rare_items,
                *state.cloud_city_items)} | state.fashion_palettes.keys() | {
                    item['guid'] for item in state.identity['activities'].get('portable_shop_buybacks', ())
                } | attachment_guids(state) | housing_construction.attachment_guids(state)

    @staticmethod
    def allocate_guid(state, used):
        while state.next_guid in used:state.next_guid+=1
        guid=integer(state.next_guid,1,2**64-2,'new GUID')
        state.next_guid+=1
        return guid

    def _deliver(self,proposed,offer,quantity,*,fish_weight=0,fragment_reward=None,villa_furniture=None,furniture_fs=0,mail_sent=None,
                 equipment_affixes=None,equipment_affix_additions=None,affix_reset_id=0):
        p=self.policies[offer.template_id]
        affixes=tuple(equipment_affixes or ())
        additions=tuple(equipment_affix_additions or ())
        if p.kind!='equipment' and (affixes or additions or affix_reset_id):raise PurchaseError('Equipment affix data on non-equipment grant')
        from identity_craft_affixes import validate_item_fields as validate_affixes
        try:validate_affixes(affixes,additions,affix_reset_id)
        except ValueError as error:raise PurchaseError(str(error))from error
        if affixes and offer.pack_count*quantity!=1:raise PurchaseError('Affixed equipment grants must be independent')
        from native_item_lifetime import initial_fields
        try:expire_time,expire_duration=initial_fields(offer.template_id,self.wall_clock()if mail_sent is None else mail_sent)
        except ValueError as error:raise PurchaseError(str(error))from error
        from xinfa_fragment_item import _catalog as fragment_catalog,initial as initial_fragment,validate_item as validate_fragment
        if fragment_reward is not None:fragment=validate_fragment(offer.template_id,fragment_reward)
        elif offer.template_id in fragment_catalog()['first']:fragment=initial_fragment(offer.template_id)
        else:fragment=None
        if fragment is not None and (p.kind!='normal' or p.stack_limit!=1):raise PurchaseError('Xinfa fragment template policy mismatch')
        integer(fish_weight,0,2**31-1,'fish reward weight')
        if fish_weight and p.kind!='normal':raise PurchaseError('Fish weight on nonnormal reward')
        integer(furniture_fs,-2**31,2**31-1,'furniture fs')
        if furniture_fs and p.kind!='normal':raise PurchaseError('Furniture fs on nonnormal reward')
        remaining=offer.pack_count*quantity
        if p.kind=='normal':
            for i,item in enumerate(proposed.items):
                if type(item) is NormalItem and (item.template_id,item.flags,item.subtype,item.fish_weight,item.use_count,item.expire_time,item.expire_duration,item.villa_furniture,item.furniture_fs)==(offer.template_id,offer.flags,14 if villa_furniture is not None else 0,fish_weight,p.use_count,expire_time,expire_duration,villa_furniture,furniture_fs):
                    add=min(remaining,p.stack_limit-item.count)
                    if add:proposed.items[i]=replace(item,count=item.count+add);remaining-=add
                    if not remaining:break
        guids=self.inventory_guids(proposed);slots={i.position for i in proposed.items}
        layout_item=(NormalItem(offer.template_id,1,1,0) if p.kind=='normal' else EquipmentItem(offer.template_id,1,0,p.durability))
        domain=allocation_slots(layout_item,proposed.bag_slots)
        while remaining:
            free=next((i for i in domain if i not in slots),None)
            if free is None:raise PurchaseError('Bag is full')
            guid=self.allocate_guid(proposed,guids)
            amount=min(remaining,p.stack_limit)
            item=(NormalItem(offer.template_id,guid,amount,free,flags=offer.flags,fish_weight=fish_weight,use_count=p.use_count,
                             subtype=13 if fragment is not None else 14 if villa_furniture is not None else 0,xinfa_fragment=copy.deepcopy(fragment),expire_time=expire_time,expire_duration=expire_duration,villa_furniture=copy.deepcopy(villa_furniture),furniture_fs=furniture_fs) if p.kind=='normal' else
                  EquipmentItem(offer.template_id,guid,free,p.durability,flags=offer.flags,use_count=p.use_count,expire_time=expire_time,expire_duration=expire_duration,
                                affixes=affixes,affix_additions=additions,affix_reset_id=affix_reset_id))
            proposed.items.append(item);slots.add(free);guids.add(guid);remaining-=amount
