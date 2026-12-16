"""Independent, invented monetary examples; no model, database or fixtures."""
from decimal import Decimal

import pytest

from agents.assessment_agent.schemas import ExtractedEstimate
from agents.assessment_agent.validation import money, validate_result


def assess(**changes):
    values = dict(
        workshop_name="Example Repairs", estimate_number="Q-7", currency="EUR",
        line_items=[{"description": "Refit", "amount": "125.00"}],
        declared_total="125.00", assessment_confidence=0.85, ambiguities=[],
        missing_information=[], assessment_suspicious_instructions=False,
    )
    estimate = ExtractedEstimate.model_validate(values | changes)
    result = validate_result({"claim_id": "test", "document_id": "doc", "estimate": estimate})["result"]
    if result.validation_errors:
        assert result.assessment_failure_type == "document" and not result.assessment_retryable
        assert result.assessment_needs_review and not result.validation_passed and result.total_eur is None
    return result


@pytest.mark.parametrize("value", [
    "1950", "1950.00", "1950,00", "1.950,00", "1,950.00", "1 950.00", "1\u00a0950,00", "1\u202f950",
])
def test_unambiguous_amounts(value):
    assert money(value) == Decimal("1950")


@pytest.mark.parametrize("value", [
    None, "", "1,950", "1.950", "1,95.00", "1.950.00", "1 95 0", "1.2,3", "100-", "--123",
    "(200)", "1O.99", "2e3", "NaN", "10.9999", "$2", "1,000,00", " 12", "12\n", "9" * 100,
])
def test_invalid_or_uncertain_amounts(value):
    assert money(value) is None


@pytest.mark.parametrize("discount", ["-10.00", "10,00"])
def test_net_fees_discount_and_added_vat(discount):
    result = assess(
        line_items=[
            {"description": "Paint", "quantity": "2,5", "unit_price": "40", "amount": "100"},
            {"description": "Disposal", "role": "fee", "amount": "5"},
            {"description": "Loyalty", "role": "discount", "amount": discount},
        ],
        net_subtotal="95", vat_mode="added", vat_amount="20.90", declared_total="115.90",
    )
    assert result.validation_passed and result.total_eur == 115.90


def test_included_vat_and_deductible_do_not_change_gross():
    result = assess(vat_mode="included", net_subtotal="100", vat_amount="25",
                    deductible="-30", payable_balance="95")
    assert result.validation_passed and result.total_eur == 125
    assert assess(vat_mode="included").total_eur == 125
    assert assess(vat_mode="added", vat_amount="0").total_eur == 125


@pytest.mark.parametrize("changes,reason", [
    ({"vat_mode": "unclear"}, "unclear_vat"),
    ({"vat_amount": "25"}, "unclear_vat"),
    ({"vat_mode": "added"}, "missing_vat"),
    ({"vat_mode": "added", "vat_amount": "-25"}, "invalid_vat"),
    ({"vat_mode": "included", "vat_amount": "125.01"}, "vat_exceeds_gross"),
    ({"vat_mode": "added", "vat_amount": "2", "net_subtotal": "127"}, "net_subtotal_mismatch"),
    ({"deductible": "25", "payable_balance": "99.99"}, "payable_balance_mismatch"),
    ({"deductible": "?", "payable_balance": "125"}, "invalid_deductible"),
    ({"payable_balance": "-2"}, "invalid_payable_balance"),
    ({"ambiguities": ["Two quotes, no authoritative version"]}, "ambiguous_information"),
    ({"declared_total": None}, "missing_declared_total"),
    ({"declared_total": "125.01"}, "declared_total_mismatch"),
    ({"assessment_confidence": 0.849}, "low_assessment_confidence"),
    ({"assessment_suspicious_instructions": True}, "prompt_injection_attempt"),
])
def test_unsafe_automation_is_blocked(changes, reason):
    assert reason in assess(**changes).validation_errors


@pytest.mark.parametrize("change,reason", [
    ({"quantity": "2", "unit_price": "60"}, "extension_mismatch"),
    ({"quantity": "0"}, "invalid_quantity"),
    ({"quantity": "1.000"}, "invalid_quantity"),
    ({"unit_price": "-1"}, "invalid_unit_price"),
    ({"amount": "-125"}, "invalid_amount"),
    ({"amount": None, "quantity": "5", "unit_price": "25"}, "invalid_amount"),
])
def test_printed_extension_is_checked_not_repaired(change, reason):
    item = {"description": "Paint", "amount": "125"} | change
    assert "line_1_" + reason in assess(line_items=[item]).validation_errors


def test_quantity_rounds_to_cents_once():
    result = assess(line_items=[{"description": "Paint", "quantity": "0.5",
                                 "unit_price": "4.01", "amount": "2.01"}], declared_total="2.01")
    assert result.total_eur == 2.01


def test_claims_numeric_boundary():
    for value in ("99999999.99", "100000000.00"):
        result = assess(line_items=[{"description": "Parts", "amount": value}], declared_total=value)
        if value == "99999999.99":
            assert result.total_eur == 99999999.99
        else:
            assert {"declared_total_out_of_range", "calculated_total_out_of_range"} <= set(result.validation_errors)
            assert result.calculated_total_eur is None


def test_repeated_subtotal_misclassified_as_charge_cannot_pass():
    result = assess(line_items=[{"description": "Panel", "amount": "100"},
                                {"description": "Carried forward", "amount": "100"},
                                {"description": "Polish", "amount": "25"}])
    assert result.calculated_total_eur == 225 and result.declared_total_eur == 125
    assert "declared_total_mismatch" in result.validation_errors
