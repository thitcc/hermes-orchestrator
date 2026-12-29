import unittest

from gate import CHROMIUM_CONTRACTS, backend, chromium


class Coverage(unittest.TestCase):
    def test_no_partial_backend(self):
        with self.assertRaises(ValueError):
            backend(
                '<testsuites><testsuite><testcase classname="tests.test_routes"/></testsuite></testsuites>'
            )

    def test_old_backend_is_not_sufficient(self):
        names = (
            "test_plugin_rpc",
            "test_native_worker",
            "test_batch_wait_rejoin",
            "test_route_commands",
            "test_wait_yields_before_either_host_deadline",
            "test_conflicting_host_workspace",
            "test_only_confirmed_review_targets_allow_warnings",
        )
        xml = (
            "<testsuite>"
            + "".join(f'<testcase name="{name}"/>' for name in names)
            + "</testsuite>"
        )
        with self.assertRaises(ValueError):
            backend(xml)

    def chromium_suites(self):
        def spec(title):
            return {
                "title": title,
                "tests": [
                    {
                        "projectName": profile,
                        "status": "expected",
                        "results": [{"status": "passed"}],
                    }
                    for profile in ("desktop", "mobile")
                ],
            }

        return [
            {"file": file, "specs": [spec(t) for t in titles] + [spec("extra")]}
            for file, titles in CHROMIUM_CONTRACTS.items()
        ]

    def test_require_each_contract_in_both_profiles(self):
        suites = self.chromium_suites()
        chromium({"suites": suites})
        with self.assertRaises(ValueError):
            chromium({"suites": suites[:-1]})
        for suite in suites:
            for spec in suite["specs"][:-1]:
                for case in list(spec["tests"]):
                    spec["tests"].remove(case)
                    with (
                        self.subTest(title=spec["title"], profile=case["projectName"]),
                        self.assertRaises(ValueError),
                    ):
                        chromium({"suites": suites})
                    spec["tests"].append(case)

    def test_reject_non_passing_or_retried_extra_tests(self):
        suites = self.chromium_suites()
        case = suites[0]["specs"][-1]["tests"][0]
        for status in ("skipped", "flaky"):
            case["status"] = status
            with self.assertRaises(ValueError):
                chromium({"suites": suites})
        case["status"] = "expected"
        case["results"].append({"status": "passed"})
        with self.assertRaises(ValueError):
            chromium({"suites": suites})
