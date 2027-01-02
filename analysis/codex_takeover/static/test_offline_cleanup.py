"""Recovery tests use only a temporary directory and mocked firewall calls.

They do not launch the game, attach Frida, or change Windows firewall rules.
"""
import importlib.util
import json
import re
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock
import uuid

SOURCE = Path(__file__).resolve().parents[1] / 'offline_prototype.py'
spec = importlib.util.spec_from_file_location('offline_test_target', SOURCE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.server = SimpleNamespace(connected=threading.Event())

    def test_slow_client_gets_time_to_connect(self):
        self.assertFalse(m.client_connected(self.server, 66))
        self.server.connected.set()
        self.assertTrue(m.client_connected(self.server, m.CLIENT_CONNECT_TIMEOUT))

    def test_unconnected_client_still_times_out(self):
        with self.assertRaisesRegex(RuntimeError, 'did not connect'):
            m.client_connected(self.server, m.CLIENT_CONNECT_TIMEOUT)

    def test_early_exit_reports_client_code(self):
        with self.assertRaisesRegex(RuntimeError, '0xdeadc0de'):
            m.client_connected(self.server, 20, '0xdeadc0de')

    def test_program_scan_matches_existing_installation_filter(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder).resolve()
            for name in ('game.EXE', 'sub/tool.exe', 'analysis/excluded.exe', 'sub/_rev_tmp/tool.exe', 'sub/data.txt'):
                path = root / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.touch()
            with mock.patch.object(m, 'ROOT', root):
                self.assertEqual(m.installation_programs(), [str(root / 'game.EXE'), str(root / 'sub/tool.exe')])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        m.ROOT = Path(self.temp.name)
        m.RUNS = m.ROOT / 'sessions'
        m.RUNS.mkdir()
        m.ORIGINAL = m.ROOT / 'SavedPacket.dat'
        self.commands = []
        m.powershell = self.commands.append
        self.token = uuid.uuid4().hex
        self.path = m.RUNS / (self.token + '.json')
        backup = m.RUNS / (self.token + '.original.dat')
        snapshot = m.RUNS / (self.token + '.candidate.dat')
        backup.write_bytes(b'original replay')
        snapshot.write_bytes(b'experimental candidate')
        m.ORIGINAL.write_bytes(snapshot.read_bytes())
        self.record = dict(token=self.token, root=str(m.ROOT),
                           group='Codex-Tianya-Offline-' + self.token,
                           game_sha256=m.EXPECTED_EXE, backup=str(backup), snapshot=str(snapshot),
                           stop=str(m.RUNS / (self.token + '.stop')), state='running',
                           install_pending=True, original_existed=True,
                           original_sha256=m.sha(backup), candidate_sha256=m.sha(snapshot))
        m.save(self.path, self.record)

    def tearDown(self):
        self.temp.cleanup()

    def test_restore_and_idempotence(self):
        m.cleanup(self.path)
        self.assertEqual(m.ORIGINAL.read_bytes(), b'original replay')
        self.assertEqual(m.load_record(self.path)['state'], 'complete')
        self.assertIn(self.record['group'], self.commands[0])
        m.cleanup(self.path)
        self.assertEqual(len(self.commands), 1)

    def test_external_edit_preserved(self):
        m.ORIGINAL.write_bytes(b'external user edit')
        with self.assertRaisesRegex(RuntimeError, 'changed externally'):
            m.cleanup(self.path)
        self.assertEqual(m.ORIGINAL.read_bytes(), b'external user edit')
        self.assertEqual(m.load_record(self.path)['firewall_cleanup'], 'complete')

    def test_corrupt_backup_not_installed(self):
        Path(self.record['backup']).write_bytes(b'corrupt')
        with self.assertRaisesRegex(RuntimeError, 'backup hash mismatch'):
            m.cleanup(self.path)
        self.assertEqual(m.ORIGINAL.read_bytes(), b'experimental candidate')
        self.assertEqual(len(self.commands), 1)

    def test_original_absent(self):
        self.record.update(original_existed=False, original_sha256=None)
        m.save(self.path, self.record)
        m.cleanup(self.path)
        self.assertFalse(m.ORIGINAL.exists())

    def test_firewall_failure_still_restores_replay(self):
        def fail(_):
            raise RuntimeError('simulated firewall failure')
        m.powershell = fail
        with self.assertRaisesRegex(RuntimeError, 'simulated firewall failure'):
            m.cleanup(self.path)
        self.assertEqual(m.ORIGINAL.read_bytes(), b'original replay')
        self.assertEqual(m.load_record(self.path)['state'], 'cleanup_attention')

    def test_reject_record_path_injection(self):
        self.record['backup'] = str(m.ROOT / 'unrelated.dat')
        m.save(self.path, self.record)
        with self.assertRaisesRegex(RuntimeError, 'artifact path'):
            m.cleanup(self.path)
        self.assertEqual(self.commands, [])

    def test_completed_record_from_moved_checkout_does_not_block_scans(self):
        old = m.ROOT / 'old-checkout'
        self.record.update(state='complete', backup=str(old / (self.token + '.original.dat')),
                           snapshot=str(old / (self.token + '.candidate.dat')),
                           stop=str(old / (self.token + '.stop')))
        m.save(self.path, self.record)
        with self.assertRaisesRegex(RuntimeError, 'artifact path'):
            m.load_record(self.path)
        self.assertEqual(m.load_record(self.path, allow_relocated_complete=True)['state'], 'complete')
        with mock.patch.object(m, 'owned_handle') as owned:
            with self.assertRaisesRegex(RuntimeError, 'Expected exactly one live owned session'):
                m.stop_session()
            owned.assert_not_called()

    def test_incomplete_record_from_moved_checkout_remains_strict(self):
        old = m.ROOT / 'old-checkout'
        self.record.update(backup=str(old / (self.token + '.original.dat')),
                           snapshot=str(old / (self.token + '.candidate.dat')),
                           stop=str(old / (self.token + '.stop')))
        m.save(self.path, self.record)
        with self.assertRaisesRegex(RuntimeError, 'artifact path'):
            m.load_record(self.path, allow_relocated_complete=True)

    def test_finished_process_does_not_require_image_query(self):
        with mock.patch.object(m,'open_process',return_value=42), \
             mock.patch.object(m,'wait',return_value=0), \
             mock.patch.object(m,'close') as closed, \
             mock.patch.object(m,'identity') as queried:
            self.assertIsNone(m.owned_handle(dict(pid=123,exe='game',created=1)))
            queried.assert_not_called()
            closed.assert_called_once_with(42)

    def test_process_exit_during_image_query_is_safe(self):
        with mock.patch.object(m,'open_process',return_value=42), \
             mock.patch.object(m,'wait',side_effect=[258,0]), \
             mock.patch.object(m,'close') as closed, \
             mock.patch.object(m,'identity',side_effect=PermissionError('process ended')):
            self.assertIsNone(m.owned_handle(dict(pid=123,exe='game',created=1)))
            closed.assert_called_once_with(42)

    def test_live_process_query_denial_is_not_treated_as_exit(self):
        with mock.patch.object(m,'open_process',return_value=42), \
             mock.patch.object(m,'wait',return_value=258), \
             mock.patch.object(m,'close') as closed, \
             mock.patch.object(m,'identity',side_effect=PermissionError('still running')):
            with self.assertRaises(PermissionError):
                m.owned_handle(dict(pid=123,exe='game',created=1))
            closed.assert_called_once_with(42)

    def test_stop_writes_request_without_termination(self):
        self.record['owner'] = dict(pid=123, exe='example', created=456)
        m.save(self.path, self.record)
        # Diagnostic JSON must never become a process-owning session record.
        (m.RUNS/(self.token+'.designer-zero-sync.json')).write_text('{"actor":1}',encoding='utf-8')
        (m.RUNS/(self.token+'.top-rating-display-sync.json')).write_text('not session json',encoding='utf-8')
        with mock.patch.object(m, 'owned_handle', return_value=42), \
             mock.patch.object(m, 'close'), mock.patch.object(m, 'terminate') as terminate:
            m.stop_session()
            terminate.assert_not_called()
        self.assertEqual(Path(self.record['stop']).read_text(), self.token)
        self.assertEqual(m.ORIGINAL.read_bytes(), b'experimental candidate')
        self.assertEqual(self.commands, [])

    def test_live_owned_game_prevents_cleanup(self):
        self.record['game'] = dict(pid=123, exe='example', created=456)
        m.save(self.path, self.record)
        with mock.patch.object(m, 'owned_handle', return_value=42), \
             mock.patch.object(m, 'close'), mock.patch.object(m, 'wait', return_value=258):
            with self.assertRaisesRegex(RuntimeError, 'still running'):
                m.cleanup(self.path)
        self.assertEqual(self.commands, [])
        self.assertEqual(m.ORIGINAL.read_bytes(), b'experimental candidate')

    def test_reused_pid_not_treated_as_owned(self):
        record = dict(pid=123, exe='old.exe', created=456)
        with mock.patch.object(m, 'open_process', return_value=42), \
             mock.patch.object(m, 'identity', return_value=dict(exe='new.exe', created=789)), \
             mock.patch.object(m, 'close') as close, mock.patch.object(m, 'terminate') as terminate:
            self.assertIsNone(m.owned_handle(record))
            close.assert_called_once_with(42)
            terminate.assert_not_called()


class HookSignatureTests(unittest.TestCase):
    def signature(self):
        match = re.search(r'const expected = \[([^\]]+)\];', m.HOOK)
        self.assertIsNotNone(match)
        return bytes(int(value.strip(), 16) for value in match.group(1).split(','))

    def test_signature_length_and_read_length_agree(self):
        self.assertEqual(len(self.signature()), 16)
        self.assertIn('if (expected.length !== 16)', m.HOOK)
        self.assertIn('address.readByteArray(expected.length)', m.HOOK)
        self.assertIn('actual.length !== expected.length', m.HOOK)

    def test_signature_matches_historical_dump(self):
        dump = SOURCE.parents[2] / 'analysis/protect/out/client_text_nr2.bin'
        with dump.open('rb') as stream:
            stream.seek(0x72d210 - 0x401000)
            actual = stream.read(16)
        self.assertEqual(actual, self.signature())


if __name__ == '__main__':
    unittest.main()
