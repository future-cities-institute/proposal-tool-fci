from typing import Any, Dict, List


def fit_programs(local_priority: str, programs: list[dict]) -> list[dict]:
    scored = []
    pr = (local_priority or "").lower()
    for program in programs:
        focus = [str(x).lower() for x in program.get("focus", [])]
        score = 1 if any(pr in item or item in pr for item in focus) else 0
        if score:
            scored.append(program)
    return scored


def generate_proposal_from_requirements(
    profile: Dict[str, Any], requirements: Dict[str, Any], requested_budget: int
) -> Dict[str, Any]:
    """
    Generates a baseline draft that follows the uploaded requirements section list.
    """
    sections_out: List[Dict[str, str]] = []

    for sec in requirements.get("sections", []):
        key = sec.get("key", "section")
        title = sec.get("title", "Section")
        guidance = sec.get("guidance", "")
        prompt_items = sec.get("prompt_items", []) or []

        body = _baseline_section_writer(
            title=title,
            guidance=guidance,
            prompt_items=prompt_items,
            profile=profile,
            requested_budget=requested_budget,
        )

        sections_out.append(
            {
                "key": key,
                "title": title,
                "body": body,
                "guidance": guidance,
                "prompt_items": prompt_items,
            }
        )

    return {
        "meta": {
            "project_title": profile.get("project_title") or profile.get("community_name"),
            "applicant_organization": profile.get("applicant_organization"),
            "requested_budget": requested_budget,
            "grant_name": requirements.get("grant_name", ""),
        },
        "sections": sections_out,
    }


def _baseline_section_writer(
    title: str, guidance: str, prompt_items: List[Dict[str, Any]], profile: Dict[str, Any], requested_budget: int
) -> str:
    """
    Non-LLM baseline text. The LLM can polish later.
    """
    project_title = profile.get("project_title") or profile.get("community_name", "")
    applicant = profile.get("applicant_organization", "")
    lead = profile.get("project_lead", "")
    region = profile.get("region", "")
    problem_statement = profile.get("problem_statement") or profile.get("local_priority", "")
    project_summary = profile.get("project_summary") or profile.get("strengths", "")
    objectives = profile.get("objectives", "")
    beneficiaries = profile.get("target_beneficiaries", "")
    activities = profile.get("key_activities", "")
    deliverables = profile.get("deliverables", "")
    expected_outcomes = profile.get("expected_outcomes", "")
    partners = profile.get("partners", "")
    timeline = profile.get("timeline", "")
    evaluation = profile.get("evaluation_plan", "")
    risks = profile.get("risks_mitigation", "")
    notes = profile.get("notes", "")
    supporting_context = profile.get("supporting_context") or profile.get("evidence_note", "")

    base: List[str] = []

    opener = applicant or "The applicant"
    if project_title:
        opener += f" is requesting ${requested_budget:,} to deliver {project_title}"
    else:
        opener += f" is requesting ${requested_budget:,} to deliver this project"
    if region:
        opener += f" in {region}"
    opener += "."
    base.append(opener)

    if problem_statement:
        base.append(f"Problem or opportunity: {problem_statement}")
    if project_summary:
        base.append(f"Project summary: {project_summary}")
    if objectives:
        base.append(f"Objectives: {objectives}")
    if beneficiaries:
        base.append(f"Target users or beneficiaries: {beneficiaries}")
    if activities:
        base.append(f"Key activities: {activities}")
    if deliverables:
        base.append(f"Deliverables: {deliverables}")
    if expected_outcomes:
        base.append(f"Expected outcomes: {expected_outcomes}")
    if partners:
        base.append(f"Partners and roles: {partners}")
    if timeline:
        base.append(f"Timeline: {timeline}")
    if evaluation:
        base.append(f"Evaluation approach: {evaluation}")
    if risks:
        base.append(f"Risks and mitigation: {risks}")
    if lead:
        base.append(f"Project lead: {lead}")
    if notes:
        base.append(f"Additional notes: {notes}")
    if supporting_context:
        base.append(f"Supporting context: {supporting_context[:2200]}")

    if guidance:
        base.append("")
        base.append("Application guidance (what this section should cover):")
        base.append(guidance)
    if prompt_items:
        base.append("")
        base.append("Application prompts to answer in this section:")
        for item in prompt_items[:6]:
            prompt_text = str(item.get("prompt_text") or "").strip()
            if prompt_text:
                word_limit = item.get("word_limit")
                response_style = str(item.get("response_style") or "").strip()
                heading = f"Sub-question: {prompt_text}"
                if isinstance(word_limit, int) and word_limit > 0:
                    heading += f" ({word_limit} words)"
                base.append(heading)
                if response_style:
                    base.append(f"Expected response style: {response_style}")
                base.append(
                    "Draft response: Provide a direct, distinct answer to this prompt using factual details from the project materials, then transition cleanly to the next sub-question."
                )

    return "\n\n".join(base).strip()
