## Milestone 1: Duplicate WebSocket Connection Fix & Annotated Logs

### Summary
Verified OBS WebSocket v5 communication (`protocol.py`, `client.py`), resolved a duplicate-connection bug, and added annotated logs tested against **OBS Studio 33.0.3 (`obs-websocket 5.7.6`)** and the mock server.

---

### Bug Fix: Duplicate WebSocket Connection
* **Cause:** `cli._client()` called `.connect()` before `with _client(...) as obs:` triggered `__enter__() -> self.connect()`, opening two sockets and duplicating incoming `op: 5` events.
* **Fix (`cli.py`):** Removed `.connect()` from `_client()`.
* **Fix (`client.py`):** Made `connect()` idempotent, added handshake error cleanup, and made `close()` atomic via `_cm.__exit__()`.

---

### Annotated Logs
* **`AUTH_PASS.log`** — Valid handshake (`op: 0` → `1` → `2`), `GetVersion` & `GetSceneList` (`op: 6` ↔ `7`), `Close 1000`.
* **`AUTH_FAIL.log`** — Invalid password rejection (`Close Code 4009`) and clean teardown.
* **`OBS_RUN.log`** — Full OBS Studio session (scene/input setup, recording, single-stream `InputVolumeMeters`, `code 702` error recovery).
* **`MOCK_RUN.log`** — Automated scene-switch cycle and screenshot polling (`op: 5`, `6`, `7`).



