# Application status transitions

The diagram is generated from the canonical status transition map.

Direct status updates cannot set APPLIED. A confirmed provider delivery or an explicit candidate attestation records that status. Bound manual handoffs revalidate the approved frozen packet, evidence and consent.

Candidate attestation records operator-provided history with a CANDIDATE_ATTESTED proof. Provider-confirmed delivery is recorded through the delivery adapter and its own approval gates.

```mermaid
stateDiagram-v2
    SAVED --> APPLIED
    SAVED --> ARCHIVED
    SAVED --> PREPARING
    SAVED --> READY_FOR_REVIEW
    PREPARING --> APPLIED
    PREPARING --> ARCHIVED
    PREPARING --> READY_FOR_REVIEW
    PREPARING --> SAVED
    READY_FOR_REVIEW --> APPLIED
    READY_FOR_REVIEW --> ARCHIVED
    READY_FOR_REVIEW --> PREPARING
    READY_FOR_REVIEW --> SAVED
    APPLIED --> ARCHIVED
    APPLIED --> INTERVIEWING
    APPLIED --> REJECTED
    APPLIED --> WITHDRAWN
    INTERVIEWING --> ARCHIVED
    INTERVIEWING --> OFFER_RECEIVED
    INTERVIEWING --> REJECTED
    INTERVIEWING --> WITHDRAWN
    OFFER_RECEIVED --> ARCHIVED
    OFFER_RECEIVED --> WITHDRAWN
    REJECTED --> ARCHIVED
    WITHDRAWN --> ARCHIVED
    ARCHIVED --> SAVED
```
