"""Original native Wenxin query, identification, spell fusion, decomposition and plans."""
import struct
from skill_protocol import request_body,response
REQUESTS=frozenset((0x1b31,0x1b33,0x1b35,0x1b37,0x1b39,0x1b3b,0x1b3d,0x1b3f,0x1b41))
MAX_PAGES=8
MAX_SLOTS=9
MAX_LABEL_WIRE_BYTES=32
MAX_IDENTIFY_ROWS=9
MAX_IDENTIFY_QUANTITY=30

def decode_request(mid,raw,actor):
    body=request_body(mid,raw)
    if int.from_bytes(raw[16:24],'big')!=actor:raise ValueError('Foreign fusion request owner')
    if mid==0x1b31:
        if len(body)!=1:raise ValueError('Original Wenxin query requires1byte')
        return dict(action='info',query=body[0])
    if mid==0x1b33:
        if len(body)!=12:raise ValueError('Original Wenxin training requires three i32 fields')
        realm,node,count=struct.unpack('>iii',body)
        return dict(action='train',realm=realm,node=node,count=count)
    if mid==0x1b35:
        # 39F74B0 names stWuxing_extract_req.b_reserve; 3CBD4EF reads one byte.
        if len(body)!=1:raise ValueError('Original Wenxin insight extraction requires1byte')
        return dict(action='extract',reserve=body[0])
    if mid==0x1b37:
        if len(body)!=9:raise ValueError('Original Wenxin breakthrough requires two i32 and a byte')
        realm,node,stable=struct.unpack('>iiB',body)
        if stable>1:raise ValueError('Invalid Wenxin breakthrough mode')
        return dict(action='breakthrough',realm=realm,node=node,stable=bool(stable))
    if mid==0x1b39:
        if len(body)!=4:raise ValueError('Original Wenxin reset requires one realm i32')
        return dict(action='reset_training',realm=struct.unpack('>i',body)[0])
    if mid==0x1b3d:
        if len(body)<4:raise ValueError('Invalid Wenxin identification header')
        count,=struct.unpack_from('>i',body)
        if not 1<=count<=MAX_IDENTIFY_ROWS or len(body)!=4+12*count:
            raise ValueError('Invalid Wenxin identification row count')
        rows=[dict(slot=slot,realm=realm,count=quantity) for slot,realm,quantity in struct.iter_unpack('>iii',body[4:])]
        return dict(action='identify',rows=rows)
    if mid==0x1b3f:
        # 3CBCF20 reads iBag_type, iBag_slot_cnt, bag_slot_arr.
        if len(body)<8:raise ValueError('Invalid Wenxin decomposition header')
        container,count=struct.unpack_from('>ii',body)
        if not 1<=count<=30 or len(body)!=8+count*4:raise ValueError('Invalid Wenxin decomposition count')
        return dict(action='decompose',container=container,slots=list(struct.unpack_from(f'>{count}i',body,8)))
    if mid==0x1b41:
        return dict(action='save_loadout',loadout=decode_loadout(body))
    if mid!=0x1b3b or len(body)!=8:raise ValueError('Original fusion request requires twoi32')
    serial,op=struct.unpack('>ii',body)
    if not 1<=serial<=28 or op not in(0,1):raise ValueError('Original fusion serial/op bounds')
    return dict(action='merge'if op==0 else'separate',serial=serial,op=op)

def result(serial,op,error=0):
    if type(serial)is not int or not 1<=serial<=28 or type(op)is not int or op not in(0,1)or type(error)is not int or not -2**31<=error<2**31:raise ValueError('Original fusion response fields')
    return response(0x1b3c,struct.pack('>iii',serial,op,error))

def decompose_result(error=0):
    return response(0x1b40,struct.pack('>i',error))

def identify_result(error=0,guids=()):
    return response(0x1b3e,struct.pack(f'>ii{len(guids)}Q',error,len(guids),*guids))

def replay_identify(packet,owned):
    error,count=struct.unpack_from('>ii',packet,12)
    guids=struct.unpack_from(f'>{count}Q',packet,20)
    return identify_result(error,[guid for guid in guids if guid in owned])

def loadout_result(error=0):
    return response(0x1b42,struct.pack('>i',error))

def training_result(error=0,points=0,node=0):
    return response(0x1b34,struct.pack('>iii',error,points,node))

def extract_result(error=0,gained=0,balance=0,refresh_time=0):
    # 3CBC520 names stWuxing_extract_rsp: iRet, llWuxing_val(本次获得),
    # llCur_wuxing_val(当前余额), iLast_refresh_time. 39724C0 decodes 4+8+8+4.
    if (type(error)is not int or not -2**31<=error<2**31
            or type(refresh_time)is not int or not 0<=refresh_time<2**31
            or any(type(value)is not int or not 0<=value<2**63 for value in (gained,balance))):
        raise ValueError('Original Wenxin insight extraction response fields')
    return response(0x1b36,struct.pack('>iqqi',error,gained,balance,refresh_time))

def reset_training_result(error=0):
    return response(0x1b3a,struct.pack('>i',error))

def breakthrough_result(error=0,success=False,node=0):
    return response(0x1b38,struct.pack('>iBi',error,success,node))

def wuxing_added(amount,balance,*,from_buff=None):
    # iInc_wuxing_val, llWuxing_val, iWuxing_val_from_buff, iSrc_type.
    return response(0x1b43,struct.pack('>iqii',amount,balance,from_buff or 0,int(from_buff is not None)))

def validate_loadout(loadout):
    if type(loadout) is not dict or set(loadout)!={'active','pages'}:
        raise ValueError('Invalid Wenxin plan fields')
    active=loadout['active'];pages=loadout['pages']
    if type(active) is not int or type(pages) is not list or len(pages)>MAX_PAGES or not 0<=active<max(1,len(pages)):
        raise ValueError('Invalid Wenxin active page or page count')
    for page in pages:
        if type(page) is not dict or set(page)!={'name','guids'}:
            raise ValueError('Invalid Wenxin page fields')
        name=page['name'];guids=page['guids']
        if type(name) is not str or '\0' in name or len(name.encode('utf-8'))>=MAX_LABEL_WIRE_BYTES:
            raise ValueError('Invalid Wenxin page name')
        if type(guids) is not list or len(guids)>MAX_SLOTS or any(type(guid) is not int or not 0<=guid<2**64 for guid in guids):
            raise ValueError('Invalid Wenxin page item list')

def decode_loadout(body):
    # 3B2A900, then 3B2A5A0 per page.
    if len(body)<2 or body[1]>MAX_PAGES:
        raise ValueError('Invalid Wenxin plan header')
    active,count=body[:2];pos=2;pages=[]
    for _ in range(count):
        if pos+4>len(body):raise ValueError('Short Wenxin plan label length')
        length=struct.unpack_from('>I',body,pos)[0];pos+=4
        if not 1<=length<=MAX_LABEL_WIRE_BYTES or pos+length>=len(body):
            raise ValueError('Invalid Wenxin plan label size')
        label=body[pos:pos+length];pos+=length
        if label[-1]!=0 or b'\0' in label[:-1]:raise ValueError('Invalid Wenxin plan label terminator')
        slots=body[pos];pos+=1
        if slots>MAX_SLOTS or pos+8*slots>len(body):raise ValueError('Invalid Wenxin plan slots')
        pages.append(dict(name=label[:-1].decode('utf-8'),guids=list(struct.unpack_from(f'>{slots}Q',body,pos))))
        pos+=8*slots
    if pos!=len(body):raise ValueError('Trailing Wenxin plan bytes')
    return dict(active=active,pages=pages)

def encode_loadout(loadout):
    validate_loadout(loadout)
    pages=loadout['pages'];body=bytearray((loadout['active'],len(pages)))
    for page in pages:
        label=page['name'].encode('utf-8')+b'\0'
        guids=page['guids']
        body+=struct.pack('>I',len(label))+label+struct.pack(f'>B{len(guids)}Q',len(guids),*guids)
    return bytes(body)

def snapshot(serial=0,source_skills=(),loadout=None,*,wuxing=0,realms=None,from_buff=0,extract_pool=0,extract_refresh=0,extracted=False):
    """3B2B100 query reply with independent spell and equipment selections."""
    if type(serial)is not int or not 0<=serial<=28:raise ValueError('Original fusion serial bounds')
    if type(extract_pool)is not int or not 0<=extract_pool<2**63:raise ValueError('Original Wenxin insight pool bounds')
    if type(extracted)is not bool:raise ValueError('Original Wenxin first extract flag')
    if serial:
        if len(source_skills)!=2 or any(type(s)is not int or not 0<s<2**31 for s in source_skills):raise ValueError('Original source pair required')
        fusion=struct.pack('>iiii',1,serial,2,source_skills[0])+struct.pack('>i',source_skills[1])
    else:
        if source_skills:raise ValueError('Empty fusion has no source records')
        fusion=bytes(4)
    plans=bytes(2) if loadout is None else encode_loadout(loadout)
    records=() if realms is None else realms.items()
    # stWenxin_common_info, then stWenxin_xinjing_info. 3B291C0 names the25byte
    # prefix: llWuxing_val, llWuxing_cap_val, iWuxing_cap_update_time,
    # bExtracted, iWuxing_val_from_buff. cap_val carries the settled extractable
    # pool, update_time is the anchor from which the next point accrues, and
    # bExtracted toggles the client's first-time panel (bFirstWuXing = !bExtracted).
    training=bytearray(struct.pack('>qqiBii',wuxing,extract_pool,extract_refresh,int(extracted),from_buff,len(records)))
    for realm,(nodes,spent_wuxing) in records:
        training+=struct.pack('>ii',realm,len(nodes))
        for node in nodes:training+=struct.pack('>iiBii',*node)
        training+=struct.pack('>qqii',0,spent_wuxing,0,0)
    return response(0x1b32,bytes(training)+fusion+plans+bytes(12))
