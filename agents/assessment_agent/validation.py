"""Deterministic checks. No network, model or graph dependencies."""
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
import re

from agents.assessment_agent.schemas import AssessmentResult, AssessmentState, ExtractedEstimate

MAX_TOTAL = Decimal("99999999.99")  # claims.claims.total_eur NUMERIC(10,2)
CENT = Decimal("0.01")


def money(value: str | None) -> Decimal | None:
    """Accept clear decimal/grouping conventions; never infer a lone 3-digit suffix."""
    if value is None:
        return None
    if re.fullmatch(r"-?[0-9]{1,3}(?:,[0-9]{3}){1,3}\.[0-9]{1,2}", value):
        value = value.replace(",", "")
    elif re.fullmatch(r"-?[0-9]{1,3}(?:\.[0-9]{3}){1,3},[0-9]{1,2}", value):
        value = value.replace(".", "")
    elif re.fullmatch(r"-?[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3}){1,3}(?:[.,][0-9]{1,2})?", value):
        value = "".join(value.split())
    if not re.fullmatch(r"-?[0-9]{1,12}(?:[.,][0-9]{1,2})?", value):
        return None
    return Decimal(value.replace(",", "."))


def check_printed_amounts(text: str, estimate: ExtractedEstimate, declared: Decimal | None,
                          errors: list[str]) -> None:
    """Each contribution and the declared total need distinct numeric evidence."""
    tokens = re.finditer(r"[-+]?[0-9]+(?:[ \u00a0\u202f][0-9]{3}\b)*(?:[.,][0-9]+)*", text)
    printed = Counter(money(match.group()) for match in tokens)

    def require(amount: Decimal | None, error: str) -> None:
        if amount is None:
            return  # Missing or malformed values have their own validation errors.
        if printed[amount]:
            printed[amount] -= 1
        else:
            errors.append(error)

    if declared is not None and 0 < declared <= MAX_TOTAL:
        require(declared, "unverified_declared_total")
    for index, item in enumerate(estimate.line_items, 1):
        require(money(item.amount), f"line_{index}_unverified_amount")
    if estimate.vat_mode == "added":
        require(money(estimate.vat_amount), "unverified_added_vat")


def line_sum(estimate: ExtractedEstimate, errors: list[str]) -> Decimal | None:
    if not any(item.role == "charge" for item in estimate.line_items):
        errors.append("missing_line_items")
        return None
    total = Decimal(0)
    complete = True
    for index, item in enumerate(estimate.line_items, 1):
        if not (item.description or "").strip():
            errors.append(f"line_{index}_missing_description")
        amount = money(item.amount)
        quantity = money(item.quantity)
        price = money(item.unit_price)
        if item.quantity is not None and (quantity is None or quantity <= 0):
            errors.append(f"line_{index}_invalid_quantity")
        if item.unit_price is not None and (price is None or price < 0):
            errors.append(f"line_{index}_invalid_unit_price")
        if amount is None or (amount < 0 and item.role != "discount"):
            errors.append(f"line_{index}_invalid_amount")
            if amount is None:
                complete = False
                continue
        if quantity is not None and price is not None:
            extension = (quantity * price).quantize(CENT, rounding=ROUND_HALF_UP)
            if extension != abs(amount):
                errors.append(f"line_{index}_extension_mismatch")
        total += -abs(amount) if item.role == "discount" else amount
    return total if complete else None


def gross_total(estimate: ExtractedEstimate, errors: list[str]) -> Decimal | None:
    subtotal = line_sum(estimate, errors)
    vat = money(estimate.vat_amount)
    net = money(estimate.net_subtotal)
    if estimate.net_subtotal is not None and (net is None or net < 0):
        errors.append("invalid_net_subtotal")
    if estimate.vat_mode == "unclear" or (estimate.vat_mode is None and estimate.vat_amount is not None):
        errors.append("unclear_vat")
        return None
    if estimate.vat_amount is not None and (vat is None or vat < 0):
        errors.append("invalid_vat")
        return None
    if estimate.vat_mode == "added" and vat is None:
        errors.append("missing_vat")
        return None
    if subtotal is None:
        return None
    gross = subtotal + vat if estimate.vat_mode == "added" else subtotal
    if vat is not None and vat > gross:
        errors.append("vat_exceeds_gross")
    if net is not None:
        if vat is None and estimate.vat_mode == "included":
            errors.append("unverifiable_net_subtotal")
        elif net + (vat or Decimal(0)) != gross:
            errors.append("net_subtotal_mismatch")
    return gross


def check_balance(estimate: ExtractedEstimate, declared: Decimal | None, errors: list[str]) -> None:
    # Excess can be shown either as a positive magnitude or a signed reduction.
    excess = money(estimate.deductible)
    balance = money(estimate.payable_balance)
    if estimate.deductible is not None and excess is None:
        errors.append("invalid_deductible")
    if estimate.payable_balance is not None and (balance is None or balance < 0):
        errors.append("invalid_payable_balance")
    if declared is not None and balance is not None and balance != declared - abs(excess or Decimal(0)):
        errors.append("payable_balance_mismatch")


def validate_result(state: AssessmentState) -> dict:
    estimate = state.get("estimate")
    extracted = estimate.model_dump() if estimate else dict(
        workshop_name=None, estimate_number=None, currency=None, line_items=[],
        declared_total=None, assessment_confidence=0.0, ambiguities=[], missing_information=[],
    )
    result = AssessmentResult(claim_id=state.get("claim_id", ""),
                              document_id=state.get("document_id", ""),
                              extraction_method=state.get("extraction_method"), **extracted)
    if state.get("assessment_error"):
        result.assessment_error = state["assessment_error"]
        result.assessment_failure_type = state["assessment_failure_type"]
        result.assessment_retryable = state.get("assessment_retryable", False)
        if result.assessment_failure_type == "document":
            result.validation_errors = [result.assessment_error]
        return {"result": result}

    errors = []
    for field in ("workshop_name", "estimate_number"):
        if not (getattr(estimate, field) or "").strip():
            errors.append(f"missing_{field}")
    if estimate.currency != "EUR":
        errors.append("currency_not_eur")
    declared = money(estimate.declared_total)
    calculated = gross_total(estimate, errors)
    check_balance(estimate, declared, errors)
    if declared is None:
        errors.append("missing_declared_total" if estimate.declared_total is None else "invalid_declared_total")
    elif declared <= 0:
        errors.append("nonpositive_declared_total")
        if declared < 0:
            errors.append("invalid_declared_total")
    elif declared > MAX_TOTAL:
        errors.append("declared_total_out_of_range")
    if "document_text" in state:
        check_printed_amounts(state["document_text"], estimate, declared, errors)
    if calculated is not None and calculated <= 0:
        errors.append("nonpositive_calculated_total")
    if calculated is not None and calculated > MAX_TOTAL:
        errors.append("calculated_total_out_of_range")
    if calculated is not None and declared is not None and calculated != declared:
        errors.append("declared_total_mismatch")
    for applies, reason in (
        (bool(estimate.ambiguities), "ambiguous_information"),
        (bool(estimate.missing_information), "missing_information"),
        (estimate.assessment_suspicious_instructions, "prompt_injection_attempt"),
        (estimate.assessment_confidence < 0.85, "low_assessment_confidence"),
        (state.get("assessment_had_retry"), "assessment_llm_retry"),
    ):
        if applies:
            errors.append(reason)
    if estimate.currency == "EUR":
        if declared is not None and 0 <= declared <= MAX_TOTAL and "unverified_declared_total" not in errors:
            result.declared_total_eur = float(declared)
        if calculated is not None and 0 <= calculated <= MAX_TOTAL and not any(
            error.endswith("_invalid_amount") for error in errors
        ):
            result.calculated_total_eur = float(calculated)
    result.validation_errors = errors
    result.validation_passed = not errors
    result.assessment_needs_review = bool(errors)
    result.assessment_failure_type = "document" if errors else None
    result.total_eur = result.calculated_total_eur if not errors else None
    return {"result": result}
