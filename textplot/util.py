from __future__ import annotations

import re
import time
import unicodedata
from datetime import datetime, timezone
from typing import Optional

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalize_name(s: Optional[str]) -> str:
    """'Óssian  Keith' / 'ossian_keith' / 'OssianKeith' -> 'ossiankeith'."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return _NON_ALNUM.sub("", s.lower())


def fix_mojibake(s):
    """Meta (Facebook/Instagram) JSON exports encode UTF-8 bytes as latin-1 code points."""
    if not isinstance(s, str) or s.isascii():
        return s
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def parse_iso(s: str) -> float:
    """Parse ISO-8601-ish strings ('2019-04-03 08:10:51 UTC', '2020-01-02T03:04:05.123Z')."""
    s = s.strip().replace(" UTC", "+00:00").replace("Z", "+00:00")
    if " " in s and "T" not in s:
        s = s.replace(" ", "T", 1)
    dt = datetime.fromisoformat(_trim_fraction(s))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _trim_fraction(s: str) -> str:
    # fromisoformat on py3.10 only accepts 3 or 6 fractional digits
    m = re.match(r"^(.*T\d{2}:\d{2}:\d{2})\.(\d+)(.*)$", s)
    if not m:
        return s
    frac = (m.group(2) + "000000")[:6]
    return f"{m.group(1)}.{frac}{m.group(3)}"


class LocalTime:
    """Converts between UTC epochs and wall-clock time in the configured timezone.

    tz=None means the operating system's local zone (DST aware via the C library).
    """

    def __init__(self, tz: Optional[str] = None):
        self.tzname = tz or None
        self.zone = None
        if tz:
            from zoneinfo import ZoneInfo
            self.zone = ZoneInfo(tz)

    def fields(self, ts: float):
        """-> (day 'YYYY-MM-DD', hour 0-23, weekday 0=Mon)"""
        if self.zone is not None:
            d = datetime.fromtimestamp(ts, self.zone)
            return d.strftime("%Y-%m-%d"), d.hour, d.weekday()
        try:
            t = time.localtime(ts)
        except (OSError, OverflowError, ValueError):
            d = datetime.fromtimestamp(ts, timezone.utc)
            return d.strftime("%Y-%m-%d"), d.hour, d.weekday()
        return f"{t.tm_year:04d}-{t.tm_mon:02d}-{t.tm_mday:02d}", t.tm_hour, t.tm_wday

    def naive_to_epoch(self, dt: datetime) -> float:
        """Interpret a naive wall-clock datetime (e.g. from WhatsApp) in this zone."""
        if self.zone is not None:
            return dt.replace(tzinfo=self.zone).timestamp()
        return dt.timestamp()  # naive -> system local


WORD_RE = re.compile(r"[^\W\d_][\w'’]*", re.UNICODE)
EMOJI_RE = re.compile(
    "[\U0001F1E6-\U0001F1FF\U0001F300-\U0001FAFF☀-➿⭐❤]"
    "(?:️|[\U0001F3FB-\U0001F3FF])?"
)
