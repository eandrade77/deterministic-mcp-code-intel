"""Demo Python module showcasing deterministic AST outlining & diagnostics."""

from __future__ import annotations


class TokenSavingsEstimator:
    """Estimate input token savings for AST coprocessors vs raw file reads."""

    def __init__(self, baseline_chars: int, returned_chars: int) -> None:
        self.baseline_chars = baseline_chars
        self.returned_chars = returned_chars

    def savings_ratio(self) -> float:
        if self.baseline_chars <= 0:
            return 0.0
        saved = max(0, self.baseline_chars - self.returned_chars)
        return round((saved / self.baseline_chars) * 100.0, 1)
