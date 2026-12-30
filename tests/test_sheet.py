import pytest
from gspread.utils import a1_to_rowcol

from app.sheet import HEADERS, CompanySheet


class FakeWorksheet:
    def __init__(self, values):
        self.values, self.writes = values, 0

    def get_all_values(self):
        return [list(row) for row in self.values]

    def update(self, values, _range, value_input_option):
        self.values = values

    def batch_update(self, updates, value_input_option):
        assert value_input_option == "RAW"
        self.writes += 1
        for item in updates:
            row, column = a1_to_rowcol(item["range"])
            cells = self.values[row - 1]
            cells += [""] * (column - len(cells))
            cells[column - 1] = item["values"][0][0]


def test_empty_sheet_gets_headers():
    worksheet = FakeWorksheet([[]])
    assert CompanySheet(worksheet).read() == []
    assert worksheet.values == [HEADERS]


def test_missing_column_is_explained():
    with pytest.raises(ValueError, match="Follow-up question"):
        CompanySheet(FakeWorksheet([["Company", "Website"]])).read()


def test_blank_rows_are_skipped_and_columns_can_move():
    worksheet = FakeWorksheet(
        [["Website", "Company", *HEADERS[2:]], [], ["zomato.com", " Zomato "]]
    )
    (row,) = CompanySheet(worksheet).read()
    assert (row.number, row.company, row.website) == (3, "Zomato", "zomato.com")


def test_result_follows_a_moved_row_and_fills_duplicates():
    worksheet = FakeWorksheet([HEADERS, ["Zomato"], ["Other"]])
    sheet = CompanySheet(worksheet)
    sheet.read()
    worksheet.values = [HEADERS, ["Other"], ["Zomato"], ["Zomato"]]
    assert sheet.sync({("Zomato", ""): {"Fit": "Maybe"}}) == 2
    assert worksheet.values[1] == ["Other"]
    assert worksheet.values[2][3] == worksheet.values[3][3] == "Maybe"


def test_second_sync_writes_nothing():
    worksheet = FakeWorksheet([HEADERS, ["Zomato"]])
    sheet = CompanySheet(worksheet)
    wanted = {("Zomato", ""): {"Fit": "Maybe", "Evidence": "=IMPORTXML(1)\n"}}
    assert sheet.sync(wanted) == 1
    assert sheet.sync(wanted) == 0
    assert worksheet.writes == 1
