from datetime import date


def compute_iv_term_structure(
    expiry_ivs: list[tuple[date, float | None]],
) -> tuple[float | None, float | None, float | None]:
    """
    Compute (near_term_iv, next_term_iv, term_structure_spread = next - near)
    from chronologically ordered (expiry, atm_iv) observations.
    """
    valid = [(exp, iv) for exp, iv in sorted(expiry_ivs, key=lambda x: x[0]) if iv is not None and iv > 0]
    if not valid:
        return None, None, None
    near_iv = round(valid[0][1], 6)
    if len(valid) < 2:
        return near_iv, None, None
    next_iv = round(valid[1][1], 6)
    return near_iv, next_iv, round(next_iv - near_iv, 6)
