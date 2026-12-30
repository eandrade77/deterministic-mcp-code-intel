from models import TokenSavingsEstimator


def test_savings_ratio_calculation() -> None:
    est = TokenSavingsEstimator(baseline_chars=60000, returned_chars=1800)
    assert est.savings_ratio() == 97.0
