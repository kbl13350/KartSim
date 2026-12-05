"""Decision rhythm shared by the training panel, job names and exported files.

The simulator advances one physics tick every 16 ms. A decision holds its keys
for `repeat` ticks, so 31.25 Hz is repeat 2. That default stays unmarked in
filenames; every other rhythm gets an explicit `-rpt<n>` or `_rpt<n>` marker.
"""

TICK_MS = 16
DEFAULT_REPEAT = 2
MIN_REPEAT = 1
MAX_REPEAT = 64

# The settings the panel offers, fastest first. CLI users may still pass any
# integer in the same range; these are the tested presets. repeat 64 is
# 0.9765625 Hz, one decision roughly every second of game time. The panel also
# exposes repeat 3 (20.8333 Hz) as its suggested lower bound.
PRESETS = (1, 2, 3, 4, 8, 16, 32, 64)


def frequency(repeat):
    return 1000.0 / (TICK_MS * int(repeat))


def label(repeat):
    return f"{frequency(repeat):.10g} Hz"


def tag(repeat, separator="-"):
    """Empty for the 31.25 Hz default, otherwise the explicit repeat marker."""
    repeat = int(repeat)
    return "" if repeat == DEFAULT_REPEAT else f"{separator}rpt{repeat}"


def from_frequency(hz):
    """Return the integer repeat for a displayed frequency, or None."""
    try:
        hz = float(hz)
    except (TypeError, ValueError):
        return None
    if not hz > 0:
        return None
    repeat = round(1000.0 / (TICK_MS * hz))
    return repeat if MIN_REPEAT <= repeat <= MAX_REPEAT and abs(frequency(repeat) - hz) < 1e-9 else None


def valid(repeat):
    return isinstance(repeat, int) and not isinstance(repeat, bool) and MIN_REPEAT <= repeat <= MAX_REPEAT
