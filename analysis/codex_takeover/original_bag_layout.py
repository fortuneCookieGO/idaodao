"""Explicit ordinary capacity plus300 original class-restricted positions.

Native30F3EB0/1E751F0 move normal nExtParamType23/28 items between the two
container2 regions. Resource identity: static/mall/read_item_catalog.js reads
world+230 normal table, +284 nExtParamType; build_catalog.py preserves those
rows in item_catalog.json. items_candidate.manifest.json independently records
2220250's original native extParamType23. No wire subtype/type ranges guessed.
"""
from functools import lru_cache
import json,re
from pathlib import Path
from native_items import NormalItem,EquipmentItem

ORDINARY_SLOTS=32
SPECIAL_SLOTS=300
TOTAL_SLOTS=ORDINARY_SLOTS+SPECIAL_SLOTS
# Native container2 combined domain is51..814 (764 positions). Installed bags
# occupy the following ten slots in separate container3, not this domain.
MAX_ORDINARY_SLOTS=464
MAX_TOTAL_SLOTS=MAX_ORDINARY_SLOTS+SPECIAL_SLOTS
_ROOT=Path(__file__).resolve().parent


def _load_special_templates(catalog_path,manifest_path):
    doc=json.loads(Path(catalog_path).read_text(encoding='utf-8'))
    if doc.get('schema')!='tianya-native-item-resources' or doc.get('version')!=1 or not doc.get('source') or type(doc.get('items')) is not dict:
        raise ValueError('Original item layout catalog provenance/schema')
    result={}
    for key,row in doc['items'].items():
        if type(row) is not dict or row.get('kind')!='normal' or row.get('ext_param_type') not in (23,28):continue
        tid=row.get('template_id')
        if type(tid) is not int or not 0<tid<2**32 or str(tid)!=key or row.get('source_table')!=0x230 or type(row['ext_param_type']) is not int:
            raise ValueError('Original special normal-item resource identity')
        result[tid]=row['ext_param_type']
    manifest=json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    # Independent original capture, not the manifest's playable item position.
    if not manifest.get('resource_source') or not re.fullmatch('[a-f0-9]{64}',manifest.get('resource_sha256','')):
        raise ValueError('Original candidate resource provenance')
    rows=[r for r in manifest.get('resources',()) if r.get('kind')=='native_item_resource' and r.get('id')==2220250]
    if len(rows)!=1 or type(rows[0].get('extParamType')) is not int or rows[0]['extParamType']!=23:
        raise ValueError('Original2220250 special-item evidence')
    existing=doc['items'].get('2220250')
    if existing is not None and (existing.get('kind')!='normal' or existing.get('ext_param_type')!=23 or existing.get('source_table')!=0x230):
        raise ValueError('Conflicting original2220250 resource facts')
    result[2220250]=23
    return frozenset(result)


@lru_cache(maxsize=1)
def _special_templates():
    return _load_special_templates(_ROOT/'static/mall/item_catalog.json',_ROOT/'items_candidate.manifest.json')


def _item_identity(item):
    if type(item) is NormalItem:return item.template_id,'normal'
    if type(item) is EquipmentItem:return item.template_id,'equipment'
    if type(item) is dict and item.get('kind') in ('normal','equipment'):
        return item.get('template_id'),item['kind']
    return None,None


def is_special_item(item):
    """Only actualNormalItem or explicit kind=normal persisted rows qualify."""
    tid,kind=_item_identity(item)
    return kind=='normal' and type(tid) is int and tid in _special_templates()


def ordinary_capacity(value):
    if type(value) is not int or not 1<=value<=MAX_ORDINARY_SLOTS:
        raise ValueError('Original ordinary capacity outside1..464')
    return value


def total_slots(bag_slots=ORDINARY_SLOTS):
    return ordinary_capacity(bag_slots)+SPECIAL_SLOTS


def valid_item_position(item,position,bag_slots=ORDINARY_SLOTS):
    """Old special items may remain in ordinary slots until original relocation.

    Special positions require verified normal resources. Unknown templates,
    equipment, inferred IDs or caller-provided extParamType cannot grant them.
    Other template/quantity/flags validation remains the state owner's duty.
    """
    bag_slots=ordinary_capacity(bag_slots)
    tid,kind=_item_identity(item)
    if kind is None or type(tid) is not int or not 0<tid<2**32 or type(position) is not int:return False
    return 0<=position<bag_slots or bag_slots<=position<total_slots(bag_slots) and is_special_item(item)


def allocation_slots(item,bag_slots=ORDINARY_SLOTS):
    """New slot domain: item/dataclass row, or an original template integer.

    Unknown IDs never gain special positions; inventory owner still rejects an
    item without its policy. No fallback to ordinary positions when special full.
    """
    bag_slots=ordinary_capacity(bag_slots)
    if type(item) is int:
        if not 0<item<2**32:raise ValueError('Original layout template ID')
        special=item in _special_templates()
    else:
        tid,kind=_item_identity(item)
        if kind is None or type(tid) is not int or not 0<tid<2**32:raise ValueError('Original layout item kind/template')
        special=is_special_item(item)
    return range(bag_slots,total_slots(bag_slots)) if special else range(bag_slots)


def update_packets(items=(),clear=(),quiet=True):
    """Original3E82 bounds each packet to600 records, including clears."""
    from native_items import build_update
    items=list(items);clear=list(clear)
    rows=[('item',i) for i in items]+[('clear',p) for p in clear]
    return [build_update([v for k,v in chunk if k=='item'],
                         [v for k,v in chunk if k=='clear'],quiet=quiet)
            for start in range(0,len(rows),600) for chunk in [rows[start:start+600]]]
