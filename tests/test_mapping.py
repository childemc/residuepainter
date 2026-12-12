from residue_painter.mapping import FilterSettings, make_attr_name


def test_attr_names():
    assert make_attr_name("RMSF (Å)", set()) == "rp_rmsf_å"
    assert make_attr_name("2nd run", set()) == "rp_d2nd_run"          # can't start with a digit
    assert make_attr_name("rmsf", {"rp_rmsf"}) == "rp_rmsf_2"
    # "rp_rmsf_flt" is the filtered copy of an existing "rp_rmsf", so it can't be used.
    assert make_attr_name("rmsf flt", {"rp_rmsf"}) == "rp_rmsf_flt_2"


def test_filter_bounds():
    both = FilterSettings(enabled=True, low=1.0, high=2.0)
    assert both.passes(1.0) and both.passes(2.0) and not both.passes(2.5)
    assert FilterSettings(enabled=True, low=2.0).passes(5.0)
    assert not FilterSettings(enabled=True, high=2.0).passes(5.0)
    # A residue without a value in the filter dataset never passes, even with no bounds.
    assert not FilterSettings(enabled=True).passes(None)
    assert both.describe() == "1 to 2" and FilterSettings().describe() == "has data"
