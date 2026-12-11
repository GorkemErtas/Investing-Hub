"""Railway-only data path validation and descriptor-based volume initialization."""
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

DEFAULT_DATA_DIR = '/data/ml'
VOLUME = Path('/data')


def parse_data_dir(value):
    # Require an explicit, canonical descendant, never the volume root itself.
    # No normalization: reject traversal, empty components and shell metacharacters.
    if (not isinstance(value, str) or len(value) > 1024 or
        not re.fullmatch(r'/data/(?:[A-Za-z0-9][A-Za-z0-9_.-]{0,254}/)*[A-Za-z0-9][A-Za-z0-9_.-]{0,254}', value)):
        raise ValueError('ML_DATA_DIR_must_be_a_canonical_directory_below_data')
    return PurePosixPath(value)


@contextmanager
def open_data_dir(value, *, create=False, volume=VOLUME):
    path = parse_data_dir(value)
    # This Linux container startup helper intentionally has no unsafe fallback.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(volume, flags)
    try:
        for name in path.parts[2:]:
            created = False
            if create:
                try:
                    os.mkdir(name, mode=0o750, dir_fd=descriptor)
                    created = True
                except FileExistsError:
                    pass
            child = os.open(name, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            if created and os.geteuid() == 0:
                # Newly created parents must remain traversable after gosu.
                os.fchown(descriptor, 10001, 10001)
        yield Path(value), descriptor
    finally:
        os.close(descriptor)


def validated_data_dir(value):
    with open_data_dir(value) as (path, descriptor):
        check_tree(descriptor)
        return path


def check_tree(descriptor):
    # Validate the complete tree before changing existing ownership/permissions.
    for _, directories, files, parent in os.fwalk('.', dir_fd=descriptor, follow_symlinks=False):
        for name in directories+files:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise ValueError('ML_DATA_DIR_must_not_contain_symlinks_or_special_files')
            if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
                raise ValueError('ML_DATA_DIR_must_not_contain_hard_linked_files')


def initialize_data_dir(value, *, volume=VOLUME):
    with open_data_dir(value, create=True, volume=volume) as (_, descriptor):
        check_tree(descriptor)
        if os.geteuid() == 0:
            for _, directories, files, parent in os.fwalk('.', dir_fd=descriptor, follow_symlinks=False):
                for name in directories+files:
                    # Even a concurrent replacement cannot redirect chown through a link.
                    os.chown(name, 10001, 10001, dir_fd=parent, follow_symlinks=False)
                os.fchown(parent, 10001, 10001)
            os.fchmod(descriptor, 0o750)


if __name__ == '__main__':
    try:
        initialize_data_dir(os.environ.get('ML_DATA_DIR', DEFAULT_DATA_DIR))
    except (OSError, ValueError):
        raise SystemExit('Invalid or unsafe ML_DATA_DIR; use a real directory below /data without links.')
