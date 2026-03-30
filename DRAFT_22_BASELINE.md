Draft 22 Baseline

Purpose
- This file records the local baseline associated with the behavior used for `grant_proposal (22).pdf`.
- Use this as the fallback reference point if later experiments need to be reverted.

Baseline Commit
- Commit: `2c5aa83e421d812994b355cc078b000335010b02`
- Short SHA: `2c5aa83`
- Commit message: `feat: stabilize extraction and restore draft-22 generation`

What This Baseline Includes
- improved extraction/parser flow
- full prompt capture instead of truncating sections
- prompt numbering preservation in output
- frontend prompt preview with prompt IDs and expandable prompt lists
- restored generation behavior matching the draft 22 output style

What This Baseline Does Not Include
- later Section 7 budget experiments after draft 22
- stricter budget-row numeric matching experiments
- post-22 local-only `llm_utils.py` budget refinements

Files That Define The Baseline Most Directly
- `backend/app/parsers/grant_parsers.py`
- `backend/app/llm/llm_utils.py`
- `backend/app/utils/grant_utils.py`
- `frontend/src/components/ProposalSections.tsx`

Current Note
- If the local working tree contains modifications to `backend/app/llm/llm_utils.py`, those should be treated as post-draft-22 experiments unless explicitly confirmed otherwise.
- If we need to return to the draft 22 behavior, reset the local code to commit `2c5aa83` or re-apply only the known-safe extraction/UI improvements from that state.
