# Human review pilot

## Product boundary

Start with one synthetic bank and one investigation team. Sell time saved preparing
evidence and reconciling records. Keep final dispositions with named bank employees.
The product records review outcomes only. It cannot transfer funds, freeze accounts,
approve customers, send information requests or submit regulatory reports.

## Proposed SaaS architecture

Deploy a dedicated data plane per bank in its own network. Each bank controls its
database, event stream, watchlist snapshots, encryption keys, model endpoint, backups
and evidence retention. The shared control plane should distribute signed releases
and collect only bank-approved aggregate service metrics. Exclude transaction IDs,
identities, case notes, prompts and generated text from shared logs and telemetry.
The private Compose overlay provisions named volumes and an identity boundary for one synthetic bank. It has no shared control plane. Never mix banks in one deployment.

Keep the stub as the default. Disable external model providers and tracing for a
private pilot. Enforce egress policy independently at the network boundary.
Require explicit bank authorization for any future external inference. Treat model
output and document text as untrusted. The model gets no credentials for review
actions. A missing draft must leave manual review usable.

## Human responsibilities

1. An analyst compares the alert or screening result against original records.
   Viewing a model draft is optional. The analyst proposes a disposition and rationale.
2. A separate supervisor reviews evidence and prior notes. Missing information can be
   returned to the owner. Reassignment and revised recommendations preserve history.
3. Approval binds the actor to a version and evidence digest. An intervening case
   change invalidates the prior version. Concurrent requests compete for one audit
   successor. A signed receipt cannot show whether a person read the evidence.
4. Track escalations and outstanding information requests in the bank's existing
   system until a separate acknowledged handoff workflow exists.

## Before any real data

Replace demo credentials with bank SSO, MFA and short-lived sessions. Use separate
service identities for ingestion, screening and case writes. Restrict source queues,
documents, investigation history and export access by assignment and business unit.
Require authenticated encrypted transport and managed keys, including key rotation
for review receipts. Remove shared demo passwords. Add independent tamper-resistant
audit export, access monitoring, incident response, retention and deletion controls.
Validate backup restore and model isolation. Obtain bank security and compliance
review. Run integration, replay, concurrent approval, failover and load tests.
The current shared worker role and application-level controls are insufficient for
a production trust boundary.

## Measure value before expanding

Compare the same synthetic cases with and without assistance, alternating order
and using independent adjudication. Measure median active analyst minutes, time
waiting for supervision, requests for rework, missed escalations, incorrect closures,
and agreement with adjudicated outcomes. Separate AML, KYC and watchlist cohorts.
Review every missed escalation before expansion. Track latency and persisted event
counts separately from labor savings. No reduction in workload has been measured yet.
