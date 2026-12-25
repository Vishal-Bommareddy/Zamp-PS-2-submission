"""Turn findings into one result. This is the whole policy, in order. No AI."""
from dataclasses import dataclass, field

from .checks import CLEARED, ERROR, INFO, NOT_APPLICABLE, PASS, REJECT, REVIEW, VENDOR, Finding

APPROVED, WAITING, UNDER_REVIEW = "approved", "waiting", "review"
RETRYING, REJECTED = "retrying", "rejected"

# Missing, wrong or mistyped paperwork. We ask for these before troubling a person.
PAPERWORK = ("H1", "D1", "D2", "H2", "H3", "H4", "H5", "H6", "H7", "H12")
# A person should see these at once, whatever else is missing.
URGENT = ("D3", "H10")


@dataclass
class Decision:
    status: str
    rule: str
    reasons: list[str] = field(default_factory=list)


def limit_for(finding: Finding, limits: dict) -> int:
    return limits[{"E1": "bank", "E3": "activity"}.get(finding.check, "general")]


def decide(findings: list[Finding], *, tries_left: bool, attempts: dict[str, int], limits: dict,
           other_limits: tuple[str, ...] = ()) -> Decision:
    def having(status):
        return [f for f in findings if f.status == status]

    if having(REJECT):
        return Decision(REJECTED, "R1", [f.text for f in having(REJECT)])

    if having(ERROR) and tries_left:
        return Decision(RETRYING, "R2", [f.text for f in having(ERROR)])

    waiting = [f.text for f in having(VENDOR)]
    reviews = having(REVIEW)
    reasons = [f"{f.text} (still failing after all tries)" for f in having(ERROR)]
    reasons += [f"{f.text} (still not fixed after {attempts[f.issue]} replies)" for f in having(VENDOR)
                if attempts.get(f.issue, 0) >= limit_for(f, limits)]
    reasons += list(other_limits)
    # An approver should get a complete case, so the vendor fixes the paperwork first.
    ask_first = (any(f.check in PAPERWORK for f in having(VENDOR)) and not reasons
                 and not any(f.check in URGENT for f in reviews))
    if (reviews or reasons) and not ask_first:
        return Decision(UNDER_REVIEW, "R3", [f.text for f in reviews] + reasons)

    if waiting:
        return Decision(WAITING, "R4", waiting)

    fine = {PASS, CLEARED, NOT_APPLICABLE, INFO}
    unfinished = [f for f in findings if f.status not in fine]
    if unfinished or not findings:
        return Decision(UNDER_REVIEW, "R3", [f"Not checked: {f.text}" for f in unfinished] or ["Nothing ran"])
    return Decision(APPROVED, "R5", [f.text for f in having(CLEARED)] or ["Every check passed"])
