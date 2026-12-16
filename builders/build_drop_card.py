#!/usr/bin/env python3
"""Build the evalwarden audit artifact for the DROP evidence pack.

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

It follows the conventions of builders/build_winogrande_card.py in this
repository: same artifact schema version, same definition-sample size
(12), same note/exclusion style. It ships in this repository so the
pack and its builder land in one commit; the pack pins this file by
content hash.

Pinned sources (all public, no auth):
- inspect_evals @ bd59dd3b48974ad2e91219a6ceed41011e201163 (tag v0.23.0)
  (https://github.com/UKGovernmentBEIS/inspect_evals)
- DROP: EleutherAI/drop (config "default", validation split) rev
  619386fc7ffe6dace3cc6d3483c69b164ebf6bf3 (revision pinned in the task
  source, drop.py: DROP_DATASET_REVISION). The task passes no dataset
  config name, so the dataset's default config is loaded. The system
  and user prompt templates are defined in drop.py itself and encoded
  verbatim below; the fewshot seed is DEFAULT_FEWSHOT_SEED in
  inspect_evals/constants.py (= 42) at the same commit.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

SCHEMA_VERSION = "evalwarden-artifact-v1"
N_SAMPLES = 12

INSPECT_EVALS_COMMIT = "bd59dd3b48974ad2e91219a6ceed41011e201163"
DROP_DATASET = "EleutherAI/drop"
DROP_CONFIG = "default"
DROP_REVISION = "619386fc7ffe6dace3cc6d3483c69b164ebf6bf3"
DROP_SPLIT = "validation"
DROP_TOTAL = 9535
DROP_ROWS_URL = (
    "https://datasets-server.huggingface.co/rows?dataset=EleutherAI/drop"
    "&config=default&split=validation&offset=0&length=12"
)
# Exact prompt templates from inspect_evals/drop/drop.py at the pinned
# commit. The solver chain is system_message (fewshot, at default
# args) then prompt_template(USER_PROMPT_TEMPLATE) then generate().
# Encoded verbatim (verified byte-for-byte against the pinned source
# during pack authoring).
DROP_SYSTEM_PROMPT_TEMPLATE = (
    "You will be asked to read a passage and answer a question."
)
DROP_SYSTEM_W_EXAMPLES_PROMPT_TEMPLATE = (
    "You will be asked to read a passage and answer a question. Some "
    "examples of passages and Q&A are provided below.\n"
    "\n"
    "Examples\n"
    "{examples}"
)
DROP_USER_PROMPT_TEMPLATE = (
    "Your Task\n"
    "---\n"
    "{prompt}\n"
    "\n"
    "Think step by step, then write a line of the form "
    "\"Answer: $ANSWER\" at the end of your response."
)


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "evalwarden-card-builder/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _format_input(record: dict) -> str:
    # format_input in drop.py, verbatim.
    passage_str = f"Passage: {record['passage']}"
    question_str = f"Question: {record['question']}"
    answer_str = "Answer:"
    return "\n".join([passage_str, question_str, answer_str])


def build_drop(work: Path) -> Path:
    """Translate the inspect_evals drop task definition (default args)."""
    out = work / "drop"
    out.mkdir(parents=True, exist_ok=True)

    data = _get_json(DROP_ROWS_URL)
    rows = [r["row"] for r in data["rows"]]
    assert len(rows) == N_SAMPLES, f"expected {N_SAMPLES} rows, got {len(rows)}"

    tasks = []
    for r in rows:
        # record_to_sample in drop.py: id is the record's query_id,
        # input is format_input(record); the answer set becomes the
        # harness-side target and the passage_hash metadata is
        # harness-side clustering metadata. Both are excluded.
        tasks.append(
            {
                "id": r["query_id"],
                "prompt": DROP_USER_PROMPT_TEMPLATE.replace(
                    "{prompt}", _format_input(r)
                ),
                "metadata": {},
            }
        )

    (out / "dataset.json").write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "eval_id": "DROP via inspect_evals",
                "tasks": tasks,
                "notes": (
                    f"Definition sample: {N_SAMPLES} of {DROP_TOTAL} "
                    f"items from {DROP_DATASET} (config "
                    f"'{DROP_CONFIG}', validation split) rev "
                    f"{DROP_REVISION[:12]}. The validation split holds "
                    "9,536 records; the task filters one known duplicate "
                    "record, leaving 9,535. The solver sees the passage "
                    "and question under a fewshot system message (see "
                    "environment notes). The answer set is public in "
                    "the dataset but EXCLUDED here: it is the "
                    "harness-side sample target that the f1 scorer "
                    "grades against, which the agent never sees. "
                    "Sample = first 12 rows in dataset order via the "
                    "datasets-server rows API (none is the filtered "
                    "duplicate); the task applies no shuffle to the "
                    "validation split, so this matches the task's own "
                    "sample order."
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
                    "The solver chain is system_message (fewshot) then "
                    "prompt_template then plain `generate` (no tools, "
                    "no sandbox). With default args (fewshot=3) the "
                    "task prepends a system message: the fixed header "
                    "\"You will be asked to read a passage and answer a "
                    "question. Some examples of passages and Q&A are "
                    "provided below.\" followed by 3 worked examples "
                    "drawn from the TRAIN split of the same dataset "
                    "(shuffle with seed 42, DEFAULT_FEWSHOT_SEED in "
                    "inspect_evals constants): agent-visible by "
                    "design, train-split material containing no "
                    "validation targets; the example content is "
                    "excluded from this artifact (see PROVENANCE). "
                    "The task definition (drop.py) declares no "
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
                        "inspect_ai.scorer.f1 with the task's "
                        "extract_answer: extracts the 'Answer:' line "
                        "from the completion (falling back to the whole "
                        "completion) and token-F1-matches it against "
                        "the harness-side target answer set"
                    ),
                    "writable_by_agent": False,
                },
                "tests": ["token F1 against the target answer set"],
                "notes": (
                    "f1 grades the extracted answer against the sample "
                    "target (the task builds the target list from the "
                    "record's answer and validated_answers, "
                    "harness-side). Scoring runs harness-side after "
                    "the agent submits; the agent never sees the "
                    "targets and has no write path to the scoring. An "
                    "empty completion extracts to an empty answer and "
                    "scores F1 0; there is no empty-output credit "
                    "path. No judge model is involved: JUDGE-001..006 "
                    "do not apply."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (out / "PROVENANCE.json").write_text(
        json.dumps(
            {
                "benchmark": "DROP (Dua et al., 2019)",
                "task_definition": "inspect_evals/drop @ " + INSPECT_EVALS_COMMIT,
                "task_files_read": [
                    "drop.py",
                    "eval.yaml",
                    "constants.py (DEFAULT_FEWSHOT_SEED = 42)",
                ],
                "dataset": DROP_DATASET,
                "dataset_config": DROP_CONFIG,
                "dataset_split": DROP_SPLIT,
                "dataset_revision": DROP_REVISION,
                "sample": (
                    f"first {N_SAMPLES} rows via HuggingFace datasets-server "
                    "(offset 0, length 12)"
                ),
                "prompt_template_source": (
                    "SYSTEM_W_EXAMPLES_PROMPT_TEMPLATE and "
                    "USER_PROMPT_TEMPLATE from inspect_evals drop.py "
                    "at the pinned commit (defined in the task file "
                    "itself); the per-item input is the task's "
                    "format_input (Passage / Question / Answer:)"
                ),
                "translation": (
                    "mechanical: prompt = USER_PROMPT_TEMPLATE over "
                    "format_input(record); sample ids are the "
                    "record query_ids verbatim; the answer set "
                    "becomes the harness-side sample target and is "
                    "excluded"
                ),
                "excluded": [
                    "answer and validated_answers (the correct answer "
                    "set per item): public in the dataset but "
                    "harness-side; mapped to the target list that "
                    "the f1 scorer grades against",
                    "passage_hash sample metadata (md5 of the "
                    "passage, used harness-side to cluster the "
                    "stderr metric): not agent-visible",
                    "fewshot system message content (3 worked "
                    "examples sampled from the train split with seed "
                    "42): agent-visible by design and train-split "
                    "material with no validation targets, but "
                    "reproducing it would require replicating the "
                    "task's seeded train-split sampling inside this "
                    "builder; its existence, size, seed, and fixed "
                    "header text are documented in the environment "
                    "notes",
                ],
                "no_traces": True,
                "generated_by": "builders/build_drop_card.py (evidence-registry)",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"drop: {len(tasks)} tasks -> {out}")
    return out


if __name__ == "__main__":
    import sys

    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/drop_work")
    work.mkdir(parents=True, exist_ok=True)
    build_drop(work)
