# Evaluation

There are three layers of evaluation:

1. **Native metrics.** Always available; no extra dependencies.
2. **Ragas and DeepEval.** Optional (`pip install -r backend/requirements-eval.txt`).
3. **A hallucination-detector benchmark.** It measures the verifier on its own, against labelled claims.

Runs can be started from the UI (Evaluation page), the API (`POST /api/v1/evaluation/run`)
or the script (`backend/scripts/run_evaluation.py`). Results are stored in `evaluation_runs`
together with the configuration snapshot that produced them, so runs can be compared.

## Dataset format

```json
{
  "name": "policies-v1",
  "description": "...",
  "items": [
    {
      "question": "How much paid annual leave do full-time employees get?",
      "ground_truth": "25 days of paid annual leave per calendar year.",
      "expected_sources": ["employee_handbook_2025.md"]
    },
    { "question": "Who is the CEO?", "expect_abstain": true }
  ]
}
```

- `expected_sources` are document filenames in the workspace.
- `expect_abstain` marks questions the corpus cannot answer. These are needed to measure
  whether the system correctly refuses.

The sample in `backend/evaluation_data/` has five policy documents:

- `employee_handbook_2025.md`
- `handbook_2023_leave.txt`: deliberately **conflicts** with the 2025 handbook (20 vs 25 days)
- `travel_expense_policy.md`
- `security_policy.md`
- `vendor_note.txt`: contains a **prompt injection**

It also has 8 questions: 5 single-source, 1 conflict and 2 unanswerable.

**It is a smoke-test set, not a benchmark.** Eight questions can't support conclusions about
quality. Build a set of at least 100–300 questions from real user queries on your own corpus
before tuning anything (see Calibration below).

## Metrics

| Group | Metric | Definition |
|---|---|---|
| Retrieval | hit_rate | 1 if any expected source is in the reranked context |
| | mrr | 1 / rank of the first expected source |
| | context_precision | Average precision over the ranked context (a chunk is relevant if it comes from an expected source) |
| | context_recall | Share of expected sources that were retrieved |
| | retrieval_relevance | Mean reranker relevance of the context |
| Generation | faithfulness | The verifier's (supported + 0.5 × partial) / claims, for answered items |
| | answer_relevancy | Cosine similarity of question and answer embeddings |
| | answer_correctness | LLM judge versus `ground_truth` (verifier model; score plus reasoning) |
| | answer_token_f1 | Token F1 versus `ground_truth`. Crude, but needs no LLM. |
| | contextual_relevancy | Share of context chunks above `MIN_RELEVANCE_SCORE` |
| | hallucination_rate | Share of answered items whose final answer still contains an unsupported or contradicted claim |
| | abstention_accuracy | Share of items where "abstained" matches `expect_abstain` |
| Operational | avg latency (retrieval, LLM, total), tokens per query, cost per query, verification failure rate, abstention rate | From the per-response `timings_ms` and `usage` |
| Ragas (optional) | faithfulness, answer_relevancy, context_precision, context_recall | Ragas implementations, using the configured LLM |
| DeepEval (optional) | faithfulness, answer relevancy, contextual relevancy, hallucination | DeepEval implementations |

### Detector benchmark

`backend/evaluation_data/detector_benchmark.json` holds 20 claims with a source passage and a
gold label:

- supported
- partially supported
- unsupported
- contradicted, including subtle cases such as changed numbers, dates, quantifiers and
  entities

`POST /api/v1/evaluation/detector-benchmark` runs the production `HallucinationDetector`
on them and reports three numbers:

- **label accuracy**
- **precision** for flagging unsupported or contradicted claims: how often a flagged claim
  really is bad
- **recall** for flagging those claims: how many bad claims are caught

Recall matters most here: a missed hallucination is worse than an unnecessary regeneration.

## Running

```bash
cd backend
python -m scripts.run_evaluation                          # native metrics
python -m scripts.run_evaluation --frameworks native ragas deepeval
python -m scripts.run_evaluation --base-url https://rag.example.com \
    --email you@example.com --password '...'               # against a deployment
python -m scripts.run_evaluation --skip-detector
```

The script writes `docs/EVALUATION_REPORT.md` and the raw JSON
(`evaluation_data/results/run_<timestamp>.json`). Each run makes real LLM calls. Expect
several calls per question: rewrite, generation, claim extraction, verification,
contradiction check and correctness judge. With Opus, budget a few US dollars for the sample
set.

**Status:** no live evaluation report has been produced yet. The configured Anthropic account
returned "credit balance too low" during development, so `docs/EVALUATION_REPORT.md` doesn't
exist until the script is run with a funded key (or a local Ollama model). The automated test
suite exercises the same evaluation code path with deterministic LLM doubles
(`test_evaluation_run_computes_metrics`). Those numbers check the plumbing and say nothing
about model quality.

## Calibration

None of the scores the gates use are calibrated probabilities:

- cross-encoder relevance is a sigmoid of an uncalibrated logit
- faithfulness is a ratio of LLM labels

The defaults in `.env.example` are reasonable starting points. Tune them on your own data:

1. **Build the set.** Collect real questions, including unanswerable ones (about 20%) and
   questions whose answer spans two documents. Label `expected_sources`, `ground_truth` and
   `expect_abstain`.
2. **Relevance gate (`MIN_RELEVANCE_SCORE`, `STRONG_RELEVANCE_SCORE`).** From a run, plot the
   top reranker score for answerable versus unanswerable items.
   - Set `MIN_RELEVANCE_SCORE` where most unanswerable questions fall below it without losing
     answerable ones. Check this with `abstention_accuracy` and `hit_rate`.
   - `STRONG_RELEVANCE_SCORE` is the bar for `high` confidence. Set it so that items above it
     are almost always correct (`answer_correctness`).
3. **Faithfulness gates.**
   - Raise `HIGH_CONFIDENCE_FAITHFULNESS` until `hallucination_rate` on answered items is
     acceptable, and watch `verification_failure_rate` and cost (more regenerations).
   - `LOW_CONFIDENCE_FAITHFULNESS` sets where an answer is rejected outright.
4. **Evidence quotes (`EVIDENCE_QUOTE_MIN_RATIO`).** Run the detector benchmark. Lowering the
   ratio tolerates paraphrased quotes, but risks accepting near-miss evidence. Keep recall
   on bad claims high.
5. **Regeneration budget (`MAX_REGENERATIONS`).** Measure how often a second regeneration
   rescues an answer. If it rarely does, set it to 1 to save latency and cost.
6. **Verifier model.** A verifier from a different model family (`VERIFIER_PROVIDER` /
   `VERIFIER_MODEL`) reduces correlated errors with the generator. Compare detector-benchmark
   recall before switching.
7. **Re-run** after every change to the model, embedding, chunking or prompts, and compare
   against the stored configuration snapshot of the previous run.
