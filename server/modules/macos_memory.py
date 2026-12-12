"""macOS page counts for sizing local LLM memory: file cache the kernel can drop at once, capped by its free share."""
from __future__ import annotations

import ctypes
import ctypes.util
import sys
from functools import cache

# Speculative pages are file-backed and already inside vm.page_pageable_external_count: not added again.
RECLAIMABLE_PAGES = ("vm.page_free_count", "vm.page_purgeable_count", "vm.page_pageable_external_count")


@cache
def _libc() -> ctypes.CDLL | None:
    if sys.platform != "darwin":
        return None
    try:
        return ctypes.CDLL(ctypes.util.find_library("c"))
    except OSError:
        return None


def _sysctl(name: str) -> int | None:
    """An unsigned integer sysctl (4 or 8 bytes); None when it is missing or unreadable."""
    libc = _libc()
    if libc is None:
        return None
    value, size = ctypes.c_uint64(0), ctypes.c_size_t(8)
    try:
        status = libc.sysctlbyname(name.encode(), ctypes.byref(value), ctypes.byref(size), None, ctypes.c_size_t(0))
    except (AttributeError, TypeError, ctypes.ArgumentError):
        return None
    if status != 0 or size.value not in (4, 8):
        return None
    return value.value & 0xFFFFFFFF if size.value == 4 else value.value


def kernel_free_percent() -> int | None:
    """`kern.memorystatus_level` (0-100). It also counts other processes' active memory, so it is only a cap."""
    level = _sysctl("kern.memorystatus_level")
    return level if level is not None and 0 <= level <= 100 else None


def reclaimable_page_bytes() -> int | None:
    """Free and purgeable pages plus file-backed pageable pages (file cache), in bytes."""
    page = _sysctl("vm.pagesize")
    counts = [_sysctl(name) for name in RECLAIMABLE_PAGES]
    if not page or any(count is None for count in counts):
        return None
    return sum(count or 0 for count in counts) * page


def sizing_available(total: int | None, available: int | None) -> int | None:
    """psutil's `available` raised by file cache the kernel can drop, never above the kernel's free share.

    psutil (free + inactive) leaves out file cache in the active queue, such as model weights just read. Active
    anonymous memory (other apps, another LLM server, a resident TTS worker) is never counted. Without the
    page counts or the kernel level, psutil's figure is used unchanged.
    """
    if total is None or available is None:
        return available
    reclaimable, level = reclaimable_page_bytes(), kernel_free_percent()
    if reclaimable is None or level is None:
        return available
    return max(available, min(reclaimable, total * level // 100))
