import math

import pytest

from conftest import DATA
from residue_painter.parsing import (WHITESPACE, ParseError, build_datasets, detect_delimiter,
                                    fill_blank_chains, find_chain_column, guess_has_header,
                                    normalize_chain, numeric_columns, parse_residue_number, parse_value,
                                    read_rows)


def _synthetic_rmsf(residue):
    """Made-up RMSF value for one residue: smooth and always positive."""
    return round(1.5 + 4.0 * abs(math.sin(residue / 7.0)), 4)


@pytest.fixture
def old_format_file(tmp_path):
    """A generated file in the old mapping_data.dat layout: a '#Residue' header,
    no chain column, columns separated by runs of spaces, residues 1-90."""
    lines = ["#Residue       RMSF       P-value"]
    lines += [f"{i:<8d}{_synthetic_rmsf(i):.4f}      0.05" for i in range(1, 91)]
    path = tmp_path / "old_format.dat"
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.mark.parametrize("raw", ["", " ", "n/a", "N/A", "nan", "NaN", "-", " - "])
def test_empty_chain_tokens(raw):
    assert normalize_chain(raw) == ""


def test_real_chain_kept():
    assert normalize_chain(" A ") == "A"


def test_residue_numbers():
    assert parse_residue_number("12") == 12
    assert parse_residue_number("-3") == -3
    assert parse_residue_number("12.0") == 12
    for bad in ["12.5", "52A", "", "x"]:
        with pytest.raises(ParseError):
            parse_residue_number(bad)


def test_values():
    assert parse_value(" 1.5 ") == 1.5
    for missing in ["", "  ", "nan", "NaN", " NAN ", "-", "NA", "na", "N/A", "n/a"]:
        assert parse_value(missing) is None
    for bad in ["abc", "inf", "-inf", "--", "1.2.3"]:
        with pytest.raises(ParseError):
            parse_value(bad)


def test_detect_delimiter():
    assert detect_delimiter(DATA / "header_csv.csv") == ","
    assert detect_delimiter(DATA / "no_header.tsv") == "\t"
    assert detect_delimiter(DATA / "mixed_whitespace.txt") == WHITESPACE
    assert detect_delimiter(DATA / "mixed_no_chain_header.txt") == WHITESPACE


def test_old_space_delimited_format_detected(old_format_file):
    # The old mapping_data.dat layout: '#' header, columns separated by runs of spaces.
    assert detect_delimiter(old_format_file) == WHITESPACE


def test_mixed_whitespace_fills_blank_chains():
    rows = read_rows(DATA / "mixed_whitespace.txt", WHITESPACE)
    assert guess_has_header(rows)
    assert all(len(r) == 4 for r in rows)            # comment line dropped, blanks filled
    rmsf, delta = build_datasets(rows[1:], chain_col=0, residue_col=1, value_cols=[2, 3],
                                 names=["rmsf", "delta"])
    assert rmsf.values == {("A", 1): 0.5, ("A", 2): 1.5, ("", 3): 2.5, ("B", 1): 3.0, ("", 4): 3.5}
    assert delta.values[("", 3)] == 2.0


def test_blank_chain_filled_in_named_column():
    rows = read_rows(DATA / "mixed_no_chain_header.txt", WHITESPACE)
    assert rows[2] == ["2", "1.5", ""]
    assert find_chain_column(rows) == 2


def test_no_chain_column_uses_fixed_chain(old_format_file):
    rows = read_rows(old_format_file, WHITESPACE)
    assert find_chain_column(rows) is None
    (blank,) = build_datasets(rows[1:], chain_col=None, residue_col=0, value_cols=[1], names=["rmsf"])
    assert len(blank.values) == 90 and blank.values[("", 1)] == _synthetic_rmsf(1)
    (chain_b,) = build_datasets(rows[1:], chain_col=None, residue_col=0, value_cols=[1], names=["rmsf"],
                                fixed_chain="B")
    assert ("B", 90) in chain_b.values
    (dash,) = build_datasets(rows[1:], chain_col=None, residue_col=0, value_cols=[1], names=["rmsf"],
                             fixed_chain="-")
    assert ("", 1) in dash.values


def test_chain_column_found_without_header():
    rows = [["1", "X", "0.5"], ["2", "0.7"], ["3", "Y", "0.9"]]
    assert fill_blank_chains(rows)[1] == ["2", "", "0.7"]


def test_header_guess():
    assert guess_has_header(read_rows(DATA / "header_csv.csv", ","))
    assert not guess_has_header(read_rows(DATA / "no_header.tsv", "\t"))


def test_build_two_datasets_from_csv():
    rows = read_rows(DATA / "header_csv.csv", ",")
    rmsf, delta = build_datasets(rows[1:], chain_col=0, residue_col=1, value_cols=[2, 3],
                                 names=["rmsf", "delta"], first_line_number=2)
    assert rmsf.values == {("A", 1): 0.5, ("A", 2): 1.5, ("B", 1): 2.5, ("", 7): 3.0, ("", 8): 3.5}
    assert delta.values[("A", 1)] == -1.0
    assert delta.data_min == -1.0 and delta.data_max == 2.0
    assert rmsf.duplicate_keys == []


def test_blank_chains_in_tsv():
    rows = read_rows(DATA / "no_header.tsv", "\t")
    (ds,) = build_datasets(rows, chain_col=0, residue_col=1, value_cols=[2], names=["v"])
    assert set(ds.values) == {("", n) for n in range(1, 6)}


def test_duplicates_reported_first_value_kept():
    rows = read_rows(DATA / "duplicates.csv", ",")
    (ds,) = build_datasets(rows[1:], chain_col=0, residue_col=1, value_cols=[2], names=["v"])
    assert ds.duplicate_keys == [("A", 1)]
    assert ds.values[("A", 1)] == 1.0


def test_blank_value_is_missing():
    rows = read_rows(DATA / "bad_value.csv", ",")
    (ds,) = build_datasets(rows[1:], chain_col=0, residue_col=1, value_cols=[2], names=["v"])
    assert ds.values == {("A", 1): 1.0, ("A", 3): 3.0}
    assert ds.missing_keys == [("A", 2)]


def test_missing_values_per_column():
    rows = [["A", "1", "nan", "1.0"], ["A", "2", "0.5", "-"], ["A", "3", "NA", "N/A"]]
    a, b = build_datasets(rows, chain_col=0, residue_col=1, value_cols=[2, 3], names=["a", "b"])
    assert a.values == {("A", 2): 0.5} and a.missing_keys == [("A", 1), ("A", 3)]
    assert b.values == {("A", 1): 1.0} and b.missing_keys == [("A", 2), ("A", 3)]


def test_missing_then_value_for_duplicate_key():
    # A later line for the same residue can still give it a value.
    rows = [["A", "1", "nan"], ["A", "1", "2.0"], ["A", "2", "1.0"]]
    (ds,) = build_datasets(rows, chain_col=0, residue_col=1, value_cols=[2], names=["v"])
    assert ds.values == {("A", 1): 2.0, ("A", 2): 1.0}
    assert ds.missing_keys == [] and ds.duplicate_keys == [("A", 1)]


def test_column_without_values_rejected():
    rows = [["A", "1", "nan", "1.0"], ["A", "2", "-", "2.0"]]
    with pytest.raises(ParseError, match="'empty' has no values"):
        build_datasets(rows, chain_col=0, residue_col=1, value_cols=[2, 3], names=["empty", "v"])


def test_bad_value_rejects_file_with_line_number():
    rows = [["A", "1", "1.0"], ["A", "2", "abc"]]
    with pytest.raises(ParseError, match="line 7"):
        build_datasets(rows, chain_col=0, residue_col=1, value_cols=[2], names=["v"],
                       first_line_number=6)


def test_same_column_twice_rejected():
    rows = read_rows(DATA / "header_csv.csv", ",")
    with pytest.raises(ParseError):
        build_datasets(rows[1:], chain_col=0, residue_col=0, value_cols=[2], names=["v"])


def test_short_row_rejected():
    with pytest.raises(ParseError, match="line 1"):
        build_datasets([["A", "1"]], chain_col=0, residue_col=1, value_cols=[2], names=["v"])


def test_line_numbers_count_blank_and_comment_lines():
    rows = read_rows(DATA / "gaps_and_comments.csv", ",")
    assert [r.line for r in rows] == [1, 2, 5, 6]
    with pytest.raises(ParseError, match="line 6"):
        build_datasets(rows[1:], chain_col=0, residue_col=1, value_cols=[2], names=["v"])


def test_leading_comment_block_and_at_lines_skipped():
    path = DATA / "xvg_like.xvg"
    assert detect_delimiter(path) == WHITESPACE
    rows = read_rows(path, WHITESPACE)
    assert rows == [["1", "0.1500"], ["2", "0.0900"], ["3", "0.0700"]]
    assert not guess_has_header(rows)
    assert [r.line for r in rows] == [8, 9, 11]


def test_commented_header_with_space_after_hash(old_format_file):
    rows = read_rows(old_format_file, WHITESPACE)
    assert rows[0][0] == "#Residue" and guess_has_header(rows)


def test_short_row_without_chain_column_reports_missing_column(tmp_path):
    path = tmp_path / "short.txt"
    path.write_text("residue rmsf other\n1 0.5 1.0\n2 0.7\n3 0.9 1.1\n")
    rows = read_rows(path, WHITESPACE)
    assert rows[2] == ["2", "0.7"]                       # not padded: no chain column
    with pytest.raises(ParseError, match="line 3: expected at least 3 columns"):
        build_datasets(rows[1:], chain_col=None, residue_col=0, value_cols=[1, 2], names=["a", "b"])


def test_numeric_columns_skip_text():
    # A residue-name column (and the chain) are not value columns.
    rows = [["A", "12", "ALA", "0.53", "1e-2"], ["A", "13", "GLY", "-1", "2"]]
    assert numeric_columns(rows) == [1, 3, 4]


def test_numeric_columns_need_every_row():
    # Missing values are fine, but a column needs one number, and every row needs the cell.
    rows = [["1", "2", "nan", "4", "x"], ["1", "", "-", "4", "1"], ["1", "NA", "N/A"]]
    assert numeric_columns(rows) == [0, 1]
    assert numeric_columns([["A", "nan"], ["B", "-"]]) == []
    assert numeric_columns([]) == []


def test_windows_excel_encoding():
    # Excel's plain "CSV" on Windows saves in cp1252, so "Å" isn't valid UTF-8.
    path = DATA / "excel_cp1252.csv"
    rows = read_rows(path, detect_delimiter(path))
    assert rows[0] == ["chain", "residue", "RMSF (Å)"]
    assert rows[2] == ["A", "2", "0.37"]


def test_binary_file_rejected(tmp_path):
    path = tmp_path / "image.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    with pytest.raises(ParseError, match="not a text file"):
        read_rows(path, ",")
