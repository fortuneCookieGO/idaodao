"""原生福利签到消息；布局见 static/welfare/wire_codecs.txt。"""
import struct
from native_items import response

DATA_REQ,DATA_RSP=0x52c8,0x52c9
SIGNIN,SIGNIN_RSP=0x52ca,0x52c6
IS_REQ,IS_RSP=0x52cb,0x52cc
RESIGN_INFO_REQ,RESIGN_INFO_RSP=0x52cd,0x52ce
RESIGN_REQ,RESIGN_RSP=0x52cf,0x52d0
GIFT_CLAIM,GIFT_CLAIM_RSP=0x5141,0x5142
GIFT_STATE_SYNC=0x514b
PANEL_OPEN=0x402
PANEL_NAME=b'QSUINewBiePlayerReward'
REQUESTS=(DATA_REQ,SIGNIN,IS_REQ,RESIGN_INFO_REQ,RESIGN_REQ,GIFT_CLAIM)
GIFT_RECORDS=256

def decode_request(inner,actor):
    if len(inner)!=32:raise ValueError('福利签到请求长度不符')
    size,mid=struct.unpack_from('>II',inner)
    if size!=len(inner)or mid not in REQUESTS or int.from_bytes(inner[16:24],'big')!=actor or int.from_bytes(inner[24:28],'big')!=mid:
        raise ValueError('福利签到请求身份或消息号不符')
    return mid,struct.unpack_from('>i',inner,28)[0]

def build_data(months,accumulated,series,claimed,counts,total):
    body=struct.pack('>3I4i',*months,accumulated,series,claimed,len(counts))
    body+=b''.join(struct.pack('>ii',*row)for row in counts)
    return response(DATA_RSP,body+struct.pack('>i',total))

def build_signin(rewards=(),error=0):
    if len(rewards)>8:raise ValueError('签到奖励超出原生8项上限')
    return response(SIGNIN_RSP,struct.pack('>ii',error,len(rewards))+b''.join(struct.pack('>i',r)for r in rewards))

def build_is(claimed):return response(IS_RSP,struct.pack('>i',claimed))
def build_resign_info():return response(RESIGN_INFO_RSP,struct.pack('>5i',0,0,0,0,0))
def build_resign(error):return response(RESIGN_RSP,struct.pack('>i',error))
def build_gift_result(gift_id,error=0):return response(GIFT_CLAIM_RSP,struct.pack('>ii',gift_id,error))

def is_newbie_panel(inner,actor):
    if len(inner)<32:return False
    size,mid=struct.unpack_from('>II',inner)
    if size!=len(inner)or mid!=PANEL_OPEN:return False
    if int.from_bytes(inner[16:24],'big')!=actor or int.from_bytes(inner[24:28],'big')!=mid:return False
    length=struct.unpack_from('>I',inner,28)[0]
    if not 0<length<=len(inner)-32:return False
    return inner[32:32+length].rstrip(b'\x00')==PANEL_NAME

def build_gift_state(claimed,online,login_days,now):
    # Native 0x514b reads 256 packed 5-byte records then seven i32 progress fields.
    values=set(claimed)
    body=bytearray(GIFT_RECORDS*5+28)
    stamp=int(now)
    for gift_id in values:
        if not 0<=gift_id<GIFT_RECORDS:raise ValueError('天涯有礼礼包编号超出同步范围')
        struct.pack_into('>Bi',body,gift_id*5,1,stamp)
    struct.pack_into('>7i',body,GIFT_RECORDS*5,0,int(online),int(login_days),0,stamp,0,0)
    return response(GIFT_STATE_SYNC,bytes(body))
