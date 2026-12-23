"""Runtime configuration for the read-only Stock Radar."""
import os

_env = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env):
    with open(_env, encoding="utf-8-sig") as f:
        for line in f:
            name, sep, value = line.strip().partition("=")
            if sep and not name.startswith("#"):
                os.environ.setdefault(name.strip(), value.strip().strip("\"'"))
TIMEFRAMES = (3, 5, 15)
DEFAULT_TIMEFRAME = 5
TIMEFRAME_LABELS = {3: "3 min", 5: "5 min", 15: "15 min"}

def get_token():
    # Analytics Token: read-only, one-year credential. Never fall back to a
    # trading token unless explicitly supplied for backwards compatibility.
    return os.getenv("UPSTOX_ANALYTICS_TOKEN", "").strip() or os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()

