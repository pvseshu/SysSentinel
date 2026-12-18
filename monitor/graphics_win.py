"""Every graphics card of a Windows computer, whoever made it: name, load, memory and temperature.

Asks the graphics part of Windows directly, as Task Manager does. No library of a manufacturer is needed, and nothing is started.
"""
from __future__ import annotations

import ctypes as C
import struct
import time

_gdi = C.WinDLL("gdi32")
_REGISTRY, _SEGMENTS, _TYPE, _PERF = 8, 3, 15, 62       # kinds of questions about a card
_ADAPTER, _SEGMENT, _NODE = 0, 3, 5                     # kinds of statistics
SMALL = 512 << 20                                       # less memory of its own than this means that it borrows from the computer


class _Info(C.Structure):
    _fields_ = [("handle", C.c_uint32), ("luid", C.c_byte * 8), ("sources", C.c_uint32), ("precise", C.c_int32)]


class _Enum(C.Structure):
    _fields_ = [("count", C.c_uint32), ("infos", C.c_void_p)]


class _Query(C.Structure):
    _fields_ = [("handle", C.c_uint32), ("kind", C.c_uint32), ("data", C.c_void_p), ("size", C.c_uint32)]


class _Card:
    def __init__(self, handle, luid):
        self.handle, self.luid, self.name = handle, luid, ""
        self.own = self.shared = self.nodes = self.segments = 0
        self._last, self._at = {}, 0.0


def _ask(handle, kind, size, start=b""):
    buf = C.create_string_buffer(start, size)
    q = _Query(handle, kind, C.addressof(buf), size)
    return buf.raw if _gdi.D3DKMTQueryAdapterInfo(C.byref(q)) == 0 else None


def _statistics(luid, kind, number=0):
    """The answer block of D3DKMTQueryStatistics, or None."""
    buf = C.create_string_buffer(1024)
    struct.pack_into("<I8s", buf, 0, kind, luid)
    struct.pack_into("<I", buf, 800, number)
    return buf.raw[24:800] if _gdi.D3DKMTQueryStatistics(buf) == 0 else None


class Cards:
    """Keeps the cards open between two readings, because the load is a difference."""

    def __init__(self):
        self.cards = []
        ask = _Enum(0, None)
        if _gdi.D3DKMTEnumAdapters2(C.byref(ask)) or not ask.count:
            return
        infos = (_Info * ask.count)()
        ask.infos = C.addressof(infos)
        if _gdi.D3DKMTEnumAdapters2(C.byref(ask)):
            return
        seen = set()
        for info in infos[:ask.count]:
            card = _Card(info.handle, bytes(info.luid))
            flags = _ask(card.handle, _TYPE, 4)
            flags = struct.unpack("<I", flags)[0] if flags else 4
            text = _ask(card.handle, _REGISTRY, 2080)
            card.name = tidy(text[:520].decode("utf-16-le", "replace").split("\0")[0]) if text else ""
            sizes = _ask(card.handle, _SEGMENTS, 24)
            if sizes:
                card.own, _, card.shared = struct.unpack("<3Q", sizes)
            counts = _statistics(card.luid, _ADAPTER)
            if counts:
                card.segments, card.nodes = struct.unpack_from("<2I", counts)
            # 1: it can draw, 4: only a program that acts like a card
            if flags & 1 and not flags & 4 and card.name and card.luid not in seen:
                seen.add(card.luid)
                self.cards.append(card)
            else:
                self._close(card)
        self.cards.sort(key=lambda c: -c.own)

    @staticmethod
    def _close(card):
        _gdi.D3DKMTCloseAdapter(C.byref(C.c_uint32(card.handle)))

    def close(self):
        for card in self.cards:
            self._close(card)
        self.cards = []

    def read(self):
        """[{name, load, used, total, shared, temp}], the strongest card first."""
        return [self._read(card) for card in self.cards]

    def _read(self, card):
        now, load = time.perf_counter(), None
        for n in range(card.nodes):
            stat = _statistics(card.luid, _NODE, n)
            if stat:
                ran = struct.unpack_from("<q", stat)[0]
                if n in card._last:
                    load = max(load or 0.0, (ran - card._last[n]) / 1e7 / max(0.1, now - card._at) * 100)
                card._last[n] = ran
        card._at = now
        own = borrowed = 0
        for n in range(card.segments):
            stat = _statistics(card.luid, _SEGMENT, n)
            if stat:
                resident, outside = struct.unpack_from("<Q", stat, 16)[0], struct.unpack_from("<I", stat, 40)[0]
                own, borrowed = (own, borrowed + resident) if outside else (own + resident, borrowed)
        shared = card.own < SMALL
        perf = _ask(card.handle, _PERF, 64)
        temp = struct.unpack_from("<I", perf, 56)[0] / 10 if perf else 0
        return {"name": card.name, "load": None if load is None else min(100.0, max(0.0, load)), "used": borrowed + own if shared else own,
                "total": card.shared if shared else card.own, "shared": shared, "temp": temp if 5 < temp < 130 else None}


def tidy(name):
    for word in ("NVIDIA ", "(TM)", "(R)", "(tm)"):
        name = name.replace(word, "")
    return " ".join(name.split())
