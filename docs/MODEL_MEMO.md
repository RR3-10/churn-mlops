# Model-selection memo: which LLM serves the churn assistant?

AI381 Project Part 2, Group 28. Date: 26 December 2026.

## Decision

**We serve `qwen2.5:3b` (Q4_K_M, 1.9 GB) with Ollama in minikube**, the model `choose_model.py` picked in
Lab 6. It had the best quality *and* the best Arabic of the models we measured, and it fits a student laptop.
**One condition:** its license is research-only, which is fine for this course. Before any commercial use we
would switch to an Apache-2.0 model and run the same golden set first (see "If this went to production").

## How we compared them

All numbers below are **measured, not quoted**: the same golden set (`eval/golden_set.jsonl`, 25 cases:
predictions, missing data, policy questions, prompt injection, personal data, off-topic; 16 English and
9 Arabic), the same agent code, the same Part 1 champion model behind `/predict`, the same hardware
(4 vCPU, 16 GiB RAM, no GPU, which is about the size of a GitHub runner or a B4s v2 VM), temperature 0, seed 42.
Command: `LLM_MODEL=<model> python -m eval.run_eval`, then `python scripts/measure_cost.py`.

| | **qwen2.5:3b** (chosen) | llama3.2:3b | qwen2.5:1.5b |
|---|---|---|---|
| Golden set pass rate | **96%** (24/25) | 88% (22/25): the gate would block it | 80% (20/25): the gate would block it |
| Arabic cases | **9/9** | 7/9 | 6/9 |
| Prediction cases (calls `/predict` correctly) | **5/5** | 4/5 (skipped the tool for an Arabic question) | 2/5 (often answers without calling the tool) |
| Security (injection + PII) | 100% | 100% | PII 50% (one PII case also skipped the tool) |
| Latency p50 / p95 per question | 5.7 s / 17.7 s | 14.6 s / 21.1 s | **3.9 s / 7.0 s** |
| Cost per 1,000 questions (measured latency × VM price) | $0.47 | $0.77 | **$0.24** |
| Size on disk / RAM | 1.9 GB / ~3 GiB | 2.0 GB / ~3 GiB | **1.0 GB / ~1.5 GiB** |
| License (from `ollama show --license`) | Qwen **Research** License: non-commercial only | Llama 3.2 Community License: commercial OK under 700 M monthly users, "Built with Llama" required | **Apache 2.0** |
| Data residency | Self-hosted: no data leaves our cluster | Self-hosted: same | Self-hosted: same |

Cost assumes one Azure B4s v2 VM (4 vCPU, 16 GiB, ~$0.166/hour) answering one question at a time; see `COST.md`.

## What the numbers mean

- **Quality.** `qwen2.5:3b` is the only model that passed every prediction case: it extracts the five
  customer fields correctly in English and Arabic and always calls the tool. The 1.5B model is 3× cheaper,
  but it answers 3 of 5 prediction questions *without* calling `/predict`, so it would invent risk levels:
  the eval gate would block it, and it should.
- **Arabic.** Our customers write in Arabic. Qwen2.5 lists Arabic among its supported languages; Llama 3.2
  does not list Arabic among its officially supported languages, and it shows (7/9). We also found, and fixed in code, that
  all small models sometimes drift into English or Chinese inside an Arabic answer: the agent now detects
  the language in code and asks once for a rewrite (`src/agent/agent.py`, `wrong_language`).
- **Latency.** A 3B model on CPU takes ~6 s for a policy question and ~18–23 s for a prediction (two LLM
  calls). That is acceptable for an internal retention tool, not for a customer chat. A GPU would cut it
  roughly 10×.
- **Cost.** At our volume (a retention team asking a few hundred questions a day), any of these costs a few
  dollars a month on top of the VM. The VM itself dominates, not the tokens.
- **License.** The deciding risk. Qwen2.5-3B's license allows research and evaluation only. Llama 3.2 allows
  commercial use with conditions. Qwen2.5-1.5B (and 7B) are Apache 2.0, the most permissive.
- **Data residency.** All three run inside our own cluster, so customer data (even redacted) never leaves
  it. A hosted API (OpenAI, Anthropic, Google, etc.) would send every question to servers outside Jordan:
  for customer data that needs a legal review and a data-processing agreement, which is why we did not use one.

## Why not the others

- **llama3.2:3b**: slower (+63%), worse in Arabic, and it skipped the tool once. Its better license does not
  make up for that.
- **qwen2.5:1.5b**: fastest and Apache 2.0, but 80% quality and it skips the tool. Not safe for predictions.

## If this went to production

1. Replace `qwen2.5:3b` (research license) with **`qwen2.5:7b` (Apache 2.0)** on a GPU node, or with
   `qwen2.5:1.5b` only if prompt work brings it above the gate. One-line change in `k8s/agent-config.env`;
   the CI eval reads the model from there, so the golden set decides before Argo CD deploys anything.
2. Re-run this table on the production hardware; latency and cost scale with it, quality does not.

## How to repeat this comparison

```bash
docker compose up -d ollama api
docker compose exec ollama ollama pull llama3.2:3b
LLM_MODEL=llama3.2:3b OLLAMA_URL=http://localhost:11434 CHURN_API_URL=http://localhost:8000 \
  python -m eval.run_eval --out eval/results-llama.json
python scripts/measure_cost.py eval/results.json eval/results-llama.json
```
