"""One pinned peer per field node. Read cache only, never send network traffic."""
import json
import re
import subprocess
import sys
from pathlib import Path

from ...round3.field.common import MiningPaused, check
from ...round5 import clock


def neighbor(peer):
    """A single numeric lookup. Multiple cache entries are ambiguous."""
    if sys.platform == 'linux':
        with Path('/proc/net/arp').open(encoding='ascii') as cache:
            rows = [row for row in map(str.split, cache)
                    if len(row) == 6 and row[0] == peer and int(row[2], 16) & 2]
        return rows[0][3].lower() if len(rows) == 1 else None
    if sys.platform == 'darwin':
        query = subprocess.run(['/usr/sbin/arp', '-n', peer], capture_output=True,
                               text=True, timeout=2, env={'LC_ALL': 'C'})
        matches = re.findall(r'\(' + re.escape(peer) + r'\) at ([\da-fA-F:]+) ', query.stdout)
        if query.returncode == 0 and len(matches) == 1:
            return ':'.join(part.lower().zfill(2) for part in matches[0].split(':'))
    return None


def verify(args, *, expected=None):
    from .permit import private_read

    _, peer = clock.hosts(args.pqlan, args.peer)
    path = getattr(args, 'devices', None) or args.record.parent/'devices.json'
    try:
        rows = json.loads(private_read(path))
    except (OSError, ValueError) as exc:
        raise ValueError('设备登记表缺失或无效，无法核对') from exc
    # There is exactly one -pqpeer. Never expand the allowlist from this file.
    check(type(rows) is list and len(rows) == 1, '设备缺登记、重复或多余登记')
    row = rows[0]
    check(type(row) is dict and set(row) == {'name', 'ip', 'mac'} and row['ip'] == peer
          and isinstance(row['name'], str) and re.fullmatch(r'[\w.-]{1,64}', row['name'])
          and isinstance(row['mac'], str) and re.fullmatch(r'(?:[\da-f]{2}:){5}[\da-f]{2}', row['mac'])
          and not int(row['mac'][:2], 16) & 1 and row['mac'] != '00:00:00:00:00:00',
          '请仅登记允许的对端、设备名称和线下核实的硬件地址')
    registered = dict(path=str(path), **row)
    check(expected is None or expected == registered, '设备登记变化，停止出块')
    try:
        actual = neighbor(peer)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise MiningPaused('无法核对对端设备，禁止开工') from exc
    if actual is None:
        raise MiningPaused('无法核对对端设备，禁止开工')
    check(row['mac'] == actual, '设备硬件地址不符，停止出块')
    return registered
