# Hackathon submission brief

## Aster Review

A human-controlled AML/KYC investigation workbench that turns real-time alerts into evidence packets, analyst recommendations and independently approved case decisions.

## Problem

AML and KYC teams spend time assembling transaction history, screening results, prior decisions and document discrepancies before a reviewer can act. The evidence is spread across systems and an unreviewed AI recommendation is unsuitable for sensitive banking operations.

## Solution

Aster Review consumes synthetic streaming transactions, evaluates transparent rules, screens KYC subjects, builds a bounded investigation packet and presents the evidence in an analyst console. The investigator is advisory. Analysts submit recommendations, while an independent supervisor reviews the current evidence and case version before approval.

## Technical highlights

- Redpanda/Kafka transaction stream with account-keyed events.
- PostgreSQL transaction and append-only audit persistence.
- Redis event-time velocity counters.
- Rule-based AML scoring with linked evidence IDs.
- Watchlist and KYC document screening.
- Optional local investigation model with data-classification gates.
- Evidence receipts for supervisor sign-off.
- Persistent analyst and supervisor case history.
- Synthetic local pilot for environments without Docker.

## Validation

The synthetic deployment passed 402 integration tests. A measured run persisted 3,600 of 3,600 benchmark events at 59.85 events per second. Alert latency was 242.7 ms at p95. Authenticated access and the analyst/supervisor workflow were also verified.

## Responsible AI boundary

The system does not independently close alerts, block payments, approve customers, file SARs or send external communications. Model output is advisory, evidence is shown to a human, and final approval is recorded under a separate supervisor identity.

## Honest limitations

The demonstration uses synthetic data, fixture watchlists and local credentials. A clean Docker rebuild still depends on resolving the Docker Hub TLS certificate issue. Production use would require bank SSO/MFA, managed keys, isolated deployment, model validation, retention controls, incident response, regulatory review and an independent security assessment.
