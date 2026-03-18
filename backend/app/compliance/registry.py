from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Set


@dataclass(frozen=True)
class SectionProfile:
    normalized_name: str
    retrieval_tags: List[str]
    aliases: List[str]


SECTION_PROFILES: List[SectionProfile] = [
    SectionProfile(
        normalized_name="project_summary",
        retrieval_tags=["project_summary", "problem_statement"],
        aliases=["overview", "summary", "project_summary", "background", "executive_summary"],
    ),
    SectionProfile(
        normalized_name="problem_statement",
        retrieval_tags=["problem_statement", "project_summary"],
        aliases=["problem", "need", "challenge", "rationale", "context"],
    ),
    SectionProfile(
        normalized_name="implementation_plan",
        retrieval_tags=["implementation_plan", "risk_management", "deliverables"],
        aliases=["implementation", "activities", "workplan", "approach", "methods", "project_description"],
    ),
    SectionProfile(
        normalized_name="staff_organization",
        retrieval_tags=["staff_organization", "implementation_plan"],
        aliases=["staff", "team", "roles", "staff_organization", "organization", "partnerships"],
    ),
    SectionProfile(
        normalized_name="budget_justification",
        retrieval_tags=["budget_justification", "program_alignment"],
        aliases=["budget", "cost", "financial", "financing", "budget_justification"],
    ),
    SectionProfile(
        normalized_name="evaluation_plan",
        retrieval_tags=["evaluation_plan", "sustainability"],
        aliases=["evaluation", "outcomes", "measurement", "monitoring", "indicators"],
    ),
    SectionProfile(
        normalized_name="sustainability",
        retrieval_tags=["sustainability", "evaluation_plan"],
        aliases=["sustainability", "continuation", "long_term", "future"],
    ),
]


SECTION_ALIASES: Dict[str, SectionProfile] = {
    alias: profile
    for profile in SECTION_PROFILES
    for alias in profile.aliases
}

FRAMEWORK_KEYWORDS = {
    "budget": {"budget", "cost", "financial", "eligible", "expense"},
    "evaluation": {"evaluation", "outcome", "indicator", "monitoring", "measure"},
    "implementation": {"timeline", "deliverable", "milestone", "implementation", "activity"},
    "program_fit": {"program", "funding", "eligibility", "objective", "priority"},
}


def normalize_section_name(section_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (section_name or "").strip().lower()).strip("_")
    if slug in SECTION_ALIASES:
        return SECTION_ALIASES[slug].normalized_name
    if any(term in slug for term in ["overview", "summary", "background", "executive"]):
        return "project_summary"
    if any(term in slug for term in ["problem", "need", "challenge", "rationale", "context"]):
        return "problem_statement"
    if any(term in slug for term in ["implementation", "activities", "workplan", "project_plan", "project_description", "methods"]):
        return "implementation_plan"
    if any(term in slug for term in ["budget", "cost", "financial", "financing"]):
        return "budget_justification"
    if any(term in slug for term in ["evaluation", "outcome", "monitor", "measurement", "indicator"]):
        return "evaluation_plan"
    if any(term in slug for term in ["staff", "team", "organization", "partner", "roles"]):
        return "staff_organization"
    if any(term in slug for term in ["sustainability", "continuation", "future", "scale"]):
        return "sustainability"
    return slug or "unknown_section"


def section_tags_for_name(section_name: str) -> List[str]:
    normalized = normalize_section_name(section_name)
    profile = SECTION_ALIASES.get(normalized)
    if profile:
        return profile.retrieval_tags
    return [normalized]


def infer_framework_tags(text: str) -> List[str]:
    haystack = text.lower()
    tags: Set[str] = set()
    for tag, keywords in FRAMEWORK_KEYWORDS.items():
        if any(keyword in haystack for keyword in keywords):
            tags.add(tag)
    return sorted(tags)
