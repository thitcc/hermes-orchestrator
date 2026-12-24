import unittest

from targets import resolve


class Resolution(unittest.TestCase):
    def test_one_commit_for_all_suites(self):
        stable = "a" * 40
        upstream = "b" * 40
        responses = {
            "releases/latest": "v9.10.2",
            "commits/v9.10.2": stable,
            "commits/main": upstream,
        }
        self.assertEqual(resolve(responses.get), [{"name": "v9.10.2", "sha": stable}])
        self.assertEqual(
            [r["sha"] for r in resolve(responses.get, True)], [stable, upstream]
        )
        responses["commits/main"] = stable
        self.assertEqual(len(resolve(responses.get, True)), 1)

    def test_bad_refs_cannot_reach_the_matrix(self):
        for value in ("main", "v1.2.3\n", "v1.2.3; touch file", "v1.2.3"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                resolve(
                    lambda path, value=value: (
                        value if path == "releases/latest" else "not-a-sha"
                    )
                )
