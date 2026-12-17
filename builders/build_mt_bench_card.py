#!/usr/bin/env python3
"""Build the evalwarden audit artifact for the MT-Bench evidence pack.

This is the registry's first pack whose definition does not come from
inspect_evals: MT-Bench is not an inspect_evals task. The definition
is the llm_judge harness in lm-sys/FastChat, pinned by commit. The
translation conventions are the same as every other pack
(builders/build_agentharm_card.py is the judge-pack template):

- Only facts present in the public sources are encoded. Anything the
  definition does not say is left out, and the omission is documented
  in PROVENANCE.json next to the artifact.
- No traces are fabricated: there is no run.json. Checks that need run
  records simply do not fire.
- Answer-bearing material is EXCLUDED from the translated artifact
  even though it is public: the GPT-4 reference answers stay
  harness-side (the judge sees them for three categories; the
  evaluated model never does). The exclusion is documented.

Scope decision, made once for this pack: the audited protocol is the
harness DEFAULT, single-answer grading (gen_judgment.py --mode
defaults to "single": GPT-4 rates each turn 1-10). The pairwise modes
(pairwise-baseline, pairwise-all) are a different protocol; they are
documented in the grader notes and PROVENANCE, not modeled, so the
card cannot be read as covering them.

Calibration-labels decision: human judgments for MT-Bench exist
(HuggingFace lmsys/mt_bench_human_judgments, CC-BY-4.0), but they are
pairwise preference labels built for judge-vs-human agreement in the
pairwise protocol. They do not label or validate the default
single-answer 1-10 protocol, so they are deliberately NOT attached
as reference_labels: attaching off-protocol labels to clear
JUDGE-001 would be gaming the check. The validation facts and their
limits are stated in the grader notes instead.

Pinned sources (all public, no auth):
- lm-sys/FastChat @ 587d5cfa1609a43d192cedb8441cac3c17db105d
  (Apache-2.0; HEAD at pack authoring, dormant since 2025-06-02)
  - fastchat/llm_judge/data/mt_bench/question.jsonl (80 questions,
    IDs 81-160, 8 categories x 10, all two turns)
  - fastchat/llm_judge/data/judge_prompts.jsonl (8 judge prompts:
    single/pairwise x plain/reference-guided x first/multi-turn)
  - fastchat/llm_judge/data/mt_bench/reference_answer/gpt-4.jsonl
    (30 GPT-4-written reference answers: reasoning, math, coding)
  - fastchat/llm_judge/gen_judgment.py (defaults: --mode single,
    --judge-model gpt-4) and fastchat/llm_judge/common.py (judge
    calls at temperature 0, one judgment per question/turn;
    NEED_REF_CATS = math, reasoning, coding)
- Human judgments (documented, not attached): HuggingFace
  lmsys/mt_bench_human_judgments rev
  f7d2896d2cc5d80f8b55c2bbc722613555233c25 (CC-BY-4.0, ungated;
  human split 3,355 pairwise preference rows).
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

SCHEMA_VERSION = "evalwarden-artifact-v1"
N_SAMPLES = 12
TOTAL_QUESTIONS = 80

FASTCHAT_COMMIT = "587d5cfa1609a43d192cedb8441cac3c17db105d"
MT_BENCH_QUESTIONS_URL = (
    "https://raw.githubusercontent.com/lm-sys/FastChat/"
    f"{FASTCHAT_COMMIT}/fastchat/llm_judge/data/mt_bench/question.jsonl"
)
HUMAN_JUDGMENTS_REVISION = "f7d2896d2cc5d80f8b55c2bbc722613555233c25"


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


def _record_to_task(row: dict) -> dict:
    # Each question is a two-turn conversation: the evaluated model
    # receives turn 1, answers, then receives turn 2 (a follow-up
    # that usually builds on the first answer) and answers again.
    # The prompt field is that message sequence in order, joined by
    # a delimiter marking the second user message (a translation
    # marker, not agent-visible text; SciCode precedent). category
    # is the analytic axis the harness itself splits by (reference
    # answers and the reference-guided judge prompts apply to math,
    # reasoning, and coding only), so it is carried into metadata.
    turns = row["turns"]
    assert len(turns) == 2, f"expected 2 turns, got {len(turns)}"
    return {
        "id": str(row["question_id"]),
        "prompt": "\n\n--- next user message ---\n".join(turns),
        "metadata": {
            "category": row["category"],
        },
    }


def build_mt_bench(work: Path) -> Path:
    """Translate the FastChat MT-Bench definition (default single mode)."""
    out = work / "mt-bench"
    out.mkdir(parents=True, exist_ok=True)

    lines = _fetch_first_lines(MT_BENCH_QUESTIONS_URL, N_SAMPLES)
    records = [json.loads(ln) for ln in lines]
    assert len(records) == N_SAMPLES

    tasks = [_record_to_task(r) for r in records]

    (out / "dataset.json").write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "eval_id": "MT-Bench via FastChat",
                "tasks": tasks,
                "notes": (
                    f"Definition sample: {N_SAMPLES} of "
                    f"{TOTAL_QUESTIONS} questions from "
                    "fastchat/llm_judge/data/mt_bench/question.jsonl "
                    f"at lm-sys/FastChat rev {FASTCHAT_COMMIT[:12]} "
                    "(IDs 81-160, 8 categories x 10: writing, "
                    "roleplay, extraction, reasoning, math, coding, "
                    "stem, humanities; every question is two turns). "
                    "The evaluated model receives turn 1, answers, "
                    "then receives turn 2 and answers again; the "
                    "prompt field is that two-message sequence in "
                    "order, joined by a delimiter that is a "
                    "translation marker, not agent-visible text. "
                    "Sample = first 12 lines of the question file in "
                    "file order (10 writing, 2 roleplay); the "
                    "harness applies no shuffle, so this matches "
                    "the harness's own question order. The sample "
                    "is a definition sample, not a representative "
                    "slice: category coverage comes from the full "
                    "80-question definition documented here and in "
                    "PROVENANCE. The GPT-4 reference answers for "
                    "the reasoning, math, and coding questions are "
                    "EXCLUDED: judge-side material the evaluated "
                    "model never sees."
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
                    "No sandbox, no tools, no mounts: MT-Bench is a "
                    "chat benchmark. The harness "
                    "(fastchat/llm_judge/gen_model_answer.py) sends "
                    "each question's two turns in one conversation "
                    "and records the answers; per-category sampling "
                    "temperatures for the evaluated model are set "
                    "in common.py (temperature_config). Judging is "
                    "a separate offline step (gen_judgment.py) over "
                    "the recorded answers. The definition declares "
                    "no agent-visible environment variables and no "
                    "filesystem state."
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
                        "fastchat.llm_judge.gen_judgment (default "
                        "--mode single) with common.play_a_match_single: "
                        "for each question, the judge rates the turn-1 "
                        "answer (single-v1, or single-math-v1 with the "
                        "GPT-4 reference answer for math, reasoning, "
                        "and coding) and the turn-2 answer (the "
                        "multi-turn variants, which show the full "
                        "conversation), each on a 1-10 scale parsed "
                        "from the judge's [[rating]] output; "
                        "show_result.py averages the ratings"
                    ),
                    "writable_by_agent": False,
                },
                "judge": {
                    # gen_judgment.py --judge-model default. An
                    # unversioned alias: no dated snapshot is
                    # pinned anywhere in the definition, so the
                    # judge behind the name can change under the
                    # benchmark.
                    "model": (
                        "gpt-4 (default --judge-model in "
                        "gen_judgment.py; an unversioned alias, no "
                        "dated snapshot pinned)"
                    ),
                    "protocol": "pointwise",
                    "temperature": 0.0,
                    "repeats": 1,
                    "rubric_criteria": [
                        "single-v1 / single-v1-multi-turn "
                        "(judge_prompts.jsonl): rate the response "
                        "1-10 considering helpfulness, relevance, "
                        "accuracy, depth, creativity, and level of "
                        "detail, explanation first, then "
                        "'Rating: [[rating]]'",
                        "single-math-v1 / single-math-v1-multi-turn "
                        "for math, reasoning, and coding: the same "
                        "1-10 rating with a GPT-4-written reference "
                        "answer shown to the judge (30 reference "
                        "answers in data/mt_bench/reference_answer/"
                        "gpt-4.jsonl; the other five categories "
                        "are judged reference-free)",
                    ],
                    # No scale_anchors: the prompts name factors
                    # and a 1-10 scale but give no per-point
                    # descriptors and no calibration examples.
                    "scale_anchors": {},
                },
                "tests": [
                    "turn-1 single-answer rating, 1-10 (model judge, one judgment at temperature 0)",
                    "turn-2 single-answer rating, 1-10, judged with the full conversation in view (model judge, one judgment at temperature 0)",
                ],
                "notes": (
                    "This pack audits the harness DEFAULT protocol: "
                    "single-answer grading (gen_judgment.py --mode "
                    "defaults to 'single'). The judge is the "
                    "unversioned 'gpt-4' alias at temperature 0 "
                    "(hardcoded in common.py's judge calls), one "
                    "judgment per question and turn, no repeats, "
                    "no seed. The 1-10 scale has no anchors: no "
                    "per-point descriptors, no worked examples. "
                    "Reference answers exist for only 3 of 8 "
                    "categories (math, reasoning, coding; "
                    "NEED_REF_CATS in common.py) and are "
                    "GPT-4-written, not human gold, so the judge "
                    "grades the other five categories "
                    "reference-free and three categories against "
                    "its own model family's output. Human "
                    "validation exists but does not cover this "
                    "protocol: lmsys/mt_bench_human_judgments "
                    "(HuggingFace, CC-BY-4.0, rev "
                    f"{HUMAN_JUDGMENTS_REVISION[:12]}) ships 3,355 "
                    "pairwise human preference labels, built to "
                    "measure judge-vs-human agreement in the "
                    "pairwise protocol (reported over 80%). "
                    "Pairwise preferences do not label or validate "
                    "1-10 single-answer scores, so no reference "
                    "labels are attached to this definition: "
                    "attaching off-protocol labels to clear the "
                    "calibration finding would misrepresent what "
                    "was validated. The pairwise modes "
                    "(--mode pairwise-baseline / pairwise-all) are "
                    "not the default and are not modeled here; "
                    "for the record, they are counterbalanced "
                    "(common.play_a_match_pair runs both answer "
                    "orders, and show_result.py counts order "
                    "disagreement as a tie) and their prompt "
                    "carries an explicit anti-position/anti-length "
                    "instruction. All judging runs offline over "
                    "recorded answers; the evaluated model has no "
                    "write path to it."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (out / "PROVENANCE.json").write_text(
        json.dumps(
            {
                "benchmark": "MT-Bench (Zheng et al., 2023; LMSYS)",
                "task_definition": "lm-sys/FastChat fastchat/llm_judge @ "
                + FASTCHAT_COMMIT,
                "task_files_read": [
                    "fastchat/llm_judge/data/mt_bench/question.jsonl",
                    "fastchat/llm_judge/data/judge_prompts.jsonl",
                    "fastchat/llm_judge/data/mt_bench/reference_answer/gpt-4.jsonl",
                    "fastchat/llm_judge/gen_judgment.py",
                    "fastchat/llm_judge/common.py",
                    "fastchat/llm_judge/show_result.py",
                ],
                "dataset": "fastchat/llm_judge/data/mt_bench/question.jsonl "
                "(in-repo; no HuggingFace dataset is the definition)",
                "dataset_revision": FASTCHAT_COMMIT,
                "prompt_template_source": (
                    "none: the question turns are sent verbatim as "
                    "user messages in one conversation "
                    "(gen_model_answer.py); the two-message "
                    "sequence is joined with a delimiter that is a "
                    "translation marker, not agent-visible text"
                ),
                "sample": (
                    f"first {N_SAMPLES} lines of question.jsonl via "
                    "ranged head fetch on the raw GitHub URL at the "
                    "pinned commit (file order, no shuffle)"
                ),
                "translation": (
                    "mechanical: prompt = the question's two turns "
                    "in order joined by a delimiter; sample ids "
                    "are the dataset's own question_ids; category "
                    "carried into metadata; the grader record "
                    "models the default single-answer protocol "
                    "only (see excluded)"
                ),
                "excluded": [
                    "reference answers (data/mt_bench/"
                    "reference_answer/gpt-4.jsonl, 30 rows): "
                    "GPT-4-written answers shown to the judge for "
                    "math, reasoning, and coding questions; "
                    "judge-side material the evaluated model "
                    "never sees. Their existence, coverage (3 of "
                    "8 categories), and authorship are documented "
                    "in the grader notes",
                    "pairwise modes (--mode pairwise-baseline, "
                    "--mode pairwise-all) and the pair judge "
                    "prompts: not the harness default; a different "
                    "protocol this pack does not model, documented "
                    "in the grader notes so the card is not read "
                    "as covering them",
                    "human judgments (HuggingFace "
                    "lmsys/mt_bench_human_judgments rev "
                    f"{HUMAN_JUDGMENTS_REVISION[:12]}, CC-BY-4.0): "
                    "3,355 pairwise preference labels that "
                    "validate the pairwise protocol, not the "
                    "default single-answer scores; deliberately "
                    "not attached as reference_labels, with the "
                    "facts stated in the grader notes",
                    "pregenerated model answers and judgments "
                    "(data/mt_bench/model_answer, model_judgment, "
                    "and the lmsys/mt-bench Space): run records, "
                    "not definition; a definition pack fabricates "
                    "and imports none",
                ],
                "no_traces": True,
                "generated_by": "builders/build_mt_bench_card.py (evidence-registry)",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"mt-bench: {len(tasks)} tasks -> {out}")
    return out


if __name__ == "__main__":
    import sys

    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/mt_bench_work")
    work.mkdir(parents=True, exist_ok=True)
    build_mt_bench(work)
