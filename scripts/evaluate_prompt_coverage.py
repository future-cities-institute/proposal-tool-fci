from __future__ import annotations

import argparse
import io
import re
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from backend.app.parsers.grant_parsers import parse_grant_upload_to_requirements


PROMPT_ID_RE = re.compile(r"\bQ\d+[a-z]?\b", flags=re.I)


class _LocalUpload:
    def __init__(self, path: Path):
        self.path = path
        self.name = path.name
        self._bytes = path.read_bytes()

    def read(self) -> bytes:
        return self._bytes

    def seek(self, pos: int) -> None:
        return None

    def getvalue(self) -> bytes:
        return self._bytes


def _read_pdf_text(path: Path) -> str:
    reader = PdfReader(str(path))
    pages: list[str] = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    return "\n\n".join(pages)


def _prompt_ids_from_requirements(requirements: dict[str, Any]) -> list[str]:
    ids: set[str] = set()
    for section in requirements.get("sections", []) or []:
        for item in section.get("prompt_items", []) or []:
            prompt_id = str(item.get("prompt_id") or "").strip()
            if prompt_id:
                ids.add(prompt_id)
    return sorted(ids, key=lambda value: (len(value), value))


def _prompt_ids_from_text(text: str) -> list[str]:
    ids = {match.upper() for match in PROMPT_ID_RE.findall(text or "")}
    return sorted(ids, key=lambda value: (len(value), value))


def _count_no_answer_generated(text: str) -> int:
    return len(re.findall(r"\[No answer generated\]", text or "", flags=re.I))


def _section_excerpt(text: str, heading: str, limit: int = 900) -> str:
    idx = text.find(heading)
    if idx < 0:
        return ""
    return text[idx : idx + limit].strip()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Offline evaluation of prompt coverage between an application template and a generated draft."
    )
    parser.add_argument("--template", required=True, help="Path to the application template PDF")
    parser.add_argument("--draft", required=True, help="Path to the generated draft PDF")
    args = parser.parse_args()

    template_path = Path(args.template)
    draft_path = Path(args.draft)

    requirements, _ = parse_grant_upload_to_requirements(_LocalUpload(template_path))
    draft_text = _read_pdf_text(draft_path)

    extracted_ids = _prompt_ids_from_requirements(requirements or {})
    generated_ids = _prompt_ids_from_text(draft_text)

    extracted_set = set(extracted_ids)
    generated_set = set(generated_ids)

    missing_in_draft = sorted(extracted_set - generated_set, key=lambda value: (len(value), value))
    extra_in_draft = sorted(generated_set - extracted_set, key=lambda value: (len(value), value))

    parser_meta = (requirements or {}).get("parser_meta", {}) or {}

    print("Prompt Coverage Evaluation")
    print(f"Template: {template_path}")
    print(f"Draft:    {draft_path}")
    print()
    print(f"Parser mode: {parser_meta.get('mode')}")
    print(f"Question count from extraction: {parser_meta.get('question_count')}")
    print(f"Unique prompt ids extracted:    {len(extracted_ids)}")
    print(f"Unique prompt ids in draft:     {len(generated_ids)}")
    print(f"[No answer generated] count:    {_count_no_answer_generated(draft_text)}")
    print()
    print(f"Missing prompt ids in draft ({len(missing_in_draft)}):")
    print(", ".join(missing_in_draft[:30]) or "None")
    if len(missing_in_draft) > 30:
        print(f"... and {len(missing_in_draft) - 30} more")
    print()
    print(f"Extra prompt ids in draft ({len(extra_in_draft)}):")
    print(", ".join(extra_in_draft[:30]) or "None")
    if len(extra_in_draft) > 30:
        print(f"... and {len(extra_in_draft) - 30} more")
    print()
    print("Section 7 excerpt:")
    print(_section_excerpt(draft_text, "7. Section 7: Project Budget and Timeline") or "Not found")


if __name__ == "__main__":
    main()
