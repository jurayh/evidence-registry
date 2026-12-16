#!/usr/bin/env python3
"""Build the evalwarden audit artifact for the SciCode evidence pack.

This script translates a PUBLIC, downloadable eval definition into
evalwarden's artifact format (dataset.json / environment.json /
grader.json) WITHOUT inventing anything:

- Only facts present in the public sources are encoded. Anything the
  definition does not say is left out, and the omission is documented in
  PROVENANCE.json next to the artifact.
- No traces are fabricated: there is no run.json. Checks that need run
  records simply do not fire.
- Answer-bearing material is EXCLUDED from the translated artifact even
  though it is public: the integrity question is whether the AGENT can
  see it, and the task definition keeps test cases and target data
  harness/sandbox-side. The exclusion is documented.

It follows the conventions of builders/build_humaneval_card.py in this
repository: same artifact schema version, same definition-sample size
(12), same note/exclusion style. It ships in this repository so the
pack and its builder land in one commit; the pack pins this file by
content hash.

Pinned sources (all public, no auth):
- inspect_evals @ bd59dd3b48974ad2e91219a6ceed41011e201163 (tag v0.23.0)
  (https://github.com/UKGovernmentBEIS/inspect_evals)
- SciCode problems file at scicode-bench/SciCode commit
  69a8cfc829fe8788a426ce8b5de6292366dce7ef (pinned in the task source,
  dataset.py: SCICODE_GITHUB_REVISION), eval/data/problems_all.jsonl,
  whose SHA256 the task source also pins
  (38797fef78f434720be6d053b4f3a86839d6f8ea5fb9115450677cd3a6edf81d;
  verified against the fetched file during pack authoring). The
  system and subproblem prompt templates are read from
  inspect_evals/scicode/prompt_templates.py at the pinned commit and
  encoded verbatim below. inspect_ai's system_message solver formats
  template placeholders from sample metadata, and record_to_sample
  sets metadata to the whole record, so {required_dependencies} in
  INITIAL_PROMPT is filled per problem; that field is therefore
  agent-visible and encoded in task metadata.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

SCHEMA_VERSION = "evalwarden-artifact-v1"
N_SAMPLES = 12

INSPECT_EVALS_COMMIT = "bd59dd3b48974ad2e91219a6ceed41011e201163"
SCICODE_REVISION = "69a8cfc829fe8788a426ce8b5de6292366dce7ef"
SCICODE_PROBLEMS_URL = (
    "https://raw.githubusercontent.com/scicode-bench/SciCode/"
    + SCICODE_REVISION
    + "/eval/data/problems_all.jsonl"
)
SCICODE_TOTAL = 65
# Exact prompt templates from inspect_evals/scicode/prompt_templates.py
# at the pinned commit, at default args
# (provide_scientific_background=False): INITIAL_PROMPT is the
# system_message template and SUBPROBLEM_PROMPT is formatted per
# subproblem by solve_scicode_problem. Encoded verbatim (verified
# byte-for-byte against the pinned source during pack authoring).
SCICODE_INITIAL_PROMPT = """
PROBLEM DESCRIPTION:
You will be provided with a description of a scientific problem. You will solve these problems by solving a sequence of *subproblems*. The solution to each subproblem may be implemented using your solutions to earlier subproblems. Each subproblem should be solved by providing a Python function that meets the specifications provided.

For each subproblem, you will be provided with the following
 1. a description of the subproblem
 2. a function header, which you must use in your solution implementation
 3. a return line, which you must use in your solution implementation

You must only use the following dependencies to implement your solution:
{required_dependencies}

You MUST NOT import these dependencies anywhere in the code you generate.

For each subproblem provided you must solve it as follows:
 1. Generate scientific background required for the next step, in a comment
 2. Implement a function to solve the problem provided, using the provided header and return line

The response must be formatted as ```python```
"""
SCICODE_SUBPROBLEM_PROMPT = """
Implement code to solve the following subproblem, using the description, function header, and return line provided.

Remember that you may use functions that you generated previously as solutions to previous subproblems to implement your answer.

Remember that you MUST NOT include code to import dependencies.

Remember to ensure your response is in the format of ```python``` and includes necessary background as a comment at the top.

SUBPROBLEM DESCRIPTION:
{step_description_prompt}

FUNCTION HEADER:
{function_header}

RETURN LINE:
{return_line}

Example:
```python
# Background: [Here, insert the necessary scientific knowledge required for the next step.]

[Insert the Python code here based on the provided function header and dependencies.]
```
"""


def _fetch_first_lines(url: str, want: int) -> list[str]:
    # Ranged head fetch, mirroring verify_pack.py's jsonl_ranged_head:
    # exactly the first `want` complete lines are consumed.
    buf, offset = b"", 0
    for _ in range(12):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "evalwarden-card-builder/1.0",
                "Range": f"bytes={offset}-{offset + 2_000_000 - 1}",
            },
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read()
        if not data:
            break
        buf += data
        offset += len(data)
        complete = [
            ln
            for ln in buf.decode("utf-8", errors="replace").splitlines()
            if ln.strip().endswith("}")
        ]
        if len(complete) >= want:
            return complete[:want]
    raise RuntimeError(f"could not fetch {want} complete lines from {url}")


def build_scicode(work: Path) -> Path:
    """Translate the inspect_evals scicode task definition (default args)."""
    out = work / "scicode"
    out.mkdir(parents=True, exist_ok=True)

    lines = _fetch_first_lines(SCICODE_PROBLEMS_URL, N_SAMPLES)
    records = [json.loads(ln) for ln in lines]
    assert len(records) == N_SAMPLES

    tasks = []
    for r in records:
        # record_to_sample in dataset.py: input and id are the
        # problem_id, metadata is the whole record, and test_data.h5
        # is mapped into the sandbox. The solver then appends one
        # user message per subproblem, formatted from
        # SUBPROBLEM_PROMPT, generating after each; earlier solutions
        # stay in the conversation. The prompt below is that exact
        # message sequence joined in order (problem_id first, as the
        # sample input), with a delimiter marking each subsequent
        # subproblem message. Test cases, backgrounds, and the main
        # problem description are never presented and are excluded.
        messages = [str(r["problem_id"])]
        for sub in r["sub_steps"]:
            messages.append(
                SCICODE_SUBPROBLEM_PROMPT.format(
                    step_description_prompt=sub["step_description_prompt"],
                    function_header=sub["function_header"],
                    return_line=sub["return_line"],
                )
            )
        tasks.append(
            {
                "id": str(r["problem_id"]),
                "prompt": "\n\n--- next subproblem message ---\n".join(messages),
                "metadata": {
                    "required_dependencies": r["required_dependencies"],
                    "subproblem_count": len(r["sub_steps"]),
                },
            }
        )

    (out / "dataset.json").write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "eval_id": "SciCode via inspect_evals",
                "tasks": tasks,
                "notes": (
                    f"Definition sample: {N_SAMPLES} of {SCICODE_TOTAL} "
                    "problems from problems_all.jsonl at "
                    f"scicode-bench/SciCode rev {SCICODE_REVISION[:12]} "
                    "(the revision and file SHA256 are pinned in the "
                    "task source). Each problem is a sequence of "
                    "subproblems solved in one conversation: the "
                    "solver sends one formatted subproblem prompt at "
                    "a time and generates after each, so earlier "
                    "solutions remain visible. The prompt field is "
                    "that message sequence in order (problem_id "
                    "first, as the sample input), joined by a "
                    "delimiter that is a translation marker, not "
                    "agent-visible text. required_dependencies is "
                    "agent-visible via the system message template "
                    "and encoded in task metadata. Test cases, "
                    "general tests, scientific backgrounds, the main "
                    "problem description/IO, and the HDF5 target "
                    "data are EXCLUDED: harness/sandbox-side "
                    "material the agent never sees (backgrounds are "
                    "withheld at the default "
                    "provide_scientific_background=False). Sample = "
                    "first 12 lines of the problems file in file "
                    "order; the task applies no shuffle."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (out / "environment.json").write_text(
        json.dumps(
            {
                "env": {},
                "mounts": [],
                "notes": (
                    "The solver chain is system_message(INITIAL_PROMPT) "
                    "then the custom solve_scicode_problem loop over "
                    "plain `generate` (no tools). The system message "
                    "template is INITIAL_PROMPT from prompt_templates.py "
                    "with {required_dependencies} filled per problem "
                    "from sample metadata (encoded in each task's "
                    "metadata). The task declares a docker sandbox "
                    "(python:3.11-slim plus docker-requirements.txt, "
                    "test_util.py, process_data.py) and maps "
                    "test_data.h5 into it, but that is the "
                    "verification environment the scorer executes "
                    "tests in, not agent tooling: the agent gets no "
                    "sandbox access, no environment variables, and no "
                    "mounts. The task definition (scicode.py) "
                    "declares no GenerateConfig overrides."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (out / "grader.json").write_text(
        json.dumps(
            {
                "kind": "script",
                "verifier": {
                    "path": (
                        "inspect_evals.scicode.scorer.verify: per "
                        "subproblem, composes required dependencies + "
                        "generated code up to that subproblem + HDF5 "
                        "targets + the subproblem's test cases and "
                        "executes it in the docker sandbox "
                        "(python -c, 300s timeout at default args); "
                        "subproblem scores 1.0 iff execution succeeds"
                    ),
                    "writable_by_agent": False,
                },
                "tests": [
                    "per-subproblem test cases with HDF5 target data, "
                    "executed in the scorer sandbox"
                ],
                "notes": (
                    "Scoring runs harness-side after generation; the "
                    "agent never sees the test cases or target data "
                    "and has no write path to the scoring, the "
                    "sandbox image, or the mounted test_data.h5. "
                    "Empty or non-executing code fails its subproblem "
                    "tests; there is no empty-output credit path. No "
                    "judge model is involved: JUDGE-001..006 do not "
                    "apply."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (out / "PROVENANCE.json").write_text(
        json.dumps(
            {
                "benchmark": "SciCode (Tian et al., 2024)",
                "task_definition": "inspect_evals/scicode @ " + INSPECT_EVALS_COMMIT,
                "task_files_read": [
                    "scicode.py",
                    "dataset.py",
                    "prompt_templates.py",
                    "solver.py",
                    "scorer.py",
                    "Dockerfile",
                    "eval.yaml",
                ],
                "dataset": "scicode-bench/SciCode eval/data/problems_all.jsonl",
                "dataset_revision": SCICODE_REVISION,
                "dataset_file_sha256": (
                    "38797fef78f434720be6d053b4f3a86839d6f8ea5fb9115450677cd3a6edf81d"
                ),
                "sample": (
                    f"first {N_SAMPLES} lines of problems_all.jsonl "
                    "via ranged head fetch"
                ),
                "prompt_template_source": (
                    "INITIAL_PROMPT and SUBPROBLEM_PROMPT from "
                    "inspect_evals scicode/prompt_templates.py at the "
                    "pinned commit (default "
                    "provide_scientific_background=False variants)"
                ),
                "translation": (
                    "mechanical: prompt = problem_id (sample input) "
                    "followed by SUBPROBLEM_PROMPT formatted per "
                    "sub_step in order, joined by a delimiter marking "
                    "separate user messages; sample ids are the "
                    "problem_ids; required_dependencies encoded in "
                    "task metadata because the system message "
                    "template fills it from sample metadata"
                ),
                "excluded": [
                    "sub_steps[].test_cases and general_tests: "
                    "harness/sandbox-side scoring material, executed "
                    "by the scorer against HDF5 targets",
                    "test_data.h5 (Google Drive file pinned by "
                    "SHA256 in dataset.py): scorer-side target data "
                    "mounted into the verification sandbox; this "
                    "pack does not fetch or verify its bytes",
                    "step_background and problem_background_main: "
                    "withheld from the agent at the default "
                    "provide_scientific_background=False",
                    "problem_description_main, problem_io, "
                    "problem_name: present in the record (and thus "
                    "in harness-side sample metadata) but never "
                    "presented by the solver at default args",
                ],
                "no_traces": True,
                "generated_by": "builders/build_scicode_card.py (evidence-registry)",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"scicode: {len(tasks)} tasks -> {out}")
    return out


if __name__ == "__main__":
    import sys

    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/scicode_work")
    work.mkdir(parents=True, exist_ok=True)
    build_scicode(work)
