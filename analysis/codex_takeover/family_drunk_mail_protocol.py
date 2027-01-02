"""Native MailSystem requests and system-award mail."""
from io import BytesIO
import struct

from native_items import NormalItem, item_wire
from skill_protocol import request_body, response

LIST_REQ, LIST_RSP = 0x145c, 0x1465
WRITE_REQ, WRITE_RSP = 0x13f8, 0x1401
READ_REQ, READ_RSP = 0x140c, 0x1415
CLAIM_REQ, CLAIM_RSP = 0x1420, 0x1429
BATCH_CLAIM_REQ = 0x14e8
DELETE_REQ, DELETE_RSP = 0x14de, 0x14e7
NEW_MAIL = 0x14d3
MAX_MAIL = 100
ATTACHMENTS = 14
MAIL_SOURCE = 1
MAIL_TYPE = 1
CLAIM_MONEY, CLAIM_ITEM, CLAIM_ITEMS = range(3)


def decode_request(mid, inner, actor):
    raw = request_body(mid, inner)
    if int.from_bytes(inner[16:24], 'big') != actor:
        raise ValueError('邮件请求角色不符')
    if mid == LIST_REQ:
        if raw != bytes(20):
            raise ValueError('无效邮件列表请求')
        return 0
    sizes = (20,) if mid == READ_REQ else (24, 28)
    if len(raw) not in sizes:
        raise ValueError('无效邮件请求尺寸')
    source, mailbox, mail = struct.unpack_from('>iQQ', raw)
    # The client fills the second Q with the opened mailbox NPC's actor id
    # (for example 大宋邮差), not a remote server selector. Local mail is
    # identified by source and mail id, so accept both zero and actor ids.
    if source not in (0, MAIL_SOURCE, 2) or not mail:
        raise ValueError('无效本地邮件来源')
    if mid == CLAIM_REQ:
        if len(raw) == 28:
            mode, slot = struct.unpack_from('>ii', raw, 20)
            if mode == CLAIM_ITEM and 0 <= slot < ATTACHMENTS:
                return mail, mode, slot
        else:
            mode, = struct.unpack_from('>i', raw, 20)
            if mode in (CLAIM_MONEY, CLAIM_ITEMS):
                return mail, mode, None
        raise ValueError('无效邮件附件操作')
    return mail


def decode_write_request(inner, actor):
    """Decode the original personal mail form with slot-identified attachments."""
    raw = BytesIO(request_body(WRITE_REQ, inner))
    if int.from_bytes(inner[16:24], 'big') != actor:
        raise ValueError('邮件请求角色不符')

    def read(size):
        data = raw.read(size)
        if len(data) != size:
            raise ValueError('发信报文长度无效')
        return data

    def unpack(fmt):
        return struct.unpack(fmt, read(struct.calcsize(fmt)))

    def string(limit):
        length, = unpack('>I')
        if not 1 <= length <= limit:
            raise ValueError('发信报文文本长度无效')
        text = read(length)
        if text[-1:] != b'\0' or b'\0' in text[:-1]:
            raise ValueError('发信报文文本未正确结束')
        return text[:-1].decode('utf-8')

    entry, entry_param, mail_id, mail_type, subtype, *_, sender_id = unpack('>iQQiB7iQ')
    sender = string(32)
    receiver_uin, receiver_type, receiver_id = unpack('>IBQ')
    receiver = string(32)
    title = string(64)
    text = string(1024)
    money_count, = unpack('>B')
    if money_count > 4:
        raise ValueError('发信报文货币附件数量无效')
    money = tuple(unpack('>iQ') for _ in range(money_count))
    charge = unpack('>iQ')
    count, = unpack('>B')
    if count > ATTACHMENTS:
        raise ValueError('发信报文附件数量无效')
    positions = unpack(f'>{ATTACHMENTS}i')
    guids = unpack(f'>{ATTACHMENTS}Q')
    # The compose panel provides bag selectors. Item records in the request
    # are the empty original unions, and the server resolves owned instances.
    empty_items = item_wire(None) * ATTACHMENTS
    if read(len(empty_items)) != empty_items:
        raise ValueError('发信报文含非空附件数据')
    source, = unpack('>I')
    source_text = string(64)
    if raw.read(1):
        raise ValueError('发信报文含多余数据')
    return dict(entry=entry, entry_param=entry_param, mail_id=mail_id, mail_type=mail_type,
                subtype=subtype, sender_id=sender_id, sender=sender, receiver_uin=receiver_uin,
                receiver_type=receiver_type, receiver_id=receiver_id, receiver=receiver,
                title=title, text=text, money=money, charge=charge,
                attachments=tuple(zip(positions[:count], guids[:count], strict=True)),
                source=source, source_text=source_text)


def decode_batch_claim_request(inner, actor):
    raw = request_body(BATCH_CLAIM_REQ, inner)
    if int.from_bytes(inner[16:24], 'big') != actor or len(raw) < 4:
        raise ValueError('无效批量领取邮件请求')
    count, = struct.unpack_from('>I', raw, 0)
    if not 0 <= count <= MAX_MAIL or len(raw) != 4 + count * 24:
        raise ValueError('无效批量领取邮件数量')
    entries = []
    for index in range(count):
        source, mailbox, mail_id, mode = struct.unpack_from('>iQQi', raw, 4 + index * 24)
        if source not in (0, MAIL_SOURCE, 2) or not mail_id or mode not in (CLAIM_MONEY, CLAIM_ITEMS):
            raise ValueError('无效批量领取邮件项')
        entries.append((mail_id, mode))
    return entries


def decode_delete_request(inner, actor):
    raw = request_body(DELETE_REQ, inner)
    if int.from_bytes(inner[16:24], 'big') != actor or len(raw) < 16:
        raise ValueError('无效邮件删除请求')
    source, server, count = struct.unpack_from('>iQi', raw)
    if source or server or not 0 <= count <= MAX_MAIL or len(raw) != 16 + count * 8:
        raise ValueError('无效邮件删除范围')
    return struct.unpack_from(f'>{count}Q', raw, 16)


def write_result(mail_id, error=0):
    return response(WRITE_RSP, struct.pack('>Qi', mail_id, error))


def _string(value, limit):
    raw = value.encode('utf-8')
    if len(raw) >= limit or b'\0' in raw:
        raise ValueError('邮件文本超出原协议容量')
    return struct.pack('>I', len(raw) + 1) + raw + b'\0'


def mail_list(rows, *, error=0):
    if len(rows) > MAX_MAIL:
        raise ValueError('邮箱超过原客户端列表容量')
    body = bytearray(struct.pack('>Qi', 0, len(rows)))
    for row in rows:
        source = 0 if row.get('personal') else MAIL_SOURCE
        # 该字段是未读标记：1=未读，0=已读；存档 read_at=0 表示未读。
        body.extend(struct.pack('>QiBiiiQ', row['id'], row.get('kind', MAIL_TYPE), 0, source,
                                int(not row['read_at']), int(not row['claimed']), 0))
        body.extend(_string(row['sender'], 32))
        body.extend(_string(row['title'], 64))
        body.extend(struct.pack('>ii', row['expires'], row['sent']))
    body.extend(struct.pack('>i', error))
    return response(LIST_RSP, body)


def read_mail(actor, name, row, *, error=0):
    if row is None:
        row = dict(id=0, sender='', title='', text='', template=0, sent=0, read_at=0, expires=0, claimed=True)
    source = 0 if row.get('personal') else MAIL_SOURCE
    body = bytearray(struct.pack('>iQiB7iQ', error, row['id'], row.get('kind', MAIL_TYPE), 0, 0, source,
                                 int(not row['read_at']), int(not row['claimed']),
                                 row['sent'], row['read_at'], row['expires'], row.get('sender_id', 0)))
    body.extend(_string(row['sender'], 32))
    body.extend(struct.pack('>IBQ', 0, 0, actor))
    body.extend(_string(name, 32))
    body.extend(_string(row['title'], 64))
    body.extend(_string(row['text'], 1024))
    money = () if row['claimed'] else row.get('money_attachments', ())
    if len(money) > 4:
        raise ValueError('邮件货币超出原协议容量')
    body.extend(bytes([len(money)]))
    for kind, amount in money:
        body.extend(struct.pack('>iQ', kind, amount))
    body.extend(struct.pack('>iQ', 0, row.get('charge', 0)))
    if row['claimed']:
        attachments = ()
    elif 'exact_attachments' in row:
        attachments = row['exact_attachments']
    else:
        rewards = row['attachments'] if 'attachments' in row else ((row['template'], 1),)
        flags = row.get('attachment_flags', {})
        attachments = tuple(NormalItem(tid, row['id'] + i, count, i, flags=flags.get(tid, 1))
                            for i, (tid, count) in enumerate(rewards))
    if len(attachments)>ATTACHMENTS:raise ValueError('邮件附件超过原协议容量')
    body.extend(bytes([sum(item is not None for item in attachments)]))
    body.extend(bytes(ATTACHMENTS * 4))
    for attachment in attachments:body.extend(struct.pack('>Q',attachment.guid if attachment is not None else 0))
    body.extend(bytes((ATTACHMENTS-len(attachments))*8))
    for attachment in attachments:body.extend(item_wire(attachment))
    body.extend(item_wire(None)*(ATTACHMENTS-len(attachments)))
    body.extend(bytes(4) + _string('', 32))
    return response(READ_RSP, body)


def claim_result(mail, error=0):
    return response(CLAIM_RSP, struct.pack('>Qi', mail, error))


def delete_result(error=0):
    return response(DELETE_RSP, struct.pack('>i', error))


def new_mail():
    return response(NEW_MAIL, struct.pack('>iQQ', 1, 0, 0))
