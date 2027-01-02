"""Adjust only the test executables' final link, never the node build."""
from pathlib import Path
import sys


def link_command(argv):
    # Keep every library in Ninja order, including intervening dynamic libraries.
    archives = [i for i, arg in enumerate(argv) if str(arg).endswith('.a')]
    names = {Path(argv[i]).name for i in archives}
    if not {'libbitcoinconsensus.a', 'libcommon.a'} <= names:
        raise ValueError('expected bitcoind static libraries in the probe link')
    if any('--start-group' in str(arg) or '--end-group' in str(arg) for arg in argv):
        raise ValueError('unexpected existing linker group in the probe link')
    if not sys.platform.startswith('linux'):
        return argv
    # GNU ld must rescan earlier archives for references introduced by libcommon.
    first, end = archives[0], archives[-1] + 1
    return [*argv[:first], '-Wl,--start-group', *argv[first:end], '-Wl,--end-group', *argv[end:]]
