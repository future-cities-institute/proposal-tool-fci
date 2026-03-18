from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Iterable, List

from backend.app.compliance.config import APP_LIBRARY_DIR
from backend.app.compliance.document_processing import normalize_whitespace, smart_chunk_paragraphs, stable_chunk_id
from backend.app.compliance.models import ComplianceCheck, SourceChunk, SourceManifestEntry


SECTION_TAG_KEYWORDS = {
    "project_summary": {"overview", "summary", "abstract", "background", "introduction"},
    "problem_statement": {"problem", "need", "challenge", "rationale", "context"},
    "implementation_plan": {"implementation", "workplan", "activities", "approach", "methods", "deliverables"},
    "staff_organization": {"team", "staff", "roles", "organization", "partnership", "responsibilities"},
    "budget_justification": {"budget", "cost", "financial", "financing"},
    "evaluation_plan": {"evaluation", "outcomes", "measurement", "monitoring", "indicators"},
    "sustainability": {"sustainability", "continuation", "long-term", "scaling", "future"},
    "risk_management": {"risk", "mitigation", "feasibility", "barrier", "contingency"},
}

FRAMEWORK_TAG_KEYWORDS = {
    "budget": {"budget", "cost", "financial", "funding", "cashflow"},
    "evaluation": {"evaluation", "indicator", "monitoring", "measurement", "outcome"},
    "implementation": {"implementation", "activity", "deliverable", "milestone", "workplan", "approach"},
    "program_fit": {"eligibility", "criteria", "program", "objective", "priority", "requirements"},
    "staffing": {"staff", "team", "lead", "partner", "responsib"},
    "risk": {"risk", "mitigation", "constraint", "barrier", "feasib"},
    "sustainability": {"sustainab", "continuation", "long-term", "scale", "future"},
}


GENERIC_CHECKS: list[dict] = [
    {
        "check_id": "problem_statement_001",
        "title": "Problem statement is evidence-based",
        "section": "problem_statement",
        "category": "problem_statement",
        "check_text": "The proposal should describe the problem or opportunity clearly and support it with concrete context, evidence, or examples.",
        "explanation": "Strong grant proposals define the need with enough specificity that a reviewer can understand why the work matters now.",
        "failure_signals": ["Problem is vague", "No evidence or context", "Need is asserted but not explained"],
        "evidence_examples": ["Named challenge with local context", "Relevant baseline data", "Clear rationale for action"],
        "severity_if_failed": "major",
        "framework_tags": ["grant_writing", "problem_framing"],
        "community_scope": ["General"],
        "source_document": "General Grant Writing Review Framework",
        "source_section": "Problem framing",
        "source_excerpt": "State the need clearly, explain why it matters, and anchor it in evidence or concrete context.",
        "priority_weight": 1.0,
    },
    {
        "check_id": "implementation_plan_001",
        "title": "Implementation plan is concrete",
        "section": "implementation_plan",
        "category": "implementation_plan",
        "check_text": "The proposal should explain what work will be done, by whom, and in what sequence.",
        "explanation": "Reviewers expect a practical delivery plan rather than broad intentions.",
        "failure_signals": ["Activities are generic", "No owner for tasks", "No sequence or milestones"],
        "evidence_examples": ["Named phases", "Assigned responsibilities", "Clear deliverables and timing"],
        "severity_if_failed": "major",
        "framework_tags": ["grant_writing", "implementation"],
        "community_scope": ["General"],
        "source_document": "General Grant Writing Review Framework",
        "source_section": "Implementation planning",
        "source_excerpt": "Show the work plan clearly enough that a reviewer can see how the project will be delivered.",
        "priority_weight": 1.0,
    },
    {
        "check_id": "budget_alignment_001",
        "title": "Budget items are tied to project work",
        "section": "budget_justification",
        "category": "budget_alignment",
        "check_text": "The proposal should explain how requested costs support specific eligible project activities or outputs.",
        "explanation": "Budget sections should justify what each cost covers and why it is necessary.",
        "failure_signals": ["Costs listed without rationale", "No link between budget and activities", "Amounts appear unsupported"],
        "evidence_examples": ["Line-item rationale", "Cost tied to named deliverable", "Clear necessity statement"],
        "severity_if_failed": "critical",
        "framework_tags": ["grant_writing", "budget"],
        "community_scope": ["General"],
        "source_document": "General Grant Writing Review Framework",
        "source_section": "Budget justification",
        "source_excerpt": "Connect each requested cost to a project activity, deliverable, or operational requirement.",
        "priority_weight": 1.0,
    },
    {
        "check_id": "evaluation_plan_001",
        "title": "Outcomes and evaluation are measurable",
        "section": "evaluation_plan",
        "category": "evaluation_plan",
        "check_text": "The proposal should define outputs or outcomes that can be measured and explain how progress will be assessed.",
        "explanation": "Reviewers need to see how success will be demonstrated.",
        "failure_signals": ["No measurable outcomes", "No indicators", "No evaluation method"],
        "evidence_examples": ["Named indicators", "Baseline or target values", "Reporting or evaluation plan"],
        "severity_if_failed": "major",
        "framework_tags": ["grant_writing", "evaluation"],
        "community_scope": ["General"],
        "source_document": "General Grant Writing Review Framework",
        "source_section": "Evaluation and outcomes",
        "source_excerpt": "Define measurable outputs or outcomes and explain how they will be tracked.",
        "priority_weight": 0.95,
    },
    {
        "check_id": "staff_capacity_001",
        "title": "Roles and staffing are clear",
        "section": "staff_organization",
        "category": "staff_capacity",
        "check_text": "The proposal should identify who is responsible for delivery and what roles key contributors will play.",
        "explanation": "A grant application should make leadership, staffing, and partner roles easy to understand.",
        "failure_signals": ["No project lead named", "Responsibilities are vague", "Partner roles unclear"],
        "evidence_examples": ["Named lead", "Role descriptions", "Clear partner responsibilities"],
        "severity_if_failed": "major",
        "framework_tags": ["grant_writing", "staffing"],
        "community_scope": ["General"],
        "source_document": "General Grant Writing Review Framework",
        "source_section": "Staffing and partnerships",
        "source_excerpt": "Name the people or organizations responsible and explain what each will contribute.",
        "priority_weight": 0.95,
    },
    {
        "check_id": "program_alignment_001",
        "title": "Proposal shows clear funder fit",
        "section": "implementation_plan",
        "category": "program_alignment",
        "check_text": "The proposal should connect the project directly to the funding program's goals, priorities, or eligible activities.",
        "explanation": "Strong applications explicitly show why the project is a fit for the opportunity.",
        "failure_signals": ["Program fit is implicit only", "No mention of eligible activities", "Benefits are not framed for the funder"],
        "evidence_examples": ["Direct reference to funder priorities", "Clear eligibility fit", "Benefits framed in program terms"],
        "severity_if_failed": "major",
        "framework_tags": ["grant_writing", "program_fit"],
        "community_scope": ["General"],
        "source_document": "General Grant Writing Review Framework",
        "source_section": "Program alignment",
        "source_excerpt": "Explain clearly how the proposed work aligns with the opportunity's goals and eligible activities.",
        "priority_weight": 0.95,
    },
    {
        "check_id": "risk_management_001",
        "title": "Key delivery risks are addressed",
        "section": "implementation_plan",
        "category": "risk_management",
        "check_text": "The proposal should acknowledge major execution risks or constraints and explain how they will be managed.",
        "explanation": "A practical proposal signals readiness by addressing likely barriers and mitigation steps.",
        "failure_signals": ["No implementation risks discussed", "Feasibility concerns ignored", "No mitigation plan"],
        "evidence_examples": ["Named risks", "Mitigation approach", "Contingency planning"],
        "severity_if_failed": "minor",
        "framework_tags": ["grant_writing", "risk"],
        "community_scope": ["General"],
        "source_document": "General Grant Writing Review Framework",
        "source_section": "Risk and feasibility",
        "source_excerpt": "Address the main delivery risks and explain how the project team will respond to them.",
        "priority_weight": 0.8,
    },
    {
        "check_id": "sustainability_001",
        "title": "Sustainability or continuation is described",
        "section": "evaluation_plan",
        "category": "sustainability",
        "check_text": "Where relevant, the proposal should explain how benefits, outputs, or operations will continue after the grant period.",
        "explanation": "Many funders expect applicants to describe longer-term value beyond the funded period.",
        "failure_signals": ["No continuation plan", "Benefits end abruptly", "No long-term value described"],
        "evidence_examples": ["Continuation approach", "Scale-up or maintenance plan", "Long-term benefit statement"],
        "severity_if_failed": "minor",
        "framework_tags": ["grant_writing", "sustainability"],
        "community_scope": ["General"],
        "source_document": "General Grant Writing Review Framework",
        "source_section": "Sustainability",
        "source_excerpt": "Describe how the value of the project will continue after the grant-funded period.",
        "priority_weight": 0.75,
    },
]


def _category_from_path(path: Path) -> tuple[str, str]:
    folder = path.parent.name
    if folder.startswith("01_"):
        return "core", "successful_proposal"
    if folder.startswith("02_"):
        return "secondary", "narrative_example"
    if folder.startswith("03_"):
        return "core", "program_guide"
    if folder.startswith("04_"):
        return "secondary", "rubric"
    return "low_priority", "reference"


def _derive_section_tags(title: str, text: str) -> List[str]:
    haystack = f"{title} {text}".lower()
    tags = [tag for tag, keywords in SECTION_TAG_KEYWORDS.items() if any(keyword in haystack for keyword in keywords)]
    return tags or ["project_summary"]


def _derive_framework_tags(title: str, text: str, document_type: str) -> List[str]:
    haystack = f"{title} {text}".lower()
    tags = [tag for tag, keywords in FRAMEWORK_TAG_KEYWORDS.items() if any(keyword in haystack for keyword in keywords)]
    if document_type == "successful_proposal":
        tags.append("proposal_example")
    if document_type == "program_guide":
        tags.append("program_rules")
    if document_type == "rubric":
        tags.append("review_criteria")
    if document_type == "narrative_example":
        tags.append("narrative_example")
    deduped: List[str] = []
    for tag in tags or ["grant_writing"]:
        if tag not in deduped:
            deduped.append(tag)
    return deduped or ["grant_writing"]


def _iter_library_text_files() -> Iterable[Path]:
    if not APP_LIBRARY_DIR.exists():
        return []
    return sorted(APP_LIBRARY_DIR.rglob("*.txt"))


def _build_manifest_entries() -> List[SourceManifestEntry]:
    entries: List[SourceManifestEntry] = []
    for path in _iter_library_text_files():
        priority_level, document_type = _category_from_path(path)
        title = path.stem.replace("_", " ").strip()
        entries.append(
            SourceManifestEntry(
                filename=str(path.relative_to(APP_LIBRARY_DIR)).replace("\\", "/"),
                canonical_title=title,
                short_description=f"{document_type.replace('_', ' ').title()} from the past proposals and program guidance library.",
                priority_level=priority_level,  # type: ignore[arg-type]
                document_type=document_type,
                community_scope=["General"],
                framework_tags=_derive_framework_tags(title, title, document_type),
                section_tags=_derive_section_tags(title, title),
                include_in_primary_retrieval=priority_level != "low_priority",
            )
        )
    return entries


def _build_chunks() -> List[SourceChunk]:
    chunks: List[SourceChunk] = []
    for path in _iter_library_text_files():
        text = normalize_whitespace(path.read_text(encoding="utf-8", errors="ignore"))
        if len(text.split()) < 80:
            continue
        priority_level, document_type = _category_from_path(path)
        title = path.stem.replace("_", " ").strip()
        framework_tags = _derive_framework_tags(title, text[:2000], document_type)
        paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
        for chunk_index, chunk_text in enumerate(smart_chunk_paragraphs(paragraphs, min_words=180, max_words=360), start=1):
            section_tags = _derive_section_tags(title, chunk_text)
            chunks.append(
                SourceChunk(
                    chunk_id=stable_chunk_id(str(path), chunk_index, chunk_text),
                    title=title,
                    brief_description=f"{document_type.replace('_', ' ').title()} excerpt for general grant-writing retrieval.",
                    source_document=title,
                    document_type=document_type,
                    priority_level=priority_level,  # type: ignore[arg-type]
                    chunk_text=chunk_text,
                    section_tags=section_tags,
                    community_scope=["General"],
                    framework_tags=framework_tags,
                )
            )
    return chunks


def _build_checks() -> List[ComplianceCheck]:
    return [ComplianceCheck.model_validate(item) for item in GENERIC_CHECKS]


@lru_cache(maxsize=1)
def load_manifest() -> List[SourceManifestEntry]:
    return _build_manifest_entries()


@lru_cache(maxsize=1)
def load_chunks() -> List[SourceChunk]:
    return _build_chunks()


@lru_cache(maxsize=1)
def load_checks() -> List[ComplianceCheck]:
    return _build_checks()
