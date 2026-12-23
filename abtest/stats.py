"""Statistical core for the A/B Test Experiment Manager.

Everything here is implemented from first principles with the Python
standard library only (``math``), so results are deterministic and the
tool runs anywhere Python 3.9+ runs — no numpy/scipy required.

Functions
---------
- ``norm_cdf`` / ``norm_ppf``     : standard-normal CDF and its inverse
- ``two_proportion_ztest``        : pooled two-proportion z-test
- ``difference_ci``               : confidence interval for a rate difference
- ``sample_size_per_variant``     : planning sample size for a given MDE
- ``achieved_power``              : power at a given per-variant sample size
- ``bayesian_probability_better`` : P(variant rate > control rate) under
                                    uniform Beta(1, 1) priors, computed by
                                    deterministic numerical integration
- ``srm_chi_square``              : sample-ratio-mismatch chi-square check
- ``chi_square_sf``               : chi-square survival function
"""

from __future__ import annotations

import math
from dataclasses import dataclass


# --------------------------------------------------------------------------
# Standard normal distribution
# --------------------------------------------------------------------------

def norm_cdf(z: float) -> float:
    """Cumulative distribution function of the standard normal."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def norm_pdf(z: float) -> float:
    """Probability density function of the standard normal."""
    return math.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)


def norm_ppf(p: float) -> float:
    """Inverse CDF (quantile) of the standard normal.

    Uses Acklam's rational approximation followed by one Halley
    refinement step, which gives full double precision for the
    probabilities used in experiment planning (0.001 < p < 0.999).
    """
    if not 0.0 < p < 1.0:
        raise ValueError("p must be strictly between 0 and 1")

    # Acklam's coefficients.
    a = [-3.969683028665376e+01, 2.209460984245205e+02,
         -2.759285984469534e+02, 1.383577518672690e+02,
         -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02,
         -1.556989798598866e+02, 6.680131188771972e+01,
         -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01,
         -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01,
         2.445134137142996e+00, 3.754408661907416e+00]

    p_low, p_high = 0.02425, 1.0 - 0.02425
    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    elif p <= p_high:
        q = p - 0.5
        r = q * q
        x = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
            (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    else:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)

    # One Halley refinement step for full precision.
    err = norm_cdf(x) - p
    u = err * math.sqrt(2.0 * math.pi) * math.exp(0.5 * x * x)
    return x - u / (1.0 + 0.5 * x * u)


# --------------------------------------------------------------------------
# Two-proportion z-test and confidence interval
# --------------------------------------------------------------------------

@dataclass
class ZTestResult:
    z: float
    p_value: float          # two-sided
    control_rate: float
    variant_rate: float
    absolute_lift: float    # variant_rate - control_rate (percentage points / 100)
    relative_lift: float    # absolute_lift / control_rate (inf if control is 0)


def two_proportion_ztest(control_conv: int, control_n: int,
                         variant_conv: int, variant_n: int) -> ZTestResult:
    """Pooled two-proportion z-test (two-sided).

    This is the standard frequentist test used by A/B testing
    calculators. With zero visitors on either side it returns a
    neutral result (z = 0, p = 1) instead of raising, so reports can
    still render for a freshly created experiment.
    """
    if control_n <= 0 or variant_n <= 0:
        return ZTestResult(0.0, 1.0, 0.0, 0.0, 0.0, 0.0)

    p_c = control_conv / control_n
    p_v = variant_conv / variant_n
    pooled = (control_conv + variant_conv) / (control_n + variant_n)
    se = math.sqrt(pooled * (1.0 - pooled) * (1.0 / control_n + 1.0 / variant_n))

    if se == 0.0:  # both rates are exactly 0 or exactly 1
        z = 0.0
    else:
        z = (p_v - p_c) / se
    p_value = 2.0 * (1.0 - norm_cdf(abs(z)))

    relative = (p_v - p_c) / p_c if p_c > 0 else (math.inf if p_v > 0 else 0.0)
    return ZTestResult(z=z, p_value=p_value, control_rate=p_c,
                       variant_rate=p_v, absolute_lift=p_v - p_c,
                       relative_lift=relative)


def difference_ci(control_conv: int, control_n: int,
                  variant_conv: int, variant_n: int,
                  confidence: float = 0.95) -> tuple[float, float]:
    """Wald confidence interval for (variant_rate - control_rate).

    Uses the *unpooled* standard error, which is the conventional
    choice for an interval (the pooled SE is for the test itself).
    """
    if control_n <= 0 or variant_n <= 0:
        return (0.0, 0.0)
    p_c = control_conv / control_n
    p_v = variant_conv / variant_n
    se = math.sqrt(p_c * (1.0 - p_c) / control_n +
                   p_v * (1.0 - p_v) / variant_n)
    z = norm_ppf(0.5 + confidence / 2.0)
    diff = p_v - p_c
    return (diff - z * se, diff + z * se)


# --------------------------------------------------------------------------
# Sample-size planning and power
# --------------------------------------------------------------------------

def sample_size_per_variant(baseline_rate: float, relative_mde: float,
                            alpha: float = 0.05, power: float = 0.80) -> int:
    """Visitors needed *per variant* to detect a relative MDE.

    Standard two-proportion formula (equal allocation, two-sided):

        n = [ z(1-a/2)*sqrt(2*pbar*(1-pbar))
              + z(power)*sqrt(p1*(1-p1) + p2*(1-p2)) ]^2 / (p2 - p1)^2

    where p1 is the baseline rate and p2 = p1 * (1 + relative_mde).
    """
    if not 0.0 < baseline_rate < 1.0:
        raise ValueError("baseline_rate must be between 0 and 1 (exclusive)")
    if relative_mde == 0:
        raise ValueError("relative_mde must be non-zero")
    p1 = baseline_rate
    p2 = baseline_rate * (1.0 + relative_mde)
    if not 0.0 < p2 < 1.0:
        raise ValueError("baseline_rate * (1 + relative_mde) must stay below 1")

    pbar = (p1 + p2) / 2.0
    z_alpha = norm_ppf(1.0 - alpha / 2.0)
    z_beta = norm_ppf(power)
    numerator = (z_alpha * math.sqrt(2.0 * pbar * (1.0 - pbar)) +
                 z_beta * math.sqrt(p1 * (1.0 - p1) + p2 * (1.0 - p2))) ** 2
    return math.ceil(numerator / (p2 - p1) ** 2)


def achieved_power(baseline_rate: float, relative_effect: float,
                   n_per_variant: float, alpha: float = 0.05) -> float:
    """Power to detect ``relative_effect`` at ``n_per_variant`` visitors.

    Inverse of :func:`sample_size_per_variant` under the same normal
    approximation. Returns a probability in [0, 1].
    """
    if n_per_variant <= 0 or relative_effect == 0:
        return alpha  # with no effect / no data, "power" is just alpha
    p1 = baseline_rate
    p2 = baseline_rate * (1.0 + relative_effect)
    if not (0.0 < p1 < 1.0 and 0.0 < p2 < 1.0):
        return 0.0
    pbar = (p1 + p2) / 2.0
    z_alpha = norm_ppf(1.0 - alpha / 2.0)
    se_null = math.sqrt(2.0 * pbar * (1.0 - pbar) / n_per_variant)
    se_alt = math.sqrt((p1 * (1.0 - p1) + p2 * (1.0 - p2)) / n_per_variant)
    z = (abs(p2 - p1) - z_alpha * se_null) / se_alt
    return min(1.0, max(0.0, norm_cdf(z)))


# --------------------------------------------------------------------------
# Bayesian probability that the variant beats the control
# --------------------------------------------------------------------------

def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta function (Numerical Recipes)."""
    max_iter, eps, fp_min = 200, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fp_min:
        d = fp_min
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fp_min:
            d = fp_min
        c = 1.0 + aa / c
        if abs(c) < fp_min:
            c = fp_min
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fp_min:
            d = fp_min
        c = 1.0 + aa / c
        if abs(c) < fp_min:
            c = fp_min
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def beta_cdf(x: float, a: float, b: float) -> float:
    """Regularized incomplete beta I_x(a, b) — the Beta CDF."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_bt = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
              + a * math.log(x) + b * math.log(1.0 - x))
    bt = math.exp(log_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _beta_pdf(x: float, a: float, b: float) -> float:
    if x <= 0.0 or x >= 1.0:
        return 0.0
    log_pdf = ((a - 1.0) * math.log(x) + (b - 1.0) * math.log(1.0 - x)
               - (math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)))
    return math.exp(log_pdf)


def bayesian_probability_better(control_conv: int, control_n: int,
                                variant_conv: int, variant_n: int,
                                intervals: int = 4000) -> float:
    """P(variant true rate > control true rate) with Beta(1, 1) priors.

    Computed by deterministic Simpson integration of

        integral_0^1  f_variant(t) * F_control(t) dt

    No randomness / Monte-Carlo, so the same data always gives the
    same number — important for reproducible reports and tests.
    The integration window is narrowed to where the variant posterior
    actually has mass (mean +/- 10 SD) so large samples stay accurate.
    """
    a_c, b_c = 1 + control_conv, 1 + control_n - control_conv
    a_v, b_v = 1 + variant_conv, 1 + variant_n - variant_conv

    mean_v = a_v / (a_v + b_v)
    var_v = (a_v * b_v) / ((a_v + b_v) ** 2 * (a_v + b_v + 1))
    sd_v = math.sqrt(var_v)
    lo = max(0.0, mean_v - 10.0 * sd_v)
    hi = min(1.0, mean_v + 10.0 * sd_v)
    if hi - lo < 1e-12:
        return 1.0 if mean_v > a_c / (a_c + b_c) else 0.0

    if intervals % 2:
        intervals += 1
    h = (hi - lo) / intervals
    total = 0.0
    for i in range(intervals + 1):
        t = lo + i * h
        weight = 1 if i in (0, intervals) else (4 if i % 2 else 2)
        total += weight * _beta_pdf(t, a_v, b_v) * beta_cdf(t, a_c, b_c)
    result = total * h / 3.0
    return min(1.0, max(0.0, result))


# --------------------------------------------------------------------------
# Chi-square (for the sample-ratio-mismatch check)
# --------------------------------------------------------------------------

def _gammaincc(a: float, x: float) -> float:
    """Regularized *upper* incomplete gamma Q(a, x) (Numerical Recipes)."""
    if x < 0 or a <= 0:
        raise ValueError("invalid arguments")
    if x == 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1.0:
        # Series representation for P(a, x); Q = 1 - P.
        ap = a
        term = 1.0 / a
        total = term
        for _ in range(1000):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-14:
                break
        return 1.0 - total * math.exp(-x + a * math.log(x) - gln)
    # Continued fraction representation for Q(a, x) directly.
    fp_min = 1e-300
    b = x + 1.0 - a
    c = 1.0 / fp_min
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fp_min:
            d = fp_min
        c = b + an / c
        if abs(c) < fp_min:
            c = fp_min
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi_square_sf(x: float, df: int) -> float:
    """Survival function P(X > x) for a chi-square with ``df`` degrees."""
    if x <= 0:
        return 1.0
    return _gammaincc(df / 2.0, x / 2.0)


@dataclass
class SrmResult:
    chi_square: float
    df: int
    p_value: float
    expected: list[float]
    observed: list[int]

    @property
    def mismatch(self) -> bool:
        """Industry convention: SRM p < 0.01 means the split is broken."""
        return self.p_value < 0.01


def srm_chi_square(observed: list[int], split_percent: list[float]) -> SrmResult:
    """Check whether observed visitor counts match the intended split.

    A significant mismatch (p < 0.01) usually means broken
    randomization, a redirect bug, or bot filtering hitting one
    variant — the experiment's results cannot be trusted until fixed.
    """
    total = sum(observed)
    split_total = sum(split_percent)
    if total <= 0 or split_total <= 0 or len(observed) < 2:
        return SrmResult(0.0, max(0, len(observed) - 1), 1.0,
                         [0.0] * len(observed), list(observed))
    expected = [total * s / split_total for s in split_percent]
    chi2 = sum((o - e) ** 2 / e for o, e in zip(observed, expected) if e > 0)
    df = len(observed) - 1
    return SrmResult(chi_square=chi2, df=df, p_value=chi_square_sf(chi2, df),
                     expected=expected, observed=list(observed))
