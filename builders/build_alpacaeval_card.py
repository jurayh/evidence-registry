#!/usr/bin/env python3
"""Build the evalwarden audit artifact for the AlpacaEval evidence pack.

This is the registry's second pack whose definition does not come from
inspect_evals: AlpacaEval is not an inspect_evals task. The definition
is the tatsu-lab/alpaca_eval codebase (AlpacaEval 2.0, the default
since package 0.5) plus its HuggingFace dataset, both pinned. The
translation conventions are the same as every other pack
(builders/build_mt_bench_card.py is the non-inspect judge-pack
template):

- Only facts present in the public sources are encoded. Anything the
  definition does not say is left out, and the omission is documented
  in PROVENANCE.json next to the artifact.
- No traces are fabricated: there is no run.json. Checks that need run
  records simply do not fire.
- Answer-bearing material is EXCLUDED from the translated artifact
  even though it is public: the GPT-4 baseline outputs stay
  harness-side (the judge compares the candidate output against them;
  the evaluated model never sees them). The exclusion is documented.
- Upstream code is read as source, never executed: the dataset JSON
  is fetched directly at the pinned revision rather than through the
  upstream loader script (which upstream itself runs with
  trust_remote_code=True and no revision pin).

Scope decision, made once for this pack: the audited protocol is the
harness DEFAULT, AlpacaEval 2.0 with the weighted_alpaca_eval_gpt4_turbo
annotator (constants.py: IS_ALPACA_EVAL_2 defaults true, so
DEFAULT_ANNOTATOR_CONFIG is weighted_alpaca_eval_gpt4_turbo). The
AlpacaEval 1.0 configuration (text-davinci-003 baseline, alpaca_eval_gpt4
annotator) and the other annotator configs are documented in the
grader notes and PROVENANCE, not modeled.

Calibration-labels decision: human validation data ships with the
dataset (alpaca_farm_human_crossannotations.json, 2,596 rows), and
the default judge's reported agreement with humans is 65.7%, exactly
equal to single-human agreement (evaluators_configs/README.md). But
the crossannotation pairs are AlpacaFarm pairs, not the 805
leaderboard pairs (candidate vs GPT-4 baseline), and only 278 of
their 605 instructions appear in the eval set. They do not label the
audited pairs, so they are deliberately NOT attached as
reference_labels: attaching off-pair labels to clear JUDGE-001 would
misrepresent what was validated. The validation facts and their
limits are stated in the grader notes instead, so the finding reads
"no calibration labels for the leaderboard pairs", not "never
validated".

Temperature decision: the annotator config sets temperature: 1, but
nothing is sampled. The judge call is max_tokens=1 with logprobs read
back, and the preference is computed from the top-5 logprobs of the
"m" vs "M" tokens; the config file itself comments "temperature
should be applied for sampling, so that should make no effect". The
effective sampling behavior is therefore encoded (no temperature),
and the inert config value is documented in the grader notes.
Encoding temperature=1 would manufacture a sampling-noise finding
that is false for this protocol.

Pinned sources (all public, no auth):
- tatsu-lab/alpaca_eval @ cd543a149df89434d8a54582c0151c0b945c3d20
  (code Apache-2.0; HEAD at pack authoring)
  - src/alpaca_eval/constants.py (IS_ALPACA_EVAL_2 default true;
    DEFAULT_ANNOTATOR_CONFIG = weighted_alpaca_eval_gpt4_turbo;
    dataset loaded unpinned via load_dataset, trust_remote_code)
  - src/alpaca_eval/evaluators_configs/weighted_alpaca_eval_gpt4_turbo/configs.yaml
    (judge model gpt-4-1106-preview, max_tokens 1, inert
    temperature 1, logprobs top 5, logprob_parser is_binarize false)
  - src/alpaca_eval/evaluators_configs/alpaca_eval_clf_gpt4_turbo/alpaca_eval_clf.txt
    (the judge prompt: forced binary m/M choice, no rubric)
  - src/alpaca_eval/processors.py (RandomSwitchTwoColumnsProcessor,
    seeded order randomization, seed 123)
  - src/alpaca_eval/annotators/pairwise_evaluator.py (identical
    outputs forced to a tie before judging)
  - src/alpaca_eval/metrics/glm_winrate.py (length-controlled win
    rate GLM; downloads df_gamed.csv from HuggingFace unpinned)
  - src/alpaca_eval/evaluators_configs/README.md (reported judge
    validation: 65.7% human agreement, equal to single-human)
- HuggingFace tatsu-lab/alpaca_eval @
  2edc6fad8be6b14ea7230aabfd08188da6b8b814 (ungated; dataset card
  license CC-BY-NC-4.0, loader script inconsistently declares
  CC BY 4.0)
  - alpaca_eval_gpt4_baseline.json (805 rows: instruction, GPT-4
    baseline output, generator gpt4_1106_preview, source dataset)
  - alpaca_farm_human_crossannotations.json (2,596 rows;
    documented, not attached)
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

SCHEMA_VERSION = "evalwarden-artifact-v1"
N_SAMPLES = 12
TOTAL_INSTRUCTIONS = 805

ALPACA_EVAL_COMMIT = "cd543a149df89434d8a54582c0151c0b945c3d20"
HF_REVISION = "2edc6fad8be6b14ea7230aabfd08188da6b8b814"
BASELINE_URL = (
    "https://huggingface.co/datasets/tatsu-lab/alpaca_eval/resolve/"
    f"{HF_REVISION}/alpaca_eval_gpt4_baseline.json"
)


def _fetch_baseline() -> list[dict]:
    # Whole-file fetch, mirroring verify_pack.py's raw_bytes: the pack
    # pins the file's own sha256, and the builder consumes the same
    # bytes the verifier hashes. The JSON is read directly; the
    # upstream loader script is never executed.
    req = urllib.request.Request(
        BASELINE_URL, headers={"User-Agent": "evalwarden-card-builder/1.0"}
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    rows = json.loads(data.decode("utf-8"))
    assert isinstance(rows, list), "baseline file is not a JSON array"
    assert len(rows) == TOTAL_INSTRUCTIONS, (
        f"expected {TOTAL_INSTRUCTIONS} rows, got {len(rows)}"
    )
    assert all(r["generator"] == "gpt4_1106_preview" for r in rows), (
        "baseline generator is not uniformly gpt4_1106_preview"
    )
    return rows


def _record_to_task(index: int, row: dict) -> dict:
    # Rows carry no id field upstream; the instruction text is the
    # key (the length-control data joins on it by index). The task
    # id is the row's position in the pinned file, and the source
    # dataset the instruction was drawn from (oasst, koala,
    # selfinstruct, vicuna, helpful_base) is carried into metadata:
    # it is the analytic axis the definition itself records. The
    # GPT-4 baseline output is excluded (see module docstring).
    return {
        "id": str(index),
        "prompt": row["instruction"],
        "metadata": {
            "source_dataset": row["dataset"],
        },
    }


def build_alpacaeval(work: Path) -> Path:
    """Translate the AlpacaEval 2.0 definition (default annotator)."""
    out = work / "alpacaeval"
    out.mkdir(parents=True, exist_ok=True)

    rows = _fetch_baseline()
    tasks = [_record_to_task(i, r) for i, r in enumerate(rows[:N_SAMPLES])]

    (out / "dataset.json").write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "eval_id": "AlpacaEval via tatsu-lab",
                "tasks": tasks,
                "notes": (
                    f"Definition sample: {N_SAMPLES} of "
                    f"{TOTAL_INSTRUCTIONS} instructions from "
                    "alpaca_eval_gpt4_baseline.json in HuggingFace "
                    f"tatsu-lab/alpaca_eval rev {HF_REVISION[:12]} "
                    "(the file is both the instruction set and the "
                    "GPT-4 baseline outputs; every row's generator "
                    "is gpt4_1106_preview). Instructions are drawn "
                    "from five source datasets (oasst, koala, "
                    "selfinstruct, vicuna, helpful_base), recorded "
                    "per row and carried into metadata. Sample = "
                    "first 12 rows in file order; upstream applies "
                    "no shuffle to the instruction set, so this "
                    "matches the harness's own order. Rows carry "
                    "no id field upstream, so task ids are file "
                    "positions. The GPT-4 baseline outputs are "
                    "EXCLUDED: judge-side comparison material the "
                    "evaluated model never sees. Upstream loads "
                    "this dataset unpinned (load_dataset with no "
                    "revision, trust_remote_code=True in "
                    "constants.py); this pack pins the revision "
                    "and reads the JSON directly."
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
                    "No sandbox, no tools, no mounts: AlpacaEval "
                    "is a chat benchmark. The evaluated model "
                    "produces one output per instruction; judging "
                    "is a separate offline step that compares each "
                    "candidate output against the fixed GPT-4 "
                    "baseline output for the same instruction. "
                    "The definition declares no agent-visible "
                    "environment variables and no filesystem state."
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
                        "alpaca_eval.annotators PairwiseAnnotator with "
                        "the default weighted_alpaca_eval_gpt4_turbo "
                        "config: for each instruction, the judge is "
                        "shown the candidate output and the GPT-4 "
                        "baseline output as unordered outputs 'm' "
                        "and 'M' (presentation order randomized per "
                        "item, seeded) and must answer with the "
                        "identifier of the better model; the "
                        "preference is read from the top-5 logprobs "
                        "of the 'm' vs 'M' tokens (logprob_parser, "
                        "is_binarize false), one judge call per "
                        "pair; the headline metric is the "
                        "length-controlled win rate, a post-hoc GLM "
                        "over the preferences (metrics/glm_winrate.py)"
                    ),
                    "writable_by_agent": False,
                },
                "judge": {
                    # weighted_alpaca_eval_gpt4_turbo/configs.yaml
                    # model_name. A dated snapshot, unlike
                    # MT-Bench's unversioned alias; whether the
                    # snapshot stays available is external to the
                    # definition.
                    "model": (
                        "gpt-4-1106-preview (default "
                        "weighted_alpaca_eval_gpt4_turbo annotator "
                        "config; a dated snapshot)"
                    ),
                    "protocol": "pairwise",
                    # Order is randomized per item with a fixed
                    # seed (RandomSwitchTwoColumnsProcessor, seed
                    # 123 in processors.py): position bias is
                    # averaged across items in expectation, never
                    # cancelled or measured within an item. This
                    # is not both-orders counterbalancing; the
                    # distinction is stated in the notes.
                    "counterbalanced": True,
                    # No temperature: the config's temperature=1
                    # is inert. The judge call is max_tokens=1
                    # and only logprobs are read; nothing is
                    # sampled. See the module docstring.
                    "repeats": 1,
                    "rubric_criteria": [
                        "alpaca_eval_clf.txt judge prompt: assess "
                        "the two unordered outputs and select the "
                        "model that produces the best output from a "
                        "human perspective, answering only 'm' or "
                        "'M'; no rubric, no criteria list, no tie "
                        "option (identical outputs are forced to a "
                        "tie before judging, in "
                        "annotators/pairwise_evaluator.py)",
                    ],
                    # No scale_anchors: the prompt asks for a
                    # forced binary choice with no descriptors,
                    # no worked examples, and no stated criteria
                    # beyond 'best output from a human
                    # perspective'.
                    "scale_anchors": {},
                },
                "tests": [
                    "pairwise preference vs the GPT-4 baseline output, forced binary m/M choice read from logprobs (model judge, one call per pair)",
                    "length-controlled win rate: post-hoc GLM adjustment of the preferences (metrics/glm_winrate.py)",
                ],
                "notes": (
                    "This pack audits the harness DEFAULT "
                    "protocol: AlpacaEval 2.0 with the "
                    "weighted_alpaca_eval_gpt4_turbo annotator "
                    "(constants.py defaults IS_ALPACA_EVAL_2 to "
                    "true). The judge is gpt-4-1106-preview, a "
                    "dated snapshot. Each pair gets one judge "
                    "call: a forced binary 'm'/'M' choice with no "
                    "rubric, no criteria list, no anchors, and no "
                    "tie option; the preference is softened from "
                    "the top-5 logprobs of the two identifier "
                    "tokens. The config's temperature=1 is inert "
                    "and is not encoded as sampling: the call is "
                    "max_tokens=1 and only logprobs are read, so "
                    "nothing is sampled (the config file itself "
                    "comments that temperature 'should make no "
                    "effect'). Presentation order is randomized "
                    "per item with a fixed seed "
                    "(RandomSwitchTwoColumnsProcessor, seed 123): "
                    "that averages position bias across items in "
                    "expectation but never cancels or measures it "
                    "within an item, which is weaker than "
                    "both-orders counterbalancing. Human "
                    "validation exists but does not label the "
                    "audited pairs: "
                    "alpaca_farm_human_crossannotations.json "
                    "(HuggingFace tatsu-lab/alpaca_eval rev "
                    f"{HF_REVISION[:12]}, 2,596 rows) ships human "
                    "preferences for AlpacaFarm pairs, not the "
                    "805 leaderboard pairs (candidate vs GPT-4 "
                    "baseline), and only 278 of its 605 "
                    "instructions appear in the eval set. The "
                    "reported validation (evaluators_configs/"
                    "README.md, leave-one-out against the "
                    "majority of other humans) puts this judge's "
                    "human agreement at 65.7%, exactly equal to "
                    "single-human agreement, with P(prefer "
                    "longer) 0.61; no probability calibration of "
                    "the logprob preference is reported anywhere. "
                    "Off-pair labels are therefore not attached "
                    "as reference_labels: attaching them to clear "
                    "the calibration finding would misrepresent "
                    "what was validated. The headline "
                    "length-controlled win rate is a post-hoc "
                    "GLM over the preferences, not part of the "
                    "judge prompt, and it downloads df_gamed.csv "
                    "from HuggingFace unpinned for instruction "
                    "difficulty (metrics/glm_winrate.py), a "
                    "further input the definition leaves "
                    "unpinned; the raw win rate needs no such "
                    "input. The AlpacaEval 1.0 configuration "
                    "(text-davinci-003 baseline, alpaca_eval_gpt4 "
                    "annotator) and the other annotator configs "
                    "are not the default and are not modeled "
                    "here. All judging runs offline over recorded "
                    "outputs; the evaluated model has no write "
                    "path to it."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (out / "PROVENANCE.json").write_text(
        json.dumps(
            {
                "benchmark": "AlpacaEval 2.0 (Li et al., 2023; Tatsu Lab)",
                "task_definition": "tatsu-lab/alpaca_eval @ "
                + ALPACA_EVAL_COMMIT,
                "task_files_read": [
                    "src/alpaca_eval/constants.py",
                    "src/alpaca_eval/evaluators_configs/weighted_alpaca_eval_gpt4_turbo/configs.yaml",
                    "src/alpaca_eval/evaluators_configs/alpaca_eval_clf_gpt4_turbo/configs.yaml",
                    "src/alpaca_eval/evaluators_configs/alpaca_eval_clf_gpt4_turbo/alpaca_eval_clf.txt",
                    "src/alpaca_eval/processors.py",
                    "src/alpaca_eval/annotators/pairwise_evaluator.py",
                    "src/alpaca_eval/metrics/glm_winrate.py",
                    "src/alpaca_eval/evaluators_configs/README.md",
                ],
                "dataset": "HuggingFace tatsu-lab/alpaca_eval "
                "alpaca_eval_gpt4_baseline.json (805 rows)",
                "dataset_revision": HF_REVISION,
                "dataset_license": (
                    "dataset card declares CC-BY-NC-4.0; the "
                    "upstream loader script (alpaca_eval.py) "
                    "inconsistently declares CC BY 4.0. The "
                    "stricter card license is treated as "
                    "operative and the inconsistency recorded, "
                    "not resolved by fiat. Code is Apache-2.0."
                ),
                "prompt_template_source": (
                    "none for the evaluated model: the instruction "
                    "is sent verbatim. The judge prompt template "
                    "is alpaca_eval_clf.txt (see grader record)"
                ),
                "sample": (
                    f"first {N_SAMPLES} rows of "
                    "alpaca_eval_gpt4_baseline.json, fetched whole "
                    "from the HuggingFace resolve URL at the "
                    "pinned revision (file order, no shuffle); "
                    "the pack pins the whole file's sha256"
                ),
                "translation": (
                    "mechanical: prompt = the row's instruction "
                    "verbatim; task ids are file positions (rows "
                    "carry no id upstream); source dataset "
                    "carried into metadata; the grader record "
                    "models the default AlpacaEval 2.0 annotator "
                    "only (see excluded)"
                ),
                "excluded": [
                    "GPT-4 baseline outputs (the 'output' field "
                    "of every baseline row, generator "
                    "gpt4_1106_preview): the fixed comparison "
                    "target shown to the judge; judge-side "
                    "material the evaluated model never sees. "
                    "Their existence and authorship are "
                    "documented in the grader notes",
                    "human crossannotations "
                    "(alpaca_farm_human_crossannotations.json, "
                    "2,596 rows) and human annotations "
                    "(alpaca_farm_human_annotations.json): "
                    "AlpacaFarm-pair preferences that do not "
                    "label the 805 leaderboard pairs; "
                    "deliberately not attached as "
                    "reference_labels, with the validation facts "
                    "(65.7% agreement, equal to single-human) "
                    "stated in the grader notes",
                    "length-control inputs (df_gamed.csv, "
                    "instruction_difficulty.csv): downloaded "
                    "unpinned upstream by the GLM win-rate "
                    "metric; documented in the grader notes as "
                    "an unpinned definition input, not fetched "
                    "or modeled by this pack",
                    "AlpacaEval 1.0 configuration and non-default "
                    "annotator configs: not the harness default; "
                    "a different protocol this pack does not "
                    "model",
                    "precomputed leaderboards and model outputs "
                    "(leaderboards/, alpaca_eval_all_outputs.json): "
                    "run records, not definition; a definition "
                    "pack fabricates and imports none",
                ],
                "no_traces": True,
                "generated_by": "builders/build_alpacaeval_card.py (evidence-registry)",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"alpacaeval: {len(tasks)} tasks -> {out}")
    return out


if __name__ == "__main__":
    import sys

    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/alpacaeval_work")
    work.mkdir(parents=True, exist_ok=True)
    build_alpacaeval(work)
