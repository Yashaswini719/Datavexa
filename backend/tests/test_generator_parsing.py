"""Task 7.2 — SQL generator response parsing (spec-required file name).

All coverage is in test_sql_generator.py.  This file imports and re-exposes
those tests under the name the spec references so pytest -q shows the correct
module name without duplicating any test logic.
"""
from tests.test_sql_generator import (  # noqa: F401 — re-export for pytest discovery
    test_generates_october_sales_sql,
    test_generates_count_sql,
    test_clarification_propagates,
    test_malformed_json_raises,
    test_missing_clarification_field_raises,
    test_clarification_false_but_no_sql_raises,
    test_tolerates_markdown_fence,
    test_tolerates_surrounding_prose,
)
