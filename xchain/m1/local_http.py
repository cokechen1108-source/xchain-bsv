"""Bounded, non-pipelined loopback RPC. Never replay a request after request() starts."""
import atexit
import base64
import errno
import hmac
import json
import queue
import select
import threading
import time
import weakref


def before_send(connect):
    deadline = time.monotonic() + 75
    for attempt in range(301):
        try:
            return connect()
        except OSError as exc:
            if (exc.errno != errno.EADDRNOTAVAIL or attempt == 300 or
                    time.monotonic() >= deadline):
                raise
            time.sleep(.25)


_live = weakref.WeakSet()


@atexit.register
def shutdown():
    for pool in list(_live):
        pool.close()


class Loopback:
    """Pin credentials for the process and the verified identity to each TCP session."""
    def __init__(self, factory, port, credentials, identity, short=10):
        self.factory, self.port, self.credentials = factory, port, credentials
        self.identity, self.short = identity, short
        self.lock = threading.Lock()
        self.pin = None
        self.closed = False
        self.slots = queue.LifoQueue(4)
        for _ in range(4):
            self.slots.put(None)
        _live.add(self)

    def close(self):
        with self.lock:
            self.closed = True
            self.pin = None
            # Active leases are closed on their way back, never by another thread.
            free = []
            while True:
                try:
                    free.append(self.slots.get_nowait())
                except queue.Empty:
                    break
            for client in free:
                if client:
                    client.close()
                self.slots.put(None)

    def _auth(self):
        try:
            value = self.credentials()
            with self.lock:
                if self.closed:
                    raise ConnectionError('本机连接已关闭')
                if self.pin is None:
                    self.pin = value
                if not value or not hmac.compare_digest(value, self.pin):
                    raise ValueError('节点凭据已变更，请重新启动本地工具')
            return 'Basic ' + base64.b64encode(value).decode('ascii')
        except Exception:
            if self.pin is not None:
                self.close()
            raise

    def exchange(self, body, timeout, *, decimal=float, allow_error=False):
        try:
            client = self.slots.get(timeout=timeout)
        except queue.Empty:
            exc = TimeoutError('本机连接繁忙，尚未发送')
            exc.sent = False
            raise exc from None
        sent = False

        def post(payload, wait, diagnostic=False):
            nonlocal sent
            headers = {'Content-Type':'application/json', 'Authorization':self._auth()}
            raw = json.dumps(payload, allow_nan=False)
            if client.sock is not None:
                client.sock.settimeout(wait)
            client.timeout = wait
            if not diagnostic:
                sent = True
            client.request('POST', '/', raw, headers)
            res = client.getresponse()
            if res.status != 200 and (diagnostic or not allow_error):
                raise ConnectionError('本机 RPC 调用失败，核对节点及同步状态')
            return json.loads(res.read(), parse_float=decimal)

        try:
            self._auth()
            if client is not None:
                # EOF or unsolicited bytes before writing a fresh request.
                if client.sock is None or select.select([client.sock], [], [], 0)[0]:
                    client.close()
                    client = None
            if client is None:
                client = self.factory('127.0.0.1', self.port, timeout=timeout)
                before_send(client.connect)
                # Never silently reconnect between identity checks and the operation.
                client.auto_open = False
            if self.identity:
                chain, genesis = self.identity
                for name, args, expected, reason in (
                        ('getblockchaininfo', [], chain, '节点与指定测试网不一致'),
                        ('getblockhash', [0], genesis, '本机创世指纹与独立预期不一致，停止')):
                    reply = post(dict(id=1,method=name,params=args), self.short, True)
                    result = reply.get('result')
                    if not args and isinstance(result, dict):
                        result = result.get('chain')
                    if reply.get('id') != 1 or reply.get('error') or result != expected:
                        raise ValueError(reason)
                    if client.sock is None:
                        raise ConnectionError('节点不支持持续连接，无法绑定网络身份')
            if body is not None:
                return post(body, timeout)
        except BaseException as exc:
            exc.sent = sent
            if client is not None:
                client.close()
                client = None
            raise
        finally:
            with self.lock:
                if self.closed and client is not None:
                    client.close()
                    client = None
                self.slots.put(client)

    def call(self, method, args, wait, **kwargs):
        reply = self.exchange(dict(id=1,method=method,params=args), wait, **kwargs)
        if reply.get('id') != 1 or reply.get('error') or 'result' not in reply:
            exc = ConnectionError('本机 RPC 返回异常')
            exc.sent = True
            raise exc
        return reply['result']

    def __del__(self):
        self.close()
