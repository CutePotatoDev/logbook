"""WSJT-X (and JTDX, MSHV) network messages: QSOs logged there are logged here too.

WSJT-X sends UDP datagrams to the "UDP Server" set in its Settings → Reporting (default 127.0.0.1:2237).
Pointed at this computer, every QSO saved in WSJT-X's "Log QSO" window arrives as a "Logged ADIF" message
and is added to the logbook in use. Heartbeat and Status messages show that WSJT-X is connected and its
frequency and mode. Nothing is sent back. Off until switched on in Settings → Online.

Message format: Qt QDataStream, big-endian: magic 0xADBCCBDA, schema, type, then the fields of that type;
strings and byte arrays are a 32-bit length (0xFFFFFFFF = null) followed by UTF-8 bytes.
"""
import asyncio
import struct
import time
from typing import Callable

from . import db

MAGIC = 0xADBCCBDA
HEARTBEAT, STATUS, QSO_LOGGED, CLOSE, LOGGED_ADIF = 0, 1, 5, 6, 12
DEFAULT = {"enabled": False, "port": 2237}
KEY = "wsjtx"

state: dict = {"listening": False, "port": None, "error": None, "client": None, "version": None, "seen": 0.0,
               "dial": None, "mode": None, "dx": None, "logged": 0, "last": None}
on_adif: Callable[[str], dict] | None = None        # set by main: logs the ADIF text, returns the QSO or raises
_transport = None


# ---------- reading the messages ----------
class _Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def _take(self, fmt: str):
        v = struct.unpack_from(fmt, self.data, self.pos)[0]
        self.pos += struct.calcsize(fmt)
        return v

    def u32(self) -> int:
        return self._take(">I")

    def u64(self) -> int:
        return self._take(">Q")

    def utf8(self) -> str | None:
        n = self.u32()
        if n == 0xFFFFFFFF:
            return None
        v = self.data[self.pos:self.pos + n]
        self.pos += n
        return v.decode("utf-8", "replace")


def parse(data: bytes) -> dict | None:
    """A datagram -> {type, id, ...fields we use}; None if it is not a WSJT-X message."""
    try:
        r = _Reader(data)
        if r.u32() != MAGIC:
            return None
        r.u32()                                             # schema
        msg = {"type": r.u32(), "id": r.utf8()}
        if msg["type"] == HEARTBEAT:
            r.u32()                                         # max schema
            msg["version"] = r.utf8()
        elif msg["type"] == STATUS:
            msg["dial"], msg["mode"], msg["dx"] = r.u64(), r.utf8(), r.utf8()
        elif msg["type"] == LOGGED_ADIF:
            msg["adif"] = r.utf8()
        return msg
    except (struct.error, IndexError):
        return None


# ---------- what the messages do ----------
def handle(data: bytes) -> None:
    msg = parse(data)
    if not msg:
        return
    state["seen"] = time.time()
    state["client"] = msg["id"]
    if msg["type"] == HEARTBEAT:
        state["version"] = msg.get("version")
    if msg["type"] == STATUS:
        state.update(dial=round(msg["dial"] / 1e6, 6) if msg["dial"] else None, mode=msg["mode"], dx=msg["dx"])
    elif msg["type"] == CLOSE:
        state["seen"] = 0.0
    elif msg["type"] == LOGGED_ADIF and msg.get("adif") and on_adif:
        try:
            q = on_adif(msg["adif"])
            state["logged"] += 1
            state["last"] = {k: q.get(k) for k in ("call", "band", "mode", "qso_date", "time_on", "logbook")}
            state["error"] = None
        except ValueError as err:                           # a dupe or a QSO the log cannot take
            state["error"] = str(err)


class _Protocol(asyncio.DatagramProtocol):
    def datagram_received(self, data, addr):
        asyncio.get_running_loop().run_in_executor(None, handle, data)


# ---------- settings and the listener ----------
def config() -> dict:
    stored = db.get_setting(KEY, {}) or {}
    return {k: stored.get(k, v) for k, v in DEFAULT.items()}


def view() -> dict:
    connected = time.time() - state["seen"] < 40            # WSJT-X sends a heartbeat every 15 s
    return {"config": config(), "status": {**state, "connected": connected}}


async def stop() -> None:
    global _transport
    if _transport:
        _transport.close()
        _transport = None
    state.update(listening=False, port=None)


async def start() -> None:
    """(Re)start listening as the settings say; a port that cannot be opened is shown as the error."""
    global _transport
    await stop()
    cfg = config()
    if not cfg["enabled"]:
        state["error"] = None
        return
    try:
        _transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            _Protocol, local_addr=("0.0.0.0", cfg["port"]))
        state.update(listening=True, port=cfg["port"], error=None)
    except OSError as err:
        state.update(error=f"UDP port {cfg['port']} cannot be opened ({err.strerror or err}): "
                           "another program uses it, choose another port")
