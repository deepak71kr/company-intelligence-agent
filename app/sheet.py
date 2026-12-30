"""Reads companies from the Google Sheet and writes verdicts back."""

import json
from dataclasses import dataclass, field

import gspread
from gspread.utils import ValueInputOption, rowcol_to_a1

INPUTS = ["Company", "Website"]
OUTPUTS = ["Status", "Fit", "Confidence", "Evidence", "Follow-up question", "Updated at"]
HEADERS = INPUTS + OUTPUTS
MAX_NAME_LENGTH = 200


@dataclass(frozen=True)
class SheetRow:
    number: int
    company: str
    website: str
    outputs: dict[str, str] = field(default_factory=dict)


def open_worksheet(service_account_json: str, sheet_id: str) -> gspread.Worksheet:
    client = gspread.service_account_from_dict(
        json.loads(service_account_json),
        scopes=["https://www.googleapis.com/auth/spreadsheets"],
    )
    client.set_timeout(30)
    return client.open_by_key(sheet_id).sheet1


class CompanySheet:
    def __init__(self, worksheet: gspread.Worksheet):
        self._worksheet = worksheet

    def _load(self) -> tuple[dict[str, int], list[SheetRow]]:
        """Read everything fresh. Columns are found by title, so they can be moved."""
        values = self._worksheet.get_all_values()
        titles = [title.strip().casefold() for title in values[0]] if values else []
        if not any(titles):
            self._worksheet.update([HEADERS], "A1", value_input_option=ValueInputOption.raw)
            titles = [title.casefold() for title in HEADERS]
        missing = [title for title in HEADERS if title.casefold() not in titles]
        if missing:
            raise ValueError(f"The Sheet's first row is missing: {', '.join(missing)}")
        columns = {title: titles.index(title.casefold()) for title in HEADERS}

        rows = []
        for number, cells in enumerate(values[1:], start=2):
            cell = {t: cells[i].strip() if i < len(cells) else "" for t, i in columns.items()}
            if cell["Company"]:
                rows.append(
                    SheetRow(
                        number=number,
                        company=cell["Company"][:MAX_NAME_LENGTH],
                        website=cell["Website"],
                        outputs={title: cell[title] for title in OUTPUTS},
                    )
                )
        return columns, rows

    def read(self) -> list[SheetRow]:
        return self._load()[1]

    def sync(self, wanted: dict[tuple[str, str], dict[str, str]]) -> int:
        """Make output cells match `wanted`, keyed by (company, website).

        The Sheet is re-read first, so results reach the right row even if rows were
        moved during the run. Only cells that differ are written. Returns rows changed.
        """
        columns, rows = self._load()
        updates, changed = [], 0
        for row in rows:
            outputs = wanted.get((row.company, row.website), {})
            different = {t: v for t, v in outputs.items() if row.outputs[t] != v.strip()}
            changed += bool(different)
            updates += [
                {"range": rowcol_to_a1(row.number, columns[title] + 1), "values": [[value]]}
                for title, value in different.items()
            ]
        if updates:
            # RAW stores text as text, so a value starting with "=" can't become a formula
            self._worksheet.batch_update(updates, value_input_option=ValueInputOption.raw)
        return changed
