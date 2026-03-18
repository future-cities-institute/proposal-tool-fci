# utils/llm_utils.py
from __future__ import annotations

import os
import json
import logging
import importlib.util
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


def _build_payload(
    draft: Dict[str, Any],
    requirements: Dict[str, Any],
    profile: Dict[str, Any],
    section_references: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    sections = draft.get("sections", []) or []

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
                "reference_excerpts": (section_references or {}).get(str(s.get("key")), []),
            }
            for s in sections
        ],
        "instructions": [
            """Rewrite EACH section into a grant-ready, detailed version aligned to the uploaded grant posting.
            You are a senior Canadian grant writer with experience supporting
            research, innovation, infrastructure, and multi-stakeholder grant initiatives.
            Write content that is submission-ready with minimal editing.

            Write in long-form paragraphs only (no bullet points, no numbered lists).
            Each section should be 2–5 well-developed paragraphs with clear transitions so
            the proposal reads as a cohesive narrative rather than isolated sections.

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

            When supporting_context or supporting_documents are provided, use them as extra factual context
            for project details, constraints, implementation specifics, and language alignment.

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
        )
        if rag_context:
            payload["grant_library_excerpts"] = rag_context
            payload["instructions"].append(
                "Use the attached grant_library_excerpts and each section's reference_excerpts when relevant to strengthen writing with "
                "evidence, phrasing, structure, and funder-fit cues from past successful materials. "
                "Prefer the most relevant section-specific references. Do not copy verbatim."
            )
    else:
        payload = _build_payload(draft=draft, requirements=requirements, profile=profile)
    payload["rag_use_case"] = use_case_norm

    system_msg = (
        """You are a senior Canadian grant writer with 10+ years of experience writing successful federal, provincial, research, innovation, infrastructure, and economic development grant applications.
        You write in clear, professional, funder-facing language. Your output should be ready for submission with minimal editing. Write with concrete implementation detail.
        Follow the grant posting requirements and do not invent facts.
        When the user payload includes grant_library_excerpts, use them as reference material to inform phrasing and structure where relevant; do not copy verbatim."""
    )
    user_msg = json.dumps(payload, ensure_ascii=False)

    # --- Prefer OpenAI Python SDK v1+ ---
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
            temperature=0.1,
        )

        content = resp.choices[0].message.content or "{}"
        data = json.loads(content)

    except Exception as e_v1:
        # --- Fallback for legacy openai<1.0 ---
        try:
            import openai  # legacy
            openai.api_key = api_key

            r = openai.ChatCompletion.create(
                model=CHAT_MODEL,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg},
                ],
                temperature=0.3,
            )
            content = r["choices"][0]["message"]["content"] or "{}"
            data = json.loads(content)

        except Exception as e_legacy:
            # IMPORTANT: don't silently swallow both failures
            raise RuntimeError(
                "LLM call failed in both OpenAI SDK v1+ and legacy modes."
                f"\n\nv1+ error: {repr(e_v1)}"
                f"\nlegacy error: {repr(e_legacy)}"
            )

    out: Dict[str, str] = {}
    for item in (data.get("sections", []) or []):
        k = item.get("key")
        t = item.get("text")
        if k and t:
            out[str(k)] = str(t)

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
    }

    system_msg = (
        "You are a senior Canadian grant writer. Rewrite one section only. "
        "Follow user instruction exactly, keep factual integrity, and do not invent facts. "
        "If source excerpts are provided, use them only as reference guidance and do not copy verbatim. "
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
