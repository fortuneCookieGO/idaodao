"""Original installed-bag container3, with explicit offline slot policy.

Keep each actual bag item/GUID. Base ordinary32 is the existing offline policy;
ExtItemTable supplies every installed bag's additional capacity. Right-click
chooses the first empty installed slot; all ten full is an explicit refusal.
Explicit drag/drop may replace a bag. A shrinking operation only relocates
ordinary overflow into free ordinary cells and shifts the300 special cells.
Neither path consumes a bag or guesses scripted/temporary item semantics.
"""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
import copy,hashlib,json,re,struct
from native_items import NormalItem,decode_use,decode_transfer,build_result
from original_bag_layout import (ORDINARY_SLOTS,SPECIAL_SLOTS,ordinary_capacity,
    total_slots,valid_item_position)

HERE=Path(__file__).resolve().parent
CATALOG_PATH=HERE/'static/items/bag_expansion_catalog.json'
INSTALLED_SLOTS=10
MAX_HISTORY=4096
POLICY='offline_existing_base32_original_extitem_capacity_first_empty_installed_slot_v1'
EMPTY_STRINGS=('condition','other_effect','other_batch_effect','client_effect')
ZERO_RULES=('preprocess','skill','quest','extra_type','extra_param','cost_item','cost_item_id',
    'gift_drop_ctrl','reward_id','count_limit_id','expire_type','expire_type2','expire_duration',
    'expire_duration2','expire_cron_bytes','expire_cron2_bytes','multi_select','choose_num')
REQUIRED_FIELDS={'id','name','binding','min_level','max_level','careers','sex',*EMPTY_STRINGS,*ZERO_RULES,
    'use_rewards','cost_item_counts','characteristics','use_num','capacity','supported','raw_sha256',
    'source_table','ext_item_table'}


class BagError(ValueError):pass


def _int(n,lo,hi,label):
    if type(n) is not int or not lo<=n<=hi:raise BagError('Invalid '+label)
    return n


@lru_cache(maxsize=1)
def catalog():
    doc=json.loads(CATALOG_PATH.read_text(encoding='utf8'))
    if (doc.get('schema')!='tianya-original-bag-expansion-v1' or
        not re.fullmatch('[a-f0-9]{64}',doc.get('source_sha256','')) or
        type(doc.get('items')) is not dict):raise BagError('Invalid original bag catalog')
    for key,row in doc['items'].items():
        if type(row) is not dict or set(row)!=(REQUIRED_FIELDS if row.get('supported') is True else REQUIRED_FIELDS|{'reason'}):
            raise BagError('Incomplete original bag resource rules')
        if not re.fullmatch('[a-f0-9]{64}',row.get('raw_sha256','')) or row.get('source_table')!=0x230 or row.get('ext_item_table')!=0x598:
            raise BagError('Missing original bag table provenance')
        if str(_int(row.get('id'),1,2**32-1,'bag template'))!=key:raise BagError('Bag template key mismatch')
        _int(row.get('capacity'),1,40,'original ExtItem capacity')
        if type(row.get('supported')) is not bool:raise BagError('Missing bag support audit')
        if row['supported']:
            if type(row.get('binding')) is not int or row['binding'] not in (0,1,2):raise BagError('Unknown original bag binding')
            _int(row.get('min_level'),1,2**31-1,'bag minimum level')
            _int(row.get('max_level'),0,2**31-1,'bag maximum level')
            if row.get('careers')!=[-1] or row.get('sex')!=[1,2,3]:raise BagError('Unrecovered original bag eligibility')
            if sorted(row.get('characteristics',()))!=[6,10000]:raise BagError('Unexpected original bag category metadata')
            # This array is original m_nCategoryArray, not executable
            # UseCondition. Exact original ExtItem membership selected rows.
            if (any(type(row[k]) is not str or row[k]!='' for k in EMPTY_STRINGS) or
                any(type(row[k]) is not int or row[k]!=0 for k in ZERO_RULES) or
                row['use_rewards']!=[] or row['cost_item_counts']!=[] or
                type(row['use_num']) is not int or row['use_num'] not in (0,1)):
                raise BagError('Supported bag contains unhandled original rule')
    return doc['items']


def bag_row(template_id):
    row=catalog().get(str(template_id))
    if row is None:raise BagError('不是原始扩展背包')
    if not row['supported']:raise BagError(row.get('reason','此背包仍有未恢复的原始条件'))
    return row


def installed_capacity(items):
    if type(items) is not list or len(items)>INSTALLED_SLOTS:raise BagError('Invalid installed bag array')
    slots=set();guids=set();capacity=ORDINARY_SLOTS
    for item in items:
        if type(item) is not NormalItem or item.container!=3 or item.count!=1 or item.subtype!=0 or item.fish_weight or item.use_count:
            raise BagError('Installed bag must retain one original normal item')
        _int(item.position,0,INSTALLED_SLOTS-1,'installed slot');_int(item.guid,1,2**64-1,'installed GUID')
        if item.position in slots or item.guid in guids:raise BagError('Duplicate installed slot/GUID')
        slots.add(item.position);guids.add(item.guid)
        capacity+=bag_row(item.template_id)['capacity']
    return ordinary_capacity(capacity)


@lru_cache(maxsize=1)
def pet_expansion_sizes():
    from identity_hunting_pet_catalog import skills
    return {skill_id: int(row['iEffectParam1']) for skill_id, row in skills().items()
            if row['eSkillType'] == 'PST_EXPAND_BAG' and row['eEffectRule'] == 'PSER_MAX'}


def capacity(state, *, enabled_only=False):
    from pet_passive import active_pets
    pets = state.identity['activities'].get('pets', {})
    sizes = pet_expansion_sizes() if pets.get('owned') else {}
    sources = ([pet for pet in pets.get('owned', {}).values() if pet['status_mask'] & 1]
               if enabled_only else active_pets(state))
    bonus = max((sizes.get(skill['skill_id'], 0)
                 for pet in sources
                 for skill in pet['common_skills']), default=0)
    return ordinary_capacity(installed_capacity(state.installed_bags) + bonus)


def project_capacity(state):
    slots = capacity(state)
    if slots != state.bag_slots:
        state.items = reflow(state.items, state.bag_slots, slots)
        state.bag_slots = slots


def validate_history(history):
    if type(history) is not dict or len(history)>MAX_HISTORY:raise BagError('Installed bag history capacity')
    for token,entry in history.items():
        if type(token) is not str or not re.fullmatch(r'bag\.[A-Za-z0-9_.:-]{1,110}',token):raise BagError('Invalid bag request identity')
        if type(entry) is not dict or set(entry)!={'action','template_id','guid','callback'}:raise BagError('Invalid bag request record')
        if entry['action'] not in (1,3) or type(entry['action']) is not int:raise BagError('Invalid bag action history')
        _int(entry['template_id'],1,2**32-1,'history template');_int(entry['guid'],1,2**64-1,'history GUID')
        _int(entry['callback'],-2**31,2**31-1,'history callback')


def capacity_packet(bag_slots):
    """6F5: publish the capacities for each supported bag container."""
    from container_capacity_protocol import build_capacities
    from wenxin_item import COLLECTION_CONTAINER,COLLECTION_SLOTS
    bag_slots=ordinary_capacity(bag_slots)
    values=[0]*55;values[2]=bag_slots+SPECIAL_SLOTS;values[3]=INSTALLED_SLOTS
    values[COLLECTION_CONTAINER]=COLLECTION_SLOTS
    from native_rare_bag import CONTAINER as RARE_CONTAINER,CAPACITY as RARE_CAPACITY
    values[RARE_CONTAINER]=RARE_CAPACITY
    from native_cloud_city_bag import CONTAINER as CLOUD_CONTAINER,SLOTS as CLOUD_SLOTS
    values[CLOUD_CONTAINER]=len(CLOUD_SLOTS)
    return build_capacities(values,values)


def reflow(items,old_slots,new_slots):
    """Conserve every item. Shift special positions; refill ordinary overflow.

    Only callers' already explicit ordinary/installed moves alter containers.
    Existing ordinary food remains ordinary; non-food never enters special.
    """
    ordinary_capacity(old_slots);ordinary_capacity(new_slots)
    if len({(i.container,i.position) for i in items})!=len(items) or len({i.guid for i in items})!=len(items):
        raise BagError('Duplicate current bag position/GUID')
    normal=[];special=[]
    for item in items:
        if item.container!=2 or not valid_item_position(item,item.position,old_slots):raise BagError('Current bag layout is invalid')
        (normal if item.position<old_slots else special).append(item)
    if len(normal)>new_slots:raise BagError('普通背包空间不足，暂时无法缩减容量。')
    kept={item.position:item for item in normal if item.position<new_slots}
    if len(kept)!=sum(item.position<new_slots for item in normal):raise BagError('Duplicate current ordinary position')
    overflow=sorted((item for item in normal if item.position>=new_slots),key=lambda i:(i.position,i.guid))
    free=(p for p in range(new_slots) if p not in kept)
    for item in overflow:kept[next(free)]=item
    result=[]
    for position,item in sorted(kept.items()):result.append(replace(item,position=position))
    result.extend(replace(item,position=item.position-old_slots+new_slots) for item in special)
    if len({i.position for i in result})!=len(result) or len({i.guid for i in result})!=len(result):raise BagError('Bag reflow identity collision')
    if any(not valid_item_position(i,i.position,new_slots) for i in result):raise BagError('Invalid resulting bag layout')
    return result


class BagExpansion:
    def __init__(self,mall,role,nonce,emit):
        self.mall=mall;self.role=role;self.nonce=nonce;self.emit=emit
        self.emit('bag_expansion_initialized',actor=mall.actor,ordinary_capacity=mall.store.state.bag_slots,
                  installed=[i.template_id for i in mall.store.state.installed_bags],policy=POLICY)

    def _eligible(self,item):
        row=bag_row(item.template_id)
        if type(item) is not NormalItem or item.count!=1 or item.subtype!=0 or item.fish_weight or item.use_count:
            raise BagError('扩展背包必须整件安装')
        level=self.role.get('level')
        if type(level) is not int or level<row['min_level'] or row['max_level'] and level>row['max_level']:
            raise BagError('背包等级条件不符')
        return replace(item,flags=item.flags|1 if row['binding']==1 else item.flags)

    def _install(self,state,source,slot):
        source=self._eligible(source)
        original=next(i for i in state.items if i.guid==source.guid)
        previous=next((i for i in state.installed_bags if i.position==slot),None)
        state.items.remove(original)
        if previous is not None:
            state.installed_bags.remove(previous)
            state.items.append(replace(previous,container=2,position=original.position))
        state.installed_bags.append(replace(source,container=3,position=slot))
        project_capacity(state)

    def _remove(self,state,source,destination):
        state.installed_bags.remove(source)
        project_capacity(state)
        new_slots=state.bag_slots
        occupied={i.position for i in state.items}
        if destination is None:destination=next((p for p in range(new_slots) if p not in occupied),None)
        if type(destination) is not int or not 0<=destination<new_slots or destination in occupied:
            raise BagError('缩小背包后没有可放回背包物品的普通空格')
        state.items.append(replace(source,container=2,position=destination))

    def handle_request(self,mid,inner):
        if mid!=0x3e80 or len(inner)<29 or inner[28] not in (1,3):return None
        if int.from_bytes(inner[16:24],'big')!=self.mall.actor:raise ValueError('Foreign bag owner')
        from native_purchase_store import PurchaseError,purchase_save_guard,transaction_lock
        store=self.mall.store;state=store.state;action=inner[28]
        request=decode_use(inner) if action==3 else decode_transfer(inner)
        key='bag.'+self.nonce+'.'+hashlib.sha256(inner).hexdigest()
        previous=state.bag_expansion_history.get(key)
        if action==3:
            container=request['container'];position=request['position']
            source=next((i for i in (state.items if container==2 else state.installed_bags if container==3 else ()) if i.position==position),None)
            if previous is None and (type(source) is not NormalItem or str(source.template_id) not in catalog()):return None
        else:
            if 3 not in (request['source'],request['destination']):return None
            source=next((i for i in (*state.items,*state.installed_bags) if (i.container,i.position)==(request['source'],request['source_slot'])),None)
        template_id=previous['template_id'] if previous is not None else source.template_id if source is not None else 0
        with transaction_lock(store),purchase_save_guard:
            try:
                store.assert_current_save()
                return self._apply(inner,request)
            except (PurchaseError,OSError) as error:
                self.emit('bag_expansion_rejected',actor=self.mall.actor,template_id=template_id,reason=str(error))
                return [build_result(action,-120008,template_id,request['callback'])]

    def _apply(self,inner,request):
        store=self.mall.store;state=store.state;action=inner[28]
        key='bag.'+self.nonce+'.'+hashlib.sha256(inner).hexdigest()
        previous=state.bag_expansion_history.get(key)
        if previous is not None:
            return [*self.mall.snapshot_packets(),build_result(previous['action'],0,previous['template_id'],previous['callback'])]
        if action==3:
            container=request['container'];position=request['position']
            source=next((i for i in (state.items if container==2 else state.installed_bags if container==3 else ()) if i.position==position),None)
            if type(source) is not NormalItem or str(source.template_id) not in catalog():return None
            def operation(proposed):
                if (request['batch'] not in (0,1) or request['target_type']!=0 or any(request['target']) or
                    request['reward'] or request['slots'] or request['amounts']):raise BagError('不支持背包批量或目标使用')
                if container==2:
                    slot=next((p for p in range(INSTALLED_SLOTS) if not any(i.position==p for i in proposed.installed_bags)),None)
                    if slot is None:raise BagError(f'{INSTALLED_SLOTS}个扩展背包槽已满，请明确拖动替换')
                    self._install(proposed,source,slot)
                else:self._remove(proposed,source,None)
        else:
            src=(request['source'],request['source_slot']);dst=(request['destination'],request['destination_slot'])
            if 3 not in (src[0],dst[0]):return None
            rows=[*state.items,*state.installed_bags]
            source=next((i for i in rows if (i.container,i.position)==src),None)
            destination=next((i for i in rows if (i.container,i.position)==dst),None)
            if source is None:
                return [build_result(1,-120008,0,request['callback'])]
            def operation(proposed):
                if src[0] not in (2,3) or dst[0] not in (2,3):raise BagError('不支持此扩展背包转移方向')
                if request['count'] not in (0,1):raise BagError('扩展背包必须整件转移')
                for cont,pos in (src,dst):
                    if not 0<=pos<(INSTALLED_SLOTS if cont==3 else state.bag_slots):raise BagError('扩展背包位置无效')
                if src==dst:return
                if src[0]==dst[0]==3:
                    proposed.installed_bags.remove(source)
                    if destination is not None:
                        proposed.installed_bags.remove(destination)
                        proposed.installed_bags.append(replace(destination,position=src[1]))
                    proposed.installed_bags.append(replace(source,position=dst[1]));return
                if src[0]==2:self._install(proposed,source,dst[1])
                elif destination is None:self._remove(proposed,source,dst[1])
                else:
                    if str(destination.template_id) not in catalog():raise BagError('普通物品不能交换到扩展背包槽')
                    self._install(proposed,destination,src[1])
        try:
            if len(state.bag_expansion_history)>=MAX_HISTORY:raise BagError('扩展背包操作记录已满')
            proposed=copy.deepcopy(state);operation(proposed)
            proposed.bag_expansion_history[key]=dict(action=action,template_id=source.template_id,guid=source.guid,callback=request['callback'])
            # All native packets must be valid before the one durable commit.
            packets=[*self.mall.snapshot_packets(proposed,clear_slots=total_slots(state.bag_slots)),
                     build_result(action,0,source.template_id,request['callback'])]
            store._commit(proposed)
        except BagError as error:
            self.emit('bag_expansion_rejected',actor=self.mall.actor,template_id=source.template_id,reason=str(error))
            return [build_result(action,-120008,source.template_id,request['callback'])]
        self.mall._restore()
        self.emit('bag_expansion_committed',actor=self.mall.actor,action=action,template_id=source.template_id,guid=str(source.guid),
                  before=state.bag_slots,after=proposed.bag_slots,installed=[dict(template_id=i.template_id,guid=str(i.guid),position=i.position) for i in proposed.installed_bags],policy=POLICY)
        return packets
