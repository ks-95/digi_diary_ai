import hashlib
import re
from datetime import date, datetime
from typing import Optional


_ROMAN_MAP = [
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
]


def int_to_roman(num: int) -> str:
    if num <= 0:
        return "I"
    n = int(num)
    result = []
    for val, sym in _ROMAN_MAP:
        while n >= val:
            result.append(sym)
            n -= val
    return "".join(result)


def roman_to_int(roman: str) -> int:
    if not roman:
        return 0
    s = roman.strip().upper()
    values = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    total = 0
    prev = 0
    for ch in reversed(s):
        v = values.get(ch, 0)
        if v < prev:
            total -= v
        else:
            total += v
            prev = v
    return total


def calculate_sha256(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def format_indian_date(d: Optional[date | datetime | str]) -> str:
    if d is None:
        return datetime.now().strftime("%d.%m.%Y")
    if isinstance(d, datetime):
        return d.strftime("%d.%m.%Y")
    if isinstance(d, date):
        return d.strftime("%d.%m.%Y")
    s = str(d).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:10], fmt).strftime("%d.%m.%Y")
        except ValueError:
            continue
    return s


def normalize_fir_number(raw_fir: Optional[str], year: Optional[str] = None) -> str:
    """
    Normalize NCRB I.I.F.-I FIR numbers into Case Diary format:
    e.g., ('0013', '2026') -> '13/2026', ('0007', '2026') -> '07/2026',
    '0007/2026' -> '07/2026', '07-26' -> '07/26'.
    """
    s = (raw_fir or "").strip()
    yr = (year or "").strip()
    if not s:
        return f"01/{yr}" if yr else "01/2026"

    m = re.match(r"^0*(\d+)(?:\s*[/\-]\s*(\d{2,4}))?$", s)
    if m:
        num = int(m.group(1))
        part_num = f"{num:02d}" if num < 10 else str(num)
        part_yr = m.group(2) or yr
        if part_yr:
            return f"{part_num}/{part_yr}"
        return part_num

    return s.replace("-", "/") if re.search(r"\d-\d{2,4}$", s) else s


def parse_time_to_minutes(time_str: Optional[str]) -> Optional[int]:
    """Parse '10:45 hrs', '19.00 hrs', '8:49:29 PM', etc. into minutes since midnight."""
    if not time_str:
        return None
    s = str(time_str).strip()
    m = re.search(r"(\d{1,2})[:.](\d{2})(?::\d{2})?\s*(AM|PM)?", s, flags=re.IGNORECASE)
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2))
    ampm = (m.group(3) or "").upper()
    if ampm == "PM" and hour < 12:
        hour += 12
    elif ampm == "AM" and hour == 12:
        hour = 0
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour * 60 + minute
    return None


def format_minutes_hrs(total_minutes: int) -> str:
    """Format minutes since midnight into PRB Form 43 'HH:MM hrs'."""
    clamped = max(0, min(23 * 60 + 59, int(total_minutes)))
    return f"{clamped // 60:02d}:{clamped % 60:02d} hrs"
