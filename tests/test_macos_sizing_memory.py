"""Free memory for oMLX sizing on macOS: file-cache correction, no over-estimate, sysctl failures."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from server import app as _app  # noqa: F401
from server.modules import macos_memory, memory_metrics, resource_coordinator

GIB = 1024 ** 3
PAGE = 16384


def _pages(free: float, speculative: float, purgeable: float, external: float, level: int | None) -> dict:
    gib = {"vm.page_free_count": free, "vm.page_speculative_count": speculative,
           "vm.page_purgeable_count": purgeable, "vm.page_pageable_external_count": external}
    values = {name: int(size * GIB) // PAGE for name, size in gib.items()}
    return {**values, "vm.pagesize": PAGE, "kern.memorystatus_level": level}


class SizingAvailableTests(unittest.TestCase):
    def _available(self, total: int, psutil_available: int, sysctls: dict) -> int | None:
        with patch.object(macos_memory, "_sysctl", side_effect=sysctls.get):
            return macos_memory.sizing_available(total, psutil_available)

    def test_file_cache_raises_psutil_up_to_the_kernel_share(self) -> None:
        sysctls = _pages(10, 1, 1, 50, 66)  # 61 GiB droppable (speculative is inside the file cache), kernel share 84.48 GiB
        self.assertEqual(self._available(128 * GIB, 47 * GIB, sysctls), 61 * GIB)
        capped = _pages(10, 1, 1, 90, 66)
        self.assertEqual(self._available(128 * GIB, 47 * GIB, capped), 128 * GIB * 66 // 100)

    def test_active_anonymous_memory_is_not_counted_on_a_16_gb_mac(self) -> None:
        # Browser and other apps hold 10 GiB active anonymous memory; the kernel level still counts it (70%).
        sysctls = _pages(0.5, 0.25, 0.25, 1.0, 70)
        self.assertEqual(self._available(16 * GIB, 3 * GIB, sysctls), 3 * GIB)

    def test_resident_tts_and_another_llm_server_are_not_counted_on_a_48_gb_mac(self) -> None:
        # A resident TTS worker (6 GiB) and another oMLX (19 GiB) are active anonymous; 4 GiB of file cache is not.
        sysctls = _pages(6, 1, 1, 4, 85)
        self.assertEqual(self._available(48 * GIB, 10 * GIB, sysctls), 11 * GIB)
        self.assertLess(self._available(48 * GIB, 10 * GIB, sysctls), 48 * GIB * 85 // 100)

    def test_never_below_psutil(self) -> None:
        self.assertEqual(self._available(32 * GIB, 20 * GIB, _pages(5, 0, 0, 5, 40)), 20 * GIB)

    def test_missing_or_out_of_range_sysctls_keep_psutil(self) -> None:
        missing_page = {**_pages(10, 1, 1, 50, 66), "vm.page_pageable_external_count": None}
        for sysctls in (missing_page, _pages(10, 1, 1, 50, None), _pages(10, 1, 1, 50, 150),
                        {**_pages(10, 1, 1, 50, 66), "vm.pagesize": None}):
            with self.subTest(sysctls=sysctls):
                self.assertEqual(self._available(128 * GIB, 47 * GIB, sysctls), 47 * GIB)
        self.assertIsNone(self._available(128 * GIB, None, _pages(10, 1, 1, 50, 66)))

    @unittest.skipUnless(sys.platform == "darwin", "real sysctl only on macOS")
    def test_real_sysctl_reads_and_an_unknown_name_is_none(self) -> None:
        level = macos_memory.kernel_free_percent()
        self.assertTrue(level is None or 0 <= level <= 100)
        self.assertGreater(macos_memory.reclaimable_page_bytes() or 0, 0)
        self.assertIsNone(macos_memory._sysctl("vm.scena_no_such_counter"))


class SplitConsumersTests(unittest.TestCase):
    def test_sizing_memory_applies_the_correction_and_physical_memory_does_not(self) -> None:
        with (
            patch.object(memory_metrics, "_physical_memory", return_value=(128 * GIB, 47 * GIB)),
            patch.object(macos_memory, "_sysctl", side_effect=_pages(10, 1, 1, 50, 66).get),
        ):
            self.assertEqual(memory_metrics.sizing_memory(), (128 * GIB, 61 * GIB))
            self.assertEqual(memory_metrics.physical_memory(), (128 * GIB, 47 * GIB))

    def test_tts_co_residency_stays_on_psutil(self) -> None:
        selected = {"provider": "scena-local", "localMetadata": {"diskBytes": 30 * GIB}, "settings": {}}
        with (
            patch("server.modules.llm_registry.resolve_default_llm", return_value=selected),
            patch.object(memory_metrics, "_physical_memory", return_value=(128 * GIB, 47 * GIB)),
            patch.object(macos_memory, "_sysctl", side_effect=AssertionError("co-residency must not use sysctl")),
            patch.object(resource_coordinator, "current_hot_cache_bytes", return_value=0),
        ):
            self.assertFalse(resource_coordinator._can_retain_tts_for_builtin_llm())

    def test_the_memory_meter_keeps_psutil_availability(self) -> None:
        with (
            patch.object(memory_metrics, "_TOTAL_MEMORY", 1000),
            patch.object(memory_metrics.psutil, "virtual_memory", return_value=SimpleNamespace(available=400)),
            patch.object(macos_memory, "_sysctl", side_effect=AssertionError("meter uses psutil")),
        ):
            self.assertEqual(memory_metrics._physical_memory(), (1000, 400))


if __name__ == "__main__":
    unittest.main()
