"""Styles of the Excel workbooks of the reports (copy of the multiline tool, multiline/reporting/excel.py)."""

from openpyxl.styles import Font, PatternFill

NAVY = "2F3E6B"
GREY = "7F7F7F"
AMOUNT = '#,##0;-#,##0;"-"'
RATIO = "0.0%"

HEADER_FONT = Font(bold=True, color="FFFFFF", size=10)
HEADER_FILL = PatternFill("solid", fgColor=NAVY)
NOTE_FONT = Font(size=8, color=GREY)
