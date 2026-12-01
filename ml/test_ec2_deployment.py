"""Offline EC2 resource/scheduler and transfer-integrity regression tests."""
import json
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy.ec2 import artifacts
from deploy.ec2 import runtime as ec2
from test_railway_runtime import temporary_directory
from job_lock import JobBusy, job_lock


class EC2Tests(unittest.TestCase):
    def test_daily_precedes_minute_and_success_then_allows_minute(self):
        now = datetime(2026, 12, 1, 0, 15, tzinfo=timezone.utc)
        self.assertEqual(ec2.choose_job({}, now, 0), 'daily')
        state = {'lastSuccess': '2026-12-01', 'nextAttempt': 0}
        self.assertEqual(ec2.choose_job(state, now, 0), 'minute')
        self.assertIsNone(ec2.choose_job(state, now, now.timestamp()+60))
        self.assertEqual(ec2.choose_job({'nextAttempt': now.timestamp()+3600}, now, 0), 'minute')

    def test_only_inference_commands_are_scheduled_with_current_registries(self):
        data = Path('/data/ml')
        self.assertIn('daily', ec2.command('daily', data))
        minute = ec2.command('minute', data)
        self.assertIn('--once', minute)
        self.assertIn(str(data/'local/objectives.json'), minute)
        self.assertIn(str(data/'local/prices.json'), minute)
        with self.assertRaises(ValueError):
            ec2.command('train', data)

    def test_timeout_and_shutdown_kill_and_reap_child_before_next_job(self):
        for stopped in (True, False):
            process = Mock()
            process.poll.return_value = None
            process.wait.side_effect = [subprocess.TimeoutExpired('worker', 5), 0]
            stop = Event()
            if stopped:
                stop.set()
            with patch.object(ec2.subprocess, 'Popen', return_value=process), \
                 patch.object(ec2.time, 'monotonic', side_effect=[0, 1000]):
                self.assertFalse(ec2.run_job('minute', Path('/data/ml'), stop, Mock()))
            process.terminate.assert_called_once()
            process.kill.assert_called_once()
            self.assertEqual(process.wait.call_count, 2)

    def test_duplicate_scheduler_cannot_start_any_child(self):
        with temporary_directory() as directory, job_lock(directory/'ec2-service'), \
             patch.object(ec2, 'verify_bundle') as verify, patch.object(ec2.subprocess, 'Popen') as spawn:
            with self.assertRaises(JobBusy):
                ec2.supervise(directory, once=True)
            verify.assert_not_called()
            spawn.assert_not_called()

    def test_heartbeat_expiry(self):
        with temporary_directory() as directory:
            self.assertFalse(ec2.healthy(directory))
            (directory/'ec2-heartbeat').touch()
            self.assertTrue(ec2.healthy(directory))
            with patch.object(ec2.time, 'time', return_value=(directory/'ec2-heartbeat').stat().st_mtime+121):
                self.assertFalse(ec2.healthy(directory))

    def test_transfer_hashes_frozen_files_and_selected_identity_survive_db_updates(self):
        with temporary_directory() as directory:
            (directory/'local').mkdir()
            (directory/'local/prices.json').write_text('frozen registry')
            (directory/'lifecycle.sqlite3').write_text('original db')
            models = [{'symbol': 'BTCUSDT', 'algorithm': 'ridge', 'id': 'same', 'checksum': 'same'}]
            manifest = {'version': 'ec2-demo-bundle-v1', 'policy': artifacts.POLICY,
                        'dailyModels': models, 'requiresTorch': False,
                        'files': {p: artifacts.checksum(directory/p) for p in ('lifecycle.sqlite3', 'local/prices.json')}}
            (directory/'bundle.json').write_text(json.dumps(manifest))
            with patch.object(artifacts, 'daily_models', return_value=models) as selected, \
                 patch.object(artifacts, 'selected_files', return_value=['prices.json']):
                artifacts.verify_bundle(directory, transferred=True)
                (directory/'lifecycle.sqlite3').write_text('daily sync changed db stamp')
                artifacts.verify_bundle(directory)
                selected.return_value = [{**models[0], 'id': 'different-selection'}]
                with self.assertRaisesRegex(ValueError, 'selected_daily_models_changed'):
                    artifacts.verify_bundle(directory)
                selected.return_value = models
                with self.assertRaisesRegex(ValueError, 'bundle_checksum_failed'):
                    artifacts.verify_bundle(directory, transferred=True)
                (directory/'local/prices.json').write_text('tampered registry')
                with self.assertRaisesRegex(ValueError, 'bundle_checksum_failed'):
                    artifacts.verify_bundle(directory)

    def test_bundle_refuses_overwrite_and_never_opens_original_database(self):
        with temporary_directory() as directory, patch.object(artifacts, 'daily_models') as inspect:
            with self.assertRaises(FileExistsError):
                artifacts.pack(directory)
            inspect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
