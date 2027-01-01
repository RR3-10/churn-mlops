# Cost estimate

What it costs to run this service: today on minikube, and in a small cloud production setup.
Prices are approximate pay-as-you-go list prices (Azure, East US, 730 hours per month, late 2026).
Check them in the [Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/) before using them for a decision.

## What the service needs

| Item | Per pod | 2 replicas |
|---|---|---|
| CPU request / limit | 0.1 / 0.5 vCPU | 0.2 / 1.0 vCPU |
| Memory request / limit | 256 / 512 MiB | 512 MiB / 1 GiB |
| Image size | ~680 MB (pandas, scikit-learn, scipy) | stored once |
| Model | ~100 KB, p95 ≈ 8 ms per prediction | |

Measured: one prediction takes about 8 ms of model time, so one pod handles roughly 30 to 50 requests per
second. Our expected load (about 1 million predictions a month, or ~0.4 per second on average, with peaks of a
few per second) is far below one pod. The second replica is there for **availability**, not for load.

## Scenario 1: what we run now (minikube on a laptop)

| Item | Cost per month |
|---|---|
| minikube, Argo CD, MLflow (SQLite) on a student laptop | $0 |
| GitHub Actions (public repository: free minutes) | $0 |
| GHCR image storage (public package) | $0 |
| **Total** | **$0** |

## Scenario 2: small cloud production (recommended first step)

| Item | Choice | Cost per month |
|---|---|---|
| Kubernetes control plane | AKS Free tier | $0 |
| Worker node | 1 × B2s (2 vCPU, 4 GiB), fits both pods + system pods | ~$30 |
| Load balancer + public IP | Standard LB, 1 static IP | ~$22 |
| MLflow tracking server | 1 × B1s VM + SQLite on its disk | ~$8 |
| Model artifacts | Blob storage, < 5 GB | ~$1 |
| Logs | Log Analytics, ~1 GB ingested | ~$3 |
| CI and image registry | GitHub Actions + GHCR (public) | $0 |
| **Total** | | **~$64 per month** |

At 1 million predictions a month that is about **$0.06 per 1,000 predictions**.

## Scenario 3: highly available production

| Item | Change from scenario 2 | Cost per month |
|---|---|---|
| Control plane | AKS Standard tier (uptime SLA) | ~$73 |
| Worker nodes | 2 × B2s in two availability zones, so a node can fail too | ~$61 |
| Load balancer, MLflow, storage, logs | as above, logs ~3 GB | ~$38 |
| **Total** | | **~$172 per month** |

## Where the money goes, and how to spend less

| Lever | Saving | Trade-off |
|---|---|---|
| Spot nodes for the API | up to ~60–80% of node cost | Nodes can be taken away. OK with 2 replicas and a PDB |
| 1-year reserved instance | roughly 30–40% of node cost | Commitment for a year |
| Scale to 1 replica at night | ~25% of node time | No redundancy at night |
| Smaller image (drop pandas at serving time) | faster pulls, less storage | More code to maintain |
| Run MLflow only when training | ~$8 | No UI between trainings |

## What we chose and why

We run scenario 1 for the course. If this went live, **scenario 2 is enough** for the expected load. The
cheapest real risk to fix first is a node failure, so the step after that is a second node (+$30), well
before paying for the Standard tier.

---

# Project Part 2: the LLM assistant

All numbers in this part are **measured** on our setup unless marked as a price assumption: `qwen2.5:3b`
(Q4_K_M) on Ollama, 4 vCPU and 16 GiB RAM, no GPU (the size of an Azure B4s v2 VM or a GitHub runner).
Tools: `python -m eval.run_eval` (25 golden questions), `scripts/load_test.py`, `scripts/measure_cost.py`.

**Price assumption:** one Azure **B4s v2** (4 vCPU, 16 GiB), Linux, pay-as-you-go: **$0.1664 per hour**
(twice the B2s v2 price used in Lab 5; check it in the Azure pricing calculator). Ollama answers one
question at a time (`OLLAMA_NUM_PARALLEL=1`), so the VM's time is the cost.

## What the assistant needs

| Component | Requests / limits | Notes |
|---|---|---|
| Ollama + qwen2.5:3b | 1 CPU, 3 GiB / 4 CPU, 6 GiB | uses all 4 CPUs while answering; model 1.9 GB on a 10 GiB volume |
| churn-agent × 2 | 50m, 128 MiB / 500m, 256 MiB each | almost idle: it waits for the LLM |
| Jaeger | 50m, 128 MiB / 500m, 512 MiB | in-memory traces |
| Prometheus, Grafana, Alertmanager | ~0.3 CPU, ~1 GiB | kube-prometheus-stack, 2 days of data |

## Unit costs (measured)

| Unit | Measured | Cost |
|---|---|---|
| One policy question (1 LLM call) | ~6 s, ~750 prompt + ~30 completion tokens | ~$0.00028 |
| One prediction question (2 LLM calls + `/predict`) | ~20 s, ~2,300 prompt + ~110 completion tokens | ~$0.00092 |
| **Average question (golden set mix)** | **10.2 s, 1,367 prompt + 62 completion tokens** | **$0.47 per 1,000 questions** |
| 1 million tokens | ~2 h of VM time (~140 tokens per second) | **$0.33 per 1M tokens** |
| Blocked request (injection, too long) | < 1 ms, 0 tokens | ~$0 |
| Capacity of one VM | ~355 questions per hour | |

The LLM is ~99% of the time and of the cost (Jaeger trace: two `llm.chat` spans of 6.9 s and 16.3 s around a
0.2 s `/predict` call). **Prompt tokens are 95% of the tokens**: the system prompt, the retrieved sections and
the tool schema, sent again on every call.

## Monthly cost

| Scenario | Cost per month |
|---|---|
| Course: minikube on a laptop, CI on GitHub (public repo) | $0 |
| LLM VM always on (730 h) + Part 1 scenario 2 (~$64) | ~$121 + $64 = **~$185** |
| LLM VM only in working hours (8 h × 22 days = 176 h, scheduled scale-to-zero) | ~$29 + $64 = **~$93** |

At a realistic volume for a retention team (~300 questions a day, ~9,000 a month) the always-on VM is busy
only ~3.5% of the time (9,000 × 10.2 s = 25.5 h of 730 h): the real cost is then **~$13 per 1,000 questions**, not $0.47. **Idle time, not tokens,
is what we pay for**, so the first saving is to switch the LLM off when nobody works.

## The optimisation we measured: a response cache

Many questions repeat (the same policy questions every day). With `CACHE_TTL_S=600` a repeated question within
10 minutes is answered from memory: no LLM call, 0 tokens, milliseconds. Measured with
`scripts/load_test.py --requests 40 --concurrency 1` (the 25 golden questions, then 15 of them again), same
code and model, cache off and then on:

| | Cache off (`CACHE_TTL_S=0`) | Cache on (`CACHE_TTL_S=600`) | Change |
|---|---|---|---|
| Wall time for 40 questions | 489 s | 276 s | **−44%** |
| LLM tokens processed (Prometheus `agent_llm_tokens_total`) | 51,940 | 28,591 | **−45%** |
| Cost per 1,000 questions (wall time × VM price) | $0.57 | $0.32 | **−44%** |
| Cache hit rate | | 15 of 35 answered questions (43%) | |
| Errors | 0 | 0 | |
| Quality | the same answers: a hit returns the stored answer | | |

So we turned it on (`k8s/agent-config.env`). The hit rate in real use will be lower than in this test;
the dashboard panel "Response cache hit rate" shows the real value, and the saving is proportional to it.

**Trade-offs we accept:** an answer can be up to 10 minutes old (a deploy restarts the pods and clears the
cache, so a knowledge change is never served stale for long); predictions are cached by question text, so the
same customer description gets the same answer for 10 minutes; each of the 2 pods has its own cache (a shared
Redis would roughly double the hit rate, for one more service to run). Answers given while `/predict` was down
are never cached.

## What we tried and did not keep

| Change | Measured | Decision |
|---|---|---|
| Retrieve 2 sections instead of 3 (`RAG_TOP_K=2`) | prompt tokens −9% (1,367 → 1,238), quality the same (96%), latency +6% (10.2 → 10.8 s, within noise) | **Rejected**: no measurable saving on CPU, and 3 sections give the model more context |
| Smaller model `qwen2.5:1.5b` | cost −50% ($0.24 per 1,000), quality 80%, skips the tool in 3 of 5 predictions | **Rejected**: the eval gate would block it ([MODEL_MEMO.md](docs/MODEL_MEMO.md)) |
| `llama3.2:3b` | cost +64% ($0.77 per 1,000), quality 88% | **Rejected** |

## Next savings, in order

1. Scale Ollama to zero outside working hours (−75% of the VM cost; first question of the day waits ~10 s
   for the model to load).
2. A shared cache (Redis) once there are many users.
3. A GPU node only if volume grows past ~350 questions an hour (one CPU VM's capacity): it is roughly 10×
   faster but costs several times more per hour (check current GPU VM prices).
