# Aster Review architecture

```mermaid
flowchart LR
    A[Bank transaction events] --> B[Redpanda Kafka]
    B --> C[Scoring workers]
    C --> D[Redis velocity counters]
    C --> E[PostgreSQL audit log]
    C --> F[AML alert]
    F --> G[Investigation agent]
    G --> H[Evidence packet and advisory draft]
    H --> I[Analyst console]
    I --> J[Supervisor review]
    J --> E
    K[KYC applications and watchlist data] --> I
```

Scoring and investigation are separate. The investigator prepares evidence and a draft, while a human analyst proposes the disposition and an independent supervisor approves the current case version. The audit log is append-only.

## Validated synthetic runtime

| Gate | Result |
| --- | --- |
| Integration suite | 402 passed |
| Alert latency | 242.7 ms p95 |
| Durable throughput | 59.85 events/second |
| Persistence check | 3,600 of 3,600 events |
| Authenticated console | HTTP 200 |

The benchmark used cached images. A clean rebuild still needs the Docker Hub TLS certificate issue resolved.
