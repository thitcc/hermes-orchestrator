"""A green command is not enough if a host suite was skipped or not collected."""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def backend(xml):
    report = ET.fromstring(xml)
    cases = report.findall(".//testcase")
    names = {x.get("name") for x in cases}
    required = {
        "test_plugin_rpc",
        "test_one_summary_across_four_surfaces",
        "test_fresh_review_per_admission",
        "test_unreadable_limits_refuse_new_work",
        "test_limit_outage_keeps_admitted_queue",
        "test_write_fence_and_explicit_history",
        "test_upgrade_rollback_and_uncertain_writer",
        "test_concurrent_retries_have_one_owner",
        "test_mixed_outcomes_share_one_summary",
        "test_opt_in_keeps_only_aggregates_and_preserves_receipts",
        "test_off_keeps_control_but_not_result_access",
        "test_shortened_output_distinguishes_adapter_from_executor",
        "test_supervisor_lock_consumes_wait_window",
        "test_native_worker",
        "test_batch_wait_rejoin",
        "test_route_commands",
        "test_wait_yields_before_either_host_deadline",
        "test_conflicting_host_workspace",
        "test_only_confirmed_review_targets_allow_warnings",
    }
    if required - names or any(
        report.find(f".//{tag}") is not None for tag in ("skipped", "failure", "error")
    ):
        raise ValueError(f"missing contracts {required - names} or non-passing tests")
    print(f"{len(cases)} backend checks passed")


def chromium(report):
    missing = {
        (file, profile)
        for file in ("control.spec.cjs", "native.spec.cjs", "activity.spec.cjs")
        for profile in ("desktop", "mobile")
    }
    stack = list(report["suites"])
    while stack:
        suite = stack.pop()
        stack.extend(suite.get("suites", []))
        for spec in suite["specs"]:
            for case in spec["tests"]:
                key = (Path(suite["file"]).name, case["projectName"])
                if case["status"] != "expected" or [
                    r["status"] for r in case["results"]
                ] != ["passed"]:
                    raise ValueError(f"non-passing or retried test: {key}")
                missing.discard(key)
    if missing:
        raise ValueError(f"missing Chromium suites: {missing}")


if __name__ == "__main__":
    report = Path(sys.argv[1]).read_text()
    if sys.argv[1].endswith(".xml"):
        backend(report)
    else:
        chromium(json.loads(report))
