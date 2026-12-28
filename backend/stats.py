"""Statistical utilities for evaluation (Phase 6)."""

import math


def clopper_pearson_lower_bound(successes: int, total: int, confidence: float = 0.95) -> float:
    """Compute the one-sided exact Clopper-Pearson lower bound on binomial accuracy.

    Examples at 95% confidence:
      300/300 -> ~0.9901 (99.0%)
      299/300 -> ~0.9843 (98.4%)
      100/100 -> ~0.9705 (97.0%)
    """
    if total <= 0:
        raise ValueError("total must be positive")
    if not (0 <= successes <= total):
        raise ValueError("successes must be between 0 and total")
    if not (0.0 < confidence < 1.0):
        raise ValueError("confidence must be in (0, 1)")

    alpha = 1.0 - confidence
    if successes == 0:
        return 0.0
    if successes == total:
        return alpha ** (1.0 / total)

    # Solve P(X >= successes | n=total, p) = alpha via bisection
    low = 0.0
    high = successes / total
    for _ in range(80):
        mid = (low + high) / 2.0
        # Compute upper tail sum_{i=successes}^{total} C(total, i) * mid^i * (1-mid)^(total-i)
        tail = 0.0
        for i in range(successes, total + 1):
            log_term = (
                math.lgamma(total + 1)
                - math.lgamma(i + 1)
                - math.lgamma(total - i + 1)
                + i * math.log(mid)
                + (total - i) * math.log(1.0 - mid)
            )
            tail += math.exp(log_term)
        if tail < alpha:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0
