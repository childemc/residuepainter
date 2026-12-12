"""Datasets of per-residue values, and matching them against a structure's residues.

A dataset is one value column from an input file. Each value belongs to a residue,
identified by its chain ID and residue number (a ResidueKey). Matching turns those keys
into the structure's Residue objects and reports anything that could not be matched.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# A residue's identity in an input file: (chain_id, residue_number). An empty chain_id
# means the residue has no chain ID (common in AMBER output).
ResidueKey = tuple[str, int]


def format_key(key: ResidueKey) -> str:
    """Format a residue key for messages, such as "A 42" or "(no chain) 42".

    Args:
        key: The (chain_id, residue_number) pair.

    Returns:
        The key as readable text.
    """
    chain, number = key
    return f"{chain or '(no chain)'} {number}"


@dataclass
class Dataset:
    """One value column from an input file, keyed by residue.

    Datasets hold per-residue values only. Residue-pair data (correlations, contacts) is
    planned for later as a separate dataset type, so code that lists datasets should not
    assume that every dataset is per-residue.

    Attributes:
        name: The name shown to the user. It can be renamed.
        attr_name: The ChimeraX residue attribute that stores the values. It is fixed
            once the dataset is created, so renaming the dataset doesn't break sessions.
        values: The value for each residue key.
        source_path: The file the values came from, or an empty string.
        duplicate_keys: Residue keys that appeared more than once in the file. The first
            value was kept.
        missing_keys: Residue keys listed in the file with no value in this column (a
            blank, 'nan', '-', 'NA' or 'N/A' cell). They are not in ``values``.
        range_min: The value mapped to the low end of palettes and sizes, or None to use
            the smallest value in the data.
        range_max: The value mapped to the high end, or None to use the largest value.
    """

    name: str
    attr_name: str
    values: dict[ResidueKey, float]
    source_path: str = ""
    duplicate_keys: list[ResidueKey] = field(default_factory=list)
    missing_keys: list[ResidueKey] = field(default_factory=list)
    range_min: float | None = None
    range_max: float | None = None

    @property
    def data_min(self) -> float:
        """The smallest value in the dataset."""
        return min(self.values.values())

    @property
    def data_max(self) -> float:
        """The largest value in the dataset."""
        return max(self.values.values())

    def mapping_range(self) -> tuple[float, float]:
        """Return the range that palettes and sizes are stretched across.

        Returns:
            (low, high): the user's range where it is set, and the data's range otherwise.
        """
        lo = self.data_min if self.range_min is None else self.range_min
        hi = self.data_max if self.range_max is None else self.range_max
        return lo, hi

    def reset_range(self) -> None:
        """Set the mapping range back to the data's smallest and largest values."""
        self.range_min = None
        self.range_max = None

    def to_snapshot(self) -> dict:
        """Convert the dataset to plain data for saving in a ChimeraX session.

        Returns:
            A dictionary of lists, strings and numbers. Residue keys are stored as lists
            because session files can't hold tuples as dictionary keys.
        """
        return {
            "name": self.name,
            "attr_name": self.attr_name,
            "values": [[chain, number, value] for (chain, number), value in self.values.items()],
            "source_path": self.source_path,
            "duplicate_keys": [list(k) for k in self.duplicate_keys],
            "missing_keys": [list(k) for k in self.missing_keys],
            "range_min": self.range_min,
            "range_max": self.range_max,
        }

    @classmethod
    def from_snapshot(cls, data: dict) -> Dataset:
        """Rebuild a dataset saved by to_snapshot.

        Args:
            data: The dictionary that to_snapshot returned.

        Returns:
            The restored dataset.
        """
        return cls(
            name=data["name"],
            attr_name=data["attr_name"],
            values={(chain, int(number)): float(value) for chain, number, value in data["values"]},
            source_path=data.get("source_path", ""),
            duplicate_keys=[(c, int(n)) for c, n in data.get("duplicate_keys", [])],
            missing_keys=[(c, int(n)) for c, n in data.get("missing_keys", [])],
            range_min=data.get("range_min"),
            range_max=data.get("range_max"),
        )


@dataclass
class MatchReport:
    """The result of matching one dataset against one structure.

    Attributes:
        total: The number of residue keys in the dataset.
        matched: The number of keys that matched exactly one residue.
        not_in_model: Keys with no residue in the structure.
        blank_chain_conflicts: Keys with a blank chain in the file, when every residue in
            the structure has a chain ID.
        ambiguous_in_model: Keys that more than one residue in the structure shares, for
            example when numbering restarts and chain IDs are missing. These are not
            mapped, because the value can't be placed on one residue.
        duplicate_keys: Keys that appeared more than once in the file.
        missing_values: Keys listed in the file without a value. This is information for
            the user, not an error: those residues are shown as having no data.
        residues_without_data: The number of residues in the structure that have no value.
            This is information for the user, not an error.
    """

    total: int = 0
    matched: int = 0
    not_in_model: list[ResidueKey] = field(default_factory=list)
    blank_chain_conflicts: list[ResidueKey] = field(default_factory=list)
    ambiguous_in_model: list[ResidueKey] = field(default_factory=list)
    duplicate_keys: list[ResidueKey] = field(default_factory=list)
    missing_values: list[ResidueKey] = field(default_factory=list)
    residues_without_data: int = 0

    @property
    def problem_count(self) -> int:
        """The number of keys that could not be used, plus duplicated keys.

        Missing values are not counted: a blank or 'nan' cell is a valid way to say "no
        data".
        """
        return (len(self.not_in_model) + len(self.blank_chain_conflicts)
                + len(self.ambiguous_in_model) + len(self.duplicate_keys))

    @property
    def has_problems(self) -> bool:
        """True if any key could not be used or was duplicated."""
        return self.problem_count > 0

    def summary_text(self) -> str:
        """Return a short summary for the dataset table, such as "88/90 matched"."""
        return f"{self.matched}/{self.total} matched"

    def detail_text(self) -> str:
        """Return the full report that the tool shows when the user asks for problems.

        Returns:
            Several paragraphs, one for each kind of problem found, each listing the
            residues involved.
        """
        lines = [f"{self.matched} of {self.total} residues with values in the file matched the model."]
        if self.blank_chain_conflicts:
            lines.append("")
            lines.append(f"{len(self.blank_chain_conflicts)} lines have no chain ID, but the model has "
                         "chain IDs. Add the chain to these lines:")
            lines.append(_key_list(self.blank_chain_conflicts))
        if self.ambiguous_in_model:
            lines.append("")
            lines.append(f"{len(self.ambiguous_in_model)} residues match more than one residue in the model "
                         "(same chain and number), so they were not mapped. This happens when "
                         "numbering restarts and chain IDs are missing:")
            lines.append(_key_list(self.ambiguous_in_model))
        if self.not_in_model:
            lines.append("")
            lines.append(f"{len(self.not_in_model)} residues are not in the model:")
            lines.append(_key_list(self.not_in_model))
        if self.duplicate_keys:
            lines.append("")
            lines.append(f"{len(self.duplicate_keys)} residues appear more than once in the file "
                         "(the first value is used):")
            lines.append(_key_list(self.duplicate_keys))
        if self.missing_values:
            lines.append("")
            lines.append(f"{len(self.missing_values)} residues are listed in the file without a value "
                         "(blank, nan, -, NA or N/A), so they are shown as having no data:")
            lines.append(_key_list(self.missing_values))
        if self.residues_without_data:
            lines.append("")
            lines.append(f"{self.residues_without_data} residues in the model have no data.")
        return "\n".join(lines)


def _key_list(keys: list[ResidueKey], limit: int = 50) -> str:
    """Format residue keys as a comma-separated list, shortened after ``limit`` keys.

    Args:
        keys: The keys to list.
        limit: The most keys to show before summarizing the rest as a count.

    Returns:
        The formatted list.
    """
    shown = ", ".join(format_key(k) for k in keys[:limit])
    if len(keys) > limit:
        shown += f", ... ({len(keys) - limit} more)"
    return shown


def residue_key(residue) -> ResidueKey:
    """Return the key for a ChimeraX Residue.

    ChimeraX reports a missing chain ID as a single space, which is stripped to "" so it
    compares equal to a blank chain in an input file.

    Args:
        residue: A ChimeraX Residue, or any object with chain_id and number.

    Returns:
        The residue's (chain_id, residue_number).
    """
    return (residue.chain_id.strip(), residue.number)


def match_to_structure(dataset: Dataset, structure) -> tuple[dict[ResidueKey, object], MatchReport]:
    """Map each of the dataset's keys to exactly one residue in a structure.

    A blank chain only matches residues that have no chain ID; it never means "any chain".
    Residues with insertion codes are not matched, because input files give residue
    numbers as plain integers. Keys that several residues in the structure share are
    reported as ambiguous and are not matched.

    Args:
        dataset: The dataset to match.
        structure: A ChimeraX AtomicStructure.

    Returns:
        (matched, report): the Residue for each matched key, and a report of the keys
        that could not be matched.
    """
    return match_residues(dataset, structure.residues)


def match_residues(dataset: Dataset, residues) -> tuple[dict[ResidueKey, object], MatchReport]:
    """Match a dataset against any collection of residues.

    This does the work for match_to_structure. Tests call it directly with simple
    stand-in objects.

    Args:
        dataset: The dataset to match.
        residues: Objects with chain_id, number and (optionally) insertion_code.

    Returns:
        (matched, report), as for match_to_structure.
    """
    by_key: dict[ResidueKey, object] = {}
    ambiguous: set[ResidueKey] = set()
    model_chains: set[str] = set()
    for r in residues:
        key = residue_key(r)
        model_chains.add(key[0])
        if getattr(r, "insertion_code", ""):
            continue
        if key in by_key:
            ambiguous.add(key)
        else:
            by_key[key] = r

    model_has_blank_chain = "" in model_chains
    report = MatchReport(total=len(dataset.values), duplicate_keys=list(dataset.duplicate_keys),
                         missing_values=list(dataset.missing_keys))
    matched: dict[ResidueKey, object] = {}
    for key in dataset.values:
        residue = by_key.get(key)
        if key in ambiguous:
            report.ambiguous_in_model.append(key)
        elif residue is not None:
            matched[key] = residue
        elif key[0] == "" and not model_has_blank_chain:
            # A blank chain in the file can't stand for a chain the model names.
            report.blank_chain_conflicts.append(key)
        else:
            report.not_in_model.append(key)
    report.matched = len(matched)
    # Count unique keys in the model that got no value. (A key shared by several residues
    # counts once.)
    report.residues_without_data = len(by_key) - len(matched)
    return matched, report
