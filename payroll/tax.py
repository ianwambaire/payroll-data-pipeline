"""Pure tax calculations: no files, database, network, or binary floats."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext

from payroll import tax_rules as rules


@dataclass(frozen=True)
class PayrollCalculation:
    gross_salary: Decimal
    nssf: Decimal
    shif: Decimal
    housing_levy: Decimal
    taxable_pay: Decimal
    tax_before_relief: Decimal
    paye: Decimal


def _validate_amount(amount: Decimal, *, allow_zero: bool) -> None:
    if not isinstance(amount, Decimal):
        raise TypeError("Money must be supplied as Decimal, constructed from a string")
    if not amount.is_finite() or amount < 0 or (amount == 0 and not allow_zero):
        raise ValueError("Amount must be finite and " + ("non-negative" if allow_zero else "positive"))


def _round(amount: Decimal) -> Decimal:
    return amount.quantize(rules.CENT, rounding=ROUND_HALF_UP)


def tax_before_relief(taxable_pay: Decimal) -> Decimal:
    """Apply progressive bands, then round the total tax once."""
    _validate_amount(taxable_pay, allow_zero=True)
    with localcontext() as context:
        context.prec = max(28, len(taxable_pay.as_tuple().digits) + max(0, taxable_pay.adjusted()) + 10)
        remaining = taxable_pay
        total = Decimal("0")
        for width, rate in rules.TAX_BANDS:
            portion = remaining if width is None else min(remaining, width)
            total += portion * rate
            remaining -= portion
            if remaining == 0:
                break
        return _round(total)


def calculate_payroll(gross_salary: Decimal) -> PayrollCalculation:
    """Round deductions first, subtract them, then apply bands and relief.

    Preserve the input salary's precision; only calculated money is rounded.
    The caller is responsible for parsing and validating CSV text.
    """
    _validate_amount(gross_salary, allow_zero=False)
    with localcontext() as context:
        context.prec = max(28, len(gross_salary.as_tuple().digits) + max(0, gross_salary.adjusted()) + 10)
        nssf = _round(min(gross_salary * rules.NSSF_RATE, rules.NSSF_CAP))
        shif = _round(max(gross_salary * rules.SHIF_RATE, rules.SHIF_MINIMUM))
        housing = _round(gross_salary * rules.HOUSING_LEVY_RATE)
        taxable = max(Decimal("0.00"), gross_salary - nssf - shif - housing)
        tax = tax_before_relief(taxable)
        paye = _round(max(Decimal("0"), tax - rules.PERSONAL_RELIEF))
        return PayrollCalculation(gross_salary, nssf, shif, housing, taxable, tax, paye)
