"""Automatic detection of the CSV regional format (tc/common/csv_format.py, copied from the multiline tool).

The R tool reads each CSV with a fixed separator (fread / read.csv) and fails or misreads a file
saved by Excel in another regional format (IMP-20, IMP-21 of the R test catalogue). The Python tool
detects the format of every CSV input.
"""

import tempfile
import unittest
from pathlib import Path

from tc.common.csv_format import CsvFormatError, parse_number, read_csv_table
from tests.evidence import TraceableTestCase


class CsvDetectionTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def write(self, text, name="file.csv", encoding="utf-8"):
        path = self.folder / name
        path.write_bytes(text.encode(encoding))
        return path

    def read(self, text, column, **kwargs):
        table, csv_format = read_csv_table(self.write(text, **kwargs))
        return table, csv_format, [parse_number(cell, csv_format.decimal) for cell in table[column]]

    def test_english_format(self):
        """[CSV-001] English CSV (comma separator, dot decimal) is detected

        Purpose: the hazard files of the R tool are written in English format; they must be read
            without any declaration.
        Source: hazard file format of the R tool (yelt/3 -load_hazard_generators.R: read.csv),
            test input MM_FAKE_Frequency_CHE.csv ("",mean,var).
        Expected: separator ',', decimal '.', mean 0.09 and variance 0.1027 parsed exactly.
        """
        table, csv_format, values = self.read('"",mean,var\n"1",0.09,0.1027\n', "mean")
        self.check_equal("separator", csv_format.separator, ",")
        self.check_equal("decimal", csv_format.decimal, ".")
        self.check_equal("mean", values, [0.09])
        self.check_equal("variance", parse_number(table["var"][0], csv_format.decimal), 0.1027)

    def test_french_format(self):
        """[CSV-002] French CSV (semicolon separator, comma decimal) is detected

        Purpose: a file saved by Excel on a French Windows must be read as it is.
        Source: R test case IMP-20 (Clymene mapping saved by Excel FR: ';' separator); supplementation
            format French of the R tool (supplementation/3 - datatreatment.R).
        Expected: separator ';', decimal ',', 0,25 -> 0.25 and 13576540,85 -> 13576540.85.
        """
        _, csv_format, values = self.read("LoBName;MissFactor\nSupp_Health;0,25\nSupp_Life;13576540,85\n",
                                          "MissFactor")
        self.check_equal("separator", csv_format.separator, ";")
        self.check_equal("decimal", csv_format.decimal, ",")
        self.check_equal("values", values, [0.25, 13576540.85])

    def test_german_format(self):
        """[CSV-003] German CSV (semicolon separator, dot decimal) is detected

        Purpose: the third format of the supplementation inputs of the R tool must also be detected;
            the decimal mark cannot be deduced from the separator alone.
        Source: supplementation format German of the R tool (supplementation/3 - datatreatment.R).
        Expected: separator ';', decimal '.', values 0.25 and 0.5 parsed exactly.
        """
        _, csv_format, values = self.read("LoBName;MissFactor\nA;0.25\nB;0.5\n", "MissFactor")
        self.check_equal("separator", csv_format.separator, ";")
        self.check_equal("decimal", csv_format.decimal, ".")
        self.check_equal("values", values, [0.25, 0.5])

    def test_excel_encodings(self):
        """[CSV-004] UTF-8 with BOM and Windows-1252 files are read

        Purpose: Excel writes "CSV UTF-8" with a byte order mark and plain "CSV" in Windows-1252;
            accented names (Zürich, Genève) must come out right, and the BOM must not stick to the
            first column name.
        Source: R test cases IMP-20 (cp1252) and IMP-21 (utf-8-sig) of the R catalogue.
        Expected: first column named exactly "Area" in both files; "Zürich" and "Genève" read.
        """
        text = "Area;Weight\nZürich;0,5\nGenève;0,5\n"
        for encoding in ("utf-8-sig", "cp1252"):
            table, _ = read_csv_table(self.write(text, name=f"{encoding}.csv", encoding=encoding))
            self.check_equal(f"{encoding}: first column name", list(table.columns)[0], "Area")
            self.check_equal(f"{encoding}: names", list(table["Area"]), ["Zürich", "Genève"])

    def test_unreadable_files_are_reported(self):
        """[CSV-005] An inconsistent file is reported instead of being guessed

        Purpose: a file mixing decimal marks, or whose lines do not have the same number of columns,
            must stop with a clear message, never be read wrong.
        Source: detection rule of tc/common/csv_format.py (multiline rule kept).
        Expected: CsvFormatError for mixed decimal marks, for ragged lines and for a file without
            data line; a number written with the other decimal mark is refused by parse_number.
        """
        cases = {
            "mixed decimal marks": "A;B\nx;0,5\ny;0.5\n",
            "ragged lines": "A,B,C\n1,2\n3,4,5,6\n",
            "header only": "A;B\n",
        }
        for label, text in cases.items():
            with self.assertRaises(CsvFormatError, msg=label):
                read_csv_table(self.write(text, name=f"{label}.csv"))
            self.check_true(f"refused: {label}", True)
        with self.assertRaises(ValueError):
            parse_number("0.5", ",")
        self.check_true("refused: '.' in a decimal-comma file", True)


if __name__ == "__main__":
    unittest.main()
