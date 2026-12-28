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
