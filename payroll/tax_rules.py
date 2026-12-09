"""Simplified monthly assessment rules, not current tax legislation.

Band widths are incremental: each rate applies only to that slice of pay.
"""

from decimal import Decimal

CENT = Decimal("0.01")
NSSF_RATE = Decimal("0.06")
NSSF_CAP = Decimal("4320.00")
SHIF_RATE = Decimal("0.0275")
SHIF_MINIMUM = Decimal("300.00")
HOUSING_LEVY_RATE = Decimal("0.015")
PERSONAL_RELIEF = Decimal("2400.00")

# None marks the final, unlimited band.
TAX_BANDS = (
    (Decimal("24000"), Decimal("0.10")),
    (Decimal("8333"), Decimal("0.25")),
    (Decimal("467667"), Decimal("0.30")),
    (Decimal("300000"), Decimal("0.325")),
    (None, Decimal("0.35")),
)
