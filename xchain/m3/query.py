"""Read-only SDK transport. One JSON filter object on stdin, one array on stdout."""
import argparse
import json
import sys

from .sdk import Client


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database')
    args = parser.parse_args()
    raw = sys.stdin.buffer.read(4097)
    if len(raw) > 4096:
        raise ValueError('filters too large')
    filters = json.loads(raw)
    if (type(filters) is not dict or
            set(filters) - {'address', 'namespace', 'kind', 'ref'} or
            not all(type(v) is str for v in filters.values())):
        raise ValueError('invalid filters')
    with Client(None, args.database) as client:
        json.dump(client.history(**filters), sys.stdout, ensure_ascii=False, separators=(',', ':'))
        print()


if __name__ == '__main__':
    main()
