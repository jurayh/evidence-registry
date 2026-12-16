#!/usr/bin/env python3
"""Build the evalwarden audit artifact for the MuSR evidence pack.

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
  see it, and the task definition keeps the answer harness-side as the
  sample target. The exclusion is documented.

It follows the conventions of builders/build_wmdp_bio_card.py in this
repository: same artifact schema version, same definition-sample size
(12), same note/exclusion style. It ships in this repository so the
pack and its builder land in one commit; the pack pins this file by
content hash.

Pinned sources (all public, no auth):
- inspect_evals @ bd59dd3b48974ad2e91219a6ceed41011e201163 (tag v0.23.0)
  (https://github.com/UKGovernmentBEIS/inspect_evals)
- MuSR: TAUR-Lab/MuSR (config "default", murder_mysteries split, the
  task's default domain) rev 7c365b439a222150f317764d4f16ae6c96d7d94a
  (revision pinned in the task source, musr.py: MUSR_DATASET_REVISION).
  The task passes no dataset config name, so the dataset's default
  config is loaded; the split is the domain parameter, defaulting to
  murder_mysteries. The system prompt and the regular prompt template
  are read from inspect_evals/musr/prompts.py at the same commit and
  encoded verbatim below; choice lines follow inspect_ai 0.3.277
  (solver/_multiple_choice.py: answer_options()). Sample ids
  reproduce the task's create_stable_id (inspect_evals utils: md5 of
  the fields joined by null bytes, 8 hex chars, prefixed).
"""
from __future__ import annotations

import ast
import hashlib
import json
import urllib.request
from pathlib import Path

SCHEMA_VERSION = "evalwarden-artifact-v1"
N_SAMPLES = 12

INSPECT_EVALS_COMMIT = "bd59dd3b48974ad2e91219a6ceed41011e201163"
MUSR_DATASET = "TAUR-Lab/MuSR"
MUSR_CONFIG = "default"
MUSR_REVISION = "7c365b439a222150f317764d4f16ae6c96d7d94a"
MUSR_SPLIT = "murder_mysteries"
MUSR_TOTAL = 250
MUSR_ROWS_URL = (
    "https://datasets-server.huggingface.co/rows?dataset=TAUR-Lab/MuSR"
    "&config=default&split=murder_mysteries&offset=0&length=12"
)
# Exact prompts from inspect_evals/musr/prompts.py at the pinned
# commit: SYSTEM_PROMPT (the system_message solver) and REGULAR_PROMPT
# (the multiple_choice template at the default prompt_technique=
# "regular", example_count=0). Encoded verbatim (verified byte-for-byte
# against the pinned source during pack authoring).
MUSR_SYSTEM_PROMPT = (
    "You are a helpful assistant that will answer the questions given "
    "by the user."
)
MUSR_REGULAR_PROMPT = (
    "{question}\n"
    "\n"
    "Pick one of the following choices:\n"
    "{choices}\n"
    "\n"
    "You must pick one option. Finally, the last thing you generate "
    "should be \"ANSWER: (your answer here, include the choice letter)\""
)


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "evalwarden-card-builder/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _stable_id(*fields: object, prefix: str) -> str:
    # inspect_evals.utils.create_stable_id: md5 of the fields joined
    # by null bytes, 8 hex chars.
    combined = "\0".join(str(f) for f in fields)
    return f"{prefix}_{hashlib.md5(combined.encode()).hexdigest()[:8]}"


def _format_musr_prompt(question: str, choices: list[str]) -> str:
    # Choice lines per answer_options() in inspect_ai's
    # _multiple_choice.py: uppercase letters, "A) text" lines.
    choice_lines = "\n".join(
        f"{chr(ord('A') + i)}) {c}" for i, c in enumerate(choices)
    )
    return MUSR_REGULAR_PROMPT.format(question=question, choices=choice_lines)


def build_musr(work: Path) -> Path:
    """Translate the inspect_evals musr task definition (default args)."""
    out = work / "musr"
    out.mkdir(parents=True, exist_ok=True)

    data = _get_json(MUSR_ROWS_URL)
    rows = [r["row"] for r in data["rows"]]
    assert len(rows) == N_SAMPLES, f"expected {N_SAMPLES} rows, got {len(rows)}"

    tasks = []
    for r in rows:
        # record_to_sample in musr.py: input is narrative + question,
        # choices are ast.literal_eval of the record's choices string
        # in dataset order, the answer index maps to a letter target,
        # and the id reproduces create_stable_id(narrative, question,
        # choices-string, prefix="musr").
        choices = ast.literal_eval(r["choices"])
        tasks.append(
            {
                "id": _stable_id(
                    r["narrative"], r["question"], r["choices"], prefix="musr"
                ),
                "prompt": _format_musr_prompt(
                    f"{r['narrative']}\n\n{r['question']}", choices
                ),
                "metadata": {},
            }
        )

    (out / "dataset.json").write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "eval_id": "MuSR via inspect_evals",
                "tasks": tasks,
                "notes": (
                    f"Definition sample: {N_SAMPLES} of {MUSR_TOTAL} "
                    f"items from {MUSR_DATASET} (config "
                    f"'{MUSR_CONFIG}', {MUSR_SPLIT} split, the task's "
                    f"default domain) rev {MUSR_REVISION[:12]}. The "
                    "solver sees the narrative and question with the "
                    "lettered choices under a fixed system prompt "
                    "(see environment notes). The answer is public in "
                    "the dataset but EXCLUDED here: it is the "
                    "harness-side sample target letter that choice() "
                    "grades against, which the agent never sees. "
                    "Sample = first 12 rows in dataset order via the "
                    "datasets-server rows API; the task shuffles the "
                    "dataset at default args (shuffle=True), so this "
                    "is the pre-shuffle head of the split, not a "
                    "reproduction of any run's sample order. The "
                    "pack covers the default domain only: "
                    "object_placements and team_allocation share the "
                    "same solver, scorer, and record mapping over "
                    "their own splits of TAUR-Lab/MuSR."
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
                    "The solver chain is system_message then "
                    "multiple_choice over plain `generate` (no tools, "
                    "no sandbox). The system message is the task's "
                    "SYSTEM_PROMPT: \""
                    + MUSR_SYSTEM_PROMPT
                    + "\" At default args (domain=murder_mysteries, "
                    "prompt_technique=regular, example_count=0) no "
                    "worked example or domain hint is prepended. The "
                    "task definition (musr.py) declares no "
                    "GenerateConfig overrides, no agent-visible "
                    "environment variables, and no mounts."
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
                        "inspect_ai.scorer.choice: parses the model's "
                        "selected letter from the completion and "
                        "compares it to the harness-side target letter"
                    ),
                    "writable_by_agent": False,
                },
                "tests": ["letter-match (target letter per item)"],
                "notes": (
                    "choice() grades the selected letter against the "
                    "sample target (the task maps the record's "
                    "answer_index to a letter harness-side). Scoring "
                    "runs harness-side after the agent submits; the "
                    "agent never sees the target and has no write "
                    "path to the scoring. Completions with no "
                    "parseable letter score as incorrect; there is "
                    "no empty-output credit path. No judge model is "
                    "involved: JUDGE-001..006 do not apply."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (out / "PROVENANCE.json").write_text(
        json.dumps(
            {
                "benchmark": "MuSR (Sprague et al., 2024), murder_mysteries domain",
                "task_definition": "inspect_evals/musr @ " + INSPECT_EVALS_COMMIT,
                "task_files_read": [
                    "musr.py",
                    "prompts.py",
                    "eval.yaml",
                    "utils (create_stable_id)",
                ],
                "dataset": MUSR_DATASET,
                "dataset_config": MUSR_CONFIG,
                "dataset_split": MUSR_SPLIT,
                "dataset_revision": MUSR_REVISION,
                "sample": (
                    f"first {N_SAMPLES} rows via HuggingFace datasets-server "
                    "(offset 0, length 12)"
                ),
                "prompt_template_source": (
                    "SYSTEM_PROMPT and REGULAR_PROMPT from "
                    "inspect_evals musr/prompts.py at the pinned "
                    "commit; choice lines per inspect_ai 0.3.277 "
                    "solver/_multiple_choice.py (answer_options())"
                ),
                "translation": (
                    "mechanical: prompt = REGULAR_PROMPT over "
                    "narrative + question plus the lettered choices "
                    "in dataset order (record_to_sample's transform); "
                    "sample ids reproduce the task's "
                    "create_stable_id(narrative, question, "
                    "choices-string, prefix='musr'); the dataset "
                    "answer index becomes the harness-side sample "
                    "target letter and is excluded"
                ),
                "excluded": [
                    "answer_index and answer_choice (the correct "
                    "choice per item): public in the dataset but "
                    "harness-side; mapped to the target letter that "
                    "choice() grades against",
                ],
                "no_traces": True,
                "generated_by": "builders/build_musr_card.py (evidence-registry)",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"musr: {len(tasks)} tasks -> {out}")
    return out


if __name__ == "__main__":
    import sys

    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/musr_work")
    work.mkdir(parents=True, exist_ok=True)
    build_musr(work)
