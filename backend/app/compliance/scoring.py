from __future__ import annotations

from backend.app.compliance.models import ComplianceGap, ScoringResult, WarningEntry


def score_section(warnings: list[WarningEntry], gaps: list[ComplianceGap]) -> ScoringResult:
    structural = max(0, 100 - len(warnings) * 12)
    proposal_quality = max(0, 100 - sum(20 if gap.severity == "critical" else 12 if gap.severity == "major" else 6 for gap in gaps))
    funding_fit = max(0, 100 - len(gaps) * 10)
    execution_readiness = max(0, 100 - sum(10 if gap.category in {"implementation_plan", "risk_management", "staff_capacity"} else 8 for gap in gaps))
    overall = round((structural + proposal_quality + funding_fit + execution_readiness) / 4)
    return ScoringResult(
        overall_score=overall,
        dimensions={
            "structural_readiness": structural,
            "funding_fit": funding_fit,
            "proposal_quality": proposal_quality,
            "execution_readiness": execution_readiness,
        },
    )
