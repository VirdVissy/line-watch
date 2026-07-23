from app.services.reports import (
    OUTLIER_MIN_PRIOR_REPORTS,
    assess_outlier,
)


def test_too_few_priors_never_flags():
    assert assess_outlier([5] * (OUTLIER_MIN_PRIOR_REPORTS - 1), 240) is False


def test_wild_deviation_from_unanimous_window_flags():
    # MAD is 0 here; the floored scale must still catch a 240 against 5s.
    assert assess_outlier([5, 5, 5, 5], 240) is True


def test_small_absolute_deviation_never_flags():
    # 2 → 12 minutes is "many MADs" but plausible line growth.
    assert assess_outlier([2, 3, 2, 4], 12) is False


def test_plausible_report_in_noisy_window_passes():
    assert assess_outlier([20, 35, 25, 40], 45) is False


def test_extreme_report_in_noisy_window_flags():
    assert assess_outlier([20, 35, 25, 40], 180) is True


def test_low_report_against_high_window_flags_symmetrically():
    assert assess_outlier([60, 65, 70, 60], 0) is True
