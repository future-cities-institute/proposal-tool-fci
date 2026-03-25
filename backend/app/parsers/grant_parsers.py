from __future__ import annotations
from typing import Dict, Any, Tuple
from io import BytesIO
import json
import logging
import os
import re

logger = logging.getLogger(__name__)
CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
VALID_SECTION_ROMANS = {"I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"}
QUESTION_ID_PATTERN = r"(?:Q\d+[a-z]?|\d+(?:\.[A-Za-z0-9]+)*)"

def _read_txt(file) -> str:
    return file.getvalue().decode("utf-8", errors="ignore")

def _read_pdf(file) -> str:
    """
    Best-effort PDF text extraction.
    Tries PyPDF2/pypdf first, then pdfplumber (if installed) as a fallback.
    """
    parts: list[str] = []
    stream = file
    if hasattr(file, "getvalue"):
        try:
            stream = BytesIO(file.getvalue())
        except Exception:
            stream = file

    reader_cls = None
    try:
        import PyPDF2
        reader_cls = PyPDF2.PdfReader
    except Exception:
        try:
            from pypdf import PdfReader as PypdfReader
            reader_cls = PypdfReader
        except Exception:
            reader_cls = None

    if reader_cls is not None:
        try:
            reader = reader_cls(stream)
            for page in reader.pages:
                parts.append(page.extract_text() or "")
        except Exception:
            parts = []

    text = "\n".join(parts).strip()
    if len(text) > 200:
        return text

    # Fallback parser for PDFs where PyPDF2 misses ordering/blocks
    try:
        # rewind underlying buffer if available
        if hasattr(stream, "seek"):
            stream.seek(0)
        import pdfplumber

        parts = []
        with pdfplumber.open(stream) as pdf:
            for page in pdf.pages:
                parts.append(page.extract_text() or "")
        return "\n".join(parts).strip()
    except Exception:
        return text

def _read_docx(file) -> str:
    try:
        import docx  # python-docx
    except Exception:
        return ""
    try:
        doc = docx.Document(file)
        return "\n".join([p.text for p in doc.paragraphs])
    except Exception:
        return ""


def _is_valid_roman_heading(line: str) -> bool:
    match = re.match(r"^\s*([IVXLCDM]{1,8})[\)\.\-:]\s+\S+", line or "", flags=re.I)
    if not match:
        return False
    return match.group(1).upper() in VALID_SECTION_ROMANS

def _is_probable_heading(line: str) -> bool:
    ln = line.strip()
    if not ln:
        return False
    if len(ln) < 3 or len(ln) > 140:
        return False
    low = ln.lower()

    # Exclude obvious body lines / bullets.
    if ln.startswith(("-", "*", "\u2022")):
        return False
    if len(ln.split()) > 18:
        return False
    if re.match(r"^page\s+\d+\s*(?:of|/)\s*\d+\b", low):
        return False
    if re.search(r"\b(?:https?://|www\.)\S+", ln):
        return False
    if re.search(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", ln, flags=re.I):
        return False
    if re.match(r"^[\(\[]?\s*[xX ]\s*[\)\]]\s+\S+", ln):
        return False

    # Strong heading patterns with explicit numbering systems.
    if _is_valid_roman_heading(ln):
        return True
    if re.match(r"^\d+(\.\d+)*[\)\.\-:]?\s+\S+", ln):
        return True
    if re.match(r"^[A-Z][\)\.\-:]\s+\S+", ln):  # A) Scope
        return True
    if re.match(r"^(SECTION|PART|APPENDIX)\s+[A-Z0-9]+", ln, flags=re.I):
        return True
    if ln.endswith(":") and len(ln.split()) <= 12:
        return True

    # All-caps headings are common in grant docs.
    letters = [c for c in ln if c.isalpha()]
    if letters:
        upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
        if upper_ratio >= 0.8 and len(ln.split()) <= 10 and not re.search(r"[,.]", ln):
            return True

    # Title Case headings are much noisier in grant PDFs, so keep this narrow.
    words = re.findall(r"[A-Za-z][A-Za-z/&'-]*", ln)
    if 2 <= len(words) <= 4:
        title_like = sum(1 for w in words if w[0].isupper())
        if title_like / max(1, len(words)) >= 0.95 and not re.search(r"[.!?,;]$", ln):
            return True

    return False

def _is_top_level_section_heading(line: str) -> bool:
    ln = line.strip()
    if not ln:
        return False
    if _is_valid_roman_heading(ln):
        return True
    if re.match(r"^\d+(\.\d+){0,2}[\)\.\-:]?\s+\S+", ln):
        return True
    if re.match(r"^(SECTION|PART|APPENDIX)\s+[A-Z0-9]+", ln, flags=re.I):
        return True
    return False


def _is_explicit_non_numeric_top_level_heading(line: str) -> bool:
    ln = line.strip()
    if not ln:
        return False
    if _is_valid_roman_heading(ln):
        return True
    if re.match(r"^(SECTION|PART|APPENDIX)\s+[A-Z0-9]+", ln, flags=re.I):
        return True
    return False


def _parse_single_level_numbered_heading(line: str) -> tuple[int, str] | None:
    match = re.match(r"^\s*(\d+)[\)\.\-:]\s+(.+?)\s*$", line or "")
    if not match:
        return None
    try:
        number = int(match.group(1))
    except Exception:
        return None
    title = match.group(2).strip()
    if not title:
        return None
    return number, title


def _base_numeric_heading_score(lines: list[str], index: int) -> float:
    line = lines[index].strip()
    parsed = _parse_single_level_numbered_heading(line)
    if not parsed:
        return float("-inf")

    _, title = parsed
    title_words = len(title.split())
    score = 0.0

    if 1 <= title_words <= 8:
        score += 2.5
    elif title_words <= 12:
        score += 1.0
    else:
        score -= 2.5

    if title.endswith(":"):
        score -= 1.0

    prev_line = lines[index - 1].strip() if index > 0 else ""
    prev_non_empty = ""
    for cursor in range(index - 1, -1, -1):
        if lines[cursor].strip():
            prev_non_empty = lines[cursor].strip()
            break

    next_non_empty = ""
    for cursor in range(index + 1, len(lines)):
        if lines[cursor].strip():
            next_non_empty = lines[cursor].strip()
            break

    if not prev_line:
        score += 1.5
    if prev_non_empty and prev_non_empty.endswith((".", ":", ";")):
        score += 0.5

    if next_non_empty:
        if next_non_empty.startswith(("o ", "•", "-", "*")):
            score -= 2.0
        elif _parse_single_level_numbered_heading(next_non_empty):
            score -= 3.0
        else:
            score += 1.5

    if re.search(r"\b(?:goal|objectives?|details?|overview|challenge|journey|program|roles?|budget|cost|timeline|evaluation|plan)\b", title, flags=re.I):
        score += 1.5

    return score


def _select_primary_numbered_heading_indices(lines: list[str]) -> list[int]:
    candidates: list[dict[str, float | int]] = []
    for idx, line in enumerate(lines):
        parsed = _parse_single_level_numbered_heading(line.strip())
        if not parsed:
            continue
        number, _ = parsed
        candidates.append(
            {
                "index": idx,
                "number": number,
                "score": _base_numeric_heading_score(lines, idx),
            }
        )

    if len(candidates) < 3:
        return []

    best_score = [float(item["score"]) for item in candidates]
    best_length = [1 for _ in candidates]
    previous = [-1 for _ in candidates]

    for i in range(len(candidates)):
        current_number = int(candidates[i]["number"])
        current_index = int(candidates[i]["index"])
        current_base = float(candidates[i]["score"])
        for j in range(i):
            prior_number = int(candidates[j]["number"])
            prior_index = int(candidates[j]["index"])
            if prior_index >= current_index:
                continue
            if prior_number + 1 != current_number:
                continue

            gap_bonus = min(2.0, max(0.0, (current_index - prior_index) / 80.0))
            candidate_score = best_score[j] + current_base + gap_bonus
            candidate_length = best_length[j] + 1
            if (
                candidate_length > best_length[i]
                or (candidate_length == best_length[i] and candidate_score > best_score[i])
            ):
                best_score[i] = candidate_score
                best_length[i] = candidate_length
                previous[i] = j

    best_idx = max(range(len(candidates)), key=lambda i: (best_length[i], best_score[i]))
    if best_length[best_idx] < 3:
        return []

    chain: list[int] = []
    cursor = best_idx
    while cursor != -1:
        chain.append(int(candidates[cursor]["index"]))
        cursor = previous[cursor]
    return list(reversed(chain))

def _is_heading_continuation(line: str) -> bool:
    ln = line.strip()
    if not ln:
        return False
    if _is_top_level_section_heading(ln):
        return False
    if len(ln) > 60:
        return False
    if re.search(r"\d", ln):
        return False
    words = re.findall(r"[A-Za-z&/\-']+", ln)
    if not words or len(words) > 4:
        return False
    if words[0].upper() not in {"OF", "AND", "FOR", "TO", "IN", "ON"}:
        return False
    letters = [c for c in ln if c.isalpha()]
    if not letters:
        return False
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    return upper_ratio >= 0.8

def _extract_sections_from_numbered_headings(lines: list[str]) -> list[dict]:
    sections = []
    seen_keys: dict[str, int] = {}
    heading_idxs: list[int] = []
    headings: list[str] = []

    primary_numeric_idxs = set(_select_primary_numbered_heading_indices(lines))

    i = 0
    while i < len(lines):
        ln = lines[i].strip()
        is_primary_numeric = i in primary_numeric_idxs
        is_other_top_level = _is_explicit_non_numeric_top_level_heading(ln)
        if is_primary_numeric or is_other_top_level:
            heading = ln.rstrip(":").strip()
            j = i + 1
            continuation_parts: list[str] = []
            while j < len(lines) and _is_heading_continuation(lines[j]):
                continuation_parts.append(lines[j].strip().rstrip(":"))
                j += 1
            if continuation_parts:
                heading = f"{heading} {' '.join(continuation_parts)}".strip()
            heading_idxs.append(i)
            headings.append(heading)
            i = j
            continue
        i += 1

    if len(heading_idxs) < 2:
        return []

    for idx, start in enumerate(heading_idxs):
        end = heading_idxs[idx + 1] if idx + 1 < len(heading_idxs) else len(lines)
        heading = headings[idx]
        body_lines = []
        cursor = start + 1
        while cursor < end and _is_heading_continuation(lines[cursor]):
            cursor += 1

        for raw_line in lines[cursor:end]:
            body_line = raw_line.strip()
            if not body_line:
                continue
            if body_line.upper() == "DISCLAIMER":
                break
            if _is_probable_heading(body_line) and not body_lines:
                # Skip table labels or cover metadata immediately beneath a true section heading.
                continue
            body_lines.append(body_line)

        body = "\n".join(body_lines).strip()
        key_base = re.sub(r"[^a-z0-9]+", "_", heading.lower()).strip("_")[:60] or f"section_{idx+1}"
        count = seen_keys.get(key_base, 0) + 1
        seen_keys[key_base] = count
        key = key_base if count == 1 else f"{key_base}_{count}"

        sec = {"key": key, "title": heading, "guidance": body[:3000]}
        wl = _extract_word_limit(f"{heading}\n{body}")
        if wl:
            sec["word_limit"] = wl
        sections.append(sec)

    return _normalize_sections(sections)


def _is_question_heading(line: str) -> bool:
    ln = (line or "").strip()
    if not ln:
        return False
    if re.match(r"(?i)^section\s+\d+[:.\-]\s+", ln):
        return False
    if re.match(rf"^\s*{QUESTION_ID_PATTERN}\.\s+", ln, flags=re.I):
        return True
    return False


def _parse_question_heading(line: str) -> tuple[str, str] | None:
    match = re.match(rf"^\s*({QUESTION_ID_PATTERN})\.\s+(.*)$", line or "", flags=re.I)
    if not match:
        return None
    prompt_id = match.group(1).strip()
    prompt_text = match.group(2).strip()
    if not prompt_text:
        return None
    return prompt_id, prompt_text


def _extract_prompt_options(details: str) -> list[str]:
    options: list[str] = []
    for raw_line in (details or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        normalized = line.lstrip("?").lstrip("•").lstrip("-").strip()
        if raw_line.strip().startswith(("?", "•", "-")) and normalized:
            options.append(normalized[:140])
    deduped: list[str] = []
    seen: set[str] = set()
    for option in options:
        key = option.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(option)
    return deduped[:10]


def _classify_prompt_type(prompt_text: str, details: str) -> str:
    combined = f"{prompt_text}\n{details}".lower()
    if "upload a file" in combined or "acceptable file types" in combined:
        return "upload"
    if re.search(r"\btopic\(s\)\b|\bcheck all that apply\b|\bselect (?:the )?topic", combined):
        return "multi_select"
    if re.search(
        r"\bwhich of the following\b|\bselect the geographic scope\b|\bselect the project stage\b|\bselect one\b|\bselect only one\b",
        combined,
    ):
        return "select_one"
    if re.search(r"\bselect one\b|\bselect only one\b", combined):
        return "select_one"
    if re.search(r"\bcheck all that apply\b|\bselect the option\(s\)\b", combined):
        return "multi_select"
    if re.search(r"\byes\b", combined) and re.search(r"\bno\b", combined):
        return "yes_no"
    if re.search(
        r"\bwebsite\b|\bemail\b|\bname\b|\bjob title\b|\btimezone\b|\bfounded\b|\bcurrent annual budget\b|\bfull-time employees\b|\benter the\b|\bplease enter\b",
        combined,
    ):
        return "short_field"
    if re.search(r"\bbudget category\b|\bbudget allocation\b|\bfunding request\b", combined):
        return "budget_row"
    if re.search(r"\bmilestone\b|\btimeframe\b|\boutcomes/key milestones\b", combined):
        return "milestone_row"
    return "narrative"


def _infer_response_style(prompt_text: str, details: str, prompt_type: str, section_title: str = "") -> str:
    combined = f"{section_title}\n{prompt_text}\n{details}".lower()
    word_limit = _extract_word_limit(f"{prompt_text}\n{details}")

    if re.search(r"\b(certification|certify|agree to the terms|privacy policy|authorized representative)\b", combined):
        return "fixed_attestation"
    if prompt_type == "upload":
        return "upload_placeholder"
    if prompt_type == "budget_row":
        return "budget_row"
    if prompt_type == "milestone_row":
        return "milestone_row"
    if prompt_type == "short_field":
        return "field"
    if prompt_type == "select_one":
        return "selection"
    if prompt_type == "multi_select":
        return "multi_selection"
    if prompt_type == "yes_no":
        return "yes_no_explanation"
    if isinstance(word_limit, int) and word_limit > 0 and word_limit <= 75:
        return "narrative_short"
    if isinstance(word_limit, int) and word_limit > 75:
        return "narrative_long"
    return "narrative_short"


def _infer_conditional_trigger(prompt_text: str) -> str | None:
    lowered = (prompt_text or "").lower()
    if not lowered.startswith("if "):
        return None
    if re.search(r'\bif (?:selected|you selected)\s+[\"“]?other[\"”]?', lowered):
        return "other"
    if re.search(r'\bif (?:answered|you answered|selected)\s+[\"“]?yes[\"”]?', lowered) or re.search(r"^if yes\b|^if you answered yes\b|^if the answer is yes\b", lowered):
        return "yes"
    if re.search(r'\bif (?:answered|you answered|selected)\s+[\"“]?no[\"”]?', lowered) or re.search(r"^if no\b|^if the answer is no\b", lowered):
        return "no"
    return "conditional"


def _extract_sections_from_question_template(lines: list[str]) -> list[dict]:
    sections: list[dict] = []
    current_section: dict[str, Any] | None = None
    current_prompt: dict[str, Any] | None = None

    def flush_prompt() -> None:
        nonlocal current_prompt, current_section
        if not current_prompt or not current_section:
            current_prompt = None
            return
        prompt_text = str(current_prompt.get("prompt_text") or "").strip()
        details = "\n".join(current_prompt.get("detail_lines", [])).strip()
        if details:
            current_prompt["detail_text"] = details[:2000]
        prompt_type = _classify_prompt_type(prompt_text, details)
        response_style = _infer_response_style(
            prompt_text,
            details,
            prompt_type,
            str(current_section.get("title") or ""),
        )
        options = _extract_prompt_options(details)
        conditional_trigger = _infer_conditional_trigger(prompt_text)
        current_prompt["word_limit"] = _extract_word_limit(f"{prompt_text}\n{details}")
        prompt_item = {
            "prompt_id": current_prompt.get("prompt_id"),
            "label": current_prompt.get("prompt_id"),
            "prompt_text": prompt_text,
            "prompt_type": prompt_type,
            "response_style": response_style,
            "answer_type": _answer_type_from_response_style(response_style),
            "word_limit": current_prompt.get("word_limit"),
            "detail_text": current_prompt.get("detail_text", ""),
            "required": _is_prompt_required(prompt_text, details),
            "sub_prompt": _is_sub_prompt_id(str(current_prompt.get("prompt_id") or "")),
            "options": options,
        }
        if conditional_trigger:
            existing_items = current_section.get("prompt_items", [])
            if existing_items:
                prompt_item["parent_prompt_id"] = existing_items[-1].get("prompt_id")
                prompt_item["conditional_on_previous"] = conditional_trigger
        prompt_item = _normalize_prompt_item_schema(
            prompt_item,
            str(current_section.get("key") or ""),
        )
        current_section.setdefault("prompt_items", []).append(prompt_item)
        current_prompt = None

    def flush_section() -> None:
        nonlocal current_section
        flush_prompt()
        if not current_section:
            return
        prompt_items = current_section.get("prompt_items", [])
        if prompt_items:
            guidance_lines = []
            for item in prompt_items:
                guidance_lines.append(item.get("prompt_text", ""))
                detail_text = str(item.get("detail_text") or "").strip()
                if detail_text:
                    guidance_lines.append(detail_text)
            current_section["guidance"] = "\n".join(line for line in guidance_lines if line).strip()[:3000]
        sections.append(current_section)
        current_section = None

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"(?i)^section\s+\d+[:.\-]\s+", line):
            flush_section()
            current_section = {
                "key": _normalize_section_key(line, len(sections)),
                "title": line,
                "guidance": "",
                "prompt_items": [],
            }
            continue
        if _is_question_heading(line):
            if current_section is None:
                current_section = {
                    "key": _normalize_section_key(f"Section {len(sections)+1}", len(sections)),
                    "title": f"Section {len(sections)+1}",
                    "guidance": "",
                    "prompt_items": [],
                }
            flush_prompt()
            parsed = _parse_question_heading(line)
            prompt_id = (parsed[0] if parsed else f"Q{len(current_section.get('prompt_items', []))+1}").strip()
            prompt_text = (parsed[1] if parsed else line).strip()
            current_prompt = {
                "prompt_id": prompt_id,
                "prompt_text": prompt_text.rstrip(),
                "detail_lines": [],
            }
            continue
        if current_prompt is not None:
            if line.upper() in {"RESPONSE", "YES", "NO"}:
                continue
            if re.match(r"(?i)^google\.org impact challenge|^application template\b|^modified:\s+.+page\s+\d+\s+of\s+\d+", line):
                continue
            if re.match(r"(?i)^(first|last) name\s*:|^email\b|^website\b|^utc\s*-?\d+", line):
                current_prompt["detail_lines"].append(line)
                continue
            if re.match(r"(?i)^limit\b|^limit:\s*\d+", line) or _extract_word_limit(line):
                current_prompt["detail_lines"].append(line)
                continue
            if line.startswith(("-", "*")) or re.match(r"^[A-Z][a-z]+\b", line):
                current_prompt["detail_lines"].append(line)
                continue
            current_prompt["detail_lines"].append(line)

    flush_section()
    return _normalize_sections(sections)


def _extract_word_limit(text: str) -> int | None:
    m = re.search(
        r"(?i)\b(?:word\s*limit|max(?:imum)?\s*words?|up to)\s*[:\-]?\s*(\d{2,5})\b",
        text,
    )
    if m:
        try:
            return int(m.group(1))
        except Exception:
            return None

    m = re.search(r"(?i)\b(\d{2,5})\s*words?\b", text)
    if m:
        try:
            return int(m.group(1))
        except Exception:
            return None
    return None


def _is_prompt_required(prompt_text: str, details: str) -> bool:
    combined = f"{prompt_text}\n{details}"
    return "*" in combined or bool(re.search(r"(?i)\brequired\b", combined))


def _is_sub_prompt_id(prompt_id: str) -> bool:
    token = (prompt_id or "").strip().lower()
    return bool(re.search(r"[a-z]$|\.", token))


def _answer_type_from_response_style(response_style: str) -> str:
    mapping = {
        "field": "field",
        "selection": "selection",
        "multi_selection": "multi_selection",
        "yes_no_explanation": "yes_no",
        "narrative_short": "narrative_short",
        "narrative_long": "narrative_long",
        "budget_row": "budget_row",
        "milestone_row": "milestone_row",
        "upload_placeholder": "upload",
        "fixed_attestation": "attestation",
    }
    return mapping.get(response_style or "", "narrative_short")


def _normalize_prompt_item_schema(prompt_item: dict[str, Any], section_key: str) -> dict[str, Any]:
    prompt_id = str(prompt_item.get("prompt_id") or "").strip()
    prompt_text = str(prompt_item.get("prompt_text") or "").strip()
    detail_text = str(prompt_item.get("detail_text") or "").strip()
    prompt_type = str(prompt_item.get("prompt_type") or "narrative")
    response_style = str(prompt_item.get("response_style") or "")
    normalized = {
        "prompt_id": prompt_id,
        "label": prompt_id,
        "section_id": section_key,
        "prompt_text": prompt_text,
        "detail_text": detail_text,
        "prompt_type": prompt_type,
        "response_style": response_style,
        "answer_type": _answer_type_from_response_style(response_style),
        "word_limit": prompt_item.get("word_limit"),
        "required": bool(prompt_item.get("required")) or _is_prompt_required(prompt_text, detail_text),
        "sub_prompt": _is_sub_prompt_id(prompt_id),
        "options": prompt_item.get("options") or [],
        "conditional_on_previous": prompt_item.get("conditional_on_previous"),
        "parent_prompt_id": prompt_item.get("parent_prompt_id"),
    }
    return normalized


def _section_question_signal_count(text: str) -> int:
    if not text:
        return 0
    return len(
        re.findall(
            rf"(?im)^\s*(?:{QUESTION_ID_PATTERN})\.\s+|^\s*(?:describe|explain|provide|list|identify|select|please enter)\b",
            text,
        )
    )


def _prompt_map_quality_issues(section: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    prompt_items = section.get("prompt_items") or []
    guidance = str(section.get("guidance") or "")
    signal_count = _section_question_signal_count(guidance)
    if signal_count >= 3 and len(prompt_items) <= 1:
        issues.append("few_prompts_extracted_relative_to_question_signals")

    prompt_texts = [str(item.get("prompt_text") or "").strip().lower() for item in prompt_items]
    if prompt_texts and len(set(prompt_texts)) < len(prompt_texts):
        issues.append("duplicate_prompt_texts_detected")

    if sum(1 for text in prompt_texts if len(text) > 180) >= 2:
        issues.append("multiple_prompt_texts_are_overlong")

    if sum(1 for item in prompt_items if not item.get("answer_type")):
        issues.append("missing_answer_types")
    return issues


def _should_normalize_prompt_items_with_llm(section: dict[str, Any]) -> bool:
    issues = _prompt_map_quality_issues(section)
    if not issues:
        return False
    guidance = str(section.get("guidance") or "")
    if len(guidance) < 300:
        return False
    return True


def _normalize_prompt_items_with_llm(section: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return [], "missing_openai_api_key"

    payload = {
        "task": "Normalize extracted application prompts for one section.",
        "section": {
            "title": section.get("title"),
            "guidance": section.get("guidance"),
            "existing_prompt_items": section.get("prompt_items", []),
        },
        "rules": [
            "Return JSON only.",
            "Extract the actual applicant response prompts and sub-prompts from this section.",
            "Preserve prompt order.",
            "Keep wording close to the source text; do not paraphrase unless needed to remove obvious OCR noise.",
            "Infer answer_type from the prompt semantics using only: field, selection, multi_selection, yes_no, narrative_short, narrative_long, budget_row, milestone_row, upload, attestation.",
            "Infer required=true only when explicit.",
            "If a word limit is explicit, include it; otherwise omit it.",
            "Use parent_prompt_id only for clear conditional follow-ups.",
        ],
        "schema": {
            "prompt_items": [
                {
                    "prompt_id": "q16a",
                    "label": "Q16a",
                    "prompt_text": "The public service challenge this project addresses is ...",
                    "detail_text": "Limit: 100 words",
                    "word_limit": 100,
                    "required": True,
                    "sub_prompt": True,
                    "answer_type": "narrative_short",
                    "options": [],
                    "parent_prompt_id": None,
                    "conditional_on_previous": None,
                }
            ]
        },
    }

    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": "You normalize application prompts into strict JSON. You do extraction only, not drafting.",
                },
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            response_format={"type": "json_object"},
            temperature=0.0,
        )
        data = json.loads(resp.choices[0].message.content or "{}")
    except Exception as exc:
        logger.exception("Prompt normalization LLM pass failed")
        return [], f"{type(exc).__name__}: {exc}"

    prompt_items: list[dict[str, Any]] = []
    for item in data.get("prompt_items") or []:
        prompt_id = str(item.get("prompt_id") or item.get("label") or "").strip()
        prompt_text = str(item.get("prompt_text") or "").strip()
        if not prompt_id or not prompt_text:
            continue
        normalized = {
            "prompt_id": prompt_id,
            "label": str(item.get("label") or prompt_id).strip(),
            "section_id": str(section.get("key") or ""),
            "prompt_text": prompt_text,
            "detail_text": str(item.get("detail_text") or "").strip()[:2000],
            "prompt_type": str(item.get("prompt_type") or "narrative"),
            "response_style": str(item.get("response_style") or ""),
            "answer_type": str(item.get("answer_type") or "narrative_short"),
            "word_limit": item.get("word_limit"),
            "required": bool(item.get("required")),
            "sub_prompt": bool(item.get("sub_prompt")) or _is_sub_prompt_id(prompt_id),
            "options": item.get("options") or [],
            "conditional_on_previous": item.get("conditional_on_previous"),
            "parent_prompt_id": item.get("parent_prompt_id"),
        }
        prompt_items.append(normalized)
    return prompt_items, None

def _normalize_section_key(title: str, index: int) -> str:
    key_base = re.sub(r"[^a-z0-9]+", "_", (title or "").lower()).strip("_")[:60]
    return key_base or f"section_{index + 1}"


def _infer_section_purpose(title: str, guidance: str, prompt_items: list[dict]) -> str:
    haystack = f"{title}\n{guidance}".lower()
    prompt_types = [str(item.get("prompt_type") or "narrative") for item in (prompt_items or [])]
    prompt_count = len(prompt_types)

    if re.search(r"\b(attachment|supporting document|upload|appendix|appendices|supplemental)\b", haystack):
        return "attachments"

    if re.search(r"\b(certification|attestation|compliance|ethics|privacy|consent|declaration|disclosure|conflict of interest)\b", haystack):
        return "compliance_attestation"

    if re.search(r"\b(budget|timeline|milestone|workplan|schedule|allocation|funding request)\b", haystack):
        return "budget_timeline"

    if prompt_count:
        budget_like = sum(1 for prompt_type in prompt_types if prompt_type in {"budget_row", "milestone_row"})
        if budget_like >= max(1, prompt_count // 3):
            return "budget_timeline"

        attachment_like = sum(1 for prompt_type in prompt_types if prompt_type == "upload")
        if attachment_like >= max(1, prompt_count // 2):
            return "attachments"

        structured_like = sum(
            1 for prompt_type in prompt_types
            if prompt_type in {"short_field", "select_one", "multi_select", "yes_no"}
        )
        if structured_like >= max(1, (prompt_count + 1) // 2):
            return "structured_form"

    if re.search(r"\b(organization|submitter|applicant|contact|profile|eligibility)\b", haystack):
        return "structured_form"

    return "narrative"


def _extract_question_prompts(guidance: str, max_prompts: int = 8) -> list[dict]:
    prompts: list[dict] = []
    seen: set[str] = set()
    trigger = re.compile(
        r"^(?:[-*•]\s*|\(?[a-z0-9]{1,3}[\).]\s+)?"
        r"(describe|explain|provide|outline|summarize|identify|demonstrate|detail|list|state|tell us|please describe)\b",
        flags=re.I,
    )
    for raw_line in (guidance or "").splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip(" -•\t")
        if not line or len(line) < 12:
            continue
        is_prompt = line.endswith("?") or bool(trigger.match(line))
        if not is_prompt:
            continue
        for prompt_text in _expand_compound_prompt(line):
            normalized = prompt_text.lower().rstrip(".?")
            if normalized in seen:
                continue
            seen.add(normalized)
            prompt_type = "question" if prompt_text.endswith("?") else "instruction"
            prompt_word_limit = _extract_word_limit(prompt_text)
            detail_text = ""
            classified_type = _classify_prompt_type(prompt_text, detail_text)
            prompts.append(
                _normalize_prompt_item_schema(
                    {
                        "prompt_id": f"prompt_{len(prompts) + 1}",
                        "label": f"prompt_{len(prompts) + 1}",
                        "prompt_text": prompt_text.rstrip(),
                        "prompt_type": classified_type if classified_type != "narrative" else prompt_type,
                        "response_style": _infer_response_style(
                            prompt_text,
                            detail_text,
                            classified_type if classified_type != "narrative" else prompt_type,
                        ),
                        "word_limit": prompt_word_limit,
                        "detail_text": detail_text,
                        "options": [],
                    },
                    "",
                )
            )
            if len(prompts) >= max_prompts:
                break
        if len(prompts) >= max_prompts:
            break
    return prompts


def _expand_compound_prompt(line: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", (line or "").strip()).rstrip(".")
    if not cleaned:
        return []

    expanded: list[str] = []

    verb_splitter = re.compile(
        r"\s+(?:and|as well as)\s+(?=(?:describe|explain|provide|outline|summarize|identify|demonstrate|detail|list|state)\b)",
        flags=re.I,
    )
    verb_parts = [part.strip(" ,") for part in verb_splitter.split(cleaned) if part.strip(" ,")]
    if len(verb_parts) > 1:
        for part in verb_parts:
            expanded.extend(_expand_compound_prompt(part))
        return expanded

    including_match = re.search(r"(?i)\b(including|covering|addressing)\b\s+(.*)$", cleaned)
    if including_match:
        prefix = cleaned[: including_match.start()].rstrip(" ,")
        suffix = including_match.group(2).strip()
        if prefix:
            expanded.append(prefix if prefix.endswith("?") else f"{prefix}.")
        list_items = _split_prompt_list(suffix)
        subject = _prompt_subject(prefix)
        lead_verb = _prompt_verb(prefix) or "Describe"
        for item in list_items:
            item = item.strip(" .")
            if not item:
                continue
            prompt = f"{lead_verb} {subject} {item}.".replace("  ", " ").strip()
            expanded.append(prompt)
        return _dedupe_prompt_list(expanded)

    comma_match = re.match(r"(?i)^(describe|explain|provide|outline|summarize|identify|demonstrate|detail|list|state)\s+([^,]+),\s*(.+)$", cleaned)
    if comma_match:
        verb = comma_match.group(1).capitalize()
        subject = comma_match.group(2).strip()
        remainder = comma_match.group(3).strip()
        subject, seed_item = _split_subject_seed(subject)
        if seed_item:
            expanded.append(f"{verb} {subject} {seed_item}.".replace("  ", " ").strip())
        else:
            expanded.append(f"{verb} {subject}.")
        for item in _split_prompt_list(remainder):
            item = item.strip(" .")
            if not item:
                continue
            expanded.append(_compose_prompt_with_subject(verb, subject, item))
        return _dedupe_prompt_list(expanded)

    return [cleaned if cleaned.endswith("?") else f"{cleaned}."]


def _split_prompt_list(text: str) -> list[str]:
    normalized = re.sub(r"\s+", " ", text or "").strip()
    normalized = re.sub(r"\s*,\s*and\s+", ", ", normalized, flags=re.I)
    normalized = re.sub(r"\s+and\s+", ", ", normalized, flags=re.I)
    parts = [part.strip(" ,.") for part in normalized.split(",") if part.strip(" ,.")]
    return parts[:6]


def _split_subject_seed(subject: str) -> tuple[str, str | None]:
    cleaned = re.sub(r"\s+", " ", subject or "").strip(" ,.")
    if not cleaned:
        return "the project", None
    match = re.match(r"^(.*?\b(?:its|their|the project'?s|your organization'?s|the organization'?s))\s+([a-z][a-z0-9 /-]*)$", cleaned, flags=re.I)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    if cleaned.endswith("'s"):
        return cleaned, None
    return cleaned, None


def _compose_prompt_with_subject(verb: str, subject: str, item: str) -> str:
    item = item.strip(" .")
    if not item:
        return f"{verb} {subject}."
    lowered_subject = subject.lower()
    if re.match(r"^(its|their|the project'?s|your organization'?s|the organization'?s)\b", item, flags=re.I):
        prompt = f"{verb} {subject} {item}."
    elif lowered_subject.endswith("'s") or lowered_subject.endswith("its") or lowered_subject.endswith("their"):
        prompt = f"{verb} {subject} {item}."
    else:
        prompt = f"{verb} {subject} {item}."
    return re.sub(r"\s+", " ", prompt).strip()


def _prompt_subject(prefix: str) -> str:
    cleaned = re.sub(
        r"(?i)^(describe|explain|provide|outline|summarize|identify|demonstrate|detail|list|state)\s+",
        "",
        prefix or "",
    ).strip(" ,")
    return cleaned or "the project"


def _prompt_verb(prefix: str) -> str | None:
    match = re.match(
        r"(?i)^(describe|explain|provide|outline|summarize|identify|demonstrate|detail|list|state)\b",
        prefix or "",
    )
    if not match:
        return None
    return match.group(1).capitalize()


def _dedupe_prompt_list(prompts: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for prompt in prompts:
        normalized = re.sub(r"\s+", " ", prompt.lower()).strip(" .?")
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        out.append(prompt)
    return out

def _normalize_sections(sections: list[dict]) -> list[dict]:
    out: list[dict] = []
    seen: dict[str, int] = {}

    for idx, sec in enumerate(sections):
        title = str(sec.get("title") or "").strip()
        guidance = str(sec.get("guidance") or "").strip()
        if not title:
            continue

        base_key = str(sec.get("key") or _normalize_section_key(title, idx)).strip()
        key = re.sub(r"[^a-z0-9_]+", "_", base_key.lower()).strip("_") or _normalize_section_key(title, idx)
        cnt = seen.get(key, 0) + 1
        seen[key] = cnt
        key = key if cnt == 1 else f"{key}_{cnt}"

        item: dict[str, Any] = {
            "key": key,
            "title": title[:140],
            "guidance": guidance[:3000],
        }
        prompt_items = sec.get("prompt_items")
        if isinstance(prompt_items, list) and prompt_items:
            item["prompt_items"] = prompt_items[:8]
        else:
            inferred_prompts = _extract_question_prompts(guidance)
            if inferred_prompts:
                item["prompt_items"] = inferred_prompts

        prompt_items_out = [
            _normalize_prompt_item_schema(prompt_item, key)
            for prompt_item in item.get("prompt_items", [])
        ]
        item["prompt_items"] = prompt_items_out

        if _should_normalize_prompt_items_with_llm(item):
            normalized_prompt_items, normalization_error = _normalize_prompt_items_with_llm(item)
            if normalized_prompt_items:
                item["prompt_items"] = [
                    _normalize_prompt_item_schema(prompt_item, key)
                    for prompt_item in normalized_prompt_items
                ]
                prompt_items_out = item["prompt_items"]
            elif normalization_error:
                item.setdefault("parser_diagnostics", []).append(
                    f"prompt_normalization_failed:{normalization_error}"
                )

        section_word_limit = _resolve_section_word_limit(
            title=title,
            guidance=guidance,
            prompt_items=prompt_items_out,
            explicit_word_limit=sec.get("word_limit"),
        )
        if section_word_limit:
            item["word_limit"] = section_word_limit

        item["section_purpose"] = str(
            sec.get("section_purpose")
            or _infer_section_purpose(title, guidance, prompt_items_out)
        )

        out.append(item)

    return out


def _resolve_section_word_limit(
    *,
    title: str,
    guidance: str,
    prompt_items: list[dict],
    explicit_word_limit: Any,
) -> int | None:
    if isinstance(explicit_word_limit, int) and explicit_word_limit > 0:
        candidate = explicit_word_limit
    else:
        candidate = _extract_word_limit(f"{title}\n{guidance}")

    if not candidate:
        return None

    if not prompt_items or len(prompt_items) <= 1:
        return candidate

    scope_text = f"{title}\n{guidance}".lower()
    if re.search(r"\b(this section|entire section|overall response|total response|full response|combined response|in total)\b", scope_text):
        return candidate

    # Multiple prompt items with no explicit section-scoped wording: avoid showing
    # a misleading blanket limit at the section level. Prompt-level limits remain available.
    return None

def _should_use_llm_fallback(raw_text: str, heuristic_sections: list[dict]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if len(raw_text.strip()) < 800:
        return False, reasons
    if len(heuristic_sections) <= 1:
        reasons.append("heuristic_detected_1_or_fewer_sections")
    if len(heuristic_sections) > 12:
        reasons.append("heuristic_detected_more_than_12_sections")

    titles = [str(s.get("title") or "").strip() for s in heuristic_sections]
    if titles:
        very_short = sum(1 for t in titles if len(t.split()) <= 2)
        if len(titles) >= 4 and (very_short / len(titles)) >= 0.5:
            reasons.append("many_heuristic_titles_are_very_short")

        normalized_titles = [
            re.sub(r"\d+", "", re.sub(r"[^a-z0-9]+", "", t.lower()))
            for t in titles
            if t
        ]
        if normalized_titles:
            unique_count = len(set(normalized_titles))
            if unique_count <= max(2, len(normalized_titles) // 3):
                reasons.append("heuristic_titles_have_low_uniqueness")

    keys = {str(s.get("key") or "") for s in heuristic_sections}
    if keys == {"application_requirements"}:
        reasons.append("heuristic_collapsed_to_application_requirements")

    return bool(reasons), reasons


def _extract_sections_with_llm(text: str) -> tuple[list[dict], str | None]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return [], "missing_openai_api_key"

    snippet = text[:20000]
    if len(snippet.strip()) < 800:
        return [], "insufficient_text_for_llm_fallback"

    prompt = {
        "task": "Extract concrete grant application sections from the posting text.",
        "rules": [
            "Return JSON only.",
            "Prefer explicit required/expected sections in the application package.",
            "Prefer top-level numbered headings (Roman numerals, numeric levels, lettered lists) when present.",
            "Return sections the applicant must respond to; exclude context-only headings and administrative notes.",
            "Do not split a single required heading into multiple micro-sections unless the document clearly requires separate responses.",
            "Do not invent sections not implied by the text.",
            "Each section needs key, title, guidance, and optional word_limit.",
            "If limits are not explicit, omit word_limit.",
        ],
        "schema": {
            "sections": [
                {
                    "key": "snake_case_key",
                    "title": "Section Title",
                    "guidance": "What the applicant should cover in this section",
                    "word_limit": 500,
                }
            ]
        },
        "text": snippet,
    }

    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You extract grant requirement sections from messy PDF text. "
                        "Output strict JSON with high recall and minimal hallucination."
                    ),
                },
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
            response_format={"type": "json_object"},
            temperature=0.0,
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        return _normalize_sections((data.get("sections") or [])), None
    except Exception as exc:
        logger.exception("Grant section LLM fallback failed")
        return [], f"{type(exc).__name__}: {exc}"

def _extract_sections_from_text(text: str) -> list[dict]:
    """
    Heuristic section extraction for grant packages.
    Finds heading-like lines and assigns following content as guidance.
    If no clear headings are found, returns a single catch-all section.
    """
    cleaned = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not cleaned:
        return [{"key": "application_requirements", "title": "Application Requirements", "guidance": ""}]

    lines = [ln.strip() for ln in cleaned.splitlines()]
    question_template_sections = _extract_sections_from_question_template(lines)
    if len(question_template_sections) >= 4:
        return question_template_sections
    numbered_sections = _extract_sections_from_numbered_headings(lines)
    if numbered_sections:
        return numbered_sections

    heading_idxs = []
    for i, ln in enumerate(lines):
        if _is_probable_heading(ln):
            # Avoid duplicate heading candidates on adjacent lines.
            if heading_idxs and i - heading_idxs[-1] <= 1 and lines[heading_idxs[-1]].lower() == ln.lower():
                continue
            heading_idxs.append(i)

    # If we cannot confidently segment headings, keep all guidance in one section
    # instead of forcing a fixed template.
    if len(heading_idxs) < 2:
        return [
            {
                "key": "application_requirements",
                "title": "Application Requirements",
                "guidance": cleaned[:6000],
                "word_limit": _extract_word_limit(cleaned),
            }
        ]

    sections = []
    seen_keys: dict[str, int] = {}
    for idx, start in enumerate(heading_idxs):
        end = heading_idxs[idx + 1] if idx + 1 < len(heading_idxs) else len(lines)
        heading = lines[start].rstrip(":").strip()
        body = "\n".join(lines[start + 1:end]).strip()
        key_base = re.sub(r"[^a-z0-9]+", "_", heading.lower()).strip("_")[:60] or f"section_{idx+1}"
        count = seen_keys.get(key_base, 0) + 1
        seen_keys[key_base] = count
        key = key_base if count == 1 else f"{key_base}_{count}"

        # Keep enough context to guide generation, but cap to avoid runaway payloads.
        guidance = body[:3000]
        sec = {"key": key, "title": heading, "guidance": guidance}
        wl = _extract_word_limit(f"{heading}\n{body}")
        if wl:
            sec["word_limit"] = wl
        sections.append(sec)

    return _normalize_sections(sections)

def parse_grant_upload_to_requirements(uploaded_file) -> Tuple[Dict[str, Any] | None, str]:
    """
    Returns:
      requirements: dict usable by the app
      raw_text: extracted text from the document (best-effort)
    """
    name = uploaded_file.name.lower()

    if name.endswith(".txt"):
        raw = _read_txt(uploaded_file)
    elif name.endswith(".pdf"):
        raw = _read_pdf(uploaded_file)
    elif name.endswith(".docx"):
        raw = _read_docx(uploaded_file)
    else:
        raw = ""

    raw = (raw or "").strip()
    heuristic_sections = _extract_sections_from_text(raw)
    sections = heuristic_sections
    parser_mode = "heuristic"
    llm_used = False
    llm_error: str | None = None
    fallback_reasons: list[str] = []
    diagnostics: list[str] = []

    should_use_llm, fallback_reasons = _should_use_llm_fallback(raw, heuristic_sections)
    diagnostics.extend(fallback_reasons)

    if should_use_llm:
        llm_sections, llm_error = _extract_sections_with_llm(raw)
        llm_used = True
        if len(llm_sections) >= 2:
            sections = llm_sections
            parser_mode = "llm_fallback"
            diagnostics.append("llm_fallback_selected")
        else:
            parser_mode = "heuristic_fallback_single"
            diagnostics.append("llm_fallback_did_not_return_enough_sections")

    confidence = "high" if len(sections) >= 4 else ("medium" if len(sections) >= 2 else "low")
    section_titles_preview = [str(s.get("title") or "") for s in sections[:8]]
    heuristic_titles_preview = [str(s.get("title") or "") for s in heuristic_sections[:8]]

    logger.info(
        "Grant parser completed file=%s mode=%s confidence=%s raw_text_length=%s heuristic_sections=%s final_sections=%s llm_used=%s reasons=%s llm_error=%s",
        uploaded_file.name,
        parser_mode,
        confidence,
        len(raw),
        len(heuristic_sections),
        len(sections),
        llm_used,
        ",".join(fallback_reasons) or "none",
        llm_error or "none",
    )

    # Minimal requirements schema the rest of the app expects
    requirements = {
        "grant_name": uploaded_file.name,
        "sections": sections,
        "eligibility": [],            # optional / can be expanded later
        "word_limits": {},            # optional
        "must_include": [],           # optional
        "raw_text": raw,
        "required_sections": [s.get("title") for s in sections],
        "parser_meta": {
            "mode": parser_mode,
            "confidence": confidence,
            "model": CHAT_MODEL,
            "raw_text_length": len(raw),
            "heuristic_section_count": len(heuristic_sections),
            "final_section_count": len(sections),
            "llm_fallback_used": llm_used,
            "llm_error": llm_error,
            "fallback_reasons": fallback_reasons,
            "diagnostics": diagnostics,
            "heuristic_titles_preview": heuristic_titles_preview,
            "section_titles_preview": section_titles_preview,
            "question_count": sum(len(s.get("prompt_items", [])) for s in sections),
            "structured_prompt_count": sum(
                sum(1 for prompt in (s.get("prompt_items") or []) if prompt.get("answer_type"))
                for s in sections
            ),
            "sections_with_prompt_quality_warnings": sum(
                1
                for s in sections
                if _prompt_map_quality_issues(s) or s.get("parser_diagnostics")
            ),
        },
    }

    return requirements, raw

