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

    def test_invalid_release_tags_even_with_a_valid_sha(self):
        for tag in ("main", "v1.2.3\n", "v1.2.3; touch file"):
            responses = {"releases/latest": tag, f"commits/{tag}": "a" * 40}
            with (
                self.subTest(tag=tag),
                self.assertRaisesRegex(ValueError, "release tag"),
            ):
                resolve(responses.__getitem__)

    def test_invalid_sha_for_a_valid_tag(self):
        responses = {"releases/latest": "v1.2.3", "commits/v1.2.3": "not-a-sha"}
        with self.assertRaisesRegex(ValueError, "commit SHA"):
            resolve(responses.__getitem__)
