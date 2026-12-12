from dataclasses import dataclass

from residue_painter.dataset import Dataset, match_residues


@dataclass
class FakeResidue:
    chain_id: str
    number: int
    insertion_code: str = ""


def make(values, duplicates=()):
    return Dataset(name="d", attr_name="rp_d", values=values, duplicate_keys=list(duplicates))


def test_blank_chain_matches_blank_model():
    residues = [FakeResidue(" ", n) for n in range(1, 4)]
    matched, report = match_residues(make({("", 1): 1.0, ("", 2): 2.0, ("", 9): 3.0}), residues)
    assert set(matched) == {("", 1), ("", 2)}
    assert report.not_in_model == [("", 9)]
    assert report.residues_without_data == 1
    assert report.summary_text() == "2/3 matched"
    assert report.has_problems


def test_blank_chain_never_matches_named_chain():
    residues = [FakeResidue("A", 1), FakeResidue("B", 1)]
    matched, report = match_residues(make({("", 1): 1.0, ("A", 1): 2.0}), residues)
    assert set(matched) == {("A", 1)}
    assert report.blank_chain_conflicts == [("", 1)]
    assert "no chain ID" in report.detail_text()


def test_chains_distinguish_same_number():
    residues = [FakeResidue("A", 5), FakeResidue("B", 5)]
    matched, report = match_residues(make({("A", 5): 1.0, ("B", 5): 2.0}), residues)
    assert matched[("A", 5)] is residues[0]
    assert matched[("B", 5)] is residues[1]
    assert not report.has_problems


def test_ambiguous_model_residues_not_matched():
    # Two molecules without chain IDs whose numbering both start at 1.
    residues = [FakeResidue(" ", 1), FakeResidue(" ", 2), FakeResidue(" ", 1)]
    matched, report = match_residues(make({("", 1): 1.0, ("", 2): 2.0}), residues)
    assert set(matched) == {("", 2)}
    assert report.ambiguous_in_model == [("", 1)]
    assert report.problem_count == 1 and report.has_problems
    assert "more than one residue in the model" in report.detail_text()


def test_insertion_code_residues_not_matched():
    residues = [FakeResidue("A", 52), FakeResidue("A", 52, "A")]
    matched, _ = match_residues(make({("A", 52): 1.0}), residues)
    assert matched[("A", 52)] is residues[0]


def test_duplicates_flow_into_report():
    _, report = match_residues(make({("A", 1): 1.0}, [("A", 1)]), [FakeResidue("A", 1)])
    assert report.has_problems and report.duplicate_keys == [("A", 1)]


def test_missing_values_are_information_not_problems():
    ds = make({("A", 1): 1.0})
    ds.missing_keys = [("A", 2)]
    _, report = match_residues(ds, [FakeResidue("A", 1), FakeResidue("A", 2)])
    assert report.missing_values == [("A", 2)] and not report.has_problems
    assert "1 residues are listed in the file without a value" in report.detail_text()


def test_range_and_snapshot_round_trip():
    ds = make({("A", 1): -2.0, ("", 3): 4.0})
    ds.missing_keys = [("B", 7)]
    assert ds.mapping_range() == (-2.0, 4.0)
    ds.range_min, ds.range_max = -5.0, 5.0
    assert ds.mapping_range() == (-5.0, 5.0)
    copy = Dataset.from_snapshot(ds.to_snapshot())
    assert copy == ds
    ds.reset_range()
    assert ds.mapping_range() == (-2.0, 4.0)
