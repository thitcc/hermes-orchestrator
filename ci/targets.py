"""Resolve once before the parallel jobs. GitHub dereferences annotated tags."""

import json
import os
import re
import subprocess


def fetch(path):
    field = ".tag_name" if path == "releases/latest" else ".sha"
    return subprocess.check_output(
        ["gh", "api", f"repos/NousResearch/hermes-agent/{path}", "--jq", field],
        text=True,
    ).removesuffix("\n")


def resolve(get, upstream=False):
    tag = get("releases/latest")
    if not re.fullmatch(r"v?[0-9]+(?:\.[0-9]+){2}", tag):
        raise ValueError("unexpected stable release tag")
    targets = {}
    for ref in [tag, "main"] if upstream else [tag]:
        sha = get("commits/" + ref)
        if not re.fullmatch("[a-f0-9]{40}", sha):
            raise ValueError("expected a full commit SHA")
        targets.setdefault(sha, {"name": ref, "sha": sha})
    return list(targets.values())


if __name__ == "__main__":
    revisions = resolve(fetch, os.getenv("CHECK_UPSTREAM") == "true")
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("targets=" + json.dumps(revisions), file=out)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        for rev in revisions:
            print(f"- Hermes {rev['name']}: `{rev['sha']}`", file=summary)
