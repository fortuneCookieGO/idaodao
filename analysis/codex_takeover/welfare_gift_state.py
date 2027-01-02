"""天涯有礼礼包领取记录与累计在线时长，与福利签到同档保存。"""

SAVE_VERSION = 299


def initial():
    return dict(claimed=[], online=0, session='', online_at=0)


def validate(progress):
    if type(progress) is not dict or set(progress) != set(initial()):
        raise ValueError('天涯有礼存档字段不符')
    claimed = progress['claimed']
    if (type(claimed) is not list or len(claimed) > 128
            or any(type(gift) is not int or not 0 <= gift < 2**31 for gift in claimed)
            or claimed != sorted(set(claimed))):
        raise ValueError('天涯有礼领取记录不符')
    if type(progress['online']) is not int or not 0 <= progress['online'] < 2**31:
        raise ValueError('天涯有礼在线时长不符')
    if type(progress['online_at']) is not int or not 0 <= progress['online_at'] < 2**31:
        raise ValueError('天涯有礼在线时间戳不符')
    session = progress['session']
    if type(session) is not str or len(session) > 64 or not session.isascii():
        raise ValueError('天涯有礼会话标识不符')
