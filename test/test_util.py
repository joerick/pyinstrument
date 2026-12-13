from pyinstrument.util import format_float_with_sig_figs


def test_format_float_with_sig_figs_handles_non_finite_values():
    assert format_float_with_sig_figs(float("nan")) == "nan"
    assert format_float_with_sig_figs(float("inf")) == "inf"
    assert format_float_with_sig_figs(float("-inf")) == "-inf"
