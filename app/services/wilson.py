import math


def wilson_lower_bound(helpful, total, z=1.96):
    if total == 0:
        return 0.0

    p = helpful / total
    z2 = z * z

    top = p + z2 / (2 * total) - z * math.sqrt((p * (1 - p) + z2 / (4 * total)) / total)
    bottom = 1 + z2 / total

    return max(0.0, top / bottom)