def worst_from_start(daily):
    """Lowest rolling 21-session net change, including the first purchase day."""
    if len(daily) < 21:
        return None
    return round(min(daily[i] - (daily[i - 21] if i >= 21 else 0)
                     for i in range(20, len(daily))), 2)
