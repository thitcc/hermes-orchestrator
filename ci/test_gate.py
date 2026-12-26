import unittest

from gate import backend, chromium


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

    def test_require_both_compositor_profiles(self):
        suites = [
            {
                "file": f,
                "specs": [
                    {
                        "tests": [
                            {
                                "projectName": profile,
                                "status": "expected",
                                "results": [{"status": "passed"}],
                            }
                            for profile in ("desktop", "mobile")
                        ]
                    }
                ],
            }
            for f in ("control.spec.cjs", "native.spec.cjs", "activity.spec.cjs")
        ]
        chromium({"suites": suites})
        with self.assertRaises(ValueError):
            chromium({"suites": suites[:2]})
        case = suites[-1]["specs"][0]["tests"][-1]
        for status in ("skipped", "flaky"):
            case["status"] = status
            with self.assertRaises(ValueError):
                chromium({"suites": suites})
        with self.assertRaises(ValueError):
            chromium({"suites": suites[:1]})
