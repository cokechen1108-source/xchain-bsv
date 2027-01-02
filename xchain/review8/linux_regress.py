"""Offline Linux VM edition of the 17-group runner. No Mac checksum or result is reused."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

from . import regress as mac

HEAD = 'd1825222c06909172d397c8c1db3b56172d8995f'
BEFORE = '75ed493a89b57b1266d96af2cadf7027b590e618'
BRANCH = 'dev/minimal-pq-bsv'
FORMAT = 'linux-vm-17-v1'
# Optional components gate only the groups which actually consume them.
BASIC = {'python', 'git'}
LIVE = {'daemon', 'crypto'}
JS = {'node', 'js'}
CHANNEL = {'sshd', 'channelPy', 'cryptography'}
NEEDS = {
    'history': {'tar', 'one', 'six', 'seven'}, 'self': {'tar', 'one'},
    'application': JS | {'crypto', 'originalPackage'},
    'node': LIVE | {'before', 'ninja', 'build', 'compiler', 'pkg-config', 'headers'},
    'wall': LIVE | JS | {'wallPy', 'playwright', 'chrome', 'six', 'seven'},
    'core': LIVE | JS, 'original': LIVE,
}


def checksum(path):
    h = sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def tree(directory, suffixes=()):
    """Pin relative names and bytes, including native libraries used by the C++ probes."""
    entries = {}
    for item in sorted(directory.rglob('*')):
        if item.is_symlink() and item.is_dir():
            raise ValueError('untracked linked directory')
        if '__pycache__' in item.parts or item.suffix == '.pyc' or item.is_dir():
            continue
        if not suffixes or item.suffix in suffixes:
            if not item.is_file():
                raise ValueError('unexpected tree entry')
            entries[item.relative_to(directory).as_posix()] = checksum(item)
    if not entries:
        raise FileNotFoundError('empty input')
    return sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


def git(*args):
    return subprocess.check_output(['git', *args], cwd=mac.ROOT, text=True,
                                   stderr=subprocess.DEVNULL).strip()


def check_build_links(root, status):
    # CMakeLists.txt creates these three untracked links even in an out-of-tree build.
    allowed = {'.gdbinit': 'contrib/gdb/.gdbinit', 'src/.gdbinit': '../contrib/gdb/.gdbinit',
               'src/test/.gdbinit': '../../contrib/gdb/.gdbinit'}
    for row in status.rstrip('\0').split('\0') if status else ():
        path = row[3:]
        candidate = root/path
        if (row.startswith('!! ') and candidate.parent.name == '__pycache__'
                and re.fullmatch(r'[\w.-]+\.cpython-\d+(\.opt-\d+)?\.pyc', candidate.name)
                and candidate.is_file() and not candidate.is_symlink() and sys.pycache_prefix
                and not Path(sys.pycache_prefix).exists()):
            continue
        if (row[:3] not in ('?? ', '!! ') or path not in allowed
                or not (root/path).is_symlink() or os.readlink(root/path) != allowed[path]):
            raise ValueError('unexpected source or test change')


def identity():
    if (not __debug__ or sys.platform != 'linux' or platform.machine() != 'aarch64'
            or Path.cwd() != mac.ROOT or os.geteuid() == 0):
        raise ValueError('requires non-root Linux aarch64, project root, assertions on')
    if any(os.getenv(k) for k in ('XCHAIN_FIELD_GENESIS', 'XCHAIN_BENCH8336', 'PYTHONOPTIMIZE',
                                  'LD_PRELOAD', 'NODE_OPTIONS', 'ESBUILD_BINARY_PATH', 'PYTHONPATH')):
        raise ValueError('use an isolated environment, see LINUX-VM.md')
    if git('symbolic-ref', '--short', 'HEAD') != BRANCH or git('rev-parse', 'HEAD') != HEAD:
        raise ValueError('wrong checkout')
    check_build_links(mac.ROOT, git('status', '--porcelain', '-z', '--untracked-files=all', '--ignored',
                                    '--', '.gdbinit', 'contrib/gdb/.gdbinit', 'src', 'cmake',
                                    'CMakeLists.txt', 'configure.ac', 'doc/xchain',
                                    'xchain/review8/regress.py', 'xchain/review8/wall/run.py'))
    if len(mac.GROUPS) != 17:
        raise ValueError('unexpected changes in pinned inputs')
    return dict(format=FORMAT, platform=sys.platform, machine=platform.machine(),
                commit=HEAD, beforeCommit=BEFORE, branch=BRANCH,
                scripts=tree(mac.ROOT/'xchain'), nodeSource=tree(mac.ROOT/'src'),
                records=tree(mac.ROOT/'doc/xchain'), ruleSet=list(mac.GROUPS))


def required_path(name):
    path = Path(os.environ[name])
    if not path.is_absolute():
        raise ValueError('absolute input path required')
    return path


def binary(path):
    if not path.is_file() or not os.access(path, os.X_OK):
        raise FileNotFoundError('executable missing')
    return checksum(path)


def daemon(path):
    with path.open('rb') as f:
        header = f.read(20)
    if not header.startswith(b'\x7fELF\x02\x01') or header[18:20] != b'\xb7\x00':
        raise ValueError('expected a Linux aarch64 ELF')
    return binary(path)


def build():
    folder = required_path('BUILD')
    if daemon(folder/'src/bitcoind') != daemon(required_path('DAEMON')):
        raise ValueError('installed binary differs from build')
    cache = (folder/'CMakeCache.txt').read_text()
    expected = {'CMAKE_HOME_DIRECTORY': str(mac.ROOT), 'CMAKE_BUILD_TYPE': 'Release',
                'USE_HARDENING': 'ON', 'enable_debug': 'OFF', 'CMAKE_GENERATOR': 'Ninja'}
    for key, value in expected.items():
        if not re.search(r'^'+key+r':[^=]+='+re.escape(value)+r'$', cache, re.M):
            raise ValueError('check Linux build settings')
    if not (folder/'build.ninja').is_file():
        raise FileNotFoundError('no Ninja rules')
    return tree(folder, ('.o', '.a', '.ninja', '.txt', '.so', '.h', '.hpp'))


def python_package(role, package):
    interpreter = os.environ.get(role, sys.executable)
    query = ('import importlib.util, sys; s=importlib.util.find_spec(sys.argv[1]); '
             'print(s.origin if s else "")')
    location = subprocess.check_output([interpreter, '-B', '-c', query, package],
                                       text=True, timeout=15).strip()
    if not location or not Path(location).is_file():
        raise FileNotFoundError(package)
    return tree(Path(location).parent)


def dependency(key, app):
    if key in ('one', 'six', 'seven'):
        commit = {'one': mac.ONE, 'six': mac.SIX, 'seven': mac.BASE}[key]
        return git('rev-parse', '--verify', commit+'^{tree}')
    if key in ('daemon', 'before'):
        return daemon(required_path(key.upper()))
    if key == 'build':
        return build()
    if key == 'originalPackage':
        if not app.is_absolute() or app.is_symlink():
            raise ValueError('expected original directory')
        approved = json.loads((mac.ROOT/mac.D7/'evidence/orders/application.json').read_text())
        extras = ({p.name for p in app.iterdir()} - set(approved['inputSHA256'])) if app.is_dir() else set()
        if extras == {'__pycache__'} and sys.pycache_prefix and not Path(sys.pycache_prefix).exists():
            extras.clear()
        if extras:
            raise ValueError('use a separate directory with only the approved three files')
        for name, digest in approved['inputSHA256'].items():
            if (app/name).is_symlink() or checksum(app/name) != digest:
                raise ValueError('changed review package')
        return tree(app)
    if key == 'crypto':
        folder = required_path('XCHAIN_DEPS')/'lib'
        if (folder/'libcrypto.3.dylib').exists():
            raise ValueError('ambiguous OpenSSL')
        return checksum(folder/'libcrypto.so.3')
    if key == 'headers':
        return tree(required_path('XCHAIN_DEPS')/'include'/'openssl')
    if key == 'js':
        folder = required_path('NODE_MODULES')
        binary(folder/'esbuild/bin/esbuild')
        for module in ('@noble/post-quantum', '@noble/hashes'):
            if not (folder/module/'package.json').is_file():
                raise FileNotFoundError('missing JS module')
        return tree(folder)
    if key in ('wallPy', 'channelPy'):
        role = 'WALL_PYTHON' if key == 'wallPy' else 'CHANNEL_PYTHON'
        return binary(Path(os.environ.get(role, sys.executable)))
    if key in ('playwright', 'cryptography'):
        return python_package('WALL_PYTHON' if key == 'playwright' else 'CHANNEL_PYTHON', key)
    if key == 'chrome':
        return binary(required_path('CHROME'))
    if key == 'sshd':
        return binary(Path('/usr/sbin/sshd'))
    name = {'compiler': 'c++', 'python': 'python3'}.get(key, key)
    tool = shutil.which(name)
    if not tool:
        raise FileNotFoundError(key)
    if key == 'python' and not Path(tool).samefile(sys.executable):
        raise ValueError('python3 does not match runner')
    return binary(Path(tool))


def collect(keys, app):
    found = {}
    for key in sorted(keys):
        try:
            found[key] = dependency(key, app)
        except (FileNotFoundError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            found[key] = None
    return found


ALL = BASIC.union(LIVE, CHANNEL, *NEEDS.values())


def inventory(app):
    host = identity()
    values = collect(ALL, app)
    if values['daemon'] and values['daemon'] == values['before']:
        raise ValueError('comparison binaries must be distinct')
    return dict(identity=host, files=values)


def approved(path, pin):
    raw = path.read_bytes()
    if not re.fullmatch(r'[0-9a-f]{64}', pin) or sha256(raw).hexdigest() != pin:
        raise ValueError('independent manifest digest mismatch')
    record = json.loads(raw)
    if record['identity'] != identity() or set(record['files']) != ALL:
        raise ValueError('wrong source or incomplete manifest')
    values = record['files']
    if values['daemon'] and values['daemon'] == values['before']:
        raise ValueError('comparison binaries must be distinct')
    if any(value is not None and not re.fullmatch(
            r'[0-9a-f]{40}' if key in {'one', 'six', 'seven'} else r'[0-9a-f]{64}', value)
           for key, value in values.items()):
        raise ValueError('bad component digest')
    return record


def readiness(expected, keys, app):
    # Do not use an unverified Python interpreter to locate its packages.
    interpreters = keys & {'channelPy', 'wallPy'}
    found = collect(interpreters, app)
    changed = sorted(key for key in interpreters if expected[key] != found[key])
    if changed:
        return 'failed', changed
    actual = collect(keys, app)
    changed = sorted(key for key in keys if expected[key] != actual[key])
    missing = sorted(key for key in keys if actual[key] is None)
    if changed:
        return 'failed', changed
    if missing:
        return 'missing', missing
    return 'ready', []


class LinuxRun(mac.Run):
    def command(self, name, argv, **kwargs):
        extra = {'channel': CHANNEL, 'm3js-build': JS, 'm3js': JS, 'adapt9-build': JS,
                 'adapt9': JS, 'index': JS}
        if self.group == 'original' and name in extra:
            state, bad = readiness(self.pins, extra[name], self.app)
            if state != 'ready':
                return self.record(name, state, components=bad)
        return super().command(name, argv, **kwargs)

    def verified(self, pins, app):
        self.pins, self.app = pins, app
        keys = BASIC | NEEDS.get(self.group, LIVE)
        try:
            status, bad = readiness(pins, keys, app)
            if status == 'ready' and shutil.disk_usage(self.dir).free <= 21 * 2**30:
                status, bad = 'insufficient-space', ['scratch']
            if status != 'ready':
                for test in sorted(mac.REQUIRED.get(self.group, {self.group})):
                    self.record(test, status, components=bad)
                return
            # Original event names, timeout/error paths, disk gates and assertions stay intact.
            super().execute()
            if readiness(pins, keys, app)[0] != 'ready':
                self.record('changed-input', 'failed')
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
            self.record('linux-input', 'failed', error=type(exc).__name__)


@contextmanager
def linux_pins(files, app):
    """Only bind independently checked Linux inputs during the serial run. Never edit regress.py."""
    original = mac.DAEMON, mac.OLD, mac.APP
    try:
        mac.DAEMON, mac.OLD, mac.APP = files['daemon'], files['before'], app
        yield
    finally:
        mac.DAEMON, mac.OLD, mac.APP = original


def outcome(groups, report, focus, pin):
    results = {g: mac.group_result(g, report.get(g)) for g in mac.GROUPS}
    if focus and results['wall'] == 'passed':
        results['wall'] = 'partial'
    focused = set(groups) != set(mac.GROUPS) or focus
    passed = [g for g in mac.GROUPS if results[g] == 'passed']
    code = mac.INCOMPLETE if focused or len(passed) != len(mac.GROUPS) else 0
    if 'failed' in results.values():
        code = 1
    return dict(scope='focused' if focused else 'full', groups=list(groups), only=[],
                wallFocus=focus, passedGroups=passed, exit=code,
                result={0: 'passed', 1: 'failed', mac.INCOMPLETE: 'incomplete'}[code],
                runner=FORMAT, commit=HEAD, manifestSHA256=pin, **{
                    '历史校验': {'history': results['history']},
                    '现行测试': {g: v for g, v in results.items() if g not in ('history', 'application')},
                    '同事原命令': {'application': results['application'],
                               'tests': {row['test']: row['result'] for row in report.get('application', [])}}})


def run(args):
    root = args.scratch
    if (not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir()
            or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077 or any(root.iterdir())):
        raise ValueError('use a private empty absolute scratch directory')
    fixed = approved(args.manifest, args.pin)
    job = Path(tempfile.mkdtemp(prefix='r8-linux-', dir=root))
    print('run', job.name, flush=True)
    report = {}
    with linux_pins(fixed['files'], args.app):
        for group in args.groups:
            trial = LinuxRun(group, job)
            trial.verified(fixed['files'], args.app)
            report[group] = trial.events
            (job/'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    if (fixed != approved(args.manifest, args.pin)
            or readiness(fixed['files'], ALL, args.app)[0] == 'failed'):
        raise ValueError('source or dependency changed, results invalid')
    focus = bool('wall' in args.groups and os.getenv('WALL_FOCUS'))
    result = outcome(args.groups, report, focus, args.pin)
    (job/'categories.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result['exit']


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument('--inventory', type=Path)
    mode.add_argument('--manifest', type=Path)
    cli.add_argument('--app', type=Path, default=mac.APP)
    cli.add_argument('--scratch', type=Path)
    cli.add_argument('--pin')
    cli.add_argument('--groups', nargs='+', choices=mac.GROUPS)
    args = cli.parse_args()
    os.umask(0o077)
    os.environ.update(GIT_OPTIONAL_LOCKS='0', GIT_NO_LAZY_FETCH='1', GIT_NO_REPLACE_OBJECTS='1')
    if args.inventory:
        if args.scratch or args.pin or args.groups:
            cli.error('inventory and acceptance are separate operations')
        record = inventory(args.app)
        with args.inventory.open('x', encoding='utf-8') as output:
            json.dump(record, output, indent=2, sort_keys=True)
            output.write('\n')
        print('inventory only, no tests. Missing:', sorted(k for k, v in record['files'].items() if v is None))
        return 0
    if not args.pin or not args.scratch:
        cli.error('independent --pin and --scratch required')
    args.groups = args.groups or mac.GROUPS
    if len(set(args.groups)) != len(args.groups):
        cli.error('duplicate group')
    return run(args)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        sys.exit('Linux inventory or verification failed: '+type(exc).__name__+' / check LINUX-VM.md')
