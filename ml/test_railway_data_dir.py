"""Data-directory configuration tests; only mocks and disposable workspace fixtures."""
import os
import stat
import sys
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy.railway import data_dir, ml_service
from test_railway_runtime import temporary_directory

TOKEN = 'synthetic-path-test-token-1234567890'
INVALID = ['', '/data', '/', '/tmp/ml', '/data-other/ml', 'data/ml',
           '/data/../etc', '/data/ml/../other', '/data/./ml', '/data//ml',
           '/data/ml/', '//data/ml', '/data/.hidden', '/data/a b',
           '/data/ml\n', '/data/$(id)', '/data/a;id', '/data/a\\b',
           '/data/a\x00b', '/data/'+'a'*256, '/data/'+'a/'*600+'ml']


def metadata(path):
    # Reading/scanning may update atime on Linux; assert data/permission metadata.
    info = path.stat()
    return (info.st_mode, info.st_uid, info.st_gid, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns, info.st_nlink, info.st_ino)


class DataDirConfigTests(unittest.TestCase):
    def test_default_and_custom_path_syntax(self):
        self.assertEqual(data_dir.DEFAULT_DATA_DIR, '/data/ml')
        for value in ('/data/ml', '/data/ml-imported', '/data/nested/ml.v2'):
            self.assertEqual(data_dir.parse_data_dir(value), PurePosixPath(value))

    def test_invalid_paths_fail_before_filesystem_access(self):
        with patch.object(data_dir.os, 'open') as opened:
            for value in INVALID:
                with self.subTest(value=value), self.assertRaises(ValueError):
                    with data_dir.open_data_dir(value):
                        self.fail('invalid path opened')
            opened.assert_not_called()

    def test_startup_uses_one_directory_for_scheduler_health_and_publications(self):
        for configured in (None, '/data/ml-imported'):
            with self.subTest(configured=configured):
                expected = Path(configured or '/data/ml')
                env = {'ML_INTERNAL_TOKEN': TOKEN}
                if configured is not None:
                    env['ML_DATA_DIR'] = configured
                with patch.dict(os.environ, env, clear=True), \
                     patch.object(ml_service, 'validated_data_dir', return_value=expected) as validate, \
                     patch.object(ml_service.signal, 'signal'), \
                     patch.object(ml_service.threading, 'Thread') as thread, \
                     patch.object(ml_service, 'Server') as server, \
                     patch.object(ml_service, 'handler') as handler, \
                     patch.object(ml_service, 'Publications') as publications, \
                     patch.object(ml_service, 'healthy', return_value=True) as healthy, \
                     patch.object(ml_service, 'supervise') as supervise:
                    def request():
                        self.assertTrue(handler.call_args.args[2]())
                        thread.call_args.kwargs['target']()
                    server.return_value.handle_request.side_effect = request
                    thread.return_value.is_alive.side_effect = [True, False]
                    supervise.side_effect = lambda *_, **kwargs: kwargs['stop'].set()
                    self.assertEqual(ml_service.main(), 0)
                    validate.assert_called_once_with(configured or '/data/ml')
                    publications.assert_called_once_with(expected)
                    healthy.assert_called_once_with(expected)
                    self.assertEqual(supervise.call_args.args, (expected,))
                    self.assertIs(supervise.call_args.kwargs['daily_enabled'], False)
                    self.assertIs(supervise.call_args.kwargs['minute_enabled'], False)
                    server.return_value.server_close.assert_called_once()
                    thread.return_value.join.assert_called_once_with(timeout=10)

    def test_invalid_setting_prevents_all_service_startup(self):
        for value in INVALID:
            with self.subTest(value=value), \
                 patch.object(ml_service.os, 'environ', {'ML_INTERNAL_TOKEN': TOKEN, 'ML_DATA_DIR': value}), \
                 patch.object(ml_service, 'validated_data_dir', side_effect=data_dir.parse_data_dir), \
                 patch.object(ml_service.threading, 'Thread') as thread, \
                 patch.object(ml_service, 'Publications') as publications, \
                 patch.object(ml_service, 'Server') as server:
                with self.assertRaises(ValueError):
                    ml_service.main()
                thread.assert_not_called()
                publications.assert_not_called()
                server.assert_not_called()


@unittest.skipUnless(os.name == 'posix', 'Linux descriptor/no-follow filesystem operations')
class DataDirFilesystemTests(unittest.TestCase):
    def test_creates_default_without_links(self):
        with temporary_directory() as volume:
            with self.assertRaises(FileNotFoundError):
                with data_dir.open_data_dir('/data/ml', volume=volume):
                    pass
            data_dir.initialize_data_dir('/data/ml', volume=volume)
            self.assertTrue((volume/'ml').is_dir())

    def test_custom_initialization_preserves_sibling_bytes_and_metadata(self):
        with temporary_directory() as volume:
            sibling = volume/'legacy-fixture'
            sibling.mkdir(mode=0o700)
            marker = sibling/'marker'
            marker.write_bytes(b'never touch this synthetic sibling')
            before = metadata(sibling), metadata(marker), marker.read_bytes()
            chosen = volume/'nested/custom'
            chosen.mkdir(parents=True, mode=0o700)
            artifact = chosen/'artifact'
            artifact.write_bytes(b'unchanged model fixture')
            payload = artifact.read_bytes(), artifact.stat().st_mtime_ns
            with patch.object(data_dir.os, 'geteuid', return_value=0), \
                 patch.object(data_dir.os, 'chown') as chown, \
                 patch.object(data_dir.os, 'fchown') as fchown:
                data_dir.initialize_data_dir('/data/nested/custom', volume=volume)
                chown.assert_called_once()
                self.assertEqual(chown.call_args.args, ('artifact', 10001, 10001))
                self.assertIs(chown.call_args.kwargs['follow_symlinks'], False)
                fchown.assert_called_once()
            self.assertEqual(stat.S_IMODE(chosen.stat().st_mode), 0o750)
            self.assertEqual((artifact.read_bytes(), artifact.stat().st_mtime_ns), payload)
            self.assertEqual((metadata(sibling), metadata(marker), marker.read_bytes()), before)
            self.assertFalse((volume/'ml').exists())

    def test_symlink_components_and_volume_are_rejected_without_touching_targets(self):
        with temporary_directory() as volume:
            outside = volume/'untouched'
            outside.mkdir(mode=0o700)
            (volume/'alias').symlink_to(outside, target_is_directory=True)
            before = metadata(outside)
            for value in ('/data/alias', '/data/alias/new-child'):
                with self.subTest(value=value), self.assertRaises(OSError):
                    data_dir.initialize_data_dir(value, volume=volume)
            with self.assertRaises(OSError):
                data_dir.initialize_data_dir('/data/ml', volume=volume/'alias')
            self.assertEqual(metadata(outside), before)
            self.assertEqual(list(outside.iterdir()), [])

    def test_links_and_special_files_in_tree_fail_before_permission_changes(self):
        for kind in ('file-link', 'directory-link', 'hard-link', 'fifo'):
            with self.subTest(kind=kind), temporary_directory() as volume:
                outside = volume/'outside'
                outside.mkdir()
                target = outside/'marker'
                target.write_text('unchanged', encoding='utf-8')
                chosen = volume/'chosen'
                chosen.mkdir(mode=0o700)
                if kind == 'file-link':
                    (chosen/'link').symlink_to(target)
                elif kind == 'directory-link':
                    (chosen/'link').symlink_to(outside, target_is_directory=True)
                elif kind == 'hard-link':
                    os.link(target, chosen/'link')
                else:
                    os.mkfifo(chosen/'pipe')
                before = metadata(chosen), metadata(outside), metadata(target)
                with patch.object(data_dir.os, 'chown') as chown, \
                     patch.object(data_dir.os, 'fchown') as fchown, \
                     patch.object(data_dir.os, 'fchmod') as fchmod:
                    with self.assertRaises(ValueError):
                        data_dir.initialize_data_dir('/data/chosen', volume=volume)
                    chown.assert_not_called()
                    fchown.assert_not_called()
                    fchmod.assert_not_called()
                self.assertEqual((metadata(chosen), metadata(outside), metadata(target)), before)

    def test_file_components_and_non_root_startup(self):
        with temporary_directory() as volume:
            (volume/'file').write_text('unchanged', encoding='utf-8')
            with self.assertRaises(OSError):
                data_dir.initialize_data_dir('/data/file', volume=volume)
            with patch.object(data_dir.os, 'geteuid', return_value=10001), \
                 patch.object(data_dir.os, 'fchown') as fchown, \
                 patch.object(data_dir.os, 'chown') as chown:
                data_dir.initialize_data_dir('/data/custom', volume=volume)
                fchown.assert_not_called()
                chown.assert_not_called()


if __name__ == '__main__':
    unittest.main()
