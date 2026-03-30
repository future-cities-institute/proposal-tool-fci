from backend.app.llm.llm_utils import _extract_budget_block_evidence


def test_budget_helper_does_not_assign_total_budget_to_row():
    prompt_item = {
        "prompt_text": "Budget Category 1 Personnel & staffing 2 grad students per project per year at ($50K/year) 4 co-op students per project per term ($20K/year) Project Manager",
        "detail_text": "",
    }
    supporting_refs = [
        {
            "snippet": "\n".join(
                [
                    "TOTAL $1,818,000",
                    "Project Manager $300,000",
                    "Training & Capacity Building Approx - $250,000",
                    "Total Program Cost $2,368,000",
                ]
            )
        }
    ]
    profile = {"supporting_documents": []}

    result = _extract_budget_block_evidence(prompt_item, supporting_refs, profile)

    assert result.get("allocation") != "$1,818,000"
    assert result.get("allocation") != "$2,368,000"


def test_budget_helper_leaves_allocation_blank_when_no_confident_category_match():
    prompt_item = {
        "prompt_text": "Budget Category 5",
        "detail_text": "",
    }
    supporting_refs = [
        {
            "snippet": "\n".join(
                [
                    "TOTAL $1,818,000",
                    "Project Manager $300,000",
                    "Training & Capacity Building Approx - $250,000",
                ]
            )
        }
    ]
    profile = {"supporting_documents": []}

    result = _extract_budget_block_evidence(prompt_item, supporting_refs, profile)

    assert result.get("allocation", "") == ""
