"""Owned offline prototype session. No timeout; close game or use --stop.

Requires start_offline_prototype.ps1 and the already installed frida package.
Only one GFS return value for log/savedpacket.dat is changed in process memory.
No executable is patched on disk. A separate watchdog handles owner crashes.
"""
import argparse
import base64
import ctypes as c
from ctypes import wintypes as w
import gc
import hashlib
import json
import msvcrt
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

from offline_game_path import resolve_game_root
from offline_wfp import WfpIsolationSession, probe_wfp_available

HERE = Path(__file__).resolve().parent
ROOT = resolve_game_root()
RUNS = HERE / 'offline_sessions'
CLIENT_CONNECT_TIMEOUT = 240  # Cold asset loading can exceed a minute before the first local connection.
EXE = ROOT / 'XVersion/WuXia_Client_dx12.exe'
EXPECTED_EXE = 'e551b79600fc0b4a210905c07ae7ca75b261db5c6cee9c09bdbfa3ef09009063'
WEGAME_20261223_EXE = 'ae1ffae2f4baab14b6da011cfde4327e0d909f9c930290f68ef26e3344ea8214'
WEGAME_20261228_EXE = 'e53b766b7ba13db13caa1b6a8d12a67fffcdd57aaed798074bbbca34d5d15740'
WEGAME_20261229_EXE = '2ef090346a0a61c90a404449c56caa39aef59fabd4a4f27e3df7dfa3ca32355f'
WEGAME_COMPAT_EXES = frozenset((WEGAME_20261223_EXE, WEGAME_20261228_EXE, WEGAME_20261229_EXE))
SUPPORTED_EXES = frozenset((EXPECTED_EXE, WEGAME_20261223_EXE, WEGAME_20261228_EXE, WEGAME_20261229_EXE))
ORIGINAL = ROOT / 'log/SavedPacket.dat'


def _set_active_root(game_root=None):
    global ROOT, EXE, ORIGINAL
    ROOT = resolve_game_root(game_root)
    EXE = ROOT / 'XVersion/WuXia_Client_dx12.exe'
    ORIGINAL = ROOT / 'log/SavedPacket.dat'
    os.environ['TIANYA_GAME_ROOT'] = str(ROOT)
    return ROOT
PS = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
K = c.WinDLL('kernel32', use_last_error=True)


def api(name, result, *args):
    fn = getattr(K, name)
    fn.restype, fn.argtypes = result, list(args)
    return fn


class SI(c.Structure):
    _fields_ = [('cb', w.DWORD), ('lpReserved', w.LPWSTR), ('lpDesktop', w.LPWSTR),
                ('lpTitle', w.LPWSTR), ('dwX', w.DWORD), ('dwY', w.DWORD),
                ('dwXSize', w.DWORD), ('dwYSize', w.DWORD), ('dwXCountChars', w.DWORD),
                ('dwYCountChars', w.DWORD), ('dwFillAttribute', w.DWORD),
                ('dwFlags', w.DWORD), ('wShowWindow', w.WORD), ('cbReserved2', w.WORD),
                ('lpReserved2', c.c_void_p), ('hStdInput', w.HANDLE),
                ('hStdOutput', w.HANDLE), ('hStdError', w.HANDLE)]


class PI(c.Structure):
    _fields_ = [('hProcess', w.HANDLE), ('hThread', w.HANDLE),
                ('dwProcessId', w.DWORD), ('dwThreadId', w.DWORD)]


class BASIC_LIMIT(c.Structure):
    _fields_ = [('PerProcessUserTimeLimit', c.c_int64), ('PerJobUserTimeLimit', c.c_int64),
                ('LimitFlags', w.DWORD), ('MinimumWorkingSetSize', c.c_size_t),
                ('MaximumWorkingSetSize', c.c_size_t), ('ActiveProcessLimit', w.DWORD),
                ('Affinity', c.c_size_t), ('PriorityClass', w.DWORD), ('SchedulingClass', w.DWORD)]


class IO_COUNTERS(c.Structure):
    _fields_ = [(name, c.c_uint64) for name in ('ReadOperationCount', 'WriteOperationCount',
                'OtherOperationCount', 'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount')]


class EXTENDED_LIMIT(c.Structure):
    _fields_ = [('BasicLimitInformation', BASIC_LIMIT), ('IoInfo', IO_COUNTERS),
                ('ProcessMemoryLimit', c.c_size_t), ('JobMemoryLimit', c.c_size_t),
                ('PeakProcessMemoryUsed', c.c_size_t), ('PeakJobMemoryUsed', c.c_size_t)]


create = api('CreateProcessW', w.BOOL, w.LPCWSTR, w.LPWSTR, c.c_void_p, c.c_void_p,
             w.BOOL, w.DWORD, c.c_void_p, w.LPCWSTR, c.POINTER(SI), c.POINTER(PI))
wait = api('WaitForSingleObject', w.DWORD, w.HANDLE, w.DWORD)
close = api('CloseHandle', w.BOOL, w.HANDLE)
terminate = api('TerminateProcess', w.BOOL, w.HANDLE, w.UINT)
resume = api('ResumeThread', w.DWORD, w.HANDLE)
get_exit = api('GetExitCodeProcess', w.BOOL, w.HANDLE, c.POINTER(w.DWORD))
open_process = api('OpenProcess', w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
query_name = api('QueryFullProcessImageNameW', w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
get_times = api('GetProcessTimes', w.BOOL, w.HANDLE, *([c.POINTER(w.FILETIME)] * 4))
current_process = api('GetCurrentProcess', w.HANDLE)
create_job = api('CreateJobObjectW', w.HANDLE, c.c_void_p, w.LPCWSTR)
set_job = api('SetInformationJobObject', w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)
assign_job = api('AssignProcessToJobObject', w.BOOL, w.HANDLE, w.HANDLE)


def checked(ok):
    if not ok:
        raise c.WinError(c.get_last_error())
    return ok


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def identity(handle):
    buf, size = c.create_unicode_buffer(32768), w.DWORD(32768)
    checked(query_name(handle, 0, buf, c.byref(size)))
    created, ended, kernel, user = (w.FILETIME() for _ in range(4))
    checked(get_times(handle, *[c.byref(v) for v in (created, ended, kernel, user)]))
    return {'exe': str(Path(buf.value).resolve()),
            'created': (created.dwHighDateTime << 32) | created.dwLowDateTime}


def owned_handle(record):
    """Return a handle only for a live PID with the exact recorded image/time."""
    handle = open_process(0x100000 | 0x1000, False, record['pid'])
    if not handle:
        if c.get_last_error() == 87:
            return None
        raise c.WinError(c.get_last_error())
    try:
        # An exited process may still have a waitable handle while Windows
        # already refuses its image-name query. Check termination first.
        if wait(handle, 0) == 0:
            close(handle)
            return None
        try:
            actual = identity(handle)
        except OSError:
            if wait(handle, 0) == 0:
                close(handle)
                return None
            raise
        if actual != {k: record[k] for k in ('exe', 'created')}:
            close(handle)
            return None
        if wait(handle, 0) == 0:
            close(handle)
            return None
        return handle
    except BaseException:
        close(handle)
        raise


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def powershell(source):
    encoded = base64.b64encode(('$ErrorActionPreference="Stop"; ' + source).encode('utf-16-le')).decode()
    result = subprocess.run([str(PS), '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                            capture_output=True, text=True, encoding='utf-8', errors='replace',
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=120)
    if result.returncode:
        raise RuntimeError('Firewall/preflight command failed: ' + result.stderr[-2500:])
    return result.stdout.strip()


def save(path, record):
    temp = path.with_suffix('.json.tmp')
    with temp.open('w', encoding='utf-8') as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def lock_session():
    RUNS.mkdir(exist_ok=True)
    handle = (RUNS / 'session.lock').open('a+b')
    # The GM's offline writer shares this exact byte lock. Windows also denies
    # reads of a locked range; brief GM snapshots/writes must not break startup.
    for attempt in range(21):
        try:
            handle.seek(0)
            if not handle.read(1):
                handle.write(b'0');handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return handle
        except OSError as error:
            if attempt==20:
                handle.close()
                raise RuntimeError('Another offline session, GM write, or cleanup is active.') from error
            time.sleep(.1)


def session_paths():
    # Diagnostic sidecars share this directory, but cannot identify or own a
    # session. Keep strict load_record validation for actual token filenames.
    return (path for path in RUNS.glob('*.json') if re.fullmatch(r'[0-9a-f]{32}\.json',path.name))


def load_record(path, *, allow_relocated_complete=False):
    path = path.resolve()
    if path.parent != RUNS.resolve() or path.suffix != '.json':
        raise RuntimeError('Session record is outside the owned session directory.')
    record = json.loads(path.read_text(encoding='utf-8'))
    token = uuid.UUID(record['token']).hex
    if path.name != token + '.json' or record['group'] != 'Codex-Tianya-Offline-' + token:
        raise RuntimeError('Session record identity mismatch.')
    record_root = record.get('root')
    if not isinstance(record_root, str) or not record_root or not Path(record_root).is_absolute() or record['game_sha256'] not in SUPPORTED_EXES:
        raise RuntimeError('Session record belongs to a different installation.')
    for field, name in [('backup', token + '.original.dat'), ('snapshot', token + '.candidate.dat'),
                        ('stop', token + '.stop')]:
        if Path(record[field]).resolve() != RUNS.resolve() / name:
            # A completed session is history, not recovery work. After the
            # project directory is moved its artifact paths still name the old
            # location; scanning must not fail startup because of that. Live or
            # incomplete records keep the strict path check used by cleanup.
            if not allow_relocated_complete or record.get('state') != 'complete':
                raise RuntimeError('Unexpected session artifact path.')
    return record


def cleanup(path):
    record = load_record(path)
    if record.get('state') == 'complete':
        return
    if record.get('game'):
        handle = owned_handle(record['game'])
        if handle:
            try:
                if wait(handle, 15000) != 0:
                    raise RuntimeError('Owned game is still running; retaining isolation and replay.')
            finally:
                close(handle)
    errors = []
    record_original = Path(record['root']) / 'log/SavedPacket.dat'
    if record.get('install_pending'):
        try:
            current = sha(record_original) if record_original.exists() else None
            if current == record['original_sha256']:
                record['replay_cleanup'] = 'already_original'
            elif current == record['candidate_sha256']:
                if record['original_existed']:
                    if sha(record['backup']) != record['original_sha256']:
                        raise RuntimeError('Original backup hash mismatch; refusing restoration.')
                    tmp = record_original.with_name('SavedPacket.' + record['token'] + '.restore.tmp')
                    shutil.copyfile(record['backup'], tmp)
                    os.replace(tmp, record_original)
                    if sha(record_original) != record['original_sha256']:
                        raise RuntimeError('Restoration hash mismatch.')
                else:
                    record_original.unlink()
                record['replay_cleanup'] = 'restored'
            else:
                record['replay_cleanup'] = 'external_change_preserved'
                errors.append('Replay changed externally; preserved it. Original backup retained.')
        except Exception as error:
            errors.append(str(error))
    if record.get('isolation_mode') == 'wfp_dynamic':
        # Dynamic WFP session filters are purged automatically by the Windows kernel
        # when the owning engine handle closes or the owner exits.
        record['firewall_cleanup'] = 'wfp_dynamic_auto'
    else:
        try:
            group = ps_quote(record['group'])
            powershell(f"Get-NetFirewallRule -Group {group} -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction Stop; "
                       f"if (@(Get-NetFirewallRule -Group {group} -ErrorAction SilentlyContinue).Count) {{ throw 'Rules remain' }}")
            record['firewall_cleanup'] = 'complete'
        except Exception as error:
            errors.append(str(error))
    record['state'] = 'cleanup_attention' if errors else 'complete'
    record['cleanup_errors'] = errors
    record['finished'] = time.time()
    save(path, record)
    if errors:
        raise RuntimeError('; '.join(errors))


def stop_session():
    matches = []
    for path in session_paths():
        record = load_record(path, allow_relocated_complete=True)
        if record.get('state') == 'complete':
            continue
        handle = owned_handle(record['owner'])
        if handle:
            close(handle)
            matches.append(record)
    if len(matches) != 1:
        raise RuntimeError('Expected exactly one live owned session; found ' + str(len(matches)))
    Path(matches[0]['stop']).write_text(matches[0]['token'], encoding='ascii')
    print('Stop requested. The owner will close its game and restore the replay and firewall rules.')


def watchdog(path):
    record = load_record(path)
    owner = owned_handle(record['owner'])
    Path(str(path) + '.watchdog-ready').write_text(record['token'], encoding='ascii')
    if owner:
        try:
            while True:
                state = wait(owner, 1000)
                if state == 0:
                    break
                if state != 258:
                    raise c.WinError(c.get_last_error())
        finally:
            close(owner)
    for _ in range(30):
        try:
            lock = lock_session()
            break
        except RuntimeError:
            time.sleep(1)
    else:
        raise RuntimeError('Cleanup lock unavailable; use -Recover after the active session ends.')
    try:
        cleanup(path)
    finally:
        lock.close()


HOOK = r"""'use strict';
const exe = Process.getModuleByName('WuXia_Client_dx12.exe');
const address = exe.base.add(0x72d210 - 0x400000);
const expected = [0x40, 0x53, 0x48, 0x81, 0xec, 0x20, 0x01, 0x00,
                  0x00, 0x83, 0x79, 0x1c, 0x00, 0x48, 0x8b, 0xd9];
if (expected.length !== 16) throw new Error('Invalid reviewed GFS signature length');
let hits=0;
const began=Date.now();
const timer=setInterval(()=>{
  let matches=false;
  try {
    const actual = Array.from(new Uint8Array(address.readByteArray(expected.length)));
    matches=!(actual.length !== expected.length || actual.some((value,index)=>value !== expected[index]));
  } catch (_) {}
  if (!matches) {
    if (Date.now()-began>=60000) {
      clearInterval(timer);
      send({kind:'failed',error:'Reviewed GFS signature was not ready within 60 seconds'});
    }
    return;
  }
  clearInterval(timer);
  try {
    Interceptor.attach(address, {
      onEnter(args) {
        this.replay=false;
        try {
          const name=args[1].readCString().replace(/\\/g,'/').toLowerCase();
          if (name.includes('savedpacket')) send({kind:'replay_path_candidate',path:name.slice(0,512)});
          this.replay=name==='log/savedpacket.dat';
        } catch (_) {}
      },
      onLeave(result) {
        if (this.replay) {
          const before=result.toInt32(); result.replace(2);
          if (++hits<=3) send({kind:'fallback_used',before:before,path:'log/savedpacket.dat'});
        }
      }
    });
    send({kind:'ready',scope:'log/savedpacket.dat only',waited_ms:Date.now()-began});
  } catch (error) {
    send({kind:'failed',error:String(error)});
  }
},100);
"""


def prepare_native_server_catalogs():
    from native_gifts import runtime_catalog as gift_catalog
    from xinfa_attributes import globals_row as xinfa_slot_rates
    from xinfa_catalog import tables as xinfa_tables
    from jingmai_catalog import node_tables as jingmai_nodes
    from native_lingshi_catalog import tables as lingshi_tables

    gift_catalog()
    xinfa_slot_rates()
    xinfa_tables()
    jingmai_nodes()
    lingshi_tables()

    if not gc.isenabled() or not gc.get_threshold()[0] or gc.get_freeze_count():
        return
    from literal_skill_books import material as literal_skills, buff_material as literal_buffs
    from native_shared_buff_resources import resources as common_buffs
    from native_career_enhancements import resources as career_rows
    from additional_attributes import rows as attribute_rows
    from achievement_catalog import catalog as achievement_rows
    from native_shenbing_profile import resources as shenbing_rows
    from native_equipment_catalog import catalog as equipment_rows
    from static.world_mobs.native_world_mob_catalog import catalog as world_mob_rows
    from role_appearance_store import item_policies as appearance_policies
    from native_dungeon_runtime import expanded_enabled
    from career_profiles import available_careers
    from native_market import base_market_catalog
    from identity_craft_catalog import catalog as craft_catalog
    from identity_hunting_resources import _catalog as hunting_catalog
    from native_pve_boss_engine import unified_catalog as pve_boss_catalog
    from native_dungeon_story import story_catalog as dungeon_story_catalog

    if expanded_enabled(HERE):
        from native_all_dungeon_content import supported_maps
        from native_all_dungeon_attacks import catalog as npc_attacks
        supported_maps()
        npc_attacks()
    literal_skills()
    literal_buffs()
    common_buffs()
    career_rows()
    attribute_rows()
    achievement_rows()
    shenbing_rows()
    equipment_rows()
    world_mob_rows()
    appearance_policies()
    available_careers()
    base_market_catalog()
    craft_catalog()
    hunting_catalog(True)
    pve_boss_catalog()
    dungeon_story_catalog()

    # Freeze the startup tables before a server thread can create role state.
    gc.collect(2)
    gc.freeze()


def installation_programs():
    root = ROOT.resolve()
    excluded = {'analysis', '_pkg_stage', 'DELIVERY', '_rev_tmp'}
    programs = []
    for directory, folders, files in os.walk(root):
        folders[:] = [name for name in folders if name not in excluded]
        for name in files:
            if name.lower().endswith('.exe'):
                path = (Path(directory) / name).resolve()
                if path.is_relative_to(root):
                    programs.append(str(path))
    return sorted(programs)


def client_connected(server, elapsed, exit_code=None):
    if server.connected.is_set():
        return True
    if exit_code is not None:
        raise RuntimeError(f'Game exited before connecting to the local server (code {exit_code}).')
    if elapsed >= CLIENT_CONNECT_TIMEOUT:
        raise RuntimeError(f'Client did not connect to the local server within {CLIENT_CONNECT_TIMEOUT}s.')
    return False


def run(candidate, supervisor_pid, native_server=False, game_root=None):
    _set_active_root(game_root)
    native_selection=None
    if native_server:
        from native_autoselect_selection import read_selection
        native_selection=read_selection(HERE)
    import frida  # Verify installed dependency before changing files or rules.
    candidate = candidate.resolve(strict=True)
    if not candidate.is_relative_to(HERE.resolve()) or not candidate.is_file() or not candidate.stat().st_size:
        raise RuntimeError('Candidate must be a nonempty explicit file inside codex_takeover.')
    if ORIGINAL.parent.resolve() != ROOT.resolve() / 'log':
        raise RuntimeError('Replay directory resolves outside this installation.')
    actual_exe_sha = sha(EXE)
    if actual_exe_sha not in SUPPORTED_EXES:
        raise RuntimeError('Unsupported client build; no game was launched.')
    ORIGINAL.parent.mkdir(parents=True, exist_ok=True)
    wfp_ok, wfp_reason = probe_wfp_available()
    preflight = (
        "$p=New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent()); "
        "if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator token required' }; "
        "if (Get-Process -Name WuXia_Client_dx12,WuXia_Client_x64 -ErrorAction SilentlyContinue) { throw 'Game already running' }"
    )
    if not wfp_ok:
        preflight += (
            "; if (@(Get-NetFirewallProfile | Where-Object { -not $_.Enabled }).Count) { "
            f"throw 'WFP (BFE) unavailable ({wfp_reason}) and Firewall must already be enabled' }}"
        )
    powershell(preflight)
    if native_server:
        # Allocate session callbacks after the startup freeze so disconnect can release them.
        print(f'Launcher {supervisor_pid} loading game data', flush=True)
        prepare_native_server_catalogs()
    return _run_session(candidate, supervisor_pid, native_server, native_selection, frida)


def _run_session(candidate, supervisor_pid, native_server, native_selection, frida):
    native_actor=native_selection['actor']if native_selection else None
    lock = lock_session()
    supervisor = None
    record_path = None
    pi = PI()
    session = None
    job = None
    local_server = None
    image_server = None
    terrain = None
    wfp_session = None
    try:
        supervisor = checked(open_process(0x100000 | 0x1000, False, supervisor_pid))
        supervisor_identity = dict(identity(supervisor), pid=supervisor_pid)
        if wait(supervisor, 0) != 258:
            raise RuntimeError('Launcher supervisor has already exited.')
        for old in session_paths():
            if load_record(old, allow_relocated_complete=True).get('state') != 'complete':
                raise RuntimeError('An earlier session needs recovery: ' + str(old) + '; run -Recover.')
        token = uuid.uuid4().hex
        record_path = RUNS / (token + '.json')
        owner = dict(identity(current_process()), pid=os.getpid())
        actual_exe_sha = sha(EXE)
        lite_compat = (actual_exe_sha in WEGAME_COMPAT_EXES)
        record = dict(token=token, root=str(ROOT), group='Codex-Tianya-Offline-' + token,
                      owner=owner, supervisor=supervisor_identity, state='preparing', started=time.time(), game_sha256=actual_exe_sha,
                      lite_compat=lite_compat,
                      candidate=str(candidate), candidate_sha256=sha(candidate),
                      snapshot=str(RUNS / (token + '.candidate.dat')),
                      backup=str(RUNS / (token + '.original.dat')), stop=str(RUNS / (token + '.stop')),
                      original_existed=ORIGINAL.exists(),
                      original_sha256=sha(ORIGINAL) if ORIGINAL.exists() else None,
                      install_pending=False, prototype=True)
        record['backend'] = 'native_local_server' if native_server else 'native_replay'
        save(record_path, record)
        if native_server:
            print(f'Launcher {supervisor_pid} preparing local server', flush=True)
        # Spawn guardian before placing ourselves in the kill-on-close job.
        # It survives this owner and all subsequently created owned subprocesses.
        with (RUNS / (token + '.watchdog.log')).open('ab') as guard_log:
            subprocess.Popen([sys.executable, '-B', str(Path(__file__).resolve()), '--watchdog', str(record_path)],
                             stdin=subprocess.DEVNULL, stdout=guard_log, stderr=guard_log,
                             creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)
        ready = Path(str(record_path) + '.watchdog-ready')
        for _ in range(100):
            if ready.exists() and ready.read_text() == token:
                break
            time.sleep(.1)
        else:
            raise RuntimeError('Cleanup watchdog did not become ready.')
        job = checked(create_job(None, None))
        limits = EXTENDED_LIMIT()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        checked(set_job(job, 9, c.byref(limits), c.sizeof(limits)))
        checked(assign_job(job, current_process()))
        # Keep job handle open for the process lifetime. Closing it here would
        # kill this owner too. Windows closes it at exit and kills owned children.
        if record['original_existed']:
            shutil.copyfile(ORIGINAL, record['backup'])
            if sha(record['backup']) != record['original_sha256']:
                raise RuntimeError('Original backup verification failed.')
        shutil.copyfile(candidate, record['snapshot'])
        if sha(record['snapshot']) != record['candidate_sha256']:
            raise RuntimeError('Candidate changed while taking snapshot.')
        programs = installation_programs()
        if str(EXE.resolve()) not in programs:
            raise RuntimeError('Client missing from firewall program list.')
        record['programs'] = programs
        save(record_path, record)  # Journal group before rule creation, even if helper fails midway.
        try:
            wfp_session = WfpIsolationSession(programs, session_name=record['group'])
            wfp_info = wfp_session.activate()
            record['isolation_mode'] = 'wfp_dynamic'
            record['wfp'] = wfp_info
            save(record_path, record)
        except Exception as wfp_err:
            if wfp_session is not None:
                wfp_session.close()
                wfp_session = None
            record['wfp_fallback_reason'] = str(wfp_err)
            record['isolation_mode'] = 'netfirewall_fallback'
            save(record_path, record)
            addresses = "'0.0.0.0-126.255.255.255','128.0.0.0-255.255.255.255','::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff'"
            source = "if (@(Get-NetFirewallProfile | Where-Object { -not $_.Enabled }).Count) { throw 'WFP unavailable and Firewall must already be enabled' }; "
            source += '$programs=@(' + ','.join(ps_quote(p) for p in programs) + '); '
            source += '$group=' + ps_quote(record['group']) + '; $i=0; '
            source += "foreach($program in $programs) { foreach($direction in @('Outbound','Inbound')) { "
            source += "$name=$group+'-'+$i; New-NetFirewallRule -Name $name -DisplayName $name -Group $group -Program $program -Direction $direction -Action Block -Profile Any -RemoteAddress " + addresses + " | Out-Null; $i++ } }; "
            source += "$active=@(Get-NetFirewallRule -PolicyStore ActiveStore -Group $group); if($active.Count -ne $i -or @($active | Where-Object { $_.Enabled -ne 'True' -or $_.Action -ne 'Block' }).Count) { throw 'Rules not active' }"
            powershell(source)
        if wait(supervisor, 0) != 258:
            raise RuntimeError('Launcher supervisor exited during preparation.')
        if Path(record['stop']).exists():
            raise RuntimeError('Stop requested during preparation; no game was launched.')
        if (sha(ORIGINAL) if ORIGINAL.exists() else None) != record['original_sha256']:
            raise RuntimeError('Original replay changed during preparation; refusing installation.')
        record['install_pending'] = True
        save(record_path, record)
        temporary = ORIGINAL.with_name('SavedPacket.' + token + '.install.tmp')
        shutil.copyfile(record['snapshot'], temporary)
        os.replace(temporary, ORIGINAL)
        if sha(ORIGINAL) != record['candidate_sha256']:
            raise RuntimeError('Installed candidate verification failed.')
        if sha(EXE) != actual_exe_sha:
            raise RuntimeError('Client changed during preparation.')
        active_hook = HOOK
        terrain = None
        if native_server:
            from native_local_server import LocalServer, connect_hook
            from raw_socket_capacity import build_hook as raw_capacity_hook
            from native_gameplay import create_handlers
            from native_raid_team import Registry
            from npc_terrain import build_hook as terrain_hook
            from native_terrain_routes import TerrainRoutes
            from fashion_youyu_cast import Casts
            from fashion_youyu_peers import Peers
            from native_player_combat_service import Service as PlayerCombatService
            team_registry=Registry()
            youyu_casts=Casts(Peers(team_registry))
            player_combat=PlayerCombatService(youyu_casts)
            os.environ.setdefault('TD_DEFERRED_SAVE', '1')
            os.environ.setdefault('TD_FAST_MOVEMENT', '1')
            os.environ.setdefault('TD_PVE_BOSS_AI', '1')
            if lite_compat:
                # WeGame 2026-12-23 dev mode: RawSocket 1 MiB capacity + ListenServer UI slot tick + Winsock connect_hook
                from wegame_1223_hooks import build_hook as wegame_1223_hook
                os.environ.pop('TD_MAX_FRAME_BYTES', None)
            local_server = LocalServer(record['snapshot'], RUNS / (token+'.server.jsonl'),
                                       lambda emit:create_handlers(record['snapshot'],emit,terrain=terrain.new_bridge(),autoselect_actor=native_actor,team_registry=team_registry,youyu_casts=youyu_casts,player_combat=player_combat))
            terrain=TerrainRoutes(local_server.port)
            local_server.start()
            import charm_images
            from charm_image_bridge import build_hook as charm_image_hook
            image_server = charm_images.ImageServer(HERE / 'collector_images', local_server.emit)
            charm_images.server = image_server
            record['charm_image_port'] = image_server.port
            if native_selection:record['native_autoselect']=native_selection
            if lite_compat:
                active_hook = wegame_1223_hook(actual_exe_sha) + '\n' + connect_hook(local_server.port)
                if actual_exe_sha == WEGAME_20261229_EXE:
                    from fix13_client_hooks import build_hook as fix13_hook
                    active_hook += '\n' + fix13_hook(actual_exe_sha)
                dump_flag = HERE / 'dump_std.flag'
                if dump_flag.is_file():
                    dump_meta = json.loads((HERE / 'wegame_1229_patches.json').read_text(encoding='utf-8'))
                    checks = [{'rva': p['va'] - 0x400000, 'exp': p['expected_hex'], 'rep': p['replacement_hex']}
                              for p in dump_meta['patches'][:12]]
                    active_hook += '\n(() => {\n' + r'''
const DUMP_CHECKS = __CHECKS__;
const DUMP_OUT = __OUT__;
function dumpHex(p, n) {
  const u = new Uint8Array(p.readByteArray(n));
  let s = ''; for (const b of u) s += b.toString(16).padStart(2, '0');
  return s;
}
function writeSection(base, rva, size, name) {
  const f = new File(DUMP_OUT + '/' + name, 'wb');
  const CH = 4 * 1024 * 1024;
  for (let off = 0; off < size; off += CH) {
    const n = Math.min(CH, size - off);
    f.write(base.add(rva + off).readByteArray(n));
  }
  f.close();
}
let dumpTries = 0;
function tryDumpStd() {
  const base = Process.getModuleByName('WuXia_Client_dx12.exe').base;
  let ok = 0;
  try {
    for (const c of DUMP_CHECKS) {
      const h = dumpHex(base.add(c.rva), c.exp.length / 2);
      if (h === c.exp || h === c.rep) ok++;
    }
  } catch (e) {}
  if (ok >= 8) {
    try {
      writeSection(base, 0x1000, 0x4d0f346, 'client_1229_text0.bin');
      writeSection(base, 0x902f000, 0x4b5b0, 'client_1229_text7.bin');
      const meta = new File(DUMP_OUT + '/client_1229_dump_meta.json', 'wb');
      meta.write(JSON.stringify({module_base: base.toString(), ok, text0: {rva: 0x1000, size: 0x4d0f346}, text7: {rva: 0x902f000, size: 0x4b5b0}}));
      meta.close();
      send({kind: 'std_dump_done', ok});
    } catch (e) {
      send({kind: 'std_dump_failed', error: String(e)});
    }
    return;
  }
  if (++dumpTries < 120) setTimeout(tryDumpStd, 1000);
  else send({kind: 'std_dump_failed', error: 'decrypt timeout', ok});
}
setTimeout(tryDumpStd, 2000);
})();'''.replace('__CHECKS__', json.dumps(checks)).replace('__OUT__', json.dumps(str(HERE.parent / 'work_tmp'))) + '\n'
            else:
                active_hook = raw_capacity_hook()+'\n'+connect_hook(local_server.port)+'\n'+terrain_hook()
                active_hook+='\n'+charm_image_hook(image_server.port)
                from offline_network_clock import build_hook as network_clock_hook
                active_hook+='\n'+network_clock_hook()
                from native_fitting_seasons import processor_source as fitting_season_source,build_hook as fitting_season_hook
                active_hook+='\n'+fitting_season_source()+'\n'+fitting_season_hook()
                from native_welfare_ui import processor_source as welfare_ui_source
                active_hook+='\n'+welfare_ui_source()
                from weather_skill_text_compile import processor_source as weather_skill_text_source
                active_hook+='\n'+weather_skill_text_source()
                from native_welfare_news import build_hook as welfare_news_hook
                active_hook+='\n'+welfare_news_hook()
                from native_identity import enabled as identity_enabled
                from identity_ui_compat_hooks import build_hook as identity_ui_hook
                identity_ui_active=identity_enabled(HERE)
                active_hook+='\n'+identity_ui_hook(medicine_observe=identity_ui_active,atlas_leaves=identity_ui_active,medicine_arity=identity_ui_active,pet_capacity=identity_ui_active,original_knack_text=True)
                from native_fumo_client_bridge import build_hook as fumo_client_hook
                active_hook+='\n'+fumo_client_hook()
                from native_fumo_entry_bridge import build_hook as fumo_entry_hook
                active_hook+='\n'+fumo_entry_hook()
                if identity_ui_active:
                    from identity_supply_ui_native import build_hook as identity_supply_ui_hook
                    active_hook+='\n'+identity_supply_ui_hook()
                # Existing public exit control, armed only by owned D47 context.
                # Expanded rules add64 exact events and11611 exit-only/null;
                # the default still accepts only the original audited five maps.
                from native_instance_exit_ui import build_hook as instance_exit_hook
                active_hook+='\n'+instance_exit_hook(HERE)
                from native_dungeon_intros import enabled as introductions_enabled
                if introductions_enabled(HERE):
                    active_hook+='\n'+(HERE/'static/dungeons/intro/boss_intro_camera_bridge.js').read_text(encoding='utf-8')
                    active_hook+='''
(() => {
 const previousNpcTick=globalThis.__offlineNpcTerrainTick;
 globalThis.__offlineNpcTerrainTick=()=>{
  if(typeof previousNpcTick==='function')previousNpcTick();
  if(typeof globalThis.__offlineBossIntroTick==='function')globalThis.__offlineBossIntroTick();
 };
})();
'''
                # ListenServer suppresses the slot rendering loop. Restore only
                # that call site's result after this verified build decrypts it.
                ui_repair=(HERE/'static/items/repair_listen_ui_tick.js').read_text(encoding='utf-8')
                active_hook+='''
let uiRepairAttempts=0;
function installOwnedUiRepair(){
 const b=Process.getModuleByName('WuXia_Client_dx12.exe').base;
 let ready=false;
 try{ready=b.add(0x1727b20).readU32()===0x5041b60f && b.add(0x1727b24).readU8()===0xc3;}catch(_){}
 if(!ready){if(++uiRepairAttempts<900)setTimeout(installOwnedUiRepair,100);else send({kind:'ui_repair_failed',reason:'Code signature unavailable'});return;}
 '''+ui_repair+'''
}
setTimeout(installOwnedUiRepair,1000);
'''
                npc_talk_repair=(HERE/'static/npc/repair_talk_exit.js').read_text(encoding='utf-8')
                active_hook+='''
let npcTalkRepairAttempts=0;
function installOwnedNpcTalkRepair(){
 const b=Process.getModuleByName('WuXia_Client_dx12.exe').base;
 let ready=false;
 try{ready=[[0x1d1bc70,0x55c48b48],[0x1d1bfd0,0x83485340],[0x1a708e0,0x245c8948],[0x1e9e1b0,0x56535540],[0x1d4f150,0x10245489]].every(([v,s])=>b.add(v-0x400000).readU32()===s);}catch(_){}
 if(!ready){if(++npcTalkRepairAttempts<900)setTimeout(installOwnedNpcTalkRepair,100);else send({kind:'npc_talk_exit_install_failed',error:'Decrypted signatures unavailable'});return;}
 '''+npc_talk_repair+'''
}
setTimeout(installOwnedNpcTalkRepair,1000);
'''
                active_hook += '\n' + __import__('native_dungeon_transport_probe').build_hook(HERE)
                active_hook += '\n' + __import__('native_dungeon_skill_probe').build_hook(HERE)
                if (HERE / 'dungeon_wall_probe.flag').is_file():
                    active_hook += '\n' + (HERE / 'static/dungeons/barrier/native_wall_probe_20261116.js').read_text(encoding='utf-8')
            record['local_server_port'] = local_server.port
            save(record_path, record)
        powershell("if (Get-Process -Name WuXia_Client_dx12,WuXia_Client_x64 -ErrorAction SilentlyContinue) { throw 'Another game started during preparation' }")
        if wait(supervisor, 0) != 258:
            raise RuntimeError('Launcher supervisor exited before game startup.')
        if Path(record['stop']).exists():
            raise RuntimeError('Stop requested before game startup; no game was launched.')
        si = SI()
        si.cb = c.sizeof(si)
        game_args=[str(EXE), '-noLauncher', '-UseListenServer', '0']
        if native_server:
            from native_autoselect_selection import launch_flag
            game_args.append(launch_flag(native_actor))
        command = subprocess.list2cmdline(game_args)
        checked(create(str(EXE), c.create_unicode_buffer(command), None, None, False, 4,
                       None, str(EXE.parent), c.byref(si), c.byref(pi)))
        record['game'] = dict(identity(pi.hProcess), pid=pi.dwProcessId)
        if Path(record['game']['exe']) != EXE.resolve():
            raise RuntimeError('Created image path mismatch.')
        record['state'] = 'running'
        save(record_path, record)
        checked(resume(pi.hThread) != 0xFFFFFFFF)
        started = time.monotonic()
        attached = False
        attach_started = None
        hook_ready = threading.Event()
        raw_capacity_ready = threading.Event()
        hook_detached = threading.Event()
        hook_errors = []
        trace = RUNS / (token + '.hook.jsonl')

        def message(data, _):
            with trace.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(data, ensure_ascii=False) + '\n')
            if terrain:
                try:terrain.receive(token,data)
                except Exception as error:hook_errors.append('Native terrain routing failed: '+repr(error))
            if data.get('type') == 'error':
                hook_errors.append(data.get('description', 'Frida error'))
            elif data.get('payload', {}).get('kind') == 'failed':
                hook_errors.append(data['payload'].get('error', 'Scoped fallback initialization failed'))
            elif data.get('payload', {}).get('kind') == 'ready':
                hook_ready.set()
            elif data.get('payload', {}).get('kind') == 'raw_capacity_repair_ready':
                raw_capacity_ready.set()
            elif data.get('payload', {}).get('kind') == 'fix13_slot_max_patched':
                try:
                    p = data['payload']
                    bases = p.get('basesPct') or []
                    effs = p.get('effInts') or []
                    if len(bases) == 5 and all(isinstance(v, int) for v in bases) and bases[0] == 100 and all(-1 <= v < 100 for v in effs):
                        target = HERE / 'static' / 'xinfa' / 'slot_base_overrides.json'
                        tmp = target.with_suffix('.json.tmp')
                        tmp.write_text(json.dumps({'bases': bases, 'source': 'client_0xd16830', 'maxs': p.get('maxsAfter')}, ensure_ascii=False), encoding='utf-8')
                        tmp.replace(target)
                except Exception:
                    pass

        print('Offline prototype started. Stop with stop_offline_prototype.cmd. Session: ' + str(record_path), flush=True)
        waiting_for_client = local_server is not None
        if waiting_for_client:
            print(f'Launcher {supervisor_pid} loading client', flush=True)
        while True:
            state = wait(pi.hProcess, 500)
            if state == 0:
                break
            if state != 258:
                raise c.WinError(c.get_last_error())
            if wait(supervisor, 0) != 258:
                record['stop_reason'] = 'launcher_supervisor_exited'
                save(record_path, record)
                break
            stop = Path(record['stop'])
            if stop.exists() and stop.read_text(encoding='ascii').strip() == token:
                record['stop_requested'] = True
                save(record_path, record)
                break
            if not attached and time.monotonic() - started >= 1:
                attach_started = time.monotonic()
                session = frida.get_local_device().attach(pi.dwProcessId)
                def detached(*unused):
                    try:
                        if terrain:terrain.unregister_source(token)
                    finally:hook_detached.set()
                session.on('detached', detached)
                script = session.create_script(active_hook)
                script.on('message', message)
                if terrain:terrain.register_source(token,pi.dwProcessId,script.post)
                script.load()
                attached = True
                record['instrumentation_attached'] = True
                save(record_path, record)
            if hook_ready.is_set() and not record.get('fallback_ready'):
                record['fallback_ready'] = True
                save(record_path, record)
            if raw_capacity_ready.is_set() and not record.get('raw_capacity'):
                record['raw_capacity']=1024*1024
                save(record_path,record)
            if attached and not hook_ready.is_set() and time.monotonic() - attach_started >= 65:
                raise RuntimeError('Scoped fallback readiness timed out; no synchronous unpack wait was used.')
            if hook_errors:
                raise RuntimeError('Scoped fallback stopped: ' + repr(hook_errors))
            if hook_detached.is_set():
                if wait(pi.hProcess, 1000) == 0:
                    break
                raise RuntimeError('Local transport hook detached while the owned game was running.')
            if waiting_for_client:
                elapsed = time.monotonic() - started
                if client_connected(local_server, elapsed):
                    waiting_for_client = False
                    print(f'Launcher {supervisor_pid} connected after {elapsed:.1f}s', flush=True)
        code = w.DWORD()
        if wait(pi.hProcess, 0) == 0:
            checked(get_exit(pi.hProcess, c.byref(code)))
            record['game_exit_code'] = hex(code.value)
        save(record_path, record)
        if waiting_for_client and 'game_exit_code' in record and not (record.get('stop_requested') or record.get('stop_reason')):
            client_connected(local_server, time.monotonic() - started, record['game_exit_code'])
    except BaseException as error:
        if record_path and record_path.exists():
            try:
                failed = load_record(record_path)
                failed['owner_error'] = repr(error)
                save(record_path, failed)
            except Exception:
                pass
        raise
    finally:
        # The original process handle cannot be redirected by PID reuse.
        if pi.hProcess and wait(pi.hProcess, 0) == 258:
            checked(terminate(pi.hProcess, 0xC0DE0002))
            if wait(pi.hProcess, 10000) != 0:
                raise RuntimeError('Game did not stop; watchdog will finish cleanup on owner exit.')
        if terrain:
            terrain.close()
        if session:
            try:
                session.detach()
            except Exception:
                pass
        if local_server:
            if image_server:
                image_server.close()
                charm_images.server = None
            for error in terrain.errors:local_server.emit('terrain_route_close_error',**error)
            local_server.close()
        if pi.hThread:
            close(pi.hThread)
        if pi.hProcess:
            close(pi.hProcess)
        if wfp_session is not None:
            wfp_session.close()
        try:
            if record_path:
                if record_path.exists():
                    cleanup(record_path)
        finally:
            if supervisor:
                close(supervisor)
            lock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--candidate', type=Path)
    actions.add_argument('--stop', action='store_true')
    actions.add_argument('--recover', action='store_true')
    actions.add_argument('--watchdog', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--supervisor-pid', type=int, help=argparse.SUPPRESS)
    parser.add_argument('--native-server', action='store_true')
    parser.add_argument('--game-root', type=Path, default=None)
    args = parser.parse_args()
    if args.stop:
        stop_session()
    elif args.watchdog:
        watchdog(args.watchdog)
    elif args.recover:
        lock = lock_session()
        try:
            for path in session_paths():
                record = load_record(path, allow_relocated_complete=True)
                if record.get('state') != 'complete':
                    owner = owned_handle(record['owner'])
                    if owner:
                        close(owner)
                        raise RuntimeError('Session owner still active. Use -Stop, not -Recover.')
                    cleanup(path)
        finally:
            lock.close()
    else:
        if not args.supervisor_pid:
            parser.error('Run through start_offline_prototype.ps1, which supplies the supervisor identity.')
        thresholds = gc.get_threshold() if args.native_server else None
        frozen_before = gc.get_freeze_count() if args.native_server else 0
        if thresholds is not None and thresholds[0]:
            # Reduce full collections during combat with the preloaded asset catalogs.
            young, middle, old = thresholds
            gc.set_threshold(max(young, 16_000), max(middle, 30), max(old, 40))
        try:
            run(args.candidate, args.supervisor_pid, args.native_server, game_root=args.game_root)
        finally:
            if thresholds is not None:
                if not frozen_before and gc.get_freeze_count():
                    gc.unfreeze()
                gc.set_threshold(*thresholds)


if __name__ == '__main__':
    main()
