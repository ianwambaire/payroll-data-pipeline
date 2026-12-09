"""Assignment examples and independent boundary/rounding checks."""

import unittest
from decimal import Decimal, localcontext

from payroll.tax import calculate_payroll, tax_before_relief

D = Decimal


class TaxTests(unittest.TestCase):
    def test_assignment_examples(self):
        examples = (
            ("20000", "1200.00", "550.00", "300.00", "17950.00", "1795.00", "0.00"),
            ("30000", "1800.00", "825.00", "450.00", "26925.00", "3131.25", "731.25"),
            ("85000", "4320.00", "2337.50", "1275.00", "77067.50", "17903.60", "15503.60"),
            ("1000000", "4320.00", "27500.00", "15000.00", "953180.00", "295896.35", "293496.35"),
        )
        for gross, *expected in examples:
            with self.subTest(gross=gross):
                result = calculate_payroll(D(gross))
                actual = (result.nssf, result.shif, result.housing_levy,
                          result.taxable_pay, result.tax_before_relief, result.paye)
                self.assertEqual(actual, tuple(map(D, expected)))

    def test_tax_band_boundaries_and_one_shilling_either_side(self):
        for boundary, total, lower_rate, upper_rate in (
            ("24000", "2400.00", "0.10", "0.25"),
            ("32333", "4483.25", "0.25", "0.30"),
            ("500000", "144783.35", "0.30", "0.325"),
            ("800000", "242283.35", "0.325", "0.35"),
        ):
            for delta, expected in ((-1, D(total) - D(lower_rate)),
                                    (0, D(total)), (1, D(total) + D(upper_rate))):
                with self.subTest(boundary=boundary, delta=delta):
                    self.assertEqual(tax_before_relief(D(boundary) + delta),
                                     expected.quantize(D("0.01"), rounding="ROUND_HALF_UP"))

    def test_deductions_round_half_up(self):
        result = calculate_payroll(D("101.00"))
        self.assertEqual(result.housing_levy, D("1.52"))
        self.assertEqual(result.shif, D("300.00"))
        self.assertEqual(result.taxable_pay, D("0.00"))
        self.assertEqual(result.paye, D("0.00"))
        self.assertEqual(calculate_payroll(D("11000.20")).shif, D("302.51"))

    def test_nssf_cap(self):
        self.assertEqual(calculate_payroll(D("71999")).nssf, D("4319.94"))
        self.assertEqual(calculate_payroll(D("72000")).nssf, D("4320.00"))
        self.assertEqual(calculate_payroll(D("72001")).nssf, D("4320.00"))

    def test_zero_taxable_pay(self):
        self.assertEqual(tax_before_relief(D("0")), D("0.00"))

    def test_invalid_salaries(self):
        for value in ("0", "-1", "NaN", "Infinity", "-Infinity", "sNaN"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                calculate_payroll(D(value))

    def test_floats_and_strings_are_not_accepted_as_money(self):
        for value in (30000.0, "30000", 30000):
            with self.subTest(value=value), self.assertRaises(TypeError):
                calculate_payroll(value)

    def test_calculation_is_independent_of_callers_decimal_context(self):
        with localcontext() as context:
            context.prec = 6
            self.assertEqual(calculate_payroll(D("1000000")).paye, D("293496.35"))


if __name__ == "__main__":
    unittest.main()
