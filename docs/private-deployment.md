# Single-bank synthetic pilot

Use fictitious records only. Default Compose uses Basic auth and plaintext demo records.
The private overlay is a separate deployment. It must never reuse the demo database.
Use a separate host or separate loopback mapping per deployment. Only one stack can
bind the default host port 8000 at a time.

## 1. Gateway identity

A bank-controlled gateway must sign users in, enforce MFA and CSRF protection,
strip any incoming Authorization header and attach a short-lived signed Bearer
token to every upstream request. Terminate TLS at the gateway. Keep the API
loopback-only and disable direct client access. No browser redirect or enrollment
service is provided here. Do not paste tokens into HTML or localStorage.

Configure BANK_ID with 1–48 lowercase ASCII letters, digits or hyphens. Gateway
claims must include an HTTPS issuer matching BANK_ISSUER, a single audience
matching BANK_AUDIENCE, sub, bank_id, amr containing mfa, and integer auth_time,
iat and exp. Token lifetime is at most 900 seconds. Authentication may precede
issuance by at most 3600 seconds. Only RS256 is accepted. The bank gateway must
translate its provider's MFA assurance to this claim contract. Keep its private
signing key outside the application.

Mount these files from secrets/<BANK_ID>/ using an approved secret manager in a pilot.

- gateway.pem contains the RSA public key, at least 2048 bits.
- directory.json maps stable subjects to unique internal usernames and roles.
- data.key holds a versioned KYC key ring. Legacy base64-encoded 32-byte keys are readable.
- payment.key holds a separate payment key ring plus a stable lookup key.
  Preserve all historical versions and the lookup key. Never commit or log these files.

Example directory for fictional users

    {"subject-1":{"name":"reviewer1","role":"analyst"},
     "subject-2":{"name":"checker1","role":"supervisor"}}

Roles come from this directory. Supervisors cannot submit initial recommendations.
Identifier changes affect historical access. Restart the API after configuration
changes and keep the same subject-to-name mapping. No demo Basic fallback is
available in private mode. Gateway files and secrets are excluded from Docker builds.

## 2. Validate a new stack

PowerShell from the repository root, after provisioning the four files

    $env:BANK_ID = "synthetic-a"
    $env:BANK_ISSUER = "https://id.example"
    $env:BANK_AUDIENCE = "aml"
    docker compose -f compose.yaml -f compose.private.yaml config --quiet
    docker compose -f compose.yaml -f compose.private.yaml up --build -d
    docker compose -f compose.yaml -f compose.private.yaml run --rm ingest seed

Use no project name override. Verify the resolved bank project, three volume names,
internal investigator network and API secrets before starting. Migration 009 runs
first as a binding guard. It rejects conflicting deployments and preexisting
activity in unbound databases. It does not migrate legacy plaintext data.
New KYC applications, review results and onboarding subject details are encrypted
using AES-256-GCM with record and purpose binding. The private producer encrypts account and counterparty fields before Kafka.
Stable keyed tokens preserve equality joins, scoring and Redis counters. The screening
worker decrypts the original counterparty for matching. Transaction amounts, times,
identifiers, channels, watchlist entries, notes and operational metadata remain visible.
Tokens expose repeated relationships. This is not full storage encryption. The API process holds the data key. Infrastructure encryption, strong
per-service credentials and per-bank infrastructure controls are still required.

## 3. Local processing

The default private model is the offline stub. For the optional local Ollama service
set PRIVATE_MODEL_MODE=local and add --profile local before up. Image builds require
network access to pull dependencies and weights. Do not combine this deployment
with compose.anthropic.yaml. The investigator rejects other model hosts and
external inference in private mode. Repeated party names get per-packet aliases.
Amounts, dates, transaction IDs and watchlist references remain sensitive.
The API is separate from this inference boundary. Enforce outbound firewall rules
for the whole deployment before any controlled pilot.

### Amazon Bedrock mode

For an AWS-hosted pilot, set `PRIVATE_MODEL_MODE=bedrock` and provide an IAM role to
the investigator task (ECS task role, EKS IRSA role, or EC2 instance profile). Do not
put AWS access keys in `.env`, Compose secrets, or the image. The role should be
restricted to `bedrock:Converse`/`bedrock:InvokeModel` for the approved model in the
approved region. The investigator uses the ambient AWS credential chain.

    $env:AWS_REGION = "us-east-1"
    $env:BEDROCK_MODEL_ID = "<approved-model-id>"
    $env:PRIVATE_MODEL_MODE = "bedrock"
    $env:BEDROCK_PRIVATE_ENDPOINT = "1"
    docker compose -f compose.yaml -f compose.private.yaml up -d

The investigator must reach Bedrock through an AWS PrivateLink interface endpoint
(`com.amazonaws.<region>.bedrock-runtime`) or an explicitly approved egress path.
The default local Compose network is intentionally closed and is not sufficient for
Bedrock until the bank supplies that VPC networking. Optional Guardrails can be
enabled with `BEDROCK_GUARDRAIL_ID` and `BEDROCK_GUARDRAIL_VERSION`. Record the
model ID, region, prompt hash, evidence IDs, latency, and reviewer outcome in the
bank audit system. Start with synthetic data and validate retention, residency,
provider terms, IAM, KMS, CloudTrail, and model-risk controls before customer data.

KYC comparison accepts synthetic English labelled PNG or JPEG pages up to 3 MiB
and six megapixels. Tesseract runs locally with a 12-second timeout. Check the
editable output before sending it to field comparison. No identity verification
is implied. Add independent parser isolation before permitting untrusted files.

## 4. Monitoring and validation

Supervisors see recommendations submitted in the last 30 days, sign-offs, unique
returned cases and median elapsed minutes to approval. Elapsed time includes waiting.
It cannot establish analyst effort, monetary ROI or error rates. The offline preview
shows fixed example counts. Rejected requests log route templates and status codes.
Configure access-log redaction separately, collect logs centrally and test alerting.
There is no automated incident response or SIEM integration.

Run the existing integration suite in the demo project only. It expects demo
credentials. Separately exercise two gateway identities and two independent banks
in staging. Check cross-bank rejection, role separation, key recovery, audit replay,
service isolation, failed approvals, backup restore and performance under load.
No real bank data until those checks and an independent review are complete.

## 5. Versioned local keys

Use an access-controlled directory. On Windows restrict its ACL before staging any
files. For a fresh synthetic bank, after creating secrets/synthetic-a, run

    python stage_keys.py secrets/synthetic-a/data.key v1
    python stage_keys.py secrets/synthetic-a/payment.key v1 --payment

For the next rotation, stage separate files. The tool refuses existing targets and
duplicate versions. It never replaces the mounted files.

    python stage_keys.py secrets/synthetic-a/data-next.key v2 --previous secrets/synthetic-a/data.key
    python stage_keys.py secrets/synthetic-a/payment-next.key v2 --payment --previous secrets/synthetic-a/payment.key

Back up the old rings securely, pause producers, drain consumers, stop the stack
without deleting volumes and promote the staged files under the original names
using the deployment secret manager. Recreate all services before resuming writes.
After rotation verify both old and new records. A rollback must retain every key
used for writes. Rotation applies to new writes only. No historical re-encryption, automated retirement or key recovery is implemented.
The optional AWS overlay wraps existing rings. It does not retire old versions.
Never change the lookup key in place. Existing plaintext payment deployments need
fresh isolated volumes and replay from a trusted source. Do not mix formats on one topic.

## 6. Review operations

The supervisor console polls GET /console/incidents every minute. A five-minute
window flags five authentication failures, three permission denials, ten conflicts
or two service errors across the current process. Counts cap at 1,000 per category.
These are triage signals, not verified incidents. They reset on restart.
Review the restricted server logs before acting. No external notification is sent.

Account connections group shared counterparties across the alert and prior activity,
using up to eight recent counterparties and twenty earlier peer transfers each.
The display links both ends to transaction IDs. Reviewers should validate names and
ownership separately. The note parser recognizes labelled invoice, transfer, wire,
payment and case references plus USD amounts. It is a local pattern matcher.
The original rationale stays authoritative. Neither feature changes the risk score.

## 7. Optional AWS KMS integration

This path requires a bank-managed AWS environment with workload credentials,
two distinct symmetric KMS key ARNs and private KMS connectivity. The internal
worker network in local Compose does not provide that connectivity. The overlay
does not provision IAM roles, endpoints or keys, and never adds an internet-facing
network to the scorer. Keep the default file mode for offline simulations.

A provisioning operator with the SDK installed can wrap the versioned rings.
Use new destination names for each rotation. Never place credentials in Compose
files or use actual client records. In PowerShell after setting BANK_ID, KYC_KMS_ARN
and PAYMENT_KMS_ARN in an authorized provisioning environment, run

    $base = "secrets/$env:BANK_ID"
    $env:RING_KEY_ARN = $env:KYC_KMS_ARN
    python managed_ring.py kyc "$base/data.key" "$base/data-wrapped.key"
    $env:RING_KEY_ARN = $env:PAYMENT_KMS_ARN
    python managed_ring.py payment "$base/payment.key" "$base/payment-wrapped.key"
    docker compose -f compose.yaml -f compose.private.yaml -f compose.kms.yaml config --quiet

The wrapper refuses rings above 4096 bytes and binds each envelope to its bank
and purpose. Use separate provisioning and runtime roles. Give the API decrypt
access to the KYC key only, and the ingestion and scoring services access to the
payment key only. The deployment uses the wrapped files instead of the cleartext
files. Provision cleartext inputs separately and keep them off deployed hosts.
The runtime decrypts into process memory at first use. A provider mismatch or
decryption error fails the operation. Restart processes when changing keys.
Do not assume a key revocation removes keys already held in memory.
This adapter has been tested with a simulated client only.

## 8. Synthetic media and review controls

Submit a fictional company named Larkspur Quay Imports LLC to trigger both an
inquiry and its later closure. Media matching compares names to a small local
list of tagged fictional subjects. Similarity is not the probability of wrongdoing.
No external media service or automatic disposition is involved.
Stored KYC results capture which sources were shown. Replays reuse the original
screening. Changing the corpus requires a separate rescreening workflow.

Parallel transfer candidates require a credit before a debit on each of two
distinct accounts, with matching source and destination names or tokens. The two
ends must differ. No amount linkage or common ownership is inferred. Sampling
limits in section 6 apply. Local note analysis also marks possible company names
by suffix. These heuristics do not constitute a trained financial language model.

The supervisor-only GET /console/control-report computes a rolling 30-day
submission cohort on demand. Counts exclude older submissions even when pending.
Sign-off exceptions include missing evidence hashes, reviewer separation issues
and incomplete review markers. A zero count does not prove regulatory compliance.
The console allows an aggregate JSON download with no case identities or notes.
The offline sample is fixed. Live downloads must follow the bank's retention policy.
