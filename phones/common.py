"""
Shared helpers for the phone-brokering vertical. Standard library only.

Everything here is deterministic (no model calls): phone-number cleanup,
IMEI format check, price/storage/battery parsing, model matching, and
loading the editable data files that live next to each agent.
"""
from __future__ import annotations

import csv
import json
import logging
import re
from pathlib import Path

log = logging.getLogger("hub.phones")

PKG_DIR = Path(__file__).resolve().parent
VALID_STORAGE = (16, 32, 64, 128, 256, 512, 1024)


# ---------------------------------------------------------------- paths / data files
def root(cfg) -> Path:
    """The phones/ folder in use. PHONES_HOME overrides it (tests point it at a temp copy)."""
    p = (getattr(cfg, "phones_home", "") or "").strip()
    return Path(p) if p else PKG_DIR


def path(cfg, *parts) -> Path:
    return root(cfg).joinpath(*parts)


def load_json(p, default=None):
    """Read a JSON data file. A missing/broken file is logged, never silent, and returns `default`."""
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("could not read %s: %s", p, e)
        return default


def load_lines(p) -> list[str]:
    """Plain-text list: one entry per line, blank lines and # comments ignored."""
    try:
        raw = Path(p).read_text(encoding="utf-8").splitlines()
    except OSError as e:
        log.warning("could not read %s: %s", p, e)
        return []
    return [ln.strip() for ln in raw if ln.strip() and not ln.strip().startswith("#")]


def load_csv(p) -> list[dict]:
    try:
        raw = Path(p).read_text(encoding="utf-8").splitlines()
    except OSError as e:
        log.warning("could not read %s: %s", p, e)
        return []
    rows = [ln for ln in raw if ln.strip() and not ln.strip().startswith("#")]
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(rows)]


def settings(cfg) -> dict:
    base = {"currency": "UGX", "usd_to_ugx": 3700, "my_name": "", "my_numbers": [],
            "min_margin_pct": 8, "overhead_ugx": 15000, "round_to_ugx": 5000}
    base.update(load_json(path(cfg, "shared", "settings.json"), {}) or {})
    return base


# ---------------------------------------------------------------- text helpers
def text(v) -> str:
    return "" if v is None else str(v).strip()


def line(v) -> str:
    """Single-line text, so a stray newline can't forge extra rows in a listing."""
    return " ".join(text(v).split())


def fmt_ugx(n) -> str:
    try:
        return f"UGX {float(n):,.0f}"
    except (TypeError, ValueError):
        return "UGX ?"


def round_to(n: float, step: int = 5000) -> float:
    step = step or 1
    return float(round(n / step) * step)


def floor_to(n: float, step: int = 5000) -> float:
    step = step or 1
    return float(int(n // step) * step)


# ---------------------------------------------------------------- contacts
def norm_contact(raw, cc: str = "256"):
    """'0772 123 456' / '772123456' / '+256772123456' -> '+256772123456'. Not a phone number -> None."""
    s = re.sub(r"[^\d+]", "", str(raw or ""))
    if not s:
        return None
    if s.startswith("+"):
        digits = s[1:]
    elif s.startswith("00"):
        digits = s[2:]
    elif s.startswith("0") and len(s) == 10:
        digits = cc + s[1:]
    elif len(s) == 9 and s[0] in "734":
        digits = cc + s
    else:
        digits = s
    if not digits.isdigit():
        return None
    if digits.startswith(cc):
        if len(digits) - len(cc) != 9:
            return None
    elif not 8 <= len(digits) <= 15:
        return None
    return "+" + digits


# Real number shapes only, so "$450 0703 000 999" is a price and a phone number, never one glued blob.
_PHONE_RE = re.compile(r"""(?<![\d+])(
    (?:\+|00)?256[\s\-]?[347]\d{2}[\s\-]?\d{3}[\s\-]?\d{3}     # +256 772 123 456
  | \+\d{1,3}[\s\-]?\d[\d\s\-()]{6,13}\d                        # other countries (needs the +)
  | 0[347]\d{2}[\s\-]?\d{3}[\s\-]?\d{3}                         # 0772 123 456
  | [347]\d{8}                                                    # 772123456
)(?!\d)""", re.X)


def find_contacts(txt: str) -> list[str]:
    out: list[str] = []
    for m in _PHONE_RE.finditer(txt or ""):
        if len(re.sub(r"\D", "", m.group(1))) == 15:  # that's an IMEI, not a phone number
            continue
        c = norm_contact(m.group(1))
        if c and c not in out:
            out.append(c)
    return out


def wa_link(contact: str, body: str) -> str:
    """WhatsApp click-to-chat link. You tap send yourself; nothing is sent by the hub."""
    from urllib.parse import quote
    return f"https://wa.me/{contact.lstrip('+')}?text={quote(body)}"


# ---------------------------------------------------------------- IMEI
def luhn_ok(digits: str) -> bool:
    if not digits.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def imei_valid(raw) -> bool:
    d = re.sub(r"[\s\-]", "", str(raw or ""))
    return len(d) == 15 and luhn_ok(d)


_IMEI_LABELED = re.compile(r"imei\W{0,12}((?:\d[\s\-]?){15})", re.I)
_IMEI_PLAIN = re.compile(r"(?<!\d)(\d{15})(?!\d)")


def find_imei(txt: str) -> str:
    """First IMEI-looking number in the text ('' if none). Format only: see imei_valid()."""
    m = _IMEI_LABELED.search(txt or "")
    if m:
        return re.sub(r"[\s\-]", "", m.group(1))
    m = _IMEI_PLAIN.search(txt or "")
    return m.group(1) if m else ""


def strip_ids(txt: str) -> str:
    """Blank out phone numbers and 15-digit IMEIs so they can never be misread as prices."""
    def repl(m):
        digits = re.sub(r"\D", "", m.group(1))
        return " " if len(digits) == 15 or norm_contact(m.group(1)) else m.group(0)
    return _IMEI_PLAIN.sub(" ", _PHONE_RE.sub(repl, txt or ""))


# ---------------------------------------------------------------- price / storage / battery
_NUM = r"(\d+(?:[.,]\d+)?)"
_MIL = re.compile(_NUM + r"\s*(?:m|mil|million)\b", re.I)
_K = re.compile(_NUM + r"\s*k\b", re.I)
_PLAIN = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d{5,9})(?![\d])")
_USD = re.compile(r"(?:\$\s*(\d+(?:,\d{3})*(?:\.\d+)?)|(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:usd|dollars?)\b)", re.I)


def parse_prices(txt: str, usd_rate: float = 3700) -> list[float]:
    """Every money amount in the text, in UGX, in order of appearance. 1.2m, 850k, 850,000/=, $300 all work."""
    t = txt or ""
    found: list[tuple[int, float]] = []
    taken: list[tuple[int, int]] = []

    def add(m, val):
        if val >= 20000 or val == 0:
            found.append((m.start(), val))
        taken.append(m.span())

    for m in _USD.finditer(t):
        v = float((m.group(1) or m.group(2)).replace(",", ""))
        add(m, v * usd_rate)
    for rx, mult in ((_MIL, 1_000_000), (_K, 1_000)):
        for m in rx.finditer(t):
            if any(a <= m.start() < b for a, b in taken):
                continue
            add(m, float(m.group(1).replace(",", ".")) * mult)
    for m in _PLAIN.finditer(t):
        if any(a <= m.start() < b or a < m.end() <= b for a, b in taken):
            continue
        add(m, float(m.group(1).replace(",", "")))
    return [v for _, v in sorted(found) if v]


def parse_storage(txt: str) -> int:
    best = 0
    for m in re.finditer(r"(?<![\d.])(\d{1,4})\s*(gb|g|tb)\b", txt or "", re.I):
        n = int(m.group(1)) * (1024 if m.group(2).lower() == "tb" else 1)
        if n in VALID_STORAGE:
            best = max(best, n)
    return best


def strip_prices(txt: str) -> str:
    """Blank out every money amount (1.2m, 850k, 1,350,000, $300) so digits in prices are never read as anything else."""
    t = txt or ""
    for rx in (_USD, _MIL, _K, _PLAIN):
        t = rx.sub(" ", t)
    return t


_BARE_STORAGE = re.compile(r"(?<![\d.,%])(1024|512|256|128|64|32|16)(?![\d.,%]|\s*(?:k|m|mp|hz|w|v|inch|in)\b)", re.I)


def bare_storage(txt: str) -> int:
    """A storage size written without 'gb' ('iphone 11 64'). Call it on text with the model name and prices removed."""
    m = _BARE_STORAGE.search(txt or "")
    return int(m.group(1)) if m else 0


def parse_battery(txt: str) -> int:
    t = txt or ""
    m = re.search(r"battery\D{0,14}(\d{2,3})\s*%", t, re.I) or re.search(r"(\d{2,3})\s*%\s*(?:battery|bh)", t, re.I)
    if m and 1 <= int(m.group(1)) <= 100:
        return int(m.group(1))
    return 0


# ---------------------------------------------------------------- model matching
class ModelIndex:
    """Matches free text ('ex-uk iphone12 128g') to a canonical model using shared/models.json aliases."""

    def __init__(self, cfg):
        data = load_json(path(cfg, "shared", "models.json"), {}) or {}
        self.models = {m["id"]: m for m in data.get("models", [])}
        self.brands = data.get("brands", {})
        pairs = []
        for m in self.models.values():
            for a in [m["name"]] + list(m.get("aliases", [])):
                pairs.append((self._norm(a), m["id"]))
        pairs.sort(key=lambda p: len(p[0]), reverse=True)  # longest alias first: "iphone 12 pro" beats "iphone 12"
        self._pairs = [(re.compile(r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z0-9])"), mid) for a, mid in pairs if a]

    @staticmethod
    def _norm(s: str) -> str:
        return " ".join(re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).split())

    def find(self, txt: str) -> str:
        n = self._norm(txt)
        for rx, mid in self._pairs:
            if rx.search(n):
                return mid
        return ""

    def remainder(self, txt: str) -> str:
        """The text with the matched model name taken out, so 'iphone 12 128' leaves ' 128'."""
        n = self._norm(txt)
        for rx, _ in self._pairs:
            if rx.search(n):
                return rx.sub(" ", n, count=1)
        return n

    def storage(self, txt: str) -> int:
        """Storage in GB: '128gb' if written, else a bare '128' once model name and prices are removed."""
        t = re.sub(r"\d+(?:\.\d+)?\s*%", " ", strip_prices(strip_ids(txt)))   # percentages go before punctuation is normalised
        return parse_storage(txt) or bare_storage(self.remainder(t))

    def name(self, model_id: str) -> str:
        return self.models.get(model_id, {}).get("name", "")

    def brand(self, model_id: str = "", txt: str = "") -> str:
        if model_id and model_id in self.models:
            return self.models[model_id].get("brand", "")
        n = self._norm(txt)
        for brand, words in self.brands.items():
            if any(re.search(r"(?<![a-z0-9])" + re.escape(self._norm(w)) + r"(?![a-z0-9])", n) for w in words):
                return brand
        return ""
