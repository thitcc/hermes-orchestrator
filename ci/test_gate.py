import unittest

from gate import backend, chromium


class Coverage(unittest.TestCase):
    def test_no_partial_backend(self):
        with self.assertRaises(ValueError):
            backend(
                '<testsuites><testsuite><testcase classname="tests.test_routes"/></testsuite></testsuites>'
            )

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
