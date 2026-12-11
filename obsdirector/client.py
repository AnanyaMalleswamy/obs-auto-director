
"""A small synchronous obs-websocket v5 client.

Written from scratch (instead of using obsws-python) so students can read the
whole protocol in ~120 lines: Hello -> Identify(auth) -> Identified, then
Request/RequestResponse matched by requestId, and Events pushed by the server.
"""
from __future__ import annotations

import logging
import queue
import threading
import uuid
from typing import Any, Callable

from websockets.sync.client import connect

from .protocol import RPC_VERSION, Op, Status, auth_string, msg, parse

log = logging.getLogger("obsdirector.client")


class OBSError(RuntimeError):
    def __init__(self, request_type: str, code: int, comment: str | None):
        super().__init__(f"{request_type} failed: code {code}{': ' + comment if comment else ''}")
        self.request_type, self.code, self.comment = request_type, code, comment


class OBSClient:
    """Connect, identify, send requests, receive events.

    Events are delivered on a background thread to callbacks registered with
    `on(event_type, fn)`; use `on('*', fn)` for all events.
    """

    def __init__(self, url: str = "ws://127.0.0.1:4455", password: str = "",
                 subscriptions: int = 0x7FF, timeout: float = 10.0):
        self.url, self.password, self.subscriptions, self.timeout = url, password, subscriptions, timeout
        self._cm = None
        self._ws = None
        self._pending: dict[str, queue.Queue] = {}
        self._handlers: dict[str, list[Callable[[dict], None]]] = {}
        self._send_lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self.hello: dict[str, Any] = {}
        self.closed = threading.Event()

    # -- connection -------------------------------------------------------
    def connect(self) -> "OBSClient":
        if self._ws is not None and not self.closed.is_set():
            return self

        self.closed.clear()

        # enter the context manager explicitly: works on websockets 13..17+
        self._cm = connect(self.url, open_timeout=self.timeout, max_size=64 * 1024 * 1024)
        self._ws = self._cm.__enter__()

        try:
            op, d = parse(self._ws.recv(timeout=self.timeout))
            if op != Op.HELLO:
                raise RuntimeError(f"expected Hello, got op {op}")
        except Exception:
            self.close()
            raise

        self.hello = d
        ident: dict[str, Any] = {"rpcVersion": RPC_VERSION, "eventSubscriptions": self.subscriptions}
        if "authentication" in d:
            if not self.password:
                raise RuntimeError("OBS requires a password (Tools > WebSocket Server Settings); pass --password")
            a = d["authentication"]
            ident["authentication"] = auth_string(self.password, a["salt"], a["challenge"])
        self._ws.send(msg(Op.IDENTIFY, ident))
        try:
            op, d = parse(self._ws.recv(timeout=self.timeout))
        except Exception as e:  # server closes the socket with code 4009 on bad auth
            raise RuntimeError(f"identify failed (wrong password?): {e}") from e
        if op != Op.IDENTIFIED:
            raise RuntimeError(f"expected Identified, got op {op}")
        log.info("connected to %s (obs-websocket %s, rpc %s)", self.url,
                 self.hello.get("obsWebSocketVersion"), d.get("negotiatedRpcVersion"))
        self._reader = threading.Thread(target=self._read_loop, name="obs-reader", daemon=True)
        self._reader.start()
        return self

    def close(self) -> None:
        self.closed.set()
        cm, ws = self._cm, self._ws
        self._cm = None
        self._ws = None
        if cm is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass
        elif ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def __enter__(self) -> "OBSClient":
        return self.connect()

    def __exit__(self, *exc) -> None:
        self.close()

    def _read_loop(self) -> None:
        try:
            for raw in self._ws:
                op, d = parse(raw)
                if op == Op.REQUEST_RESPONSE:
                    q = self._pending.pop(d.get("requestId", ""), None)
                    if q:
                        q.put(d)
                elif op == Op.EVENT:
                    et = d.get("eventType", "")
                    for fn in self._handlers.get(et, []) + self._handlers.get("*", []):
                        try:
                            fn(d)
                        except Exception:  # never kill the reader because of a handler bug
                            log.exception("event handler for %s failed", et)
        except Exception as e:
            log.debug("reader stopped: %s", e)
        finally:
            self.closed.set()
            for q in list(self._pending.values()):
                q.put({"requestStatus": {"result": False, "code": -1, "comment": "connection closed"}})

    # -- API ----------------------------------------------------------------
    def on(self, event_type: str, fn: Callable[[dict], None]) -> None:
        self._handlers.setdefault(event_type, []).append(fn)

    def request(self, request_type: str, data: dict[str, Any] | None = None,
                check: bool = True) -> dict[str, Any]:
        """Send a request and wait for its response. Returns responseData."""
        rid = uuid.uuid4().hex
        q: queue.Queue = queue.Queue(maxsize=1)
        self._pending[rid] = q
        body: dict[str, Any] = {"requestType": request_type, "requestId": rid}
        if data:
            body["requestData"] = data
        with self._send_lock:
            self._ws.send(msg(Op.REQUEST, body))
        try:
            d = q.get(timeout=self.timeout)
        except queue.Empty:
            self._pending.pop(rid, None)
            raise TimeoutError(f"{request_type}: no response in {self.timeout}s")
        st = d.get("requestStatus", {})
        if check and not st.get("result"):
            raise OBSError(request_type, st.get("code", -1), st.get("comment"))
        return d.get("responseData") or {}

    def try_request(self, request_type: str, data: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Like request() but returns None instead of raising on a failed status."""
        try:
            return self.request(request_type, data)
        except OBSError as e:
            log.debug("%s", e)
            return None

    def has_scene(self, name: str) -> bool:
        return any(s["sceneName"] == name for s in self.request("GetSceneList").get("scenes", []))

    def has_input(self, name: str) -> bool:
        return any(i["inputName"] == name for i in self.request("GetInputList").get("inputs", []))


def is_already_exists(e: Exception) -> bool:
    return isinstance(e, OBSError) and e.code == Status.RESOURCE_ALREADY_EXISTS
