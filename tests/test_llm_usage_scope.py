from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from unittest import mock

from server.modules import llm_usage_ledger
from server.modules.llm_usage_ledger import llm_usage_scope


def _run_scope(body, **options) -> bool:
    """Run body inside a usage scope and return the failed flag the scope recorded."""
    with mock.patch.object(llm_usage_ledger, "record_llm_usage") as record:
        try:
            with llm_usage_scope("job", system="s", user={}, provider="p", model="m", **options) as ledger:
                body(ledger)
        except RuntimeError:
            pass
    record.assert_called_once()
    return record.call_args.kwargs["failed"]


def _fail(ledger) -> None:
    raise RuntimeError("provider down")


class LlmUsageScopeFailedFlagTests(unittest.TestCase):
    def test_a_call_that_returns_is_recorded_as_not_failed(self) -> None:
        self.assertFalse(_run_scope(lambda ledger: None))

    def test_a_call_that_raises_is_recorded_as_failed(self) -> None:
        self.assertTrue(_run_scope(_fail))

    def test_a_call_made_inside_an_except_block_that_succeeds_is_not_failed(self) -> None:
        def retry_after_failure(ledger) -> None:
            try:
                raise RuntimeError("structured output unsupported")
            except RuntimeError:
                self.assertFalse(_run_scope(lambda inner: None))

        retry_after_failure(None)

    def test_track_failure_false_never_records_a_failure(self) -> None:
        self.assertFalse(_run_scope(_fail, track_failure=False))


if __name__ == "__main__":
    unittest.main()
