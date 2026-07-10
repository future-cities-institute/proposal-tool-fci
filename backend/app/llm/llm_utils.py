# utils/llm_utils.py
from __future__ import annotations

import os
import json
import logging
import importlib.util
import re
from typing import Dict, Any, Optional, List

from backend.app.rag.use_cases import collection_for_use_case, normalize_use_case

_RAG_AVAILABLE: Optional[bool] = None
logger = logging.getLogger(__name__)
CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")


def _openai_sdk_available() -> bool:
    return importlib.util.find_spec("openai") is not None


def _get_rag_context(
    query: str,
    top_k: int = 6,
    persist_dir: Optional[str] = None,
    collection_name: str = "grant_library",
    where: Optional[Dict[str, Any]] = None,
) -> str:
    """Retrieve relevant grant-library excerpts for the query. Returns empty string if RAG unavailable."""
    global _RAG_AVAILABLE
    if _RAG_AVAILABLE is False:
        return ""
    try:
        from backend.app.rag.retrieve import retrieve
        _RAG_AVAILABLE = True
        out = retrieve(
            query=query,
            top_k=top_k,
            persist_dir=persist_dir,
            collection_name=collection_name,
            where=where,
        )
        return (out or "").strip()
    except Exception:
        _RAG_AVAILABLE = False
        return ""


def _tokenize_supporting_text(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _infer_supporting_tags(text: str, file_name: str) -> List[str]:
    haystack = f"{file_name}\n{text}".lower()
    tags: List[str] = []
    tag_rules = {
        "budget": [r"\bbudget\b", r"\bcost\b", r"\bfinancial\b", r"\$\d"],
        "timeline": [r"\btimeline\b", r"\bschedule\b", r"\bmilestone\b", r"\bphase\b"],
        "partners": [r"\bpartner\b", r"\bcollaborat", r"\bstakeholder\b", r"\bteam\b"],
        "deliverables": [r"\bdeliverable\b", r"\boutput\b", r"\bactivity\b"],
        "evaluation": [r"\bevaluation\b", r"\bmeasure\b", r"\bindicator\b", r"\bmonitor\b"],
        "outcomes": [r"\boutcome\b", r"\bimpact\b", r"\bbenefit\b", r"\bresult\b"],
        "risk": [r"\brisk\b", r"\bmitigat", r"\bconstraint\b", r"\bfeasib"],
        "project_need": [r"\bproblem\b", r"\bneed\b", r"\bchallenge\b", r"\bgap\b"],
    }
    for tag, patterns in tag_rules.items():
        if any(re.search(pattern, haystack) for pattern in patterns):
            tags.append(tag)
    return tags


def _chunk_supporting_text(text: str, max_chars: int = 900) -> List[str]:
    paragraphs = [re.sub(r"\s+", " ", part).strip() for part in re.split(r"\n{2,}", text or "") if part.strip()]
    chunks: List[str] = []
    current = ""
    for paragraph in paragraphs:
        if not current:
            current = paragraph
            continue
        if len(current) + len(paragraph) + 2 <= max_chars:
            current = f"{current}\n\n{paragraph}"
        else:
            chunks.append(current)
            current = paragraph
    if current:
        chunks.append(current)
    if chunks:
        return chunks
    compact = re.sub(r"\s+", " ", text or "").strip()
    return [compact[i : i + max_chars].strip() for i in range(0, len(compact), max_chars) if compact[i : i + max_chars].strip()]


def _build_supporting_doc_chunks(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    chunks: List[Dict[str, Any]] = []
    for doc in profile.get("supporting_documents", []) or []:
        file_name = str(doc.get("file_name") or "supporting_document")
        raw_text = str(doc.get("raw_text") or "").strip()
        if not raw_text:
            continue
        tags = _infer_supporting_tags(raw_text[:2500], file_name)
        for idx, chunk_text in enumerate(_chunk_supporting_text(raw_text), start=1):
            chunks.append(
                {
                    "file_name": file_name,
                    "chunk_index": idx,
                    "text": chunk_text,
                    "tags": tags,
                }
            )
    return chunks


def _score_supporting_chunk(query_tokens: List[str], chunk: Dict[str, Any], section: Dict[str, Any] | None = None) -> float:
    chunk_tokens = _tokenize_supporting_text(" ".join([chunk.get("text", ""), " ".join(chunk.get("tags", []))]))
    if not query_tokens or not chunk_tokens:
        return 0.0
    score = len(set(query_tokens) & set(chunk_tokens)) / max(1, len(set(query_tokens)))
    if section:
        title = str(section.get("title") or "").lower()
        guidance = str(section.get("guidance") or "").lower()
        if any(tag in title or tag in guidance for tag in chunk.get("tags", [])):
            score += 0.25
        if title and any(term in chunk.get("text", "").lower() for term in title.split()[:3]):
            score += 0.15
        if any(item.get("prompt_text", "").lower()[:24] in chunk.get("text", "").lower() for item in section.get("prompt_items", [])[:2]):
            score += 0.2
    return score


def _retrieve_supporting_doc_references(
    *,
    query: str,
    profile: Dict[str, Any],
    section: Dict[str, Any] | None = None,
    top_k: int = 4,
) -> List[Dict[str, Any]]:
    chunks = _build_supporting_doc_chunks(profile)
    query_tokens = _tokenize_supporting_text(query)
    ranked = sorted(chunks, key=lambda item: _score_supporting_chunk(query_tokens, item, section), reverse=True)
    refs: List[Dict[str, Any]] = []
    for idx, item in enumerate(ranked[:top_k], start=1):
        refs.append(
            {
                "rank": idx,
                "source": item["file_name"],
                "chunk_index": item["chunk_index"],
                "distance": None,
                "snippet": item["text"][:500],
                "source_type": "supporting_document",
            }
        )
    return refs


def _normalize_text_snippet(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _source_texts_for_prompt(profile: Dict[str, Any], supporting_refs: List[Dict[str, Any]]) -> List[str]:
    texts: List[str] = []
    for doc in profile.get("supporting_documents", []) or []:
        raw_text = str(doc.get("raw_text") or "").strip()
        if raw_text:
            texts.append(raw_text)
    for ref in supporting_refs or []:
        snippet = str(ref.get("snippet") or "").strip()
        if snippet:
            texts.append(snippet)
    return texts


def _prompt_keywords(prompt_text: str) -> List[str]:
    stopwords = {
        "the", "and", "for", "that", "this", "with", "from", "your", "please", "provide",
        "enter", "share", "what", "which", "about", "more", "than", "into", "over",
        "have", "has", "will", "would", "should", "could", "their", "organization",
        "project", "application", "below", "following", "information",
    }
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z/&'-]{2,}", prompt_text or "")]
    return [word for word in words if word not in stopwords][:8]


def _looks_like_question_boundary(line: str) -> bool:
    text = (line or "").strip()
    if not text:
        return True
    if re.match(r"(?i)^section\s+\d+", text):
        return True
    if re.match(r"(?i)^q\d+[a-z]?\.", text):
        return True
    if re.match(r"^\d+(?:\.[A-Za-z0-9]+)*\.\s+", text):
        return True
    if text.startswith(("?", "•", "-", "*")):
        return True
    if re.match(r"(?i)^limit\b|^select one\b|^check all that apply\b|^acceptable file types\b", text):
        return True
    return False


def _looks_like_instruction_line(line: str) -> bool:
    text = (line or "").strip()
    if not text:
        return True
    return bool(
        re.match(
            r"(?i)^(enter as|please |do not |limit\b|select one\b|select all\b|check all\b|e\.g\.|note:|acceptable file types\b)",
            text,
        )
    )


def _extract_answer_span_for_prompt(prompt_text: str, source_texts: List[str]) -> str:
    keywords = _prompt_keywords(prompt_text)
    if not keywords:
        return ""

    best_answer = ""
    best_score = 0
    for source_text in source_texts:
        lines = [line.strip() for line in (source_text or "").splitlines()]
        for idx, line in enumerate(lines):
            normalized = _normalize_text_snippet(line).lower()
            if not normalized:
                continue
            overlap = sum(1 for keyword in keywords if keyword in normalized)
            if overlap < max(2, min(3, len(keywords))):
                continue

            inline_match = re.search(r":\s*(.+)$", line)
            if inline_match and inline_match.group(1).strip():
                candidate = inline_match.group(1).strip()
                if candidate.upper() != "RESPONSE" and len(candidate) <= 220:
                    return candidate

            answer_lines: List[str] = []
            for next_line in lines[idx + 1 : idx + 5]:
                if _looks_like_question_boundary(next_line):
                    break
                cleaned = next_line.strip()
                if _looks_like_instruction_line(cleaned):
                    continue
                if cleaned and cleaned.upper() != "RESPONSE":
                    answer_lines.append(cleaned)
            candidate = _normalize_text_snippet(" ".join(answer_lines))
            if candidate and len(candidate) <= 500 and overlap > best_score:
                best_score = overlap
                best_answer = candidate

    return best_answer


def _extract_first_url(source_texts: List[str], *, prefer_social: bool = False) -> str:
    urls: List[str] = []
    for source_text in source_texts:
        urls.extend(re.findall(r"https?://[^\s)>\]]+", source_text or "", flags=re.I))
    if prefer_social:
        for url in urls:
            if any(domain in url.lower() for domain in ["linkedin.com", "x.com", "twitter.com", "facebook.com", "instagram.com"]):
                return url
    return urls[0] if urls else ""


def _extract_first_email(source_texts: List[str]) -> str:
    for source_text in source_texts:
        match = re.search(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", source_text or "", flags=re.I)
        if match:
            return match.group(0)
    return ""


def _extract_first_currency(source_texts: List[str]) -> str:
    for source_text in source_texts:
        match = re.search(r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s*USD)?", source_text or "", flags=re.I)
        if match:
            return _normalize_text_snippet(match.group(0))
    return ""


def _extract_first_year(source_texts: List[str]) -> str:
    for source_text in source_texts:
        match = re.search(r"\b(19|20)\d{2}\b", source_text or "")
        if match:
            return match.group(0)
    return ""


def _extract_last_year(text: str) -> str:
    years = re.findall(r"\b(?:19|20)\d{2}\b", text or "")
    return years[-1] if years else ""


def _extract_first_timezone(source_texts: List[str]) -> str:
    for source_text in source_texts:
        match = re.search(r"\bUTC\s*[+-]\s*\d{1,2}\b(?:[^\n,;.]*)", source_text or "", flags=re.I)
        if match:
            return _normalize_text_snippet(match.group(0))
    return ""


def _extract_first_integer(source_texts: List[str]) -> str:
    for source_text in source_texts:
        match = re.search(r"\b\d{1,4}\b", source_text or "")
        if match:
            return match.group(0)
    return ""


def _extract_first_integer_from_text(text: str) -> str:
    match = re.search(r"\b\d{1,4}\b", text or "")
    return match.group(0) if match else ""


def _profile_field_value_for_prompt(prompt_text: str, profile: Dict[str, Any]) -> str:
    lowered = (prompt_text or "").lower()
    if (
        "legal name" in lowered
        or "registered name" in lowered
        or "name of your organization" in lowered
        or ("organization" in lowered and "name" in lowered)
    ):
        return str(profile.get("applicant_organization") or "").strip()
    if "project" in lowered and "name" in lowered:
        return str(profile.get("project_title") or "").strip()
    if "funding opportunity" in lowered or "funding program" in lowered:
        return str(profile.get("funding_opportunity") or "").strip()
    if "project lead" in lowered or "primary contact" in lowered or "lead applicant" in lowered:
        return str(profile.get("project_lead") or "").strip()
    if "funding request" in lowered or "requested budget" in lowered or "amount requested" in lowered:
        requested_budget = profile.get("requested_budget")
        if requested_budget is None or requested_budget == "":
            return ""
        return str(requested_budget).strip()
    if "region" in lowered or "province" in lowered or "city" in lowered or "location" in lowered:
        return str(profile.get("region") or "").strip()
    if "website" in lowered:
        return str(profile.get("website") or "").strip()
    if "summary" in lowered:
        return str(profile.get("project_summary") or "").strip()
    if "problem" in lowered:
        return str(profile.get("problem_statement") or "").strip()
    if "objective" in lowered:
        return str(profile.get("objectives") or "").strip()
    if "partner" in lowered:
        return str(profile.get("partners") or "").strip()
    if "timeline" in lowered:
        return str(profile.get("timeline") or "").strip()
    return ""


def _prefill_prompt_response(
    *,
    prompt_item: Dict[str, Any],
    profile: Dict[str, Any],
    supporting_refs: List[Dict[str, Any]],
) -> str:
    explicit_value = _normalize_text_snippet(str(prompt_item.get("response_value") or ""))
    if explicit_value:
        return explicit_value

    prompt_text = str(prompt_item.get("prompt_text") or "").strip()
    response_style = str(prompt_item.get("response_style") or "")
    source_texts = _source_texts_for_prompt(profile, supporting_refs)
    lowered = prompt_text.lower()

    if response_style == "field" or any(
        token in lowered
        for token in [
            "website",
            "social media",
            "social channel",
            "email",
            "timezone",
            "current annual budget",
            "full-time employees",
            "what year was your organization founded",
            "what year",
        ]
    ):
        extracted = _extract_answer_span_for_prompt(prompt_text, source_texts)
        if extracted:
            if "website" in lowered:
                local_url = _extract_first_url([extracted], prefer_social=False)
                if local_url:
                    return local_url
            if "social media" in lowered or "social channel" in lowered:
                local_social = _extract_first_url([extracted], prefer_social=True)
                if local_social:
                    return local_social
            if "email" in lowered:
                local_email = _extract_first_email([extracted])
                if local_email:
                    return local_email
            if "timezone" in lowered:
                local_timezone = _extract_first_timezone([extracted])
                if local_timezone:
                    return local_timezone
            if "budget" in lowered and "annual" in lowered:
                local_budget = _extract_first_currency([extracted])
                if local_budget:
                    return local_budget
            if "founded" in lowered or "year" in lowered:
                local_year = _extract_last_year(extracted)
                if local_year:
                    return local_year
            if "number of full-time employees" in lowered or "full-time employees" in lowered:
                local_count = _extract_first_integer_from_text(extracted)
                if local_count:
                    return local_count
            return extracted
        if "website" in lowered:
            if "partner organization" in lowered:
                return ""
            return _extract_first_url(source_texts, prefer_social=False)
        if "social media" in lowered or "social channel" in lowered:
            return _extract_first_url(source_texts, prefer_social=True)
        if "email" in lowered:
            if "partner organization" in lowered:
                return ""
            return _extract_first_email(source_texts)
        if "timezone" in lowered:
            return _extract_first_timezone(source_texts)
        if "budget" in lowered and "annual" in lowered:
            return _extract_first_currency(source_texts)
        if "founded" in lowered or "year" in lowered:
            return _extract_first_year(source_texts)
        if "number of full-time employees" in lowered or "full-time employees" in lowered:
            return _extract_first_integer(source_texts)
        return _profile_field_value_for_prompt(prompt_text, profile)

    if response_style in {"selection", "multi_selection", "yes_no_explanation"}:
        extracted = _extract_answer_span_for_prompt(prompt_text, source_texts)
        if extracted:
            return extracted

        options = [str(option).strip() for option in (prompt_item.get("options") or []) if str(option).strip()]
        if not options:
            return ""
        source_blob = "\n".join(source_texts).lower()
        matched = [option for option in options if option.lower() in source_blob]
        if response_style == "selection":
            return matched[0] if matched else ""
        if response_style == "multi_selection":
            return ", ".join(matched[:4]) if matched else ""
        if response_style == "yes_no_explanation":
            if matched:
                first = matched[0]
                return first
            if re.search(r"\byes\b", source_blob):
                return "Yes"
            if re.search(r"\bno\b", source_blob):
                return "No"

    if response_style == "fixed_attestation":
        return _extract_answer_span_for_prompt(prompt_text, source_texts)

    return ""


def _build_payload(
    draft: Dict[str, Any],
    requirements: Dict[str, Any],
    profile: Dict[str, Any],
    section_references: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    supporting_doc_references: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    supporting_doc_context: str = "",
) -> Dict[str, Any]:
    sections = draft.get("sections", []) or []
    requirements_by_key = {str(s.get("key")): s for s in requirements.get("sections", []) or []}

    grant_name = (
        requirements.get("grant_name")
        or requirements.get("program_name")
        or requirements.get("name")
        or ""
    )
    raw_req_text = (requirements.get("raw_text") or "")[:6000]

    payload = {
        "grant_name": grant_name,
        "project_profile": {
            "project_title": profile.get("project_title", ""),
            "funding_opportunity": profile.get("funding_opportunity", ""),
            "applicant_organization": profile.get("applicant_organization", ""),
            "project_lead": profile.get("project_lead", ""),
            "region": profile.get("region", ""),
            "project_summary": profile.get("project_summary", ""),
            "problem_statement": profile.get("problem_statement", ""),
            "objectives": profile.get("objectives", ""),
            "target_beneficiaries": profile.get("target_beneficiaries", ""),
            "key_activities": profile.get("key_activities", ""),
            "deliverables": profile.get("deliverables", ""),
            "expected_outcomes": profile.get("expected_outcomes", ""),
            "timeline": profile.get("timeline", ""),
            "partners": profile.get("partners", ""),
            "other_funding_sources": profile.get("other_funding_sources", ""),
            "evaluation_plan": profile.get("evaluation_plan", ""),
            "risks_mitigation": profile.get("risks_mitigation", ""),
            "notes": profile.get("notes", ""),
            "supporting_context": (profile.get("supporting_context") or "").strip(),
            "supporting_documents": profile.get("supporting_documents", []) or [],
            "requested_budget": profile.get("requested_budget", None),
        },
        "requirements_text_snippet": raw_req_text,
        "sections_to_improve": [
            {
                "key": s.get("key"),
                "title": s.get("title"),
                "current_body": s.get("body", ""),
                "guidance_from_application": s.get("guidance", ""),
                "word_limit": s.get("word_limit", None),
                "prompt_items": requirements_by_key.get(str(s.get("key")), {}).get("prompt_items", []),
                "supporting_doc_excerpts": (supporting_doc_references or {}).get(str(s.get("key")), []),
                "reference_excerpts": (section_references or {}).get(str(s.get("key")), []),
            }
            for s in sections
        ],
        "supporting_document_excerpts": supporting_doc_context,
        "source_priority": [
            "uploaded supporting documents",
            "project info form",
            "funding package requirements",
            "past proposal library examples",
        ],
        "instructions": [
            """Rewrite EACH section into a grant-ready, detailed version aligned to the uploaded grant posting.
            You are a senior Canadian grant writer with experience supporting
            research, innovation, infrastructure, and multi-stakeholder grant initiatives.
            Write content that is submission-ready with minimal editing.

            Write in long-form paragraphs only (no bullet points, no numbered lists).
            Each section should be 2–5 well-developed paragraphs with clear transitions so
            the proposal reads as a cohesive narrative rather than isolated sections.

            If a section contains prompt_items, treat them as mandatory sub-questions.
            In that case, structure the section with short in-line subheadings for each prompt
            and provide a direct response under each one. Do not collapse multiple prompt_items
            into one generic paragraph if the application is clearly asking for distinct answers.
            Preserve the order of prompt_items as closely as possible.
            If a prompt item includes its own word limit, treat that as more specific than any section-level limit.

            Use respectful, strengths-based, plain-language writing.
            Avoid academic jargon, corporate buzzwords, or generic claims.

            Ground all writing strictly in the provided information.
            Do NOT invent facts, partners, legal status, timelines, funding amounts,
            or commitments that were not explicitly provided.

            Add practical implementation detail where appropriate, including:
            - phased activities (e.g., planning → implementation → evaluation),
            - who is responsible for what,
            - how partners or stakeholders are involved,
            - and key risks with reasonable mitigation approaches.

            Follow standard Canadian grant application norms:
            - clearly distinguish needs, activities, outputs, and outcomes,
            - describe feasibility and readiness,
            - and ensure alignment with funder priorities stated in the application.

            When supporting_context or supporting_documents are provided, use them as high-priority factual context
            for project details, constraints, implementation specifics, and language alignment.

            Source priority is critical:
            1. Uploaded supporting documents are the primary factual source.
            2. Project info form fields are secondary clarification/context.
            3. Funding package requirements define what must be answered.
            4. Past proposal library examples are style/structure references only.

            When a section includes prompt_items, answer each prompt directly within that section rather than leaving sub-questions implied.
            If the application template is question-heavy, the section should read like a polished response set, not a single blended summary.
            Preserve prompt-level subheadings in the rewritten output when they improve clarity.

            Respect any provided word_limit for each section where possible.
            Prioritize clarity and completeness over verbosity.

            Return JSON ONLY in this exact format:
            {"sections":[{"key":"<section_key>","text":"<rewritten section text>"}]}
            """
        ],
    }
    return payload


def _build_section_reference_map(
    sections: List[Dict[str, Any]],
    requirements: Dict[str, Any],
    profile: Dict[str, Any],
    *,
    top_k: int,
    persist_dir: Optional[str],
    collection_name: str,
) -> Dict[str, List[Dict[str, Any]]]:
    refs_by_key: Dict[str, List[Dict[str, Any]]] = {}
    grant_name = (
        requirements.get("grant_name")
        or requirements.get("program_name")
        or requirements.get("name")
        or profile.get("funding_opportunity")
        or ""
    )
    project_title = profile.get("project_title", "")
    project_summary = (profile.get("project_summary") or "")[:600]
    problem_statement = (profile.get("problem_statement") or "")[:600]

    for section in sections:
        section_key = str(section.get("key") or "")
        if not section_key:
            continue
        query = "\n\n".join(
            [
                grant_name,
                project_title,
                section.get("title", "") or "",
                section.get("guidance", "") or "",
                " ".join(item.get("prompt_text", "") for item in (section.get("prompt_items") or [])),
                (section.get("body", "") or "")[:1200],
                project_summary,
                problem_statement,
            ]
        ).strip()
        refs = _retrieve_rag_references(
            query=query,
            top_k=top_k,
            persist_dir=persist_dir,
            collection_name=collection_name,
        )
        refs_by_key[section_key] = refs
    return refs_by_key


def _build_supporting_doc_reference_map(
    sections: List[Dict[str, Any]],
    requirements: Dict[str, Any],
    profile: Dict[str, Any],
    *,
    top_k: int,
) -> Dict[str, List[Dict[str, Any]]]:
    refs_by_key: Dict[str, List[Dict[str, Any]]] = {}
    project_title = profile.get("project_title", "")
    project_summary = (profile.get("project_summary") or "")[:600]
    problem_statement = (profile.get("problem_statement") or "")[:600]

    for section in sections:
        section_key = str(section.get("key") or "")
        if not section_key:
            continue
        query = "\n\n".join(
            [
                project_title,
                section.get("title", "") or "",
                section.get("guidance", "") or "",
                " ".join(item.get("prompt_text", "") for item in (section.get("prompt_items") or [])),
                (section.get("body", "") or "")[:1000],
                project_summary,
                problem_statement,
                (requirements.get("grant_name") or ""),
            ]
        ).strip()
        refs_by_key[section_key] = _retrieve_supporting_doc_references(
            query=query,
            profile=profile,
            section=section,
            top_k=top_k,
        )
    return refs_by_key


def _retrieve_rag_references(
    query: str,
    top_k: int = 5,
    persist_dir: Optional[str] = None,
    collection_name: str = "grant_library",
    where: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Return structured RAG references for UI side panels."""
    try:
        from backend.app.rag.retrieve import embed_query
        from backend.app.rag.store import get_collection
    except Exception:
        return []

    q = (query or "").strip()
    if not q:
        return []

    try:
        col = get_collection(persist_dir=persist_dir, collection_name=collection_name)
        q_emb = embed_query(q)
        res = col.query(
            query_embeddings=[q_emb],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
            where=where,
        )
    except Exception:
        return []

    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]

    refs: List[Dict[str, Any]] = []
    for idx, (doc, meta, dist) in enumerate(zip(docs, metas, dists), start=1):
        m = meta or {}
        refs.append(
            {
                "rank": idx,
                "source": m.get("source", "unknown"),
                "chunk_index": m.get("chunk_index"),
                "distance": dist,
                "snippet": (doc or "").strip()[:500],
            }
        )
    return refs


def _call_chat_json(api_key: str, system_msg: str, user_payload: Dict[str, Any], *, temperature: float = 0.1) -> Dict[str, Any]:
    user_msg = json.dumps(user_payload, ensure_ascii=False)
    # Quick heuristic: detect likely non-OpenAI keys (e.g., OpenRouter keys start
    # with `sk-or-`). If such a key is present but no custom base URL is set,
    # fail fast with a helpful message to avoid confusing 401s.
    try:
        _base_url_env = os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE") or os.getenv("OPENAI_BASE_URL")
    except Exception:
        _base_url_env = None
    if api_key and isinstance(api_key, str) and api_key.startswith("sk-or-") and not _base_url_env:
        msg = (
            "OPENAI_API_KEY appears to be an OpenRouter/proxy key (starts with 'sk-or-'). "
            "If you're using a proxy (OpenRouter, self-hosted adapter, or Azure), set the appropriate base URL env var (e.g. OPENAI_BASE_URL) "
            "or use a native OpenAI API key from https://platform.openai.com/account/api-keys."
        )
        logger.error(msg)
        raise RuntimeError(msg)
    try:
        from openai import OpenAI  # v1+

        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            response_format={"type": "json_object"},
            temperature=temperature,
        )
        content = resp.choices[0].message.content or "{}"
        return json.loads(content)
    except Exception as e_v1:
        # Log useful debug info (masked API key and openai package version) to help
        # diagnose authentication problems without exposing the full secret.
        try:
            import openai as _openai_pkg

            _openai_ver = getattr(_openai_pkg, "__version__", None)
        except Exception:
            _openai_ver = None
        try:
            masked = "<none>"
            if api_key:
                masked = f"{api_key[:8]}...{api_key[-4:]} (len={len(api_key)})"
        except Exception:
            masked = "<error>"
        logger.error("OpenAI v1+ request failed: %s; api_key(masked)=%s; openai_pkg_version=%s", repr(e_v1), masked, _openai_ver)
        try:
            import openai  # legacy

            openai.api_key = api_key
            r = openai.ChatCompletion.create(
                model=CHAT_MODEL,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg},
                ],
                temperature=temperature,
            )
            content = r["choices"][0]["message"]["content"] or "{}"
            return json.loads(content)
        except Exception as e_legacy:
            raise RuntimeError(
                "LLM call failed in both OpenAI SDK v1+ and legacy modes."
                f"\n\nv1+ error: {repr(e_v1)}"
                f"\nlegacy error: {repr(e_legacy)}"
            )


def _format_prompt_response_section(section_title: str, responses: List[Dict[str, Any]]) -> str:
    blocks: List[str] = []
    for response in responses:
        heading = str(response.get("heading") or response.get("prompt_text") or "").strip()
        text = str(response.get("text") or "").strip()
        if response.get("is_container"):
            text = text or str(response.get("detail_text") or "").strip()
            if heading and text:
                blocks.append(f"{heading}\n{text}")
            elif heading:
                blocks.append(heading)
            elif text:
                blocks.append(text)
            continue
        if not text:
            text = "[No answer generated]"
        if heading:
            blocks.append(f"{heading}\n{text}")
        else:
            blocks.append(text)
    return "\n\n".join(blocks).strip()


def _is_structured_response_style(response_style: str) -> bool:
    return response_style in {
        "field",
        "selection",
        "multi_selection",
        "yes_no_explanation",
        "fixed_attestation",
        "upload_placeholder",
    }


def _should_preserve_prompt_labels(section_purpose: str, responses: List[Dict[str, Any]]) -> bool:
    if len(responses) > 1:
        return True
    if section_purpose in {"structured_form", "budget_timeline", "compliance_attestation", "attachments"}:
        return True
    if len(responses) <= 1:
        return False
    structured_count = sum(
        1
        for response in responses
        if _is_structured_response_style(str(response.get("response_style") or ""))
    )
    return structured_count >= max(2, len(responses) // 2)


def _format_section_output_by_purpose(section_title: str, responses: List[Dict[str, Any]], section_purpose: str) -> str:
    if section_purpose == "narrative" and not _should_preserve_prompt_labels(section_purpose, responses):
        paragraphs: List[str] = []
        for response in responses:
            text = str(response.get("text") or "").strip()
            if text:
                paragraphs.append(text)
        return "\n\n".join(paragraphs).strip()
    return _format_prompt_response_section(section_title, responses)


def _response_style_instructions(response_style: str) -> List[str]:
    if response_style == "field":
        return [
            "Return only the factual field value or a very short sentence if context is needed.",
            "Do not add rhetorical framing or background explanation.",
        ]
    if response_style == "selection":
        return [
            "Return the selected option first, then add a brief justification only if needed.",
            "Do not repeat all available options.",
        ]
    if response_style == "multi_selection":
        return [
            "List only the options that apply, then add a brief explanation if needed.",
            "Do not restate options that were not selected.",
        ]
    if response_style == "yes_no_explanation":
        return [
            "Start with a clear yes or no answer.",
            "Add a brief explanation only if the prompt or form context requires it.",
        ]
    if response_style == "budget_row":
        return [
            "Answer this like a budget row.",
            "State the category, the allocation amount if supported, and a concise description tied to project activities or deliverables.",
        ]
    if response_style == "milestone_row":
        return [
            "Answer this like a milestone row.",
            "State the timeframe, activities, and expected outcomes or key milestones directly.",
        ]
    if response_style == "fixed_attestation":
        return [
            "Preserve the attestation or certification intent of the template.",
            "Do not convert this into proposal narrative prose.",
            "Respond conservatively and directly.",
        ]
    if response_style == "upload_placeholder":
        return [
            "Acknowledge the upload or supporting material request succinctly.",
            "Do not invent attachment content that is not in the provided materials.",
        ]
    if response_style == "narrative_long":
        return [
            "Provide a direct but well-developed narrative response.",
            "Use concrete details and stay tightly aligned to the prompt.",
        ]
    return [
        "Provide a direct response to the prompt.",
        "Keep it concise and focused on the requested information.",
    ]


def _word_count(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text or ""))


def _default_budget_for_prompt_type(prompt_type: str) -> int:
    budgets = {
        "short_field": 20,
        "select_one": 20,
        "multi_select": 35,
        "yes_no": 18,
        "budget_row": 65,
        "milestone_row": 80,
        "upload": 8,
        "instruction": 70,
        "question": 80,
        "narrative": 95,
    }
    return budgets.get(prompt_type or "", 80)


def _prompt_generation_style(prompt_type: str) -> str:
    styles = {
        "short_field": "Return a concise field-style answer, usually one short sentence or phrase.",
        "select_one": "Select the single best-fit option and justify it briefly in one or two sentences. Do not list every option.",
        "multi_select": "List only the relevant selected options, then briefly explain why they apply. Do not restate irrelevant options.",
        "yes_no": "Answer Yes or No directly first, then add a short explanation only if needed.",
        "budget_row": "Return a concise budget-row style response with concrete category, amount logic, and what the funding covers.",
        "milestone_row": "Return a concise milestone response with timeframe, activities, and measurable milestone outcome.",
        "upload": "Acknowledge the requested upload or attachment briefly; do not invent file contents.",
    }
    return styles.get(prompt_type or "", "Write a direct, concise narrative answer to the prompt.")


def _normalize_response_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _response_triggers_condition(response_text: str, trigger: str | None) -> bool:
    normalized = _normalize_response_text(response_text)
    if not trigger:
        return True
    if trigger == "yes":
        return normalized.startswith("yes") or bool(re.search(r"\byes\b", normalized))
    if trigger == "no":
        return normalized.startswith("no") or bool(re.search(r"\bno\b", normalized))
    if trigger == "other":
        return bool(re.search(r"\bother\b", normalized))
    return bool(normalized)


def _is_active_prompt(prompt_item: Dict[str, Any], response_map: Dict[str, str]) -> bool:
    parent_prompt_id = str(prompt_item.get("parent_prompt_id") or "").strip()
    trigger = prompt_item.get("conditional_on_previous")
    if not parent_prompt_id or not trigger:
        return True
    parent_response = response_map.get(parent_prompt_id, "")
    return _response_triggers_condition(parent_response, str(trigger))

def _structured_heading_for_prompt(prompt_item: Dict[str, Any]) -> str:
    prompt_id = str(prompt_item.get("prompt_id") or "").strip()
    prompt_text = str(prompt_item.get("prompt_text") or "").strip()
    if prompt_text:
        prompt_text = re.sub(r"\s+", " ", prompt_text)
    if prompt_id and prompt_text:
        return f"{prompt_id}: {prompt_text}".strip()
    return prompt_text if prompt_text else prompt_id


def _normalize_selection_answer(text: str, options: List[str], *, allow_multiple: bool) -> str:
    cleaned = _normalize_text_snippet(text)
    if not cleaned:
        return ""
    normalized_options = [(option, option.lower()) for option in options if str(option).strip()]
    if not normalized_options:
        return cleaned

    selected: List[str] = []
    lower_text = cleaned.lower()
    for option, lower_option in normalized_options:
        if lower_option in lower_text:
            selected.append(option)

    if not selected:
        for candidate in re.split(r"[,;\n]+", cleaned):
            candidate_clean = candidate.strip(" .")
            if not candidate_clean:
                continue
            match = next((option for option, _ in normalized_options if option.lower() == candidate_clean.lower()), None)
            if match:
                selected.append(match)

    deduped: List[str] = []
    seen: set[str] = set()
    for option in selected:
        key = option.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(option)

    if not deduped:
        return ""
    if allow_multiple:
        return ", ".join(deduped[:4])
    return deduped[0]


def _validate_structured_prompt_response(prompt_item: Dict[str, Any], text: str) -> str:
    cleaned = _normalize_text_snippet(text)
    if not cleaned:
        return ""

    response_style = str(prompt_item.get("response_style") or "")
    options = [str(option).strip() for option in (prompt_item.get("options") or []) if str(option).strip()]

    if response_style == "field":
        lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
        first_line = lines[0] if lines else cleaned
        return first_line[:220]

    if response_style == "selection":
        return _normalize_selection_answer(cleaned, options, allow_multiple=False)

    if response_style == "multi_selection":
        return _normalize_selection_answer(cleaned, options, allow_multiple=True)

    if response_style == "yes_no_explanation":
        lowered = cleaned.lower()
        if lowered.startswith("yes"):
            return "Yes"
        if lowered.startswith("no"):
            return "No"
        if re.search(r"\byes\b", lowered) and not re.search(r"\bno\b", lowered):
            return "Yes"
        if re.search(r"\bno\b", lowered) and not re.search(r"\byes\b", lowered):
            return "No"
        return ""

    if response_style in {"fixed_attestation", "upload_placeholder"}:
        lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
        first_line = lines[0] if lines else cleaned
        return first_line[:280]

    return cleaned


def _structured_prompt_requires_deterministic_answer(prompt_item: Dict[str, Any]) -> bool:
    response_style = str(prompt_item.get("response_style") or "")
    return response_style in {
        "field",
        "selection",
        "multi_selection",
        "yes_no_explanation",
        "fixed_attestation",
        "upload_placeholder",
    }


def _section_purpose_generation_instructions(section_purpose: str) -> List[str]:
    if section_purpose == "structured_form":
        return [
            "Keep the section concise and field-oriented.",
            "Answer each active prompt directly without adding persuasive filler between fields.",
        ]
    if section_purpose == "budget_timeline":
        return [
            "Keep the section highly structured and implementation-focused.",
            "For budget prompts, state the category, the allocation or funding amount if supported, and a concise rationale tied to activities or deliverables.",
            "For milestone or timeline prompts, state the timeframe, core activities, and expected outcomes or milestones directly.",
        ]
    if section_purpose == "compliance_attestation":
        return [
            "Use conservative, declaration-style language.",
            "Do not turn this section into general proposal prose.",
            "Only include compliance, ethics, attestation, or disclosure details that are supported by the inputs.",
        ]
    if section_purpose == "attachments":
        return [
            "Answer attachment or upload prompts succinctly.",
            "Do not invent attachment names or content that were not provided.",
        ]
    return [
        "Answer each active prompt directly in order.",
        "Preserve the prompt headings and numbering in the final section output.",
        "Keep each answer context-aware, but do not merge multiple prompts into one blended response.",
    ]


def _build_prompt_instructions(prompt_item: Dict[str, Any]) -> List[str]:
    prompt_type = str(prompt_item.get("prompt_type") or "narrative")
    instructions = [_prompt_generation_style(prompt_type)]
    response_style = str(prompt_item.get("response_style") or "")
    instructions.extend(_response_style_instructions(response_style))
    effective_limit = prompt_item.get("effective_word_limit")
    if isinstance(effective_limit, int) and effective_limit > 0:
        instructions.append(f"Keep the answer within roughly {effective_limit} words.")
    options = prompt_item.get("options") or []
    if options and prompt_type in {"select_one", "multi_select", "yes_no"}:
        instructions.append(f"Relevant options available in the template: {', '.join(str(option) for option in options[:8])}.")
    if prompt_item.get("conditional_on_previous"):
        instructions.append("This is a conditional follow-up. Only answer it if the prior answer triggers it.")
    return instructions


def _should_use_prompt_by_prompt(section: Dict[str, Any]) -> bool:
    prompt_items = section.get("prompt_items") or []
    if len(prompt_items) <= 1:
        return False
    section_purpose = str(section.get("section_purpose") or "narrative")
    if section_purpose in {"structured_form", "budget_timeline", "compliance_attestation", "attachments"}:
        return True
    return False


def _allocate_prompt_word_budgets(prompt_items: List[Dict[str, Any]], section_word_limit: Optional[int]) -> List[Dict[str, Any]]:
    items = [dict(item) for item in (prompt_items or [])]
    if not items:
        return items

    explicit_total = 0
    unscoped_indices: List[int] = []
    weights: List[int] = []
    for idx, item in enumerate(items):
        explicit_limit = item.get("word_limit")
        if isinstance(explicit_limit, int) and explicit_limit > 0:
            item["effective_word_limit"] = explicit_limit
            explicit_total += explicit_limit
            continue
        prompt_type = str(item.get("prompt_type") or "")
        response_style = str(item.get("response_style") or "")
        weight = _default_budget_for_prompt_type(prompt_type)
        if response_style in {"field", "selection", "yes_no_explanation", "upload_placeholder"}:
            weight = min(weight, 24)
        elif response_style == "multi_selection":
            weight = min(weight, 35)
        elif response_style == "narrative_long":
            weight = max(weight, 100)
        weights.append(weight)
        unscoped_indices.append(idx)

    if isinstance(section_word_limit, int) and section_word_limit > 0 and unscoped_indices:
        remaining = max(20 * len(unscoped_indices), section_word_limit - explicit_total)
        total_weight = sum(_default_budget_for_prompt_type(str(items[idx].get("prompt_type") or "")) for idx in unscoped_indices) or len(unscoped_indices)
        for idx in unscoped_indices:
            weight = _default_budget_for_prompt_type(str(items[idx].get("prompt_type") or ""))
            allocated = max(18, round((weight / total_weight) * remaining))
            items[idx]["effective_word_limit"] = allocated
    else:
        for idx in unscoped_indices:
            items[idx]["effective_word_limit"] = _default_budget_for_prompt_type(str(items[idx].get("prompt_type") or ""))

    return items


def _compress_section_to_limit(
    *,
    api_key: str,
    section_title: str,
    section_text: str,
    word_limit: int,
    prompt_items: List[Dict[str, Any]],
) -> str:
    if not section_text or _word_count(section_text) <= word_limit:
        return section_text

    payload = {
        "section_title": section_title,
        "word_limit": word_limit,
        "current_word_count": _word_count(section_text),
        "prompt_items": [
            {
                "prompt_id": item.get("prompt_id"),
                "prompt_text": item.get("prompt_text"),
                "prompt_type": item.get("prompt_type"),
                "effective_word_limit": item.get("effective_word_limit"),
            }
            for item in (prompt_items or [])
        ],
        "text": section_text,
        "instructions": [
            "Shorten the section to fit within the stated limit.",
            "Preserve direct answers to every prompt item.",
            "Remove redundancy and filler first.",
            "Keep factual integrity and do not invent anything.",
            "Return JSON only: {\"text\":\"<compressed section>\"}",
        ],
    }
    data = _call_chat_json(
        api_key,
        "You are a precise grant editor compressing a proposal section to a hard word limit without losing required answers.",
        payload,
        temperature=0.0,
    )
    compressed = str(data.get("text") or "").strip()
    return compressed or section_text


def _generate_prompt_aware_sections(
    *,
    api_key: str,
    sections: List[Dict[str, Any]],
    requirements: Dict[str, Any],
    profile: Dict[str, Any],
    section_references: Dict[str, List[Dict[str, Any]]],
    supporting_doc_references: Dict[str, List[Dict[str, Any]]],
    use_case_norm: str,
    coverage_out: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, str]:
    out: Dict[str, str] = {}
    grant_name = (
        requirements.get("grant_name")
        or requirements.get("program_name")
        or requirements.get("name")
        or profile.get("funding_opportunity")
        or ""
    )
    system_msg = (
        "You are a senior Canadian grant writer. Generate one section at a time for a question-heavy application template. "
        "Answer prompt items directly and concisely. Use uploaded supporting documents as the primary factual source, "
        "project profile fields as secondary context, and proposal-library references only as secondary style/structure guidance. "
        "Do not invent facts or restate every checkbox option when the form only needs the selected answer."
    )

    for section in sections:
        section_purpose = str(section.get("section_purpose") or "narrative")
        prompt_items = _allocate_prompt_word_budgets(
            section.get("prompt_items") or [],
            section.get("word_limit"),
        )
        if len(prompt_items) <= 1:
            continue
        response_map: Dict[str, str] = {}
        response_blocks: List[Dict[str, str]] = []
        shared_payload = {
            "grant_name": grant_name,
            "section": {
                "key": section.get("key"),
                "title": section.get("title"),
                "guidance": section.get("guidance", ""),
                "word_limit": section.get("word_limit"),
                "section_purpose": section_purpose,
            },
            "project_profile": profile,
            "supporting_document_excerpts": supporting_doc_references.get(str(section.get("key")), []),
            "reference_excerpts": section_references.get(str(section.get("key")), []),
            "source_priority": [
                "uploaded supporting documents",
                "project info form",
                "funding package requirements",
                "past proposal library examples",
            ],
            "rag_use_case": use_case_norm,
        }

        if section_purpose == "narrative" and len(prompt_items) <= 1:
            active_prompt_items = [item for item in prompt_items if _is_active_prompt(item, response_map)]
            if not active_prompt_items:
                continue
            prompt_payload = {
                **shared_payload,
                "prompt_items": active_prompt_items,
                "instructions": [
                    *_section_purpose_generation_instructions(section_purpose),
                    "Address every active prompt item in order, but keep the output readable as one coherent narrative section.",
                    "Treat each prompt item as a distinct response obligation even when the final section reads smoothly.",
                    "Respect each prompt item's response_style, word limit, and local instructions.",
                    "Do not answer in disconnected mini-fields unless the prompt wording clearly requires it.",
                    "Return JSON only in this format: {\"text\":\"<section text>\"}.",
                ],
            }
            data = _call_chat_json(api_key, system_msg, prompt_payload, temperature=0.1)
            formatted = str(data.get("text") or "").strip()
            if not formatted:
                continue
            section_limit = section.get("word_limit")
            if isinstance(section_limit, int) and section_limit > 0:
                formatted = _compress_section_to_limit(
                    api_key=api_key,
                    section_title=str(section.get("title") or ""),
                    section_text=formatted,
                    word_limit=section_limit,
                    prompt_items=prompt_items,
                )
            if formatted:
                out[str(section.get("key"))] = formatted
            continue

        for prompt_item in prompt_items:
            if not _is_active_prompt(prompt_item, response_map):
                continue
            prefilled = _prefill_prompt_response(
                prompt_item=prompt_item,
                profile=profile,
                supporting_refs=supporting_doc_references.get(str(section.get("key")), []),
            )
            prefilled = _validate_structured_prompt_response(prompt_item, prefilled)
            if prefilled:
                prompt_id = str(prompt_item.get("prompt_id") or "")
                heading = _structured_heading_for_prompt(prompt_item)
                response_map[prompt_id] = prefilled
                response_blocks.append({"prompt_id": prompt_id, "heading": heading, "text": prefilled})
                continue
            if _structured_prompt_requires_deterministic_answer(prompt_item):
                continue
            prompt_payload = {
                **shared_payload,
                "prompt_item": prompt_item,
                "prior_answers": [
                    {"prompt_id": item["prompt_id"], "text": response_map[item["prompt_id"]]}
                    for item in prompt_items
                    if item.get("prompt_id") in response_map
                ],
                "instructions": [
                    "Answer this prompt directly.",
                    "Do not restate the whole section.",
                    "Use a short heading and a compact answer.",
                    *_section_purpose_generation_instructions(section_purpose),
                    *_build_prompt_instructions(prompt_item),
                    f"Prompt ID: {prompt_item.get('prompt_id')}",
                    f"Prompt text: {str(prompt_item.get('prompt_text') or '').strip()}",
                    f"Prompt detail/context: {str(prompt_item.get('detail_text') or '').strip()[:400]}",
                    "Return JSON only in this format: {\"prompt_id\":\"...\",\"heading\":\"...\",\"text\":\"...\"}",
                ],
            }
            data = _call_chat_json(api_key, system_msg, prompt_payload, temperature=0.1)
            text = str(data.get("text") or "").strip()
            text = _validate_structured_prompt_response(prompt_item, text)
            if not text:
                continue
            prompt_id = str(data.get("prompt_id") or prompt_item.get("prompt_id") or "")
            heading = _structured_heading_for_prompt(prompt_item)
            response_map[prompt_id] = text
            response_blocks.append({"prompt_id": prompt_id, "heading": heading, "text": text})

        missing_prompts = [
            item for item in prompt_items
            if _is_active_prompt(item, response_map) and str(item.get("prompt_id") or "") not in response_map
        ]
        for prompt_item in missing_prompts:
            prefilled = _prefill_prompt_response(
                prompt_item=prompt_item,
                profile=profile,
                supporting_refs=supporting_doc_references.get(str(section.get("key")), []),
            )
            prefilled = _validate_structured_prompt_response(prompt_item, prefilled)
            if prefilled:
                prompt_id = str(prompt_item.get("prompt_id") or "")
                heading = _structured_heading_for_prompt(prompt_item)
                response_map[prompt_id] = prefilled
                response_blocks.append({"prompt_id": prompt_id, "heading": heading, "text": prefilled})
                continue
            if _structured_prompt_requires_deterministic_answer(prompt_item):
                continue
            fallback_payload = {
                **shared_payload,
                "prompt_item": prompt_item,
                "prior_answers": response_blocks[-3:],
                "instructions": [
                    "A previous pass did not answer this required prompt. Fill it now.",
                    *_section_purpose_generation_instructions(section_purpose),
                    *_build_prompt_instructions(prompt_item),
                    f"Prompt ID: {prompt_item.get('prompt_id')}",
                    f"Prompt text: {str(prompt_item.get('prompt_text') or '').strip()}",
                    f"Prompt detail/context: {str(prompt_item.get('detail_text') or '').strip()[:400]}",
                    "Return JSON only in this format: {\"prompt_id\":\"...\",\"heading\":\"...\",\"text\":\"...\"}",
                ],
            }
            data = _call_chat_json(api_key, system_msg, fallback_payload, temperature=0.0)
            text = str(data.get("text") or "").strip()
            text = _validate_structured_prompt_response(prompt_item, text)
            if not text:
                continue
            prompt_id = str(data.get("prompt_id") or prompt_item.get("prompt_id") or "")
            heading = _structured_heading_for_prompt(prompt_item)
            response_map[prompt_id] = text
            response_blocks.append({"prompt_id": prompt_id, "heading": heading, "text": text})

        ordered_responses: List[Dict[str, Any]] = []
        for prompt_item in prompt_items:
            prompt_id = str(prompt_item.get("prompt_id") or "")
            ordered_responses.append(
                {
                    "prompt_id": prompt_id,
                    "heading": next((block["heading"] for block in response_blocks if block["prompt_id"] == prompt_id), _structured_heading_for_prompt(prompt_item)),
                    "text": response_map.get(prompt_id, ""),
                    "prompt_text": str(prompt_item.get("prompt_text") or ""),
                    "response_style": str(prompt_item.get("response_style") or ""),
                }
            )
        if coverage_out is not None:
            coverage_out[str(section.get("key"))] = {
                "section_key": str(section.get("key") or ""),
                "section_title": str(section.get("title") or ""),
                "prompts": [
                    {
                        "prompt_id": str(item.get("prompt_id") or ""),
                        "prompt_text": str(item.get("prompt_text") or ""),
                        "response_style": str(item.get("response_style") or ""),
                        "answered": bool(str(item.get("text") or "").strip()),
                        "text": str(item.get("text") or ""),
                    }
                    for item in ordered_responses
                ],
            }
        formatted = _format_section_output_by_purpose(
            str(section.get("title") or ""),
            ordered_responses,
            section_purpose,
        )
        section_limit = section.get("word_limit")
        if isinstance(section_limit, int) and section_limit > 0:
            formatted = _compress_section_to_limit(
                api_key=api_key,
                section_title=str(section.get("title") or ""),
                section_text=formatted,
                word_limit=section_limit,
                prompt_items=prompt_items,
            )
        if formatted:
            out[str(section.get("key"))] = formatted
    return out


def _build_prompt_coverage_map(
    sections: List[Dict[str, Any]],
    requirements: Dict[str, Any] | None = None,
) -> Dict[str, Dict[str, Any]]:
    requirements_by_key = {
        str(section.get("key") or ""): section
        for section in (requirements or {}).get("sections", []) or []
    }
    coverage: Dict[str, Dict[str, Any]] = {}
    for section in sections or []:
        section_key = str(section.get("key") or "")
        prompt_items = (
            section.get("prompt_items")
            or requirements_by_key.get(section_key, {}).get("prompt_items", [])
            or []
        )
        if not prompt_items:
            continue
        coverage[section_key] = {
            "section_key": section_key,
            "section_title": str(section.get("title") or ""),
            "prompts": [
                {
                    "prompt_id": str(item.get("prompt_id") or ""),
                    "prompt_text": str(item.get("prompt_text") or ""),
                    "response_style": str(item.get("response_style") or ""),
                    "answered": False,
                    "text": "",
                }
                for item in prompt_items
                if str(item.get("prompt_id") or "").strip() and str(item.get("prompt_text") or "").strip()
            ],
        }
    return coverage


def enhance_sections_with_metadata(
    draft: Dict[str, Any],
    requirements: Dict[str, Any] | None = None,
    profile: Dict[str, Any] | None = None,
    *,
    use_rag: bool = True,
    rag_top_k: int = 6,
    rag_persist_dir: Optional[str] = None,
    rag_collection_name: str = "grant_library",
    use_case: Optional[str] = None,
) -> Dict[str, Any]:
    coverage: Dict[str, Dict[str, Any]] = {}
    enhanced = enhance_sections(
        draft=draft,
        requirements=requirements,
        profile=profile,
        use_rag=use_rag,
        rag_top_k=rag_top_k,
        rag_persist_dir=rag_persist_dir,
        rag_collection_name=rag_collection_name,
        use_case=use_case,
        coverage_out=coverage,
    )
    sections = draft.get("sections", []) or []
    fallback_coverage = _build_prompt_coverage_map(sections, requirements=requirements)
    for section_key, section_coverage in fallback_coverage.items():
        if section_key not in coverage:
            coverage[section_key] = section_coverage

    return {
        "enhanced": enhanced,
        "prompt_coverage": coverage,
    }


def enhance_sections(
    draft: Dict[str, Any],
    requirements: Dict[str, Any] | None = None,
    profile: Dict[str, Any] | None = None,
    *,
    use_rag: bool = True,
    rag_top_k: int = 6,
    rag_persist_dir: Optional[str] = None,
    rag_collection_name: str = "grant_library",
    use_case: Optional[str] = None,
    coverage_out: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, str]:
    """
    Returns dict mapping section_key -> improved body text
    ex: {"need_statement": "...", "budget_justification": "..."}
    When use_rag is True, retrieves relevant grant-library excerpts and injects them into the prompt.
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        # fail gracefully (app still works)
        return {}
    if not _openai_sdk_available():
        logger.warning("OpenAI SDK not installed; skipping section enhancement")
        return {}

    requirements = requirements or {}
    profile = profile or {}

    sections = draft.get("sections", []) or []
    if not sections:
        return {}

    use_case_norm = normalize_use_case(use_case)
    rag_collection = collection_for_use_case(use_case_norm, base_collection=rag_collection_name)
    section_references: Dict[str, List[Dict[str, Any]]] = {}
    supporting_doc_references: Dict[str, List[Dict[str, Any]]] = {}
    supporting_doc_context = ""

    if profile.get("supporting_documents"):
        supporting_doc_references = _build_supporting_doc_reference_map(
            sections=sections,
            requirements=requirements,
            profile=profile,
            top_k=min(4, rag_top_k),
        )
        supporting_blocks: List[str] = []
        for refs in supporting_doc_references.values():
            for ref in refs[:2]:
                block = (
                    f"Source: {ref.get('source', 'supporting document')} "
                    f"(chunk {ref.get('chunk_index', '—')})\n{ref.get('snippet', '')}"
                )
                if block not in supporting_blocks:
                    supporting_blocks.append(block)
        supporting_doc_context = "\n\n---\n\n".join(supporting_blocks)

    # RAG: retrieve relevant grant-library context and add to payload when available
    if use_rag:
        grant_name = (
            requirements.get("grant_name")
            or requirements.get("program_name")
            or requirements.get("name")
            or ""
        )
        raw_req = (requirements.get("raw_text") or "")[:2000]
        rag_query = f"{grant_name}\n\n{raw_req}".strip() or "grant application project development"
        rag_context = _get_rag_context(
            query=rag_query,
            top_k=rag_top_k,
            persist_dir=rag_persist_dir,
            collection_name=rag_collection,
        )
        if rag_context:
            section_references = _build_section_reference_map(
                sections=sections,
                requirements=requirements,
                profile=profile,
                top_k=min(3, rag_top_k),
                persist_dir=rag_persist_dir,
                collection_name=rag_collection,
            )
        payload = _build_payload(
            draft=draft,
            requirements=requirements,
            profile=profile,
            section_references=section_references,
            supporting_doc_references=supporting_doc_references,
            supporting_doc_context=supporting_doc_context,
        )
        if rag_context:
            payload["grant_library_excerpts"] = rag_context
            payload["instructions"].append(
                "Use the attached grant_library_excerpts and each section's reference_excerpts only as secondary examples to strengthen writing with "
                "evidence, phrasing, structure, and funder-fit cues from past successful materials. "
                "Prefer uploaded supporting document excerpts over proposal-library examples for project-specific facts. Do not copy verbatim."
            )
    else:
        payload = _build_payload(
            draft=draft,
            requirements=requirements,
            profile=profile,
            supporting_doc_references=supporting_doc_references,
            supporting_doc_context=supporting_doc_context,
        )
    payload["rag_use_case"] = use_case_norm

    prompt_heavy_sections = [
        section for section in sections
        if len(section.get("prompt_items") or []) > 1
        and (
            _should_use_prompt_by_prompt(section)
            or str(section.get("section_purpose") or "narrative") == "narrative"
        )
    ]
    prompt_aware_output: Dict[str, str] = {}
    if prompt_heavy_sections:
        prompt_aware_output = _generate_prompt_aware_sections(
            api_key=api_key,
            sections=prompt_heavy_sections,
            requirements=requirements,
            profile=profile,
            section_references=section_references,
            supporting_doc_references=supporting_doc_references,
            use_case_norm=use_case_norm,
            coverage_out=coverage_out,
        )
        if len(prompt_aware_output) == len(sections):
            return prompt_aware_output

    system_msg = (
        """You are a senior Canadian grant writer with 10+ years of experience writing successful federal, provincial, research, innovation, infrastructure, and economic development grant applications.
        You write in clear, professional, funder-facing language. Your output should be ready for submission with minimal editing. Write with concrete implementation detail.
        Follow the grant posting requirements and do not invent facts.
        When the user payload includes grant_library_excerpts, use them as reference material to inform phrasing and structure where relevant; do not copy verbatim."""
    )
    data = _call_chat_json(api_key, system_msg, payload, temperature=0.1)

    out: Dict[str, str] = {}
    for item in (data.get("sections", []) or []):
        k = item.get("key")
        t = item.get("text")
        if k and t:
            out[str(k)] = str(t)

    out.update(prompt_aware_output)

    sections_by_key = {str(section.get("key") or ""): section for section in sections}
    for section_key, text in list(out.items()):
        section = sections_by_key.get(section_key)
        if not section:
            continue
        section_limit = section.get("word_limit")
        if not isinstance(section_limit, int) or section_limit <= 0:
            continue
        prompt_items = _allocate_prompt_word_budgets(section.get("prompt_items") or [], section_limit)
        if _word_count(text) > section_limit:
            out[section_key] = _compress_section_to_limit(
                api_key=api_key,
                section_title=str(section.get("title") or ""),
                section_text=text,
                word_limit=section_limit,
                prompt_items=prompt_items,
            )

    return out


def rewrite_section_with_instruction(
    *,
    section_key: str,
    section_title: str,
    current_text: str,
    instruction: str,
    requirements: Optional[Dict[str, Any]] = None,
    profile: Optional[Dict[str, Any]] = None,
    use_rag: bool = True,
    rag_top_k: int = 5,
    rag_persist_dir: Optional[str] = None,
    rag_collection_name: str = "grant_library",
    use_case: Optional[str] = None,
) -> Dict[str, Any]:
    """Rewrite a single section using user instruction; returns text + structured references."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return {"text": (current_text or "").strip(), "references": []}
    if not _openai_sdk_available():
        logger.warning("OpenAI SDK not installed; skipping section rewrite")
        return {"text": (current_text or "").strip(), "references": []}

    requirements = requirements or {}
    profile = profile or {}

    use_case_norm = normalize_use_case(use_case)
    rag_collection = collection_for_use_case(use_case_norm, base_collection=rag_collection_name)

    grant_name = (
        requirements.get("grant_name")
        or requirements.get("program_name")
        or requirements.get("name")
        or ""
    )
    rag_query = "\n\n".join(
        [
            grant_name,
            section_title or section_key,
            instruction or "",
            (current_text or "")[:1200],
            (requirements.get("raw_text") or "")[:1200],
        ]
    ).strip()

    references: List[Dict[str, Any]] = []
    excerpts = ""
    if use_rag:
        references = _retrieve_rag_references(
            query=rag_query,
            top_k=rag_top_k,
            persist_dir=rag_persist_dir,
            collection_name=rag_collection,
        )
        excerpt_blocks = []
        for ref in references:
            source = ref.get("source", "unknown")
            chunk_index = ref.get("chunk_index", "—")
            snippet = ref.get("snippet", "")
            excerpt_blocks.append(
                f"Source: {source} (chunk {chunk_index})\n{snippet}"
            )
        excerpts = "\n\n---\n\n".join(excerpt_blocks)

    payload = {
        "grant_name": grant_name,
        "section": {
            "key": section_key,
            "title": section_title,
            "current_text": current_text or "",
        },
        "instruction": (instruction or "").strip(),
        "project_profile": profile,
        "requirements_text_snippet": (requirements.get("raw_text") or "")[:3000],
        "rag_use_case": use_case_norm,
        "grant_library_excerpts": excerpts,
        "supporting_document_excerpts": _retrieve_supporting_doc_references(
            query=rag_query,
            profile=profile,
            top_k=4,
        ),
    }

    system_msg = (
        "You are a senior Canadian grant writer. Rewrite one section only. "
        "Follow user instruction exactly, keep factual integrity, and do not invent facts. "
        "Use uploaded supporting document excerpts as the primary factual source. "
        "Use grant-library excerpts only as secondary structural guidance and do not copy verbatim. "
        "Return JSON only: {\"text\":\"<rewritten section>\"}."
    )
    user_msg = json.dumps(payload, ensure_ascii=False)

    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
        )
        content = resp.choices[0].message.content or "{}"
        data = json.loads(content)
    except Exception as e_v1:
        try:
            import openai

            openai.api_key = api_key
            r = openai.ChatCompletion.create(
                model=CHAT_MODEL,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg},
                ],
                temperature=0.2,
            )
            content = r["choices"][0]["message"]["content"] or "{}"
            data = json.loads(content)
        except Exception as e_legacy:
            raise RuntimeError(
                "Section rewrite failed in both OpenAI SDK modes."
                f"\n\nv1+ error: {repr(e_v1)}"
                f"\nlegacy error: {repr(e_legacy)}"
            )

    text = str(data.get("text") or "").strip() or (current_text or "").strip()
    return {"text": text, "references": references}
