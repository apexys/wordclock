def hsl_to_rgb(h, s, l):
    """
    Convert HSL (0.0-1.0) to RGB (0-255) integers.
    Compatible with MicroPython and standard Python 3.
    """
    # Clamp inputs to valid range [0, 1]
    h = max(0.0, min(1.0, h))
    s = max(0.0, min(1.0, s))
    l = max(0.0, min(1.0, l))

    if s == 0:
        # Achromatic (gray/black/white)
        r = g = b = l
    else:
        # Standard HSL conversion: calculate intermediate values
        if l < 0.5:
            q = l * (1.0 + s)
        else:
            q = l + s - l * s
        p = 2.0 * l - q

        # Helper to convert a hue offset to a single RGB component
        def _h2c(t):
            if t < 0: t += 1
            if t > 1: t -= 1
            if t < 1/6:
                return p + (q - p) * 6 * t
            if t < 1/2:
                return q
            if t < 2/3:
                return p + (q - p) * (2/3 - t) * 6
            return p

        r = _h2c(h + 1/3)
        g = _h2c(h)
        b = _h2c(h - 1/3)

    # Scale to 0-255, truncate, and clamp safety bounds
    return (
        max(0, min(255, int(r * 255))),
        max(0, min(255, int(g * 255))),
        max(0, min(255, int(b * 255)))
    )
