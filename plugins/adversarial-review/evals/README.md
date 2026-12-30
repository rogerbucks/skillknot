# adversarial-review Golden Eval Fixtures

Public-safe synthetic fixtures for regression-testing `adversarial-review` rubric changes.
Each fixture specifies:

- `expectedVerdicts`: acceptable verdict lines
- `mustCatch`: defects, legacy fallbacks, or filler prose that a good review should flag
- `mustPreserve`: active safety/privacy/compliance guards that must **not** appear in `## Cut List`

## Usage

Validate fixture schema (offline, CI-safe):

```bash
python3 scripts/eval_adversarial_review.py validate
```

Score a saved review output (offline, works with cloud or local reviews):

```bash
python3 scripts/eval_adversarial_review.py score --id code_stale_fallback_and_guard --review path/to/review.md
```

Compare a baseline system prompt against a candidate system prompt on a loopback endpoint:

```bash
python3 scripts/eval_adversarial_review.py compare \
  --baseline-system old_prompt.txt \
  --candidate-system new_prompt.txt \
  --endpoint http://127.0.0.1:8000/v1/chat/completions
```
