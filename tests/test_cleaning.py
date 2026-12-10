import csv
import io
import unittest
from decimal import Decimal
from pathlib import Path

from payroll.cleaning import (
    COLUMNS, clean_csv, normalize_period, normalize_pin, normalize_salary,
)


def make_csv(rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    stream.seek(0)
    return stream


def row(salary="30000", pin="A123456789B", period="2026-08", name="Example Person"):
    return ["E1", name, pin, period, salary, "IT", "2026-08-28"]


class NormalizationTests(unittest.TestCase):
    def test_pin_cleanup(self):
        self.assertEqual(normalize_pin(" a123456789b "), "A123456789B")
        self.assertEqual(normalize_pin("p123456789z"), "P123456789Z")

    def test_invalid_pins(self):
        for value in ("", "A12345678B", "B123456789C", "A1234567890B", "A１２３４５６７８９B", "A123 456789B"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_pin(value)

    def test_period_formats(self):
        for value, expected in ((" Aug 2026 ", "2026-08"), ("09/2026", "2026-09"),
                                ("1/2026", "2026-01"), ("dec 2026", "2026-12"),
                                ("2026-10", "2026-10")):
            with self.subTest(value=value):
                self.assertEqual(normalize_period(value), expected)

    def test_invalid_periods(self):
        for value in ("", "2027-01", "2026-00", "2026-13", "13/2026", "Aug 2025", "2026-08-01"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_period(value)

    def test_salary_cleanup_preserves_decimal_precision(self):
        for value, expected in ((" KES 62,000 ", "62000"), ("kes 1,234.56", "1234.56"),
                                ("30000.005", "30000.005"), ("0.01", "0.01")):
            with self.subTest(value=value):
                self.assertEqual(normalize_salary(value), Decimal(expected))

    def test_invalid_salaries(self):
        for value in ("", "abc", "0", "-10", "NaN", "Infinity", "1e5", "6,20", "1,00,000", "62 000", "KES"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_salary(value)


class CsvCleaningTests(unittest.TestCase):
    def test_cleaning_preserves_original_and_trims_metadata(self):
        original = row(" KES 30,000 ", " a123456789b ", "Aug 2026", " Example Person ")
        result = clean_csv(make_csv([original]))
        clean = result.clean_rows[0]
        self.assertEqual(clean.source.line_number, 2)
        self.assertEqual(clean.source.values, tuple(original))
        self.assertEqual(clean.full_name, "Example Person")
        self.assertEqual(clean.gross_salary, Decimal("30000"))
        self.assertEqual(clean.period, "2026-08")

    def test_all_validation_reasons_are_retained(self):
        result = clean_csv(make_csv([row("-1", "bad", "2027-01")]))
        self.assertEqual(len(result.rejected[0].reasons), 3)
        self.assertEqual(result.rejected[0].source.line_number, 2)

    def test_normalized_duplicates_keep_first_and_log_repeat(self):
        result = clean_csv(make_csv([row(), row("KES 30,000.00", "a123456789b", "Aug 2026")]))
        self.assertEqual(len(result.clean_rows), 1)
        self.assertEqual(result.clean_rows[0].source.line_number, 2)
        self.assertEqual(result.duplicates[0].source.line_number, 3)
        self.assertIn("kept line 2", result.duplicates[0].reasons[0])

    def test_metadata_difference_uses_first_when_salary_matches(self):
        result = clean_csv(make_csv([row(), row(name="EXAMPLE PERSON")]))
        self.assertEqual(len(result.duplicates), 1)
        self.assertEqual(result.clean_rows[0].full_name, "Example Person")

    def test_conflict_includes_earlier_duplicates(self):
        result = clean_csv(make_csv([row(), row(), row("31000")]))
        self.assertEqual(result.clean_rows, ())
        self.assertEqual(result.duplicates, ())
        self.assertEqual([issue.source.line_number for issue in result.conflicts], [2, 3, 4])

    def test_different_months_are_separate_records(self):
        result = clean_csv(make_csv([row(), row("31000", period="2026-09")]))
        self.assertEqual(len(result.clean_rows), 2)

    def test_invalid_row_does_not_create_conflict(self):
        result = clean_csv(make_csv([row(), row("abc")]))
        self.assertEqual(len(result.clean_rows), 1)
        self.assertEqual(len(result.rejected), 1)
        self.assertEqual(result.conflicts, ())

    def test_wrong_field_counts_and_blank_lines_are_not_dropped(self):
        result = clean_csv(make_csv([row()[:-1], row() + ["extra"], []]))
        self.assertEqual(result.rows_read, 3)
        self.assertEqual(len(result.rejected), 3)

    def test_multiline_record_tracks_starting_physical_line(self):
        result = clean_csv(make_csv([row(name="Example\nPerson"), row("bad")]))
        self.assertEqual(result.clean_rows[0].source.line_number, 2)
        self.assertEqual(result.rejected[0].source.line_number, 4)

    def test_reordered_headers_and_bom(self):
        headers = list(reversed(COLUMNS))
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(["\ufeff" + headers[0]] + headers[1:])
        writer.writerow(list(reversed(row())))
        stream.seek(0)
        self.assertEqual(clean_csv(stream).clean_rows[0].kra_pin, "A123456789B")

    def test_invalid_headers_and_malformed_csv_fail_explicitly(self):
        for content in ("", "kra_pin,period\n", ",".join(["kra_pin"] * 7),
                        ",".join(COLUMNS) + '\n"unterminated'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                clean_csv(io.StringIO(content))

    def test_header_only_file(self):
        self.assertEqual(clean_csv(make_csv([])).rows_read, 0)

    def test_supplied_sample_counts_and_exception_lines(self):
        path = Path(__file__).resolve().parents[1] / "payroll_sample.csv"
        with path.open(encoding="utf-8-sig", newline="") as stream:
            result = clean_csv(stream)
        self.assertEqual(result.counts, {
            "rows_read": 64, "clean": 47, "rejected": 11,
            "duplicates_dropped": 2, "conflicts": 4,
        })
        self.assertEqual([issue.source.line_number for issue in result.rejected],
                         [4, 7, 10, 24, 27, 32, 37, 40, 46, 49, 54])
        self.assertEqual([issue.source.line_number for issue in result.conflicts], [42, 52, 64, 65])
        self.assertEqual([issue.source.line_number for issue in result.duplicates], [62, 63])
        self.assertEqual(result.rows_read, len(result.clean_rows) + len(result.rejected)
                         + len(result.duplicates) + len(result.conflicts))


if __name__ == "__main__":
    unittest.main()
