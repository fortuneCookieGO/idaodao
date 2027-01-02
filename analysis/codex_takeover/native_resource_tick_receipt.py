"""原MP/杀意周期恢复的Store提交凭据，供待地形的纯位移保留最新资源。"""
from collections import deque
from dataclasses import dataclass
import copy,hashlib,pickle

_SEAL=object()


@dataclass(frozen=True)
class Receipt:
    seal:object;store:object;producer:object;index:int;before:object;after:object;signature:str


def _signature(store,producer,index,before,after):
    # This runs on the socket-owner thread once per active second. Pickling
    # two complete multi-megabyte state graphs here made every XP4/MP tick
    # stall the loop for tens of milliseconds. Store states are immutable
    # snapshots: bind their exact top-level object references and the exact
    # power maps, which are the only values changed by a resource tick.
    # Full value matching of the before/after chains remains in matches().
    field_refs=lambda state:tuple((key,id(value))for key,value in state.__dict__.items())
    bound=(id(store),id(producer),index,id(before),id(after),
           field_refs(before),field_refs(after),before.powers,after.powers)
    return hashlib.sha256(pickle.dumps(bound,protocol=5)).hexdigest()


def commit(producer,proposed):
    from native_power4 import Power4Ticker
    from native_mana_restore import ManaRestore
    if type(producer)is Power4Ticker:index=4
    elif type(producer)is ManaRestore:index=1
    else:raise ValueError('资源周期凭据必须来自原杀意或MP恢复器')
    store=producer.store;before=store.state
    old=before.powers[index];new=proposed.powers[index]
    # Deferred resource drafts share every unchanged top-level field with the
    # immutable Store snapshot. Accept that identity-preserving form without
    # deep-copying and comparing the entire multi-megabyte graph every tick.
    shallow=(type(proposed)is type(before)
        and hasattr(before,'__dict__') and proposed.__dict__.keys()==before.__dict__.keys()
        and proposed.powers is not before.powers
        and all(getattr(proposed,key)is value for key,value in before.__dict__.items() if key!='powers')
        and set(proposed.powers)==set(before.powers)
        and all(proposed.powers[key]==value for key,value in before.powers.items() if key!=index)
        and proposed.powers[index]==new)
    if not shallow:
        expected=copy.deepcopy(before);expected.powers[index]=new
        if proposed!=expected:raise ValueError('资源周期恢复提交了额外Store变化')
    store._commit(proposed)
    # 最大值重算不属于周期恢复，不授权位移接受这种资料变更。
    if new[1]!=old[1]or not old[0]<new[0]<=new[1]:return
    receipt=Receipt(_SEAL,store,producer,index,before,proposed,_signature(store,producer,index,before,proposed))
    rows=getattr(store,'_resource_tick_receipts',None)
    if rows is None:rows=deque(maxlen=16);store._resource_tick_receipts=rows
    rows.append(receipt)


def matches(store,before,after,before_powers,after_powers):
    """只接受已成功写盘的完整连续链；手改资源或无凭据写盘不会匹配。"""
    current=before;powers=dict(before_powers)
    for row in getattr(store,'_resource_tick_receipts',()):
        if row.before!=current:continue
        if(row.seal is not _SEAL or row.store is not store or row.producer.store is not store
           or row.signature!=_signature(store,row.producer,row.index,row.before,row.after)):
            raise ValueError('原资源周期恢复凭据已改变')
        powers[row.index]=row.after.powers[row.index];current=row.after
        if current==after:return powers==after_powers
    return False
