"""Reading CSV, tab-delimited and whitespace-delimited input files into Datasets.

Reading is done in two steps so the import dialog can show a preview in between:
read_rows splits the file into rows of raw strings, and build_datasets turns the columns
the user chose into Datasets. A value cell that is blank, 'nan', '-', 'NA' or 'N/A' means
the residue has no value in that dataset. Any other cell that isn't a number rejects the
whole file with a message that names the line.
"""

from __future__ import annotations

import csv
import math
import re
from collections import Counter

from .dataset import Dataset, ResidueKey

# Chain cells that mean "no chain ID". They are compared after strip() and lower(), so a
# chain of a single space becomes "" and is covered too.
EMPTY_CHAIN_TOKENS = {"", "n/a", "nan", "-"}

# Value cells that mean "no value for this residue", also compared after strip() and
# lower(). Python reads 'nan' as a float, so it is caught here before conversion.
MISSING_VALUE_TOKENS = {"", "nan", "-", "na", "n/a"}
MISSING_DESCRIPTION = "blank, nan, -, NA or N/A"

# The delimiter value meaning that any run of spaces and/or tabs separates columns.
WHITESPACE = "whitespace"
DELIMITERS = {"CSV": ",", "Tab": "\t", "Spaces/tabs": WHITESPACE}

# Header names that identify the chain and residue-number columns.
CHAIN_HEADER = re.compile(r"^(chain|chain_?id|chn|segid)$", re.I)
RESIDUE_HEADER = re.compile(r"^(res|residue|resid|resnum|residue_?number|resi|seq|position|pos)$", re.I)

# Lines starting with these are comments. GROMACS .xvg files use '@' for plot settings.
COMMENT_PREFIXES = ("#", "@")

# The number of lines examined when detecting the delimiter.
_SAMPLE_LINES = 200


class ParseError(Exception):
    """Raised for input that can't be read. The message is shown to the user."""


class Row(list):
    """The cells of one line, remembering the line's number in the file.

    Attributes:
        line: The line number in the file (counting from 1), for error messages. It is 0
            when unknown.
    """

    def __init__(self, cells, line: int = 0):
        """Make a row.

        Args:
            cells: The row's cells, as strings.
            line: The line number in the file, or 0 if unknown.
        """
        super().__init__(cells)
        self.line = line


def _numbered_lines(path: str) -> list[tuple[int, str]]:
    """Read a text file and return its non-blank lines with their line numbers.

    Args:
        path: The file to read.

    Returns:
        A (line_number, text) pair for every line that isn't blank.

    Raises:
        ParseError: If the file can't be read or isn't text.
    """
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise ParseError(f"Could not read {path}: {e}") from e
    text = _decode(data)
    if text is None:
        raise ParseError(f"{path} is not a text file")
    return [(n, line) for n, line in enumerate(text.splitlines(), start=1) if line.strip()]


def _decode(data: bytes) -> str | None:
    """Decode a text file's bytes.

    UTF-8 is tried first. 'utf-8-sig' also drops the byte-order mark that spreadsheet
    programs often add. If that fails, the Windows encoding (cp1252) is tried, because
    Excel's plain "CSV" format on Windows saves in it, so a header such as "RMSF (Å)"
    isn't valid UTF-8.

    A few cp1252 byte pairs are also valid UTF-8 (cp1252 "Å²" reads as "Ų"). Such text is
    decoded as UTF-8 and shows wrongly. Only header and chain text can be affected, since
    values and residue numbers are plain digits.

    Args:
        data: The file's contents.

    Returns:
        The text, or None if the data isn't text: it contains NUL bytes (which binary files
        have and text files don't), or neither encoding can decode it.
    """
    if b"\x00" in data:
        return None
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def _is_comment_line(text: str) -> bool:
    """Return True if the line is a comment (it starts with '#' or '@')."""
    return text.lstrip().startswith(COMMENT_PREFIXES)


def _split_line(text: str, delimiter: str) -> list[str]:
    """Split one line into cells.

    Args:
        text: The line.
        delimiter: ',' or a tab (read with the csv module, so quoted cells work), or
            WHITESPACE.

    Returns:
        The line's cells.

    Raises:
        ParseError: If the csv module can't split the line.
    """
    if delimiter == WHITESPACE:
        return text.split()
    try:
        return next(csv.reader([text], delimiter=delimiter), [])
    except csv.Error as e:
        raise ParseError(f"could not split line: {e}") from None


def detect_delimiter(path: str) -> str:
    """Pick the delimiter that splits the file's data lines most consistently.

    CSV, tab and whitespace (for files that mix spaces and tabs) are tried in that order.
    Each must give at least 2 columns. Ties go to the earlier delimiter, because CSV and
    tab keep blank chain cells and whitespace can't. Comment lines are ignored.

    Args:
        path: The file to examine.

    Returns:
        A value from DELIMITERS.

    Raises:
        ParseError: If the file can't be read or has no data lines.
    """
    lines = [t for _, t in _numbered_lines(path) if not _is_comment_line(t)][:_SAMPLE_LINES]
    if not lines:
        raise ParseError(f"{path} has no data lines")
    best, best_score = WHITESPACE, -1.0
    for delimiter in DELIMITERS.values():
        rows = [_split_line(t, delimiter) for t in lines]
        rows = rows[1:] or rows          # skip the first line: a header can split differently
        counts = [len(r) for r in rows]
        widest = max(counts)
        if widest < 2:
            continue
        # Score the share of rows with the expected number of columns. With whitespace a
        # blank chain leaves no cell, so rows one short of the widest also count.
        ok = {widest, widest - 1} if delimiter == WHITESPACE else {Counter(counts).most_common(1)[0][0]}
        score = sum(c in ok for c in counts) / len(counts)
        if score > best_score + 1e-9:    # strictly better, so ties keep the earlier delimiter
            best, best_score = delimiter, score
    return best


def read_rows(path: str, delimiter: str) -> list[Row]:
    """Read the file's data lines as Rows of raw strings.

    Comment lines ('#' or '@') are skipped. In a block of comments at the top of the file,
    the last '#' line is kept as the header when it has as many columns as the data and
    isn't all numbers (for example '#Residue RMSF'). Its first cell keeps the '#' so that
    guess_has_header recognizes it. For whitespace-delimited files, rows one cell short
    get an empty chain cell (see fill_blank_chains).

    Args:
        path: The file to read.
        delimiter: A value from DELIMITERS.

    Returns:
        The rows, each remembering its line number.

    Raises:
        ParseError: If the file can't be read.
    """
    numbered = _numbered_lines(path)
    leading: list[tuple[int, str]] = []          # the comment block at the top
    while len(leading) < len(numbered) and _is_comment_line(numbered[len(leading)][1]):
        leading.append(numbered[len(leading)])
    rows = [Row(_split_line(t, delimiter), n) for n, t in numbered[len(leading):] if not _is_comment_line(t)]
    rows = [r for r in rows if any(c.strip() for c in r)]

    header_lines = [(n, t.lstrip()[1:]) for n, t in leading if t.lstrip().startswith("#")]
    if rows and header_lines:
        n, text = header_lines[-1]
        cells = [c.strip() for c in _split_line(text, delimiter)]
        width = max(len(r) for r in rows)
        if cells and len(cells) == width and not all(_is_number(c) for c in cells):
            cells[0] = "#" + cells[0]
            rows.insert(0, Row(cells, n))

    if delimiter == WHITESPACE:
        rows = fill_blank_chains(rows)
    return rows


def fill_blank_chains(rows: list[list[str]]) -> list[list[str]]:
    """Insert an empty chain cell into rows that are exactly one cell short.

    When columns are separated by whitespace, a blank chain leaves no cell at all. The
    chain is the only column allowed to be blank, so a row one cell shorter than the
    widest row is missing its chain. This is only done when the file has a chain column
    (see find_chain_column). Otherwise short rows are left alone, and build_datasets
    reports them as missing a column.

    Args:
        rows: The rows read from the file, including any header row.

    Returns:
        The rows, with short rows padded. Rows keep their line numbers.
    """
    if not rows:
        return rows
    width = max(len(r) for r in rows)
    if not any(len(r) == width - 1 for r in rows):
        return rows
    chain_col = find_chain_column(rows, width)
    if chain_col is None:
        return rows
    return [Row(r[:chain_col] + [""] + r[chain_col:], getattr(r, "line", 0)) if len(r) == width - 1 else r
            for r in rows]


def find_chain_column(rows: list[list[str]], width: int | None = None) -> int | None:
    """Find the column that holds chain IDs.

    A header named like a chain column ('chain', 'chain_id', 'segid' and so on) wins.
    Otherwise it is the first column in which no cell is a number, looking only at full
    rows (rows with a blank chain may be missing that cell).

    Args:
        rows: The rows read from the file, including any header row.
        width: The number of columns in a full row, if already known.

    Returns:
        The column's index, or None if no column looks like a chain column (for example,
        a file with only residue numbers and values).
    """
    if not rows:
        return None
    width = width or max(len(r) for r in rows)
    has_header = guess_has_header(rows)
    if has_header:
        for i, name in enumerate(header_names(rows[0])):
            if CHAIN_HEADER.match(name):
                return i
    full = [r for r in (rows[1:] if has_header else rows) if len(r) == width]
    for i in range(width):
        if full and not any(_is_number(r[i]) for r in full):
            return i
    return None


def numeric_columns(rows: list[list[str]]) -> list[int]:
    """Find the columns that hold values: numbers, with perhaps some missing values.

    The import dialog ticks these as value columns, so text columns such as residue names
    aren't ticked and then rejected as "not a number".

    Args:
        rows: Data rows, without the header row. A sample of the file is enough.

    Returns:
        The indexes, in order, of the columns in which every row has a finite number or a
        missing value (see MISSING_VALUE_TOKENS), and at least one row has a number.
    """
    if not rows:
        return []
    width = max(len(r) for r in rows)
    columns = []
    for i in range(width):
        cells = [r[i] if i < len(r) else None for r in rows]
        if None in cells:
            continue                      # a short row has no cell here
        try:
            values = [parse_value(c) for c in cells]
        except ParseError:
            continue
        if any(v is not None for v in values):
            columns.append(i)
    return columns


def header_names(header: list[str]) -> list[str]:
    """Return the column names from a header row, without a leading '#'.

    Args:
        header: The header row's cells.

    Returns:
        The cleaned-up column names.
    """
    return [c.strip().lstrip("#").strip() for c in header]


def guess_has_header(rows: list[list[str]]) -> bool:
    """Decide whether the first row holds column names rather than data.

    Args:
        rows: The rows read from the file.

    Returns:
        True if the first row begins with '#' or none of its cells is a number.
    """
    if not rows:
        return False
    first = rows[0]
    if first and first[0].lstrip().startswith("#"):
        return True
    return not any(_is_number(cell) for cell in first)


def normalize_chain(raw: str) -> str:
    """Clean up a chain cell.

    Args:
        raw: The cell's text.

    Returns:
        The chain ID, or "" if the cell is one of EMPTY_CHAIN_TOKENS.
    """
    chain = raw.strip()
    return "" if chain.lower() in EMPTY_CHAIN_TOKENS else chain


def parse_residue_number(raw: str) -> int:
    """Parse a residue number, which must be a whole number.

    Args:
        raw: The cell's text.

    Returns:
        The residue number. Text such as '12.0' (common in spreadsheet exports) is
        accepted, but '12.5' is not.

    Raises:
        ParseError: If the cell isn't a whole number.
    """
    text = raw.strip()
    try:
        return int(text)
    except ValueError:
        pass
    try:
        number = float(text)
    except ValueError:
        raise ParseError(f"residue number {raw!r} is not an integer") from None
    if not number.is_integer():
        raise ParseError(f"residue number {raw!r} is not an integer")
    return int(number)


def parse_value(raw: str) -> float | None:
    """Parse a data value.

    Args:
        raw: The cell's text.

    Returns:
        The value, or None if the cell means "no value" (blank, 'nan', '-', 'NA' or 'N/A',
        in any case).

    Raises:
        ParseError: If the value is not a number, or is infinite. This rejects the whole
            file.
    """
    text = raw.strip()
    if text.lower() in MISSING_VALUE_TOKENS:
        return None
    try:
        value = float(text)
    except ValueError:
        raise ParseError(f"value {raw!r} is not a number") from None
    if not math.isfinite(value):
        raise ParseError(f"value {raw!r} is not a finite number")
    return value


def build_datasets(rows: list[list[str]], *, chain_col: int | None, residue_col: int,
                   value_cols: list[int], names: list[str], source_path: str = "",
                   first_line_number: int = 1, fixed_chain: str = "") -> list[Dataset]:
    """Make one Dataset for each chosen value column.

    Repeated (chain, residue) keys keep their first value and are listed in each
    Dataset's duplicate_keys. A missing value (see parse_value) leaves the residue out of
    that dataset's values and lists it in its missing_keys; a later line for the same
    residue can still give it a value. The tool sets each Dataset's attr_name later.

    Args:
        rows: The data rows, without the header row.
        chain_col: The chain column's index, or None if the file has no chain column.
        residue_col: The residue-number column's index.
        value_cols: The indexes of the value columns to read, one Dataset each.
        names: A name for each value column.
        source_path: The file the rows came from.
        first_line_number: The file line of rows[0]. It is only used for rows that don't
            remember their own line number (plain lists rather than Rows).
        fixed_chain: The chain ID given to every row when chain_col is None. "" means no
            chain ID.

    Returns:
        The datasets, in the order of value_cols.

    Raises:
        ParseError: If no value column is chosen, columns are repeated, there are no rows,
            any row is too short or has a bad residue number or value (the message names
            the line), or a chosen column has no values at all.
        ValueError: If names and value_cols differ in length (a programming error).
    """
    if not value_cols:
        raise ParseError("no value column chosen")
    if len(names) != len(value_cols):
        raise ValueError("names and value_cols must be the same length")
    fixed = normalize_chain(fixed_chain)
    used = [residue_col, *value_cols] if chain_col is None else [chain_col, residue_col, *value_cols]
    if len(set(used)) != len(used):
        raise ParseError("the chain, residue and value columns must all be different")
    if not rows:
        raise ParseError("the file has no data rows")

    keys: list[ResidueKey] = []
    columns: list[dict[ResidueKey, float]] = [{} for _ in value_cols]
    # The keys with a missing value in each column, in file order.
    missing: list[dict[ResidueKey, None]] = [{} for _ in value_cols]
    max_col = max(used)
    for offset, row in enumerate(rows):
        line = getattr(row, "line", 0) or first_line_number + offset
        if len(row) <= max_col:
            raise ParseError(f"line {line}: expected at least {max_col + 1} columns, found {len(row)}")
        try:
            chain = fixed if chain_col is None else normalize_chain(row[chain_col])
            key = (chain, parse_residue_number(row[residue_col]))
            values = [parse_value(row[c]) for c in value_cols]
        except ParseError as e:
            raise ParseError(f"line {line}: {e}") from None
        keys.append(key)
        for column, gaps, value in zip(columns, missing, values):
            if value is None:
                gaps[key] = None
            else:
                column.setdefault(key, value)   # keep the first value for a duplicate key

    for name, column in zip(names, columns):
        if not column:
            raise ParseError(f"column {name!r} has no values (every cell is {MISSING_DESCRIPTION})")
    duplicates = _find_duplicates(keys)
    return [Dataset(name=name, attr_name="", values=values, source_path=source_path,
                    duplicate_keys=list(duplicates),
                    missing_keys=[k for k in gaps if k not in values])
            for name, values, gaps in zip(names, columns, missing)]


def _find_duplicates(keys: list[ResidueKey]) -> list[ResidueKey]:
    """Return the keys that appear more than once, each listed once, in order of first repeat."""
    seen: set[ResidueKey] = set()
    duplicates: list[ResidueKey] = []
    for key in keys:
        if key in seen and key not in duplicates:
            duplicates.append(key)
        seen.add(key)
    return duplicates


def _is_number(text: str) -> bool:
    """Return True if the text parses as a float (including 'nan' and 'inf')."""
    try:
        float(text)
    except ValueError:
        return False
    return True
