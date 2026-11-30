from claimledger.contracts import FieldChange, Proposal, Revision


def proposal_diff(previous: Revision | None, proposal: Proposal) -> list[FieldChange]:
    if previous is None:
        return []
    old = previous.proposal
    values = (
        ("refund_cents", old.refund_cents, proposal.refund_cents),
        ("compensation_cents", old.compensation_cents, proposal.compensation_cents),
        ("clause_id", old.clause_id, proposal.clause_id),
        ("policy_cap_cents", old.limits.policy_cap_cents, proposal.limits.policy_cap_cents),
        ("rationale", old.rationale, proposal.rationale),
    )
    return [
        FieldChange(field=field, before=before, after=after)
        for field, before, after in values
        if before != after
    ]
