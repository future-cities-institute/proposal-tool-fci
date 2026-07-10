"""
FastAPI backend for the Grant Proposal Builder frontend.
Run from repo root: uvicorn api.main:app --reload --port 8000
Set PYTHONPATH to include repo root so backend.app imports resolve.
"""
from __future__ import annotations

import sys
import re
from io import BytesIO
from pathlib import Path
from datetime import date

# Ensure repo root is on path (ced-suite)
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Optional

from backend.app.compliance import build_default_service, ComplianceEvaluationService
from backend.app.compliance.proposal_analysis import ProposalAnalysisService
from backend.app.compliance.models import (
    ComplianceEvaluationRequest,
    ComplianceEvaluationResponse,
)
from backend.app.compliance.proposal_models import (
    ProposalAnalysisResponse,
    ProposalChatRequest,
    ProposalChatResponse,
    ProposalReanalyzeRequest,
    ProposalSectionRewriteRequest,
    ProposalSectionRewriteResponse,
)

app = FastAPI(title="Grant Proposal API", version="0.1.0")

import logging as _logging


@app.on_event("startup")
def _log_openai_env_on_startup() -> None:
    # Masked logging to help debug authentication/environment issues without
    # exposing the actual secret.
    try:
        import os as _os
        import importlib as _importlib

        key = _os.getenv("OPENAI_API_KEY")
        if key:
            try:
                masked = f"{key[:8]}...{key[-4:]} (len={len(key)})"
            except Exception:
                masked = "<error>"
        else:
            masked = "<none>"

        openai_ver = None
        try:
            _openai = _importlib.import_module("openai")
            openai_ver = getattr(_openai, "__version__", None) or getattr(_openai, "VERSION", None)
        except Exception:
            openai_ver = None

        _logging.getLogger(__name__).info(
            "OPENAI env at startup: api_key(masked)=%s; openai_pkg_version=%s; OPENAI_API_TYPE=%s; OPENAI_BASE_URL=%s; OPENAI_API_VERSION=%s",
            masked,
            openai_ver,
            _os.getenv("OPENAI_API_TYPE"),
            _os.getenv("OPENAI_BASE_URL") or _os.getenv("OPENAI_BASE_URL"),
            _os.getenv("OPENAI_API_VERSION"),
        )
    except Exception:
        # Do not fail startup due to diagnostic logging
        pass

app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Pydantic models for request/response ----------
class SupportingDocument(BaseModel):
    file_name: str
    raw_text: str = ""
    extraction_confidence: str = "unknown"
    section_count: int = 0
    prompt_count: int = 0


class ProjectProfile(BaseModel):
    project_title: str = ""
    funding_opportunity: str = ""
    applicant_organization: str = ""
    project_lead: str = ""
    region: str = ""
    project_summary: str = ""
    problem_statement: str = ""
    objectives: str = ""
    target_beneficiaries: str = ""
    key_activities: str = ""
    deliverables: str = ""
    expected_outcomes: str = ""
    timeline: str = ""
    partners: str = ""
    requested_budget: Optional[int] = None
    other_funding_sources: str = ""
    evaluation_plan: str = ""
    risks_mitigation: str = ""
    notes: str = ""
    supporting_context: str = ""
    supporting_documents: List[SupportingDocument] = []

    # Compatibility fields retained for older internal utilities.
    community_name: str = ""
    local_priority: str = ""
    challenges: str = ""
    strengths: str = ""
    evidence_note: str = ""
    indicators_before: Optional[Dict[str, Any]] = None
    indicators_after: Optional[Dict[str, Any]] = None
    scenario: Optional[Dict[str, Any]] = None


class SectionSpec(BaseModel):
    key: str
    title: str
    guidance: str = ""
    word_limit: Optional[int] = None
    prompt_items: List[Dict[str, Any]] = []


class RequirementsBody(BaseModel):
    grant_name: str = ""
    program_name: Optional[str] = None
    name: Optional[str] = None
    sections: List[SectionSpec] = []
    eligibility: List[str] = []
    word_limits: Dict[str, int] = {}
    must_include: List[str] = []
    raw_text: str = ""
    required_sections: List[str] = []


class GenerateDraftRequest(BaseModel):
    profile: ProjectProfile
    requirements: Dict[str, Any]  # full requirements as returned by parse
    requested_budget: int = Field(..., ge=0)


class EnhanceRequest(BaseModel):
    draft: Dict[str, Any]
    requirements: Dict[str, Any]
    profile: Dict[str, Any]
    use_case: Optional[str] = None


class ValidateRequest(BaseModel):
    draft: Dict[str, Any]
    requirements: Dict[str, Any]


class RewriteSectionRequest(BaseModel):
    section_key: str
    section_title: str = ""
    current_text: str = ""
    instruction: str = Field(..., min_length=1)
    requirements: Dict[str, Any]
    profile: Dict[str, Any]
    use_case: Optional[str] = None


class ExportSection(BaseModel):
    key: str = ""
    title: str
    body: str


class ExportProgressCategory(BaseModel):
    label: str
    score: int
    issues: int = 0
    weakest_metrics: List[str] = []


class ExportDraftPdfRequest(BaseModel):
    grant_name: str = ""
    project_title: str = ""
    applicant_organization: str = ""
    region: str = ""
    project_summary: str = ""
    requested_budget: Optional[int] = None
    overall_score: Optional[int] = None
    issue_count: Optional[int] = None
    exported_at: Optional[str] = None
    analysis_timestamp: Optional[str] = None
    progress_categories: List[ExportProgressCategory] = []
    sections: List[ExportSection] = []


class ExportDraftDocxRequest(ExportDraftPdfRequest):
    pass


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\- ]+", "", (value or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned[:60] or "grant_proposal"


def _render_pdf(body: ExportDraftPdfRequest) -> bytes:
    try:
        from reportlab.lib.pagesizes import LETTER
        from reportlab.pdfgen import canvas
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"PDF export dependency missing: {e}. Install reportlab.",
        )

    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=LETTER)
    width, height = LETTER
    left = 72
    right = width - 72
    top = height - 72
    bottom = 72
    line_h = 14
    y = top

    def new_page() -> None:
        nonlocal y
        c.showPage()
        y = top

    def ensure_room(lines: int = 1) -> None:
        nonlocal y
        if y - (lines * line_h) < bottom:
            new_page()

    def draw_line(text: str, *, font: str = "Helvetica", size: int = 11, extra_gap: float = 0.0) -> None:
        nonlocal y
        ensure_room(1)
        c.setFont(font, size)
        c.drawString(left, y, text)
        y -= line_h + extra_gap

    def wrap_text(text: str, size: int = 11) -> List[str]:
        from reportlab.pdfbase.pdfmetrics import stringWidth

        max_w = right - left
        words = (text or "").split()
        if not words:
            return [""]

        lines: List[str] = []
        cur = words[0]
        for w in words[1:]:
            candidate = f"{cur} {w}"
            if stringWidth(candidate, "Helvetica", size) <= max_w:
                cur = candidate
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        return lines

    def draw_paragraph(text: str, *, size: int = 11, gap: float = 4.0) -> None:
        nonlocal y
        chunks = [p.strip() for p in (text or "").replace("\r\n", "\n").split("\n")]
        for chunk in chunks:
            lines = wrap_text(chunk, size=size)
            for ln in lines:
                ensure_room(1)
                c.setFont("Helvetica", size)
                c.drawString(left, y, ln)
                y -= line_h
            y -= gap

    has_progress_summary = (
        body.overall_score is not None
        or body.issue_count is not None
        or body.progress_categories
        or body.exported_at
        or body.analysis_timestamp
    )

    if has_progress_summary:
        draw_line("Draft Progress Summary", font="Helvetica-Bold", size=18, extra_gap=6)
        draw_line(f"File name: {body.grant_name or 'N/A'}", font="Helvetica", size=10)
        draw_line(f"Draft title: {body.project_title or 'N/A'}", font="Helvetica", size=10)
        if body.exported_at:
            draw_line(f"Exported at: {body.exported_at}", font="Helvetica", size=10)
        if body.analysis_timestamp:
            draw_line(f"Analysis snapshot: {body.analysis_timestamp}", font="Helvetica", size=10)
        if body.overall_score is not None:
            draw_line(f"Overall score: {body.overall_score}/100", font="Helvetica-Bold", size=12)
        if body.issue_count is not None:
            draw_line(f"Open findings: {body.issue_count}", font="Helvetica", size=11, extra_gap=6)

        for category in body.progress_categories:
            draw_line(
                f"{category.label}: {category.score}/100 ({category.issues} issue{'s' if category.issues != 1 else ''})",
                font="Helvetica-Bold",
                size=11,
                extra_gap=1,
            )
            if category.weakest_metrics:
                draw_paragraph(
                    f"Watch areas: {', '.join(category.weakest_metrics)}",
                    size=10,
                    gap=4.0,
                )
            else:
                y -= 4

        new_page()

    # Proposal body header
    draw_line("Grant Proposal", font="Helvetica-Bold", size=22, extra_gap=8)
    if body.grant_name:
        draw_line(body.grant_name, font="Helvetica-Bold", size=14, extra_gap=6)
    draw_line(f"Project: {body.project_title or 'N/A'}", font="Helvetica", size=11)
    draw_line(f"Applicant: {body.applicant_organization or 'N/A'}", font="Helvetica", size=11)
    draw_line(f"Region: {body.region or 'N/A'}", font="Helvetica", size=11)
    draw_line(f"Summary: {body.project_summary or 'N/A'}", font="Helvetica", size=11)
    if body.requested_budget is not None:
        draw_line(
            f"Requested Funding: ${body.requested_budget:,.0f}",
            font="Helvetica",
            size=11,
        )
    draw_line(f"Generated: {date.today().isoformat()}", font="Helvetica", size=10, extra_gap=14)

    # Body sections
    for i, sec in enumerate(body.sections, start=1):
        if y < bottom + 120:
            new_page()
        title = (sec.title or f"Section {i}").strip()
        draw_line(f"{i}. {title}", font="Helvetica-Bold", size=13, extra_gap=3)
        draw_paragraph((sec.body or "").strip() or "No content provided.", size=11, gap=6.0)

    c.save()
    buf.seek(0)
    return buf.read()


def _render_docx(body: ExportDraftDocxRequest) -> bytes:
    try:
        from docx import Document
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"DOCX export dependency missing: {e}. Install python-docx.",
        )

    document = Document()
    has_progress_summary = (
        body.overall_score is not None
        or body.issue_count is not None
        or body.progress_categories
        or body.exported_at
        or body.analysis_timestamp
    )

    if has_progress_summary:
        document.add_heading("Draft Progress Summary", level=1)
        document.add_paragraph(f"File name: {body.grant_name or 'N/A'}")
        document.add_paragraph(f"Draft title: {body.project_title or 'N/A'}")
        if body.exported_at:
            document.add_paragraph(f"Exported at: {body.exported_at}")
        if body.analysis_timestamp:
            document.add_paragraph(f"Analysis snapshot: {body.analysis_timestamp}")
        if body.overall_score is not None:
            document.add_paragraph(f"Overall score: {body.overall_score}/100")
        if body.issue_count is not None:
            document.add_paragraph(f"Open findings: {body.issue_count}")
        for category in body.progress_categories:
            document.add_paragraph(
                f"{category.label}: {category.score}/100 ({category.issues} issue{'s' if category.issues != 1 else ''})"
            )
            if category.weakest_metrics:
                document.add_paragraph(
                    f"Watch areas: {', '.join(category.weakest_metrics)}"
                )
        document.add_page_break()

    document.add_heading("Grant Proposal", level=0)
    if body.grant_name:
        document.add_paragraph(body.grant_name)
    document.add_paragraph(f"Project: {body.project_title or 'N/A'}")
    document.add_paragraph(f"Applicant: {body.applicant_organization or 'N/A'}")
    document.add_paragraph(f"Region: {body.region or 'N/A'}")
    document.add_paragraph(f"Summary: {body.project_summary or 'N/A'}")
    if body.requested_budget is not None:
        document.add_paragraph(f"Requested Funding: ${body.requested_budget:,.0f}")
    document.add_paragraph(f"Generated: {date.today().isoformat()}")

    for i, sec in enumerate(body.sections, start=1):
        title = (sec.title or f"Section {i}").strip()
        document.add_heading(f"{i}. {title}", level=1)
        for paragraph in (sec.body or "No content provided.").replace("\r\n", "\n").split("\n\n"):
            cleaned = paragraph.strip()
            if cleaned:
                document.add_paragraph(cleaned)

    buf = BytesIO()
    document.save(buf)
    buf.seek(0)
    return buf.read()


# ---------- Endpoints ----------
@app.get("/health")
def health():
    return {"status": "ok"}


def get_compliance_service() -> ComplianceEvaluationService:
    service = getattr(app.state, "compliance_service", None)
    if service is None:
        service = build_default_service()
        app.state.compliance_service = service
    return service


def get_proposal_analysis_service() -> ProposalAnalysisService:
    service = getattr(app.state, "proposal_analysis_service", None)
    if service is None:
        service = ProposalAnalysisService(get_compliance_service())
        app.state.proposal_analysis_service = service
    return service


@app.post("/evaluate/compliance", response_model=ComplianceEvaluationResponse)
def evaluate_compliance(body: ComplianceEvaluationRequest):
    return get_compliance_service().evaluate_section(body)


@app.post("/evaluate/proposal", response_model=ProposalAnalysisResponse)
async def evaluate_proposal(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="A PDF or DOCX file is required.")
    lower = file.filename.lower()
    if not (lower.endswith(".pdf") or lower.endswith(".docx")):
        raise HTTPException(status_code=400, detail="Only PDF and DOCX files are supported.")
    try:
        content = await file.read()
        analysis = get_proposal_analysis_service().analyze_upload(file.filename, content)
        return analysis
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/evaluate/proposal/reanalyze", response_model=ProposalAnalysisResponse)
def reanalyze_proposal(body: ProposalReanalyzeRequest):
    try:
        return get_proposal_analysis_service().reanalyze_sections(
            proposal_id=body.proposal_id,
            sections=body.sections,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Proposal analysis not found.") from exc


@app.get("/evaluate/proposal/{proposal_id}", response_model=ProposalAnalysisResponse)
def get_proposal_analysis(proposal_id: str):
    try:
        return get_proposal_analysis_service().load_analysis(proposal_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Proposal analysis not found.") from exc


@app.post("/evaluate/proposal/section-rewrite", response_model=ProposalSectionRewriteResponse)
def rewrite_proposal_section(body: ProposalSectionRewriteRequest):
    try:
        return get_proposal_analysis_service().rewrite_section(
            proposal_id=body.proposal_id,
            section_key=body.section_key,
            instruction=body.instruction,
            rewrite_scope=body.rewrite_scope,
            target_text=body.target_text,
            metric_id=body.metric_id,
            issue_id=body.issue_id,
            issue_message=body.issue_message,
            issue_recommendation=body.issue_recommendation,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Proposal analysis not found.") from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Section not found.") from exc


@app.post("/evaluate/proposal/chat", response_model=ProposalChatResponse)
def proposal_chat(body: ProposalChatRequest):
    try:
        return get_proposal_analysis_service().chat(
            proposal_id=body.proposal_id,
            message=body.message,
            section_key=body.section_key,
            metric_id=body.metric_id,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Proposal analysis not found.") from exc


@app.post("/api/parse-grant")
async def parse_grant(file: UploadFile = File(...)):
    """Parse uploaded grant document (PDF/DOCX/TXT) into structured requirements."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename")
    name = file.filename.lower()
    if not (name.endswith(".txt") or name.endswith(".pdf") or name.endswith(".docx")):
        raise HTTPException(status_code=400, detail="Only .txt, .pdf, .docx supported")
    try:
        content = await file.read()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not read file: {e}")
    # Parser expects a file-like with .name and .read() / .getvalue()
    class FileLike:
        def __init__(self, data: bytes, filename: str):
            self._io = BytesIO(data)
            self.name = filename
        def read(self, n=-1):
            return self._io.read(n)
        def getvalue(self):
            return self._io.getvalue()
    file_like = FileLike(content, file.filename)
    try:
        from backend.app.parsers.grant_parsers import parse_grant_upload_to_requirements
        requirements, raw_text = parse_grant_upload_to_requirements(file_like)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    if requirements is None:
        raise HTTPException(status_code=422, detail="Could not parse document")
    # Convert sections to serializable dicts
    req_dict = {
        "grant_name": requirements.get("grant_name"),
        "sections": [
            {
                "key": s.get("key"),
                "title": s.get("title"),
                "guidance": s.get("guidance", ""),
                "word_limit": s.get("word_limit"),
                "prompt_items": s.get("prompt_items", []),
            }
            for s in requirements.get("sections", [])
        ],
        "eligibility": requirements.get("eligibility", []),
        "word_limits": requirements.get("word_limits", {}),
        "must_include": requirements.get("must_include", []),
        "raw_text": requirements.get("raw_text", raw_text),
        "required_sections": requirements.get("required_sections", []),
        "parser_meta": requirements.get("parser_meta", {}),
    }
    return {"requirements": req_dict, "raw_text": raw_text}


@app.post("/api/generate-draft")
def generate_draft(body: GenerateDraftRequest):
    """Generate a baseline draft from project info and extracted requirements."""
    try:
        from backend.app.utils.grant_utils import generate_proposal_from_requirements
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"Backend import error: {e}")
    profile = body.profile.model_dump()
    profile.setdefault("community_name", profile.get("project_title", ""))
    profile.setdefault("local_priority", profile.get("problem_statement", ""))
    profile.setdefault("challenges", profile.get("problem_statement", ""))
    profile.setdefault("strengths", profile.get("project_summary", ""))
    profile.setdefault("evidence_note", profile.get("supporting_context", ""))
    requirements = body.requirements
    budget = body.requested_budget
    draft = generate_proposal_from_requirements(profile=profile, requirements=requirements, requested_budget=budget)
    return draft


@app.post("/api/enhance")
def enhance(body: EnhanceRequest):
    """Enhance draft sections using RAG + LLM."""
    try:
        from backend.app.llm.llm_utils import enhance_sections_with_metadata
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"Backend import error: {e}")
    result = enhance_sections_with_metadata(
        draft=body.draft,
        requirements=body.requirements,
        profile=body.profile,
        use_case=body.use_case,
    )
    return result


@app.post("/api/validate")
def validate(body: ValidateRequest):
    """Validate draft against requirements."""
    try:
        from backend.app.utils.validation_utils import validate_proposal_against_requirements
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"Backend import error: {e}")
    result = validate_proposal_against_requirements(draft=body.draft, requirements=body.requirements)
    return result


@app.post("/api/rewrite-section")
def rewrite_section(body: RewriteSectionRequest):
    """Rewrite one draft section with user instruction and return source references."""
    try:
        from backend.app.llm.llm_utils import rewrite_section_with_instruction
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"Backend import error: {e}")

    try:
        out = rewrite_section_with_instruction(
            section_key=body.section_key,
            section_title=body.section_title,
            current_text=body.current_text,
            instruction=body.instruction,
            requirements=body.requirements,
            profile=body.profile,
            use_case=body.use_case,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    return out


@app.post("/api/export-draft-pdf")
def export_draft_pdf(body: ExportDraftPdfRequest):
    """Export the final draft as a professionally formatted PDF."""
    if not body.sections:
        raise HTTPException(status_code=400, detail="At least one section is required for export.")

    pdf_bytes = _render_pdf(body)
    base = _safe_filename(body.project_title or body.grant_name or "grant_proposal")
    filename = f"{base}_proposal.pdf"
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export-draft-docx")
def export_draft_docx(body: ExportDraftDocxRequest):
    """Export the final draft as a DOCX document."""
    if not body.sections:
        raise HTTPException(status_code=400, detail="At least one section is required for export.")

    docx_bytes = _render_docx(body)
    base = _safe_filename(body.project_title or body.grant_name or "grant_proposal")
    filename = f"{base}_proposal.docx"
    return StreamingResponse(
        BytesIO(docx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
