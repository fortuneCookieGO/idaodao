"""Loopback-only native raw protocol responder for this owned offline client.

The validated replay supplies initial login/world messages. Stateful feature
handlers can answer repeated requests; no external endpoint or JSON wire format.
"""
from collections import Counter, defaultdict, deque
import gc
import json
import os
from pathlib import Path
import select
import socket
import struct
import threading
import time
import traceback

from build_create_role_probe import records_from_file, grouping

# The client's expanded input buffer also contains the four-byte outer prefix.
MAX_FRAME = 1024 * 1024 - 4
RESPONSE_SEND_TIMEOUT = 2.0

def _full_gc_fields(before):
    after = gc.get_stats()[2]
    collections = after['collections'] - before['collections']
    if not collections:
        return {}
    fields = {'full_gc_collections': collections}
    if 'duration' in before:
        fields['full_gc_ms'] = round((after['duration'] - before['duration']) * 1000, 1)
    return fields

def _exception_fields(error):
    """Bounded diagnostics without locals; never changes transport handling."""
    detail=error;seen=set()
    while id(detail)not in seen:
        seen.add(id(detail));cause=detail.__cause__ or detail.__context__
        if cause is None:break
        detail=cause
    io=detail if isinstance(detail,OSError) else error
    trace=''.join(traceback.format_exception(type(io),io,io.__traceback__,limit=-12,chain=False))[-4096:]
    return dict(error=repr(error)[:4096],traceback=trace,errno=getattr(io,'errno',None),winerror=getattr(io,'winerror',None),
        filename=None if getattr(io,'filename',None)is None else str(io.filename)[:1024],
        filename2=None if getattr(io,'filename2',None)is None else str(io.filename2)[:1024])


def wire(inner):
    if len(inner) < 8 or len(inner) > MAX_FRAME:
        raise ValueError('Invalid response length')
    if struct.unpack_from('>I', inner)[0] != len(inner):
        raise ValueError('Response inner length mismatch')
    return struct.pack('<I', len(inner)) + inner


try:
    from td_native_rs import RustFrameReader as _RustFrameReader
except ImportError:
    _RustFrameReader = None


class FrameReader:
    def __new__(cls,*,allow_npc_stop_echo=False,allow_attribute_echo=False,allow_instance_entry_echo=False,
                allow_calendar_info_echo=False,allow_knack_info_echo=False,allow_statistics_echo=False,
                allow_login_3fa_echo=False,allow_manor_info_echo=False,allow_actor_info_echo=False,
                allow_mode_info_echo=False,allow_rank_info_echo=False,allow_any_s2c_echo_resync=False,
                allow_stream_resync=False,on_echo=None):
        if cls is FrameReader and _RustFrameReader is not None:
            try:
                return _RustFrameReader(
                    allow_npc_stop_echo=allow_npc_stop_echo,allow_attribute_echo=allow_attribute_echo,
                    allow_instance_entry_echo=allow_instance_entry_echo,allow_calendar_info_echo=allow_calendar_info_echo,
                    allow_knack_info_echo=allow_knack_info_echo,allow_statistics_echo=allow_statistics_echo,
                    allow_login_3fa_echo=allow_login_3fa_echo,allow_manor_info_echo=allow_manor_info_echo,
                    allow_actor_info_echo=allow_actor_info_echo,allow_mode_info_echo=allow_mode_info_echo,
                    allow_rank_info_echo=allow_rank_info_echo,allow_any_s2c_echo_resync=allow_any_s2c_echo_resync,
                    allow_stream_resync=allow_stream_resync,on_echo=on_echo)
            except TypeError:
                pass
        return super().__new__(cls)

    def __init__(self,*,allow_npc_stop_echo=False,allow_attribute_echo=False,allow_instance_entry_echo=False,
                 allow_calendar_info_echo=False,allow_knack_info_echo=False,allow_statistics_echo=False,
                 allow_login_3fa_echo=False,allow_manor_info_echo=False,allow_actor_info_echo=False,
                 allow_mode_info_echo=False,allow_rank_info_echo=False,allow_any_s2c_echo_resync=False,
                 allow_stream_resync=False,on_echo=None):
        self.pending = bytearray()
        self.allow_any_s2c_echo_resync=allow_any_s2c_echo_resync
        self.allow_stream_resync=allow_stream_resync
        self.allow_npc_stop_echo=allow_npc_stop_echo;self.on_echo=on_echo
        self.recent_npc_stops=deque(maxlen=32)
        self.allow_attribute_echo=allow_attribute_echo
        self.recent_attribute_echoes=deque(maxlen=32)
        self.allow_instance_entry_echo=allow_instance_entry_echo
        self.recent_instance_entry_echoes=deque(maxlen=32)
        self.allow_calendar_info_echo=allow_calendar_info_echo
        self.recent_calendar_info_echoes=deque(maxlen=32)
        self.allow_knack_info_echo=allow_knack_info_echo
        self.recent_knack_info_echoes=deque(maxlen=32)
        self.allow_statistics_echo=allow_statistics_echo
        self.recent_statistics_echoes=deque(maxlen=32)
        self.allow_login_3fa_echo=allow_login_3fa_echo
        self.allow_manor_info_echo=allow_manor_info_echo
        self.allow_actor_info_echo=allow_actor_info_echo
        self.allow_mode_info_echo=allow_mode_info_echo
        self.allow_rank_info_echo=allow_rank_info_echo
        self.recent_sent_echoes=deque(maxlen=64)

    def note_response(self,inner):
        # Observed on the retained69aa session: a native NPC-stop response was
        # echoed verbatim without the four-byte raw transport prefix. It is
        # never a C2S command. Accept only an exact response sent on THIS
        # connection, once; unknown bare packets still fail closed.
        if self.allow_npc_stop_echo and len(inner)==24 and struct.unpack_from('>III',inner)==(24,0xb,0xb):
            self.recent_npc_stops.append(bytes(inner))
        #98cf retained the16B bare1BD prefix only, not a full received frame.
        #Prospectively tolerate32B only if it exactly echoes a response noted
        #on this connection. No opcode-wide exception or stream resync.
        if self.allow_attribute_echo and len(inner)==32 and struct.unpack_from('>III',inner)==(32,0x1bd,0x1bd):
            self.recent_attribute_echoes.append(bytes(inner))
        # 3a6a has variable-length map responses; tolerate only a full one-shot
        # bare echo recorded on this connection.
        if self.allow_instance_entry_echo and len(inner)>=12 and struct.unpack_from('>III',inner)==(len(inner),0x3a6a,0x3a6a):
            self.recent_instance_entry_echoes.append(bytes(inner))
        # 5bf968b4 reached villa D47, then echoed the full 16-byte 5FB reply.
        if self.allow_instance_entry_echo and len(inner)==16 and struct.unpack('>IIII',inner)==(16,0x5fb,0x5fb,0):
            self.recent_instance_entry_echoes.append(bytes(inner))
        # 5ee1da87 failed on a bare72CF header during villa entry. Only a
        # complete byte-identical response sent here earns one echo credit.
        if self.allow_instance_entry_echo and len(inner)>=12 and struct.unpack_from('>III',inner)==(len(inner),0x72cf,0x72cf):
            self.recent_instance_entry_echoes.append(bytes(inner))
        # f8fed935 returned from villa then echoed this complete access clear.
        if self.allow_instance_entry_echo and len(inner)==16 and struct.unpack('>IIII',inner)==(16,0x7304,0x7304,0):
            self.recent_instance_entry_echoes.append(bytes(inner))
        # f4bdcba6 retained the first16B of this61B warehouse response.
        # Credit only the complete response sent here; never match its header alone.
        if self.allow_instance_entry_echo and len(inner)==61 and struct.unpack_from('>III',inner)==(61,0x72c0,0x72c0):
            self.recent_instance_entry_echoes.append(bytes(inner))
        # e4452141 retained a bare36B property-update header in villa preview.
        # Only the full exact response sent here earns one bounded echo credit.
        if self.allow_instance_entry_echo and len(inner)==36 and struct.unpack_from('>III',inner)==(36,0xda3,0xda3):
            self.recent_sent_echoes.append(bytes(inner))
        # 40455ef echoed the complete empty calendar response without its raw
        # prefix. Retain only that observed 16-byte shape, on this connection.
        if self.allow_calendar_info_echo and len(inner)==16 and struct.unpack('>IIII',inner)==(16,0x6b0a,0x6b0a,0):
            self.recent_calendar_info_echoes.append(bytes(inner))
        # db87c604 retained only the first16B of a bare1966-shaped input.
        # Prospectively consume only a full exact response noted here, once.
        if self.allow_knack_info_echo and len(inner)>=12 and struct.unpack_from('>III',inner)==(len(inner),0x1966,0x1966):
            self.recent_knack_info_echoes.append(bytes(inner))
        # 1d6c was retained as a 24-byte response immediately before the
        # framing failure. Only a complete response sent on this connection
        # earns one exact bare-echo credit; the observed 16-byte prefix alone
        # remains an invalid/partial frame and cannot resynchronise transport.
        if self.allow_statistics_echo and len(inner)==24 and struct.unpack_from('>III',inner)==(24,0x1d6c,0x1d6c):
            self.recent_statistics_echoes.append(bytes(inner))
        # The live failures retained bare reply headers for login and manor info.
        # Only the complete, byte-identical reply sent on this connection can match.
        if ((self.allow_login_3fa_echo and len(inner)==280 and struct.unpack_from('>III',inner)==(280,0x3fa,0x3fa))
            or (self.allow_manor_info_echo and len(inner)==186 and struct.unpack_from('>III',inner)==(186,0x5018,0x5018))):
            self.recent_sent_echoes.append(bytes(inner))
        # cafed8d6 retained a bare 5369 header after villa return. Only the
        # complete 28-byte reply sent here can earn a one-use echo credit.
        if self.allow_actor_info_echo and len(inner)==28 and struct.unpack_from('>III',inner)==(28,0x5369,0x5369):
            self.recent_sent_echoes.append(bytes(inner))
        # 3afd0c10 retained this bare 0492 header while entering villa. The
        # complete 29-byte reply must have finished sending on this connection.
        if self.allow_mode_info_echo and len(inner)==29 and struct.unpack_from('>III',inner)==(29,0x492,0x492):
            self.recent_sent_echoes.append(bytes(inner))

        # 30bc7c69 returned from Donghai with the prefix of the empty ranking reply.
        if self.allow_rank_info_echo and inner==struct.pack('>IIIII',20,0x38b6,0x38b6,0,0):
            self.recent_sent_echoes.append(bytes(inner))
        # 49d48cef / 3f0ad6d6 echoed exact sent S2C replies (e.g. 0x1b6d, 0x37dd) during bursts.
        if 12<=len(inner)<=262144 and struct.unpack_from('>III',inner)==(len(inner),struct.unpack_from('>I',inner,4)[0],struct.unpack_from('>I',inner,4)[0]):
            mid=struct.unpack_from('>I',inner,4)[0]
            if mid not in (0xb,0x1bd,0x3a6a,0x5fb,0x72cf,0x7304,0x72c0,0x6b0a,0x1966,0x1d6c):
                self.recent_sent_echoes.append(bytes(inner))

    def feed(self, chunk):
        self.pending.extend(chunk)
        frames = []
        while len(self.pending) >= 4:
            echoed=next((response for response in self.recent_knack_info_echoes
                         if self.pending.startswith(response)),None)
            if echoed is not None:
                self.recent_knack_info_echoes.remove(echoed);del self.pending[:len(echoed)]
                if self.on_echo:self.on_echo(echoed)
                continue
            if self.allow_knack_info_echo and any(response.startswith(self.pending) for response in self.recent_knack_info_echoes):
                break
            echoed=next((response for response in self.recent_statistics_echoes
                         if self.pending.startswith(response)),None)
            if echoed is not None:
                self.recent_statistics_echoes.remove(echoed);del self.pending[:len(echoed)]
                if self.on_echo:self.on_echo(echoed)
                continue
            if self.allow_statistics_echo and any(response.startswith(self.pending) for response in self.recent_statistics_echoes):
                break
            size = struct.unpack_from('<I', self.pending)[0]
            # This1966 header can be wrapped only if its outerLE length is
            # also1966. Reject unmatched bare candidates before a long wait.
            if self.allow_knack_info_echo and len(self.pending)>=12 and self.pending[4:12]==struct.pack('>II',0x1966,0x1966) and size!=0x1966:
                raise ValueError('Unmatched native KNACK INFO bare response: prefix='+bytes(self.pending[:16]).hex())
            inner_mismatch = (8 <= size <= MAX_FRAME and len(self.pending) >= 8
                              and struct.unpack_from('>I', self.pending, 4)[0] != size)
            if not 8 <= size <= MAX_FRAME or inner_mismatch:
                echoed=next((response for response in self.recent_sent_echoes
                             if self.pending.startswith(response)),None)
                if echoed is not None:
                    self.recent_sent_echoes.remove(echoed);del self.pending[:len(echoed)]
                    if self.on_echo:self.on_echo(echoed)
                    continue
                if any(response.startswith(self.pending) for response in self.recent_sent_echoes):
                    break
                echoed=next((response for response in self.recent_calendar_info_echoes
                             if self.pending.startswith(response)),None)
                if echoed is not None:
                    self.recent_calendar_info_echoes.remove(echoed);del self.pending[:len(echoed)]
                    if self.on_echo:self.on_echo(echoed)
                    continue
                if self.allow_calendar_info_echo and any(response.startswith(self.pending) for response in self.recent_calendar_info_echoes):
                    break
                echoed=next((response for response in self.recent_instance_entry_echoes
                             if self.pending.startswith(response)),None)
                if echoed is not None:
                    self.recent_instance_entry_echoes.remove(echoed);del self.pending[:len(echoed)]
                    if self.on_echo:self.on_echo(echoed)
                    continue
                if self.allow_instance_entry_echo and any(response.startswith(self.pending) for response in self.recent_instance_entry_echoes):
                    break
                prefix=struct.pack('>III',32,0x1bd,0x1bd)
                if self.allow_attribute_echo and self.pending[:min(len(self.pending),12)]==prefix[:min(len(self.pending),12)]:
                    if len(self.pending)<32:
                        if any(p.startswith(self.pending) for p in self.recent_attribute_echoes):break
                    else:
                        echoed=bytes(self.pending[:32])
                        if echoed in self.recent_attribute_echoes:
                            self.recent_attribute_echoes.remove(echoed);del self.pending[:32]
                            if self.on_echo:self.on_echo(echoed)
                            continue
                prefix=struct.pack('>III',24,0xb,0xb)
                if self.allow_npc_stop_echo and self.pending[:min(len(self.pending),12)]==prefix[:min(len(self.pending),12)]:
                    if len(self.pending)<24:break
                    echoed=bytes(self.pending[:24])
                    if echoed in self.recent_npc_stops:
                        self.recent_npc_stops.remove(echoed);del self.pending[:24]
                        if self.on_echo:self.on_echo(echoed)
                        continue
                if self.allow_any_s2c_echo_resync:
                    if len(self.pending)<12:break
                    be_len,mid1,mid2=struct.unpack_from('>III',self.pending)
                    if 12<=be_len<=MAX_FRAME and mid1==mid2 and mid1!=0:
                        if len(self.pending)<be_len:break
                        echoed=bytes(self.pending[:be_len]);del self.pending[:be_len]
                        if self.on_echo:self.on_echo(echoed)
                        continue
                if self.allow_stream_resync:
                    found=None
                    n=len(self.pending)
                    for off in range(1,n-11):
                        le_l=struct.unpack_from('<I',self.pending,off)[0]
                        be_l,m1=struct.unpack_from('>II',self.pending,off+4)
                        if 8<=le_l<=MAX_FRAME and be_l==le_l and 1<=m1<=0xffff:
                            if le_l<28 or off+32>n or struct.unpack_from('>I',self.pending,off+28)[0]==m1:
                                found=off;break
                    if found is None:
                        for off in range(1,n-11):
                            bl,m1,m2=struct.unpack_from('>III',self.pending,off)
                            if 12<=bl<=MAX_FRAME and m1==m2 and 1<=m1<=0xffff:
                                found=off;break
                    if found is not None:
                        discarded=bytes(self.pending[:found]);del self.pending[:found]
                        if self.on_echo:self.on_echo(discarded)
                        continue
                    if n>32:
                        discarded=bytes(self.pending[:n-32]);del self.pending[:n-32]
                        if self.on_echo:self.on_echo(discarded)
                    break
                if inner_mismatch:
                    if len(self.pending) < size + 4:
                        break
                    del self.pending[:4+size]
                    raise ValueError('Native inner length mismatch')
                # Retain bounded known response-shaped candidates for
                # diagnostics; never dump arbitrary payloads or relax framing.
                detail_size=32 if self.pending[:12]==struct.pack('>III',32,0x1bd,0x1bd) else 24 if self.pending[:12] in (struct.pack('>III',24,0x1d6c,0x1d6c),struct.pack('>III',24,0x1b6d,0x1b6d)) else 16
                raise ValueError('Native raw frame length outside bounds: '+str(size)+' prefix='+bytes(self.pending[:detail_size]).hex())
            if len(self.pending) < size + 4:
                break
            inner = bytes(self.pending[4:4+size])
            del self.pending[:4+size]
            if struct.unpack_from('>I', inner)[0] != size:
                raise ValueError('Native inner length mismatch')
            frames.append(inner)
        return frames


class ReplaySession:
    def __init__(self, candidate, handlers=(), *, connection=None, emit=None):
        self.groups = grouping(records_from_file(Path(candidate)))
        self.cursors = defaultdict(int)
        self.handlers = list(handlers)
        self.closed = False
        self.connection=connection
        self.emit=emit
        from native_action_boundary import RequestSource
        self.request_source=RequestSource()
        for batches in self.groups.values():
            for batch in batches:
                for _, _, payload in batch:
                    wire(payload)
        for index,handler in enumerate(self.handlers):
            binder=getattr(handler,'bind_request_source',None)
            if callable(binder):binder(self.request_source)
            binder=getattr(handler,'bind_next_received_response',None)
            if callable(binder):binder(lambda inner,boundary,start=index+1:self._respond_from(inner,start,boundary))
            binder=getattr(handler,'bind_next_response',None)
            if callable(binder):binder(lambda inner,start=index+1:self._respond_from(inner,start))
        if connection is not None:
            for handler in self.handlers:
                binder=getattr(handler,'bind_connection',None)
                if callable(binder):binder(connection)

    def send_owned_response(self,connection,packet):
        if self.closed:raise ValueError('Original response session is closed')
        if self.connection is not None and connection is not self.connection:raise ValueError('Original response connection changed')
        for handler in self.handlers:
            send=getattr(handler,'send_owned_response',None)
            if callable(send)and send(connection,packet):return True
        return False

    def response_sent(self,connection,packet):
        for handler in self.handlers:
            notify=getattr(handler,'response_sent',None)
            if callable(notify):notify(connection,packet)

    def respond(self, inner):
        return self._respond_from(inner,0)

    def receive_frames(self,reader,chunk):
        frames=[(inner,self.request_source.frame(inner))for inner in reader.feed(chunk)]
        # Every complete frame is stamped before an earlier frame can block.
        for inner,boundary in frames:
            mid=int.from_bytes(inner[4:8],'big')
            for handler in self.handlers:
                capture=getattr(handler,'capture_received_request',None)
                if callable(capture):capture(mid,inner,boundary)
        return frames

    def respond_received(self,inner,boundary):
        self.request_source.validate(boundary)
        if boundary.inner!=inner:raise ValueError('Received frame differs from its socket receipt')
        return self._respond_from(inner,0,boundary)

    def iter_received(self,inner,boundary):
        return self.request_source.paid_replies(self.respond_received,inner,boundary)

    def _respond_from(self,inner,start,boundary=None):
        if len(inner) < 8:
            raise ValueError('Short native request')
        mid = struct.unpack_from('>I', inner, 4)[0]
        for handler in self.handlers[start:]:
            timed=getattr(handler,'handle_received_request',None)
            result=timed(mid,inner,boundary)if boundary is not None and callable(timed)else handler.handle_request(mid,inner)
            if result is not None:
                return result
        key = mid
        groups = self.groups.get(key, ())
        index = self.cursors[key]
        if index >= len(groups):
            return []
        self.cursors[key] += 1
        packets=[payload for _, _, payload in groups[index]]
        for handler in self.handlers:
            if hasattr(handler,'decorate_replies'):
                packets=handler.decorate_replies(mid,packets)
        return packets

    def next_skill_poll_delay(self,*,maximum=.008):
        delay=maximum
        for handler in self.handlers:
            reader=getattr(handler,'next_skill_poll_delay',None)
            if reader is not None:
                value=reader()
                if value is not None:delay=value if delay is None else min(delay,value)
        return delay

    def poll_replies(self):
        return list(self.iter_replies())

    def iter_replies(self):
        for handler in self.handlers:
            elapsed_ms=0;cpu_ms=0.
            if hasattr(handler,'iter_replies'):
                replies=handler.iter_replies()
            elif hasattr(handler,'poll_replies'):
                started=time.perf_counter();cpu_started=time.thread_time()
                replies=iter(handler.poll_replies())
                elapsed_ms+=(time.perf_counter()-started)*1000
                cpu_ms+=(time.thread_time()-cpu_started)*1000
            else:continue
            while True:
                started=time.perf_counter();cpu_started=time.thread_time()
                try:response=next(replies)
                except StopIteration:
                    elapsed_ms+=(time.perf_counter()-started)*1000
                    cpu_ms+=(time.thread_time()-cpu_started)*1000
                    break
                elapsed_ms+=(time.perf_counter()-started)*1000
                cpu_ms+=(time.thread_time()-cpu_started)*1000
                yield response
            if self.emit is not None and elapsed_ms>=100:
                self.emit('native_handler_poll_slow',handler=f'{type(handler).__module__}.{type(handler).__qualname__}',
                          elapsed_ms=round(elapsed_ms,1),cpu_ms=round(cpu_ms,1))

    def close(self):
        if self.closed:return []
        self.closed=True
        self.request_source.close()
        return close_handlers(self.handlers,emit=self.emit)


def close_handlers(handlers,*,emit=None):
    """Release per-connection services on their owning socket thread."""
    from native_player_combat_transfer import UncommittedStoreError

    errors=[]
    for handler in handlers:
        closer=getattr(handler,'close',None)
        if not callable(closer):continue
        retries=0
        while True:
            try:closer()
            except UncommittedStoreError as error:
                retries+=1
                if retries==1 and emit is not None:
                    try:
                        emit('handler_close_save_pending',handler=type(handler).__name__,error=repr(error))
                    except OSError as log_error:
                        errors.append(dict(handler=type(handler).__name__,error=repr(log_error)))
                time.sleep(.1)
            except Exception as error:
                errors.append(dict(handler=type(handler).__name__,error=repr(error)))
                break
            else:
                if retries and emit is not None:
                    try:
                        emit('handler_close_save_recovered',handler=type(handler).__name__,retries=retries)
                    except OSError as log_error:
                        errors.append(dict(handler=type(handler).__name__,error=repr(log_error)))
                break
    return errors


class LocalServer:
    def __init__(self, candidate, log_path, handler_factory=None):
        self.candidate = Path(candidate)
        self.log_path = Path(log_path)
        self.handler_factory = handler_factory
        self.control_path = self.log_path.with_suffix('.control.jsonl')
        self.control_offset = 0
        self.shutdown = threading.Event()
        self.connected = threading.Event()
        self.lock = threading.RLock()
        self._log_stream = None
        self._log_closed = False
        self._log_last_flush = 0.0
        self.log_write_error = None
        self.connections_lock = threading.Lock()
        self.control_lock = threading.Lock()
        self.control_dispatch_lock = threading.Lock()
        self.connections = {}
        self.workers = {}
        self.control_queues = {}
        self.connection_serial = 0
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Loopback and an OS-selected free port; no public listening interface.
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen()
        self.listener.settimeout(.5)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._run, name='native-local-server', daemon=True)

    def emit(self, kind, **fields):
        with self.lock:
            if self._log_closed:raise ValueError('Native local server log is closed')
            line=json.dumps(dict(kind=kind, time=time.time(), **fields), ensure_ascii=False)+'\n'
            try:
                if self._log_stream is None:
                    self._log_stream = self.log_path.open('a', encoding='utf-8')
                self._log_stream.write(line)
                now_mono = time.monotonic()
                if kind not in ('response', 'scheduled_response') or (now_mono - self._log_last_flush) >= 0.5:
                    self._log_stream.flush()
                    self._log_last_flush = now_mono
            except OSError as error:
                import logging
                self.log_write_error=(kind,error)
                logging.getLogger(__name__).error('Native log write failed for %s: %s',kind,error)
            else:
                self.log_write_error=None

    def start(self):
        self.emit('listening', host='127.0.0.1', port=self.port, gc_thresholds=gc.get_threshold(),
                  gc_frozen_objects=gc.get_freeze_count())
        self.thread.start()
        return self

    def _echo_ignored(self,packet,emit=None):
        emit=self.emit if emit is None else emit
        if len(packet)<12:
            emit('native_stream_resync_discarded',length=len(packet),prefix=packet[:32].hex())
            return
        mid=int.from_bytes(packet[4:8],'big')
        if mid==0xb:
            emit('native_npc_stop_echo_ignored',actor=int.from_bytes(packet[12:20],'big'),length=len(packet))
        elif mid in (0x3a6a,0x5fb,0x72cf,0x7304,0x72c0):
            emit('native_instance_entry_echo_ignored',mid=mid,length=len(packet))
        elif mid==0xda3:
            emit('native_property_update_echo_ignored',mid=mid,length=len(packet))
        elif mid==0x1bd:
            emit('native_attribute_echo_ignored',mid=mid,length=len(packet))
        elif mid==0x6b0a:
            emit('native_calendar_info_echo_ignored',mid=mid,length=len(packet))
        elif mid==0x1966:
            emit('native_knack_info_echo_ignored',mid=mid,length=len(packet))
        elif mid==0x1d6c:
            emit('native_statistics_echo_ignored',mid=mid,length=len(packet))
        elif mid==0x3fa:
            emit('native_login_3fa_echo_ignored',mid=mid,length=len(packet))
        elif mid==0x5018:
            emit('native_manor_info_echo_ignored',mid=mid,length=len(packet))
        elif mid==0x5369:
            emit('native_actor_info_echo_ignored',mid=mid,length=len(packet))
        elif mid==0x492:
            emit('native_mode_info_echo_ignored',mid=mid,length=len(packet))
        elif mid==0x38b6:
            emit('native_rank_info_echo_ignored',mid=mid,length=len(packet))
        else:
            emit('native_stream_resync_discarded',mid=mid,length=len(packet),prefix=packet[:32].hex())

    def _send_response(self,connection,response,session=None,reader=None):
        """One original socket write,or a sealed handler-owned replacement."""
        payload=wire(response) # Codec validation still precedes any send.
        max_bytes=int(os.environ.get('TD_MAX_FRAME_BYTES') or 0)
        if max_bytes>0 and len(payload)>max_bytes:
            self.emit('native_oversize_frame_skipped',mid=hex(int.from_bytes(response[4:8],'big')),length=len(payload),limit=max_bytes)
            if session is not None:session.response_sent(connection,response)
            return
        after_write=int.from_bytes(response[4:8],'big') in (0x1d6c,0x3fa,0x5018,0xda3,0x5369,0x492,0x38b6)
        if reader is not None and not after_write:reader.note_response(response)
        if session is None or not session.send_owned_response(connection,response):
            connection.sendall(payload)
            # A handled packet can be suppressed. Only this completed write
            # proves the full response was sent on this connection.
            if reader is not None and after_write:reader.note_response(response)
        if session is not None:session.response_sent(connection,response)

    def _run(self):
        while not self.shutdown.is_set():
            try:
                connection, address = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self.connections_lock:
                if self.shutdown.is_set():
                    connection.close()
                    break
                self.workers={key:worker for key,worker in self.workers.items() if worker.is_alive()}
                self.connection_serial+=1
                connection_id=self.connection_serial
                worker=threading.Thread(target=self._serve_connection,args=(connection_id,connection,address),
                                        name=f'native-local-session-{connection_id}',daemon=True)
                self.connections[connection_id]=connection
                self.control_queues[connection_id]=deque()
                self.workers[connection_id]=worker
                worker.start()

    def _serve_connection(self,connection_id,connection,address):
        # Factory, binding, polling, sends and teardown all stay on this owner.
        # A factory may capture a shared registry, but must return fresh handlers.
        def emit(kind,**fields):self.emit(kind,connection_id=connection_id,**fields)
        connection.settimeout(RESPONSE_SEND_TIMEOUT)
        try:
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        counts=Counter();session=None;handlers=()
        try:
            if address[0] != '127.0.0.1':raise ValueError('Non-loopback peer rejected')
            handlers = list(self.handler_factory(emit)) if self.handler_factory else ()
            session = ReplaySession(self.candidate, handlers,connection=connection,emit=emit)
            reader = FrameReader(allow_npc_stop_echo=True,allow_attribute_echo=True,allow_instance_entry_echo=True,
                                 allow_calendar_info_echo=True,allow_knack_info_echo=True,allow_statistics_echo=True,
                                 allow_login_3fa_echo=True,allow_manor_info_echo=True,allow_actor_info_echo=True,
                                 allow_mode_info_echo=True,allow_rank_info_echo=True,
                                 allow_any_s2c_echo_resync=True,
                                 allow_stream_resync=(os.environ.get('TD_FAST_MOVEMENT') == '1'),
                                 on_echo=lambda packet:self._echo_ignored(packet,emit))
            def _record_runtime_error(stage, error, **extra):
                fields = _exception_fields(error)
                emit(stage, **extra, **fields)
                try:
                    err_log = Path(__file__).resolve().parent / 'server_runtime_errors.log'
                    stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
                    with err_log.open('a', encoding='utf-8') as f:
                        f.write(f'[{stamp}] {stage} {extra} {fields["error"]}\n{fields["traceback"]}\n')
                except OSError:
                    pass
            emit('connected', peer=list(address))
            self.connected.set()
            while not self.shutdown.is_set():
                commands=self._take_controls(connection_id)
                if commands:
                    # Skill-test one-use receipts are server-scoped, so their
                    # existing dispatch must not race across socket owners.
                    with self.control_dispatch_lock:
                        self._controls(connection,session,reader,commands=commands,emit=emit)
                poll_gc=gc.get_stats()[2]
                upcoming=session.next_skill_poll_delay(maximum=None)
                poll_started=time.perf_counter();poll_cpu_started=time.thread_time();poll_count=0
                try:
                    for response in session.iter_replies():
                        self._send_response(connection,response,session,reader)
                        poll_count+=1
                        emit('scheduled_response',mid=int.from_bytes(response[4:8],'big'),
                                  length=len(response),hex=response.hex())
                except OSError:
                    raise
                except Exception as error:
                    _record_runtime_error('handler_poll_error', error)
                poll_ms=(time.perf_counter()-poll_started)*1000
                poll_cpu_ms=(time.thread_time()-poll_cpu_started)*1000
                if poll_ms>=100:
                    emit('native_poll_slow',elapsed_ms=round(poll_ms,1),cpu_ms=round(poll_cpu_ms,1),
                         responses=poll_count,**_full_gc_fields(poll_gc))
                try:
                    delay=session.next_skill_poll_delay()
                    # A future deadline can expire during this poll and stop
                    # being advertised. Give it one immediate follow-up poll.
                    if upcoming is not None and 0<upcoming<=time.perf_counter()-poll_started:
                        delay=0.
                    # 读就绪仍按技能轮询间隔等待，发送使用独立的单帧超时。
                    if not select.select([connection],[],[],delay)[0]:continue
                    chunk = connection.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    if reader.pending:
                        emit('partial_frame_on_close', bytes=len(reader.pending))
                    break
                frames = session.receive_frames(reader,chunk)
                decoded_at = time.perf_counter()
                for inner,boundary in frames:
                    dequeued_at = time.perf_counter()
                    mid = struct.unpack_from('>I', inner, 4)[0]
                    counts[mid] += 1
                    if counts[mid] <= 32:
                        emit('request', mid=mid, opcode=hex(mid), length=len(inner),
                                  hex=inner[:8192].hex(), truncated=len(inner)>8192)
                    request_gc = gc.get_stats()[2] if mid == 0x172 else None
                    request_started = time.perf_counter()
                    first_response_at = first_response_finished_at = None
                    try:
                        for response in session.iter_received(inner,boundary):
                            first_response = first_response_at is None
                            if first_response:
                                first_response_at = time.perf_counter()
                            self._send_response(connection,response,session,reader)
                            if first_response:
                                first_response_finished_at = time.perf_counter()
                            emit('response', mid=struct.unpack_from('>I', response, 4)[0],
                                      length=len(response), hex=response[:8192].hex())
                    except OSError:
                        raise
                    except Exception as error:
                        _record_runtime_error('handler_request_error', error, mid=mid, opcode=hex(mid), length=len(inner))
                        continue
                    request_finished = time.perf_counter()
                    request_ms = (request_finished - request_started) * 1000
                    decode_to_done_ms = (request_finished - decoded_at) * 1000
                    if decode_to_done_ms >= 100:
                        timings = dict(
                            batch_queue_ms=round((dequeued_at - decoded_at) * 1000, 3),
                            decode_to_route_ms=round((request_started - decoded_at) * 1000, 3),
                            decode_to_done_ms=round(decode_to_done_ms, 3),
                            preceding_poll_ms=round(poll_ms, 3),
                            preceding_poll_cpu_ms=round(poll_cpu_ms, 3),
                        )
                        if first_response_at is not None:
                            timings['route_to_first_response_ms'] = round((first_response_at - request_started) * 1000, 3)
                            timings['first_response_dispatch_ms'] = round((first_response_finished_at - first_response_at) * 1000, 3)
                        if request_gc is not None:
                            timings.update(_full_gc_fields(request_gc))
                        emit('native_request_slow', mid=mid, elapsed_ms=round(request_ms, 1), **timings)
        except Exception as error:
            if not self.shutdown.is_set():
                emit('connection_error', **_exception_fields(error))
        finally:
            try:
                for error in session.close() if session is not None else close_handlers(handlers,emit=emit):
                    emit('handler_close_error',**error)
            finally:
                connection.close()
                try:emit('disconnected', requests={hex(k):v for k,v in counts.items()})
                finally:
                    with self.connections_lock:
                        self.connections.pop(connection_id,None)
                        self.control_queues.pop(connection_id,None)

    def _read_controls(self):
        if not self.control_path.exists():
            return
        with self.control_path.open('rb') as stream:
            stream.seek(self.control_offset)
            for _ in range(32):
                before=stream.tell()
                line=stream.readline(2*MAX_FRAME+256)
                if not line or not line.endswith(b'\n'):
                    break
                self.control_offset=stream.tell()
                try:
                    command=json.loads(line)
                    if type(command)is not dict:raise ValueError('Native control object required')
                except ValueError as error:
                    self.emit('control_error',error=repr(error),offset=before)
                    continue
                yield before,command

    def _take_controls(self,connection_id):
        # Read each append once, then let only its destination worker execute it.
        with self.control_lock:
            for before,command in self._read_controls():
                target=command.pop('connection_id',None)
                with self.connections_lock:
                    if target is None and len(self.connections)==1:target=next(iter(self.connections))
                    queue=self.control_queues.get(target)if type(target)is int else None
                    if queue is None:
                        reason='Explicit live connection_id required for multi-session native control'
                    elif len(queue)>=32:reason='Native connection control queue full'
                    else:
                        queue.append((before,command));continue
                self.emit('control_error',error=reason,offset=before)
            with self.connections_lock:
                queue=self.control_queues[connection_id]
                commands=list(queue);queue.clear()
            return commands

    def _controls(self, connection,session=None,reader=None,*,commands=None,emit=None):
        """Development-only queue, executed on the destination socket thread."""
        emit=self.emit if emit is None else emit
        if commands is None:commands=self._read_controls()
        for before,command in commands:
            try:
                if command.get('action')=='skill_autotest':
                    from native_skill_test_control import dispatch
                    packets=dispatch(self,session,command)
                elif command.get('action')=='send_native':packets=[bytes.fromhex(command['inner_hex'])]
                else:raise ValueError('Unsupported owned native packet control')
                encoded=[(inner,wire(inner))for inner in packets]
                for inner,payload in encoded:
                    self._send_response(connection,inner,session,reader)
                    emit('control_response',mid=struct.unpack_from('>I',inner,4)[0],length=len(inner),offset=before)
            except OSError:
                raise # Actual send failure belongs to the connection loop.
            except Exception as error:
                emit('control_error',error=repr(error),offset=before)

    def close(self):
        self.shutdown.set()
        self.listener.close()
        with self.connections_lock:
            connections=list(self.connections.values())
            workers=list(self.workers.values())
        for connection in connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        deadline=time.monotonic()+3
        if self.thread.is_alive():
            self.thread.join(max(0,deadline-time.monotonic()))
        for worker in workers:
            worker.join(max(0,deadline-time.monotonic()))
        if self.thread.is_alive()or any(worker.is_alive()for worker in workers):
            raise RuntimeError('Native local server owner threads did not stop')
        with self.lock:
            if self._log_closed:return
            self.emit('stopped')
            if self._log_stream is not None:self._log_stream.close()
            self._log_stream = None
            self._log_closed = True


def connect_hook(port):
    if not 1 <= port <= 65535:
        raise ValueError('Invalid local port')
    return r"""'use strict';
const targetPort = PORT_VALUE;
const winsock = Process.getModuleByName('ws2_32.dll');
const endpoints=new Map();
let endpointSequence=0;
globalThis.__offlineNativeEndpointProof=socketKey=>{
  const proof=endpoints.get(socketKey);
  if(!proof || proof.confirmed!==true)return null;
  try {
    const handle=Number(proof.socket),local=Socket.localAddress(handle),peer=Socket.peerAddress(handle);
    if(local===null || local.ip!==proof.host || local.port!==proof.port ||
       peer===null || peer.ip!=='127.0.0.1' || peer.port!==proof.server_port)return null;
    return {pid:proof.pid,sequence:proof.sequence,socket:proof.socket,
      host:proof.host,port:proof.port,server_port:proof.server_port};
  }catch(_){return null;}
};
let installed=0;
let blockedEvents=0;
function isLoopbackV6(p){
  let allZero10=true;
  for(let i=0;i<10;i++)if(p.add(8+i).readU8()!==0){allZero10=false;break;}
  if(!allZero10)return false;
  if(p.add(18).readU8()===0 && p.add(19).readU8()===0 && p.add(20).readU8()===0 &&
     p.add(21).readU8()===0 && p.add(22).readU8()===0 && p.add(23).readU8()===1)return true;
  if(p.add(18).readU8()===0xff && p.add(19).readU8()===0xff && p.add(20).readU8()===127)return true;
  return false;
}
for(const name of ['connect','WSAConnect']) {
  let address;
  try { address=winsock.getExportByName(name); } catch(_) { continue; }
  Interceptor.attach(address, {
    onEnter(args) {
      const lastError=this.lastError;
      this.copy=null;this.redirected=false;this.blocked=false;this.socketHandle=null;
      try {
        const namelen=args[2].toInt32();
        if(namelen<16)return;
        const p=args[1];
        const af=p.readU16();
        if(af===2){
          const port=(p.add(2).readU8()<<8)|p.add(3).readU8();
          const b0=p.add(4).readU8(),b1=p.add(5).readU8(),b2=p.add(6).readU8(),b3=p.add(7).readU8();
          if(b0===127){
            if(port!==5002 || b1!==0 || b2!==0 || b3!==1)return;
            this.copy=Memory.alloc(16);
            this.copy.writeByteArray(p.readByteArray(16));
            this.copy.add(2).writeU8(targetPort>>8);
            this.copy.add(3).writeU8(targetPort&255);
            args[1]=this.copy;
            this.redirected=true;this.socketKey=args[0].toString();
            this.endpointBefore=endpoints.get(this.socketKey);
            const handle=Number(this.socketKey);
            if(Number.isSafeInteger(handle)&&handle>=0)this.socketHandle=handle;
            send({kind:'local_connection_redirected',api:name,host:'127.0.0.1',from:5002,to:targetPort});
            return;
          }
          // In-process defense-in-depth: never allow non-loopback IPv4 outbound connect.
          this.copy=Memory.alloc(16);
          this.copy.writeByteArray(p.readByteArray(16));
          this.copy.add(2).writeU8(0);this.copy.add(3).writeU8(0);
          this.copy.add(4).writeU8(127);this.copy.add(5).writeU8(0);
          this.copy.add(6).writeU8(0);this.copy.add(7).writeU8(1);
          args[1]=this.copy;
          this.blocked=true;
          if(++blockedEvents<=16){
            send({kind:'non_loopback_blocked',api:name,family:2,host:`${b0}.${b1}.${b2}.${b3}`,port:port});
          }
          return;
        }
        if(af===23 && namelen>=28 && !isLoopbackV6(p)){
          const port=(p.add(2).readU8()<<8)|p.add(3).readU8();
          this.copy=Memory.alloc(28);
          this.copy.writeByteArray(p.readByteArray(28));
          this.copy.add(2).writeU8(0);this.copy.add(3).writeU8(0);
          for(let i=8;i<23;i++)this.copy.add(i).writeU8(0);
          this.copy.add(23).writeU8(1);
          args[1]=this.copy;
          this.blocked=true;
          if(++blockedEvents<=16){
            send({kind:'non_loopback_blocked',api:name,family:23,host:'non-loopback-v6',port:port});
          }
        }
      }catch(e){send({kind:'failed',error:String(e)});}
      finally{this.lastError=lastError;}
    },
    onLeave(retval) {
      if(this.blocked){
        try{if(typeof retval.replace==='function' && typeof ptr==='function')retval.replace(ptr(-1));}catch(_){}
        this.lastError=10013;
        return;
      }
      const lastError=this.lastError;
      try {
        if(!this.redirected || this.socketHandle===null)return;
        const result=retval.toInt32();
        // WSAEWOULDBLOCK starts a new nonblocking connection attempt.
        const newAttempt=result===0 || result===-1&&lastError===10035;
        const local=Socket.localAddress(this.socketHandle);
        if(local===null || local.ip!=='127.0.0.1' || !Number.isInteger(local.port) ||
           local.port<1 || local.port>65535)return;
        const previous=endpoints.get(this.socketKey);
        if(previous && previous.host===local.ip && previous.port===local.port &&
           (!newAttempt || previous!==this.endpointBefore))return;
        if(previous){
          endpoints.delete(this.socketKey);
          send({...previous,kind:'native_connection_closed'});
        }
        const proof={kind:'native_connection_endpoint',pid:Process.id,sequence:++endpointSequence,
          socket:this.socketKey,host:local.ip,port:local.port,server_port:targetPort};
        endpoints.set(this.socketKey,proof);send(proof);
      }catch(e){send({kind:'failed',error:String(e)});}
      finally{this.lastError=lastError;}
    }
  });
  installed++;
}
if(!installed)throw new Error('No supported Winsock connect entrypoint');
let closeAddress;
try { closeAddress=winsock.getExportByName('closesocket'); } catch(_) {}
if(closeAddress)Interceptor.attach(closeAddress,{
  onEnter(args) {
    const lastError=this.lastError;
    try{this.socketKey=args[0].toString();this.endpoint=endpoints.get(this.socketKey);}
    finally{this.lastError=lastError;}
  },
  onLeave(retval) {
    const lastError=this.lastError;
    try {
      if(retval.toInt32()!==0 || !this.endpoint || endpoints.get(this.socketKey)!==this.endpoint)return;
      endpoints.delete(this.socketKey);
      send({...this.endpoint,kind:'native_connection_closed'});
    }finally{this.lastError=lastError;}
  }
});
function armProbe(){
  recv('native_connection_probe',message=>{
    try{
      const request=message.payload;
      const fields=request!==null && typeof request==='object' ? request : {};
      const reject=reason=>send({kind:'native_connection_rejected',pid:Process.id,
        nonce:fields.nonce,sequence:fields.sequence,socket:fields.socket,
        host:fields.host,port:fields.port,server_port:fields.server_port,reason:reason});
      if(typeof fields.nonce!=='string' || !/^[0-9a-f]{32}$/.test(fields.nonce) ||
         !Number.isSafeInteger(fields.sequence) || fields.sequence<1 || typeof fields.socket!=='string' ||
         fields.host!=='127.0.0.1' || !Number.isInteger(fields.port) || fields.port<1 || fields.port>65535 ||
         fields.server_port!==targetPort){reject('invalid_probe');return;}
      const proof=endpoints.get(fields.socket);
      if(!proof){reject('endpoint_record_missing');return;}
      if(proof.sequence!==fields.sequence || proof.socket!==fields.socket || proof.host!==fields.host ||
         proof.port!==fields.port || proof.server_port!==fields.server_port){reject('endpoint_record_changed');return;}
      const handle=Number(fields.socket);
      if(!Number.isSafeInteger(handle) || handle<0){reject('unsafe_socket_handle');return;}
      let local,peer;
      try{local=Socket.localAddress(handle);peer=Socket.peerAddress(handle);}
      catch(_){reject('socket_unavailable');return;}
      if(local===null || local.ip!==fields.host || local.port!==fields.port){reject('local_endpoint_changed');return;}
      if(peer===null || peer.ip!=='127.0.0.1' || peer.port!==targetPort){reject('peer_endpoint_changed');return;}
      proof.confirmed=true;
      send({...proof,kind:'native_connection_confirmed',nonce:fields.nonce});
    }finally{armProbe();}
  });
}
armProbe();
send({kind:'ready',scope:'Only client 127.0.0.1:5002 redirected to owned local responder',port:targetPort});
""".replace('PORT_VALUE', str(port))
