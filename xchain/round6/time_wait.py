"""Wait after completing the proof or identity record, before handing it over."""
import time

from ..round5.clock import LIMIT, NS

# Conservative even at the maximum permitted measurement error. This does
# not change the separate zero-tolerance rules in the node or field checks.
WAIT_NS = 2 * LIMIT


def wait():
    start = time.monotonic_ns()
    while True:
        elapsed = time.monotonic_ns() - start
        if elapsed >= WAIT_NS:
            return elapsed
        time.sleep((WAIT_NS-elapsed)/NS)


def completed():
    print(f'已自然等待 {wait()/NS:.6f} 秒。请两人确认对时记录有效，再交接原件。')


if __name__=='__main__':
    completed()
