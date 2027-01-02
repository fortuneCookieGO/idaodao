"""Build closed installed-bag rules from an owned-session read-only capture."""
from pathlib import Path
import hashlib,json,re,struct,sys

HERE=Path(__file__).resolve().parent
FIELDS=('id','name','binding','min_level','max_level','careers','sex','condition',
    'other_effect','other_batch_effect','client_effect','preprocess','skill','quest',
    'extra_type','extra_param','cost_item','cost_item_id','gift_drop_ctrl','reward_id',
    'count_limit_id','expire_type','expire_type2','expire_duration','expire_duration2',
    'expire_cron_bytes','expire_cron2_bytes','use_rewards','cost_item_counts','multi_select',
    'choose_num','characteristics','use_num')


def build(source):
    source=Path(source);blob=source.read_bytes();capture=json.loads(blob)
    if (capture.get('schema')!='tianya-choice-bag-resources-v1' or capture.get('read_only') is not True or
        capture.get('method')!='ReadProcessMemory' or capture.get('stable') is not True):
        raise ValueError('Original stable read-only bag capture required')
    original_xml=(HERE/'ext_items.xml').read_text(encoding='utf8')
    declared={int(t):int(c) for t,c in re.findall(r'<m_ExtItems dwItemID="(\d+)"[^>]+nValue="(\d+)"',original_xml)}
    live={r['id']:r['value'] for r in capture['ext_items']}
    if declared!=live or len(live)!=15:raise ValueError('Original declared/loaded ExtItem rows disagree')
    items={}
    for tid,capacity in live.items():
        rawrow=capture['bags'][str(tid)]
        row={k:rawrow[k] for k in FIELDS}
        raw=bytes.fromhex(rawrow['raw_hex'])
        if len(raw)!=0x6e8 or struct.unpack_from('<I',raw)[0]!=tid:raise ValueError('Original bag raw identity')
        if rawrow['kind']!='normal' or struct.unpack_from('<i',raw,0x280)[0]!=1:raise ValueError('Original bag must be a nonstacking normal resource')
        if sorted(row['characteristics'])!=[6,10000]:raise ValueError('Unexpected original bag category metadata')
        if row['binding'] not in (0,1,2) or row['sex']!=[1,2,3] or row['careers']!=[-1]:raise ValueError('Original bag eligibility unresolved')
        if row['min_level']!=1 or row['max_level']!=0 or row['use_num'] not in (0,1):raise ValueError('Unexpected original bag level/use fields')
        if any(row[k] for k in ('condition','other_effect','other_batch_effect','client_effect','preprocess',
            'skill','quest','extra_type','extra_param','cost_item','cost_item_id','gift_drop_ctrl','reward_id',
            'count_limit_id','use_rewards','cost_item_counts','multi_select','choose_num')):
            raise ValueError('Original bag contains unhandled gameplay rule')
        temporary=any(row[k] for k in ('expire_type','expire_type2','expire_duration','expire_duration2','expire_cron_bytes','expire_cron2_bytes'))
        row.update(capacity=capacity,supported=not temporary,raw_sha256=hashlib.sha256(raw).hexdigest(),
            source_table=0x230,ext_item_table=0x598)
        if temporary:row['reason']='此背包有原始时效，尚未恢复到期处理；保留物品，不予永久扩容'
        items[str(tid)]=row
    return dict(schema='tianya-original-bag-expansion-v1',source=str(source.resolve()),
        source_sha256=hashlib.sha256(blob).hexdigest(),executable_sha256=capture['exe_sha256'],
        ext_table_xml_sha256=hashlib.sha256((HERE/'ext_items.xml').read_bytes()).hexdigest(),items=items,
        metadata_note='m_nCategoryArray at1a0 is captured category metadata [6,10000], not arbitrary executable UseCondition; exact ExtItem membership identifies bags.',
        offline_policy=dict(base_ordinary_slots=32,installed_slots=10,
            right_click='First empty installed slot; refuse all ten full.',
            explicit_replacement='Original container3 transfer, retaining old bag GUID in container2.',
            shrink='Retain ordinary positions below new capacity; refill only overflow into first free ordinary slots; shift all special offsets.',
            capacity='existing offline base32 + sum of original ExtItem nValue for actual installed bags'))


if __name__=='__main__':
    doc=build(sys.argv[1]);destination=HERE/'bag_expansion_catalog.json'
    destination.write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'path':str(destination),'supported':sum(r['supported'] for r in doc['items'].values()),
        'unsupported':[int(k) for k,r in doc['items'].items() if not r['supported']],
        'source_sha256':doc['source_sha256']},ensure_ascii=False))
