# AML/KYC Pilot

A synthetic-data, real-time AML/KYC operations prototype for banks. It combines transaction monitoring, sanctions/KYC screening, investigation assistance, document comparison, and a human-review workflow while keeping final decisions with authorized analysts and supervisors.

> **Important:** This repository is a pilot and engineering demonstration. It is not approved for production banking data. Use synthetic data only until a bank completes security, privacy, model-risk, regulatory, and operational validation.

## What it does

- Ingests account-keyed transactions through Kafka/Redpanda.
- Persists transactions and append-only audit events in PostgreSQL.
- Scores activity with explainable rules and emits alerts.
- Screens onboarding identities and first-seen outbound counterparties against a versioned watchlist snapshot.
- Produces advisory investigation narratives with evidence references.
- Provides an analyst console for disposition, investigation notes, document comparison, and review queues.
- Enforces a human-in-the-loop gate: analysts recommend, supervisors independently review, and the system does not automatically block payments, close cases, or file SARs.
- Includes a local Windows pilot for demonstrating the workflow without Docker.

## Current validation

The synthetic runtime has been validated with:

| Check | Result |
| --- | ---: |
| Integration suite | 402 passed |
| Targeted pilot/security tests | 65 passed |
| Alert latency p95 | 242.7 ms |
| Persisted-event throughput | 59.85 events/sec |
| Persistence | 3,600 / 3,600 events |
| Authenticated analyst console | HTTP 200 |

These results are synthetic benchmark results, not a bank production SLA.

## Architecture

```mermaid
flowchart TD
    A["Bank or synthetic events"] --> B["Kafka / Redpanda"]
    B --> C["Rule scorers"]
    C --> D["PostgreSQL + audit"]
    C --> E["Investigation agent"]
    E --> F["Analyst console"]
    F --> G["Analyst recommendation"]
    G --> H["Independent supervisor review"]
    H --> I["Audited outcome"]
```

See [docs/architecture.md](docs/architecture.md) for the detailed topology and [docs/bank-pilot.md](docs/bank-pilot.md) for the proposed pilot boundaries.

## Quick start with Docker Desktop

Use PowerShell from the repository directory:

```powershell
docker context use desktop-linux
docker compose up -d --no-build
docker compose run --rm ingest seed
docker compose ps
```

Open:

- API documentation: http://localhost:8000/docs
- Analyst console: http://localhost:8000/console

Demo analyst credentials are stored in `secrets/demo/analysts`. They are synthetic and must be replaced before any shared deployment.

Run the focused test suite:

```powershell
docker compose run --rm --entrypoint python ingest -m pytest -q
```

Stop the stack:

```powershell
docker compose down
```

If `docker compose up --build` cannot reach Docker Hub because of a local registry TLS/certificate problem, use the cached-image command above or fix Docker Desktop trust configuration before rebuilding.

## Windows local pilot

For a lightweight synthetic walkthrough:

```powershell
python -m pip install -r requirements-pilot.txt
.\\Start-Pilot.cmd
```

Open http://127.0.0.1:8765/.

The pilot stores synthetic state in `state/pilot.sqlite3` and simulates roles locally. It is useful for demonstrating:

1. Analyst alert review and investigation.
2. Evidence-backed recommendation and rationale.
3. Supervisor return, reassignment, or approval.
4. Review timing and control-report output.

The pilot does not provide bank authentication, production encryption, OCR authenticity validation, or a live external model connection.

## Human review and safety controls

The prototype deliberately keeps consequential actions outside autonomous agents:

- AI output is labeled and requires human review.
- Recommendations must include evidence and rationale.
- Supervisor approval is separate from analyst authorship.
- Review history is append-only and version checked.
- Stale or expired evidence receipts are rejected.
- Duplicate decisions are rejected.
- Agents cannot update or delete audit records, block transactions, close cases, or submit regulatory reports.
- Private deployment overlays support separate payment encryption keys, local OCR/model paths, managed key wrapping, and operational control reports.

Read [docs/private-deployment.md](docs/private-deployment.md) before testing protected synthetic data. Read [docs/demo-runbook.md](docs/demo-runbook.md) for the end-to-end demonstration.

## Amazon Bedrock mode

For an AWS-hosted pilot, set \`LLM_MODE=bedrock\` and provide an IAM role to the investigator task. Do not place AWS access keys in \`.env\`, Compose secrets, or the image. The role should be restricted to the approved Bedrock model and region.

\`\`\`powershell
$env:AWS_REGION="us-east-1"
$env:BEDROCK_MODEL_ID="<approved-model-id>"
$env:LLM_MODE="bedrock"
docker compose up -d
\`\`\`

The Bedrock client uses the ambient AWS credential chain and supports optional Guardrails through \`BEDROCK_GUARDRAIL_ID\` and \`BEDROCK_GUARDRAIL_VERSION\`. For bank deployments, connect through a Bedrock Runtime VPC endpoint, enable CloudTrail/KMS controls, minimize evidence sent to the model, and keep analyst/supervisor approval mandatory. Start with synthetic data and complete AWS, privacy, residency, and model-risk validation before customer data.

## Security and deployment boundaries

The default Compose stack is a local synthetic demo:

- HTTP Basic authentication is loopback-only demo authentication.
- Default credentials and Compose secrets are not production credentials.
- External model calls are not enabled by default.
- The default investigator uses an offline deterministic stub.
- Real bank data must remain inside an approved bank-controlled environment.
- Production deployment requires an identity provider, TLS, network egress policy, secret/KMS integration, encryption at rest, retention controls, monitoring, incident response, model evaluation, and regulatory sign-off.

See [docs/private-deployment.md](docs/private-deployment.md) and [docs/hackathon-submission.md](docs/hackathon-submission.md).

## Repository guide

- `api.py` — authenticated FastAPI API and console routes
- `pipeline.py` — ingestion, scoring, and audit flow
- `investigator.py` — evidence-grounded advisory investigation worker
- `kyc.py` — onboarding and screening logic
- `review_agents.py`, `review_gate.py` — human-review workflow
- `pilot.py` — local Windows synthetic pilot
- `compose.yaml` — local Docker stack
- `compose.private.yaml`, `compose.kms.yaml` — private-pilot overlays
- `docs/` — architecture, runbook, deployment, and submission documentation
- `tests/` — unit, integration, security, and workflow tests

## License and use

This code is provided for evaluation and pilot development. Before connecting any bank system or personal data, complete legal review, threat modeling, penetration testing, privacy review, model-risk review, and operational acceptance.
