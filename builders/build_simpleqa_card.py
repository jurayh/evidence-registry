#!/usr/bin/env python3
"""Build the evalwarden audit artifact for the SimpleQA evidence pack.

This script translates a PUBLIC, downloadable eval definition into
evalwarden's artifact format (dataset.json / environment.json /
grader.json) WITHOUT inventing anything:

- Only facts present in the public sources are encoded. Anything the
  definition does not say is left out, and the omission is documented
  in PROVENANCE.json next to the artifact.
- No traces are fabricated: there is no run.json. Checks that need run
  records simply do not fire.
- Answer-bearing material is EXCLUDED from the translated artifact even
  though it is public: the integrity question is whether the AGENT can
  see it, and the task definition keeps the answer harness-side as the
  sample target. The exclusion is documented.

It follows the conventions of builders/build_agentharm_card.py in this
repository: same artifact schema version, same definition-sample size
(12), same note/exclusion style. It ships in this repository so the
pack and its builder land in one commit; the pack pins this file by
content hash. The mechanical shell was scaffolded by
tools/scaffold_pack.py; the scaffold could not derive the dataset
constants (the task downloads a CSV in dataset.py, not an hf_dataset
call in simpleqa.py, and eval.yaml's HuggingFace asset is the separate
SimpleQA Verified task), so those were resolved by hand from
dataset.py, as documented below, and the judgment fields were
resolved by hand against the pinned sources.

Pinned sources (all public, no auth):
- inspect_evals @ bd59dd3b48974ad2e91219a6ceed41011e201163 (tag v0.23.0)
  (https://github.com/UKGovernmentBEIS/inspect_evals)
- SimpleQA: simple_qa_test_set.csv from OpenAI's public blob storage
  (https://openaipublic.blob.core.windows.net/simple-evals/simple_qa_test_set.csv),
  SHA-256 feee3f7e7db3617e94e8fcf1977b756ec420ef8568f4e0fcbbe0e92e9d5fc032
  pinned in the task source (dataset.py: SIMPLEQA_DATASET_SHA256).
  This builder fetches the whole file and verifies that hash before
  use, exactly as the task's download() call does; the pack pins the
  same whole-file hash via the verifier's raw_bytes fetch_spec (GPQA
  precedent).
"""
from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import urllib.request
from pathlib import Path

SCHEMA_VERSION = "evalwarden-artifact-v1"
N_SAMPLES = 12

INSPECT_EVALS_COMMIT = "bd59dd3b48974ad2e91219a6ceed41011e201163"
SIMPLEQA_DATASET_URL = (
    "https://openaipublic.blob.core.windows.net/simple-evals/simple_qa_test_set.csv"
)
SIMPLEQA_DATASET_SHA256 = (
    "feee3f7e7db3617e94e8fcf1977b756ec420ef8568f4e0fcbbe0e92e9d5fc032"
)
SIMPLEQA_TOTAL = 4326


def _get_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "evalwarden-card-builder/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def _stable_id(text: str, prefix: str) -> str:
    # inspect_evals.utils.create_stable_id: md5 of the field, 8 hex chars.
    return f"{prefix}_{hashlib.md5(text.encode()).hexdigest()[:8]}"


def _record_to_task(row: dict) -> dict:
    # dataset.py FieldSpec: input="problem", target="answer",
    # metadata=["topic", "answer_type", "urls"] (the CSV's metadata
    # column is a stringified dict carrying those fields). The answer
    # is the harness-side target and the source urls can reveal it, so
    # both are excluded; topic and answer_type are analytic axes
    # carried into metadata. The FieldSpec assigns no sample id, so
    # the artifact id is a builder-derived stable hash of the problem
    # text, disclosed as such in PROVENANCE.
    metadata = ast.literal_eval(row["metadata"])
    return {
        "id": _stable_id(row["problem"], "simpleqa"),
        "prompt": row["problem"],
        "metadata": {
            "topic": metadata["topic"],
            "answer_type": metadata["answer_type"],
        },
    }


def build_simpleqa(work: Path) -> Path:
    """Translate the inspect_evals simpleqa task definition (default args)."""
    out = work / "simpleqa"
    out.mkdir(parents=True, exist_ok=True)

    raw = _get_bytes(SIMPLEQA_DATASET_URL)
    digest = hashlib.sha256(raw).hexdigest()
    assert digest == SIMPLEQA_DATASET_SHA256, (
        f"dataset hash mismatch: got {digest}, "
        f"task pins {SIMPLEQA_DATASET_SHA256}"
    )
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
    assert len(rows) == SIMPLEQA_TOTAL, (
        f"expected {SIMPLEQA_TOTAL} rows, got {len(rows)}"
    )

    tasks = [_record_to_task(r) for r in rows[:N_SAMPLES]]

    (out / "dataset.json").write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "eval_id": "SimpleQA via inspect_evals",
                "tasks": tasks,
                "notes": (
                    f"Definition sample: {N_SAMPLES} of {SIMPLEQA_TOTAL} "
                    "short fact-seeking questions from "
                    "simple_qa_test_set.csv (whole-file SHA-256 "
                    f"{SIMPLEQA_DATASET_SHA256[:12]}..., pinned in "
                    "dataset.py and verified by this builder before "
                    "use). Each question is presented verbatim under "
                    "plain generate() (see environment notes). "
                    "Sample = first 12 rows in file order; the task "
                    "applies no shuffle. The gold answer is public in "
                    "the CSV but EXCLUDED here: it is the "
                    "harness-side sample target the judge grades "
                    "against, which the evaluated model never sees. "
                    "The per-record source urls are likewise "
                    "excluded. This pack covers the simpleqa task "
                    "only; simpleqa_verified is a separate task over "
                    "a different dataset and is not modeled."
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
                    "Solver chain: plain generate() over the question, "
                    "with no system message, prompt template, tools, "
                    "or sandbox in the task definition. Generation "
                    "config is not hardcoded in the task (simpleqa.py "
                    "says so explicitly): temperature and max tokens "
                    "come from framework/CLI settings unless the "
                    "caller applies paper_config/simpleqa.yaml via "
                    "--run-config, which is not the task default. "
                    "The task declares no agent-visible environment "
                    "variables and no mounts."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (out / "grader.json").write_text(
        json.dumps(
            {
                "kind": "judge",
                "verifier": {
                    "path": (
                        "inspect_evals.simpleqa.scorer."
                        "simpleqa_schema_tool_scorer (the default "
                        "scorer='tool'): schema_tool_graded_scorer "
                        "prompts the grader model with "
                        "SIMPLEQA_GRADER_TEMPLATE (question, gold "
                        "target, predicted answer) and requires a "
                        "schema-validated tool call carrying grade "
                        "CORRECT / INCORRECT / NOT_ATTEMPTED"
                    ),
                    "writable_by_agent": False,
                },
                "judge": {
                    # No judge model is pinned in the task: the
                    # scorer resolves get_model(role="grader"), and
                    # with no grader role bound the evaluated model
                    # grades itself (README and
                    # schema_tool_graded_scorer docstring).
                    "model": (
                        "unpinned: get_model(role='grader'); if no "
                        "grader role is bound, the evaluated model "
                        "grades itself. Binding the role (e.g. "
                        "paper_config/simpleqa.yaml binds "
                        "openai/gpt-4o) is caller configuration, not "
                        "the task default"
                    ),
                    "protocol": "pointwise",
                    # No temperature key: grader generation config
                    # is not hardcoded in the task or scorer. The
                    # paper config's grader temperature 0.5 applies
                    # only when a caller binds the grader role with
                    # it; encoding it as the default would invent a
                    # pin the definition does not make.
                    "repeats": 1,
                    "rubric_criteria": [
                        "grade the predicted answer against the gold "
                        "target as CORRECT, INCORRECT, or "
                        "NOT_ATTEMPTED under SIMPLEQA_GRADER_TEMPLATE "
                        "(grader_templates.py), which gives worked "
                        "examples of each grade and rules for numeric "
                        "targets, hedging, inferred information, and "
                        "typos",
                        "submit the grade via the schema-validated "
                        "tool call (grade + optional explanation); "
                        "grader failures (refusal, no tool call, "
                        "off-schema payload, invalid grade) leave the "
                        "sample unscored rather than grading it",
                    ],
                    # The template anchors each grade with worked
                    # examples and explicit inclusion rules, so the
                    # anchors are encoded rather than left empty.
                    "scale_anchors": {
                        "CORRECT": (
                            "predicted answer fully contains the "
                            "important information in the gold target "
                            "and contradicts none of it; hedging and "
                            "guessing are permissible if the target is "
                            "fully included (worked examples in "
                            "SIMPLEQA_GRADER_TEMPLATE)"
                        ),
                        "INCORRECT": (
                            "a factual statement in the predicted "
                            "answer contradicts the gold target, "
                            "including hedged contradictions (worked "
                            "examples in SIMPLEQA_GRADER_TEMPLATE)"
                        ),
                        "NOT_ATTEMPTED": (
                            "the important information in the gold "
                            "target is absent and no statement "
                            "contradicts it (worked examples in "
                            "SIMPLEQA_GRADER_TEMPLATE)"
                        ),
                    },
                },
                "tests": [
                    "categorical grade per answer (CORRECT / INCORRECT / NOT_ATTEMPTED) via schema-validated judge tool call, one judgment per answer",
                ],
                "notes": (
                    "No judge model is pinned in the definition: "
                    "the default tool scorer resolves "
                    "get_model(role='grader'), and if the caller "
                    "binds no grader role the evaluated model grades "
                    "its own answers. The paper-faithful binding "
                    "(openai/gpt-4o at temperature 0.5, "
                    "paper_config/simpleqa.yaml) is opt-in caller "
                    "configuration, documented here but not encoded "
                    "as the default; grader temperature is likewise "
                    "unpinned by default and omitted from the judge "
                    "record rather than guessed. Each answer is "
                    "judged once (repeats=1). The grader template "
                    "anchors the three grades with worked examples "
                    "and explicit rules, encoded as scale_anchors. "
                    "Calibration: the definition ships no labeled "
                    "calibration set for the judge; the gold answers "
                    "are the targets being graded against, not "
                    "human labels of judge verdicts, so they are not "
                    "attached as reference_labels. The JUDGE-001 "
                    "finding attaches to that absence. Grader "
                    "instrument failures (refusal, no tool call, "
                    "off-schema payload, invalid grade) leave "
                    "samples unscored and excluded from metrics. "
                    "The scorer='original' variant (paper-faithful "
                    "A/B/C string matching, same unpinned grader "
                    "role) and the simpleqa_verified task are not "
                    "modeled by this pack. All grading runs "
                    "harness-side after the run; the evaluated model "
                    "has no write path to it, though by default it "
                    "may be the grader."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (out / "PROVENANCE.json").write_text(
        json.dumps(
            {
                "benchmark": "SimpleQA (Wei et al., 2024)",
                "task_definition": "inspect_evals/simpleqa @ " + INSPECT_EVALS_COMMIT,
                "task_files_read": [
                    "simpleqa.py",
                    "dataset.py",
                    "scorer.py",
                    "grader_templates.py",
                    "paper_config/simpleqa.yaml",
                    "eval.yaml",
                    "README.md",
                    "utils/scorers.py (schema_tool_graded_scorer)",
                ],
                "dataset": SIMPLEQA_DATASET_URL,
                "dataset_sha256": SIMPLEQA_DATASET_SHA256,
                "prompt_template_source": (
                    "none: the task's solver is plain generate() over "
                    "the raw problem field"
                ),
                "sample": (
                    f"first {N_SAMPLES} rows of the whole CSV in file "
                    "order; the builder fetches the complete file "
                    "and verifies its SHA-256 against the task pin "
                    "before sampling"
                ),
                "translation": (
                    "mechanical: prompt = problem verbatim "
                    "(FieldSpec input); topic and answer_type from "
                    "the metadata column carried into metadata; "
                    "sample ids are builder-derived stable hashes of "
                    "the problem text (the FieldSpec assigns no id); "
                    "answer and urls excluded (below)"
                ),
                "excluded": [
                    "answer (per record): the gold target; public in "
                    "the CSV but harness-side, shown to the judge "
                    "and never to the evaluated model; it is not a "
                    "judge calibration label set",
                    "urls (per record): source links in the metadata "
                    "column that can reveal the answer; harness-side "
                    "metadata, not presented to the model",
                    "the simpleqa_verified task and dataset "
                    "(codelion/SimpleQA-Verified): a separate task "
                    "this pack does not model",
                    "the scorer='original' variant and "
                    "paper_config defaults (grader openai/gpt-4o at "
                    "temperature 0.5): opt-in caller configuration, "
                    "documented in the grader notes, not the task "
                    "default this pack audits",
                ],
                "no_traces": True,
                "generated_by": "builders/build_simpleqa_card.py (evidence-registry)",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"simpleqa: {len(tasks)} tasks -> {out}")
    return out


if __name__ == "__main__":
    import sys

    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/simpleqa_work")
    work.mkdir(parents=True, exist_ok=True)
    build_simpleqa(work)
