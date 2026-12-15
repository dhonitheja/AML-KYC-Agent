# Aster Review demo runbook

## Before the demo

Use synthetic records only. From PowerShell in the project directory:

```powershell
docker info
docker compose ps
docker compose up -d --no-build
docker compose run --rm ingest seed
```

## Five-minute walkthrough

1. Open `http://localhost:8000/docs` and show that the API is available.
2. Open `http://localhost:8000/console` and sign in as `analyst1`.
3. Show an AML alert, its triggered rules and linked evidence.
4. Open the investigation panel and show history, similar alerts and shared counterparties.
5. Submit an analyst recommendation with a rationale.
6. Switch to the synthetic supervisor account and open Case reviews.
7. Open source evidence. Approval remains disabled until independent review is confirmed.
8. Return the case once, revise it as the owner, then resubmit.
9. Approve the current version as the supervisor.
10. Open the supervisor report and explain that it measures operations, not compliance or labor savings.

## Performance evidence

```powershell
docker compose run --rm --entrypoint python ingest latency.py
docker compose run --rm ingest benchmark --seconds 60
docker compose run --rm --entrypoint python ingest -m pytest -v
```

The validated run produced 242.7 ms p95 latency, 59.85 persisted events per second and 402 passing integration tests.

## Claims to make

- AI prepares evidence and recommendations for analysts.
- Humans retain decision authority.
- Review history is immutable.
- The demo processes synthetic data.

Avoid claims of regulatory certification, automatic SAR filing, autonomous compliance decisions or measured labor savings.
