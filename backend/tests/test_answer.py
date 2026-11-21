"""Task 7.4 — answer formatting (spec-required file name).

All coverage is in test_answer_generator.py.  Re-exported here so pytest
discovers tests under the spec-required module name.
"""
from tests.test_answer_generator import (  # noqa: F401
    test_answer_uses_actual_rows,
    test_answer_empty_result_case,
    test_answer_null_aggregate_case,
    test_answer_genuine_zero_case,
    test_answer_multiple_currencies_separate,
    test_answer_notes_truncation_without_claiming_completeness,
    test_empty_model_response_rejected,
)
