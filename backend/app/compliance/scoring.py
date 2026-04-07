from __future__ import annotations

from backend.app.compliance.models import ComplianceGap, ScoringResult, WarningEntry


WARNING_WEIGHTS = {
    "missing_section": 26,
    "empty_section": 24,
    "whitespace_only_section": 24,
    "incomplete_section": 18,
    "word_limit_exceeded": 8,
    "below_expected_word_limit": 10,
}

GAP_SEVERITY_WEIGHTS = {
    "critical": 22,
    "major": 15,
    "minor": 8,
}

STRUCTURAL_CATEGORIES = {
    "implementation_plan",
    "staff_capacity",
    "risk_management",
}

FUNDING_FIT_CATEGORIES = {
    "budget_alignment",
    "program_alignment",
    "eligibility_requirements",
}

EXECUTION_CATEGORIES = {
    "implementation_plan",
    "risk_management",
    "staff_capacity",
    "evaluation_plan",
}


def _clamp_score(value: float) -> int:
    return max(0, min(100, round(value)))


def _warning_penalty(warning: WarningEntry) -> float:
    base = WARNING_WEIGHTS.get(warning.type, 6)
    if warning.type in {"missing_section", "empty_section", "whitespace_only_section"}:
        return float(base)
    return float(base)


def _gap_penalty(gap: ComplianceGap, *, multiplier: float = 1.0) -> float:
    severity_weight = GAP_SEVERITY_WEIGHTS.get(gap.severity, 8)
    confidence_factor = 0.7 + (gap.confidence_score / 100.0) * 0.6
    return severity_weight * confidence_factor * multiplier


def score_section(warnings: list[WarningEntry], gaps: list[ComplianceGap]) -> ScoringResult:
    structural_deduction = sum(_warning_penalty(warning) for warning in warnings)
    structural_deduction += sum(
        _gap_penalty(gap, multiplier=1.1 if gap.category in STRUCTURAL_CATEGORIES else 0.55)
        for gap in gaps
    )

    funding_fit_deduction = sum(
        _gap_penalty(gap, multiplier=1.15 if gap.category in FUNDING_FIT_CATEGORIES else 0.5)
        for gap in gaps
    )

    proposal_quality_deduction = sum(_warning_penalty(warning) * 0.6 for warning in warnings)
    proposal_quality_deduction += sum(_gap_penalty(gap, multiplier=0.95) for gap in gaps)

    execution_deduction = sum(_warning_penalty(warning) * 0.4 for warning in warnings)
    execution_deduction += sum(
        _gap_penalty(gap, multiplier=1.1 if gap.category in EXECUTION_CATEGORIES else 0.5)
        for gap in gaps
    )

    structural = _clamp_score(100 - structural_deduction)
    funding_fit = _clamp_score(100 - funding_fit_deduction)
    proposal_quality = _clamp_score(100 - proposal_quality_deduction)
    execution_readiness = _clamp_score(100 - execution_deduction)

    overall = _clamp_score(
        structural * 0.24
        + funding_fit * 0.28
        + proposal_quality * 0.24
        + execution_readiness * 0.24
    )

    return ScoringResult(
        overall_score=overall,
        dimensions={
            "structural_readiness": structural,
            "funding_fit": funding_fit,
            "proposal_quality": proposal_quality,
            "execution_readiness": execution_readiness,
        },
    )
