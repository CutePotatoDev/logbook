"""Search bar language -> SQL WHERE part.

  ly2ab              word anywhere: call, name, QTH, country, grid, notes, comment, band, mode
  ly lithuania       both words (AND is implied; writing AND is allowed)
  ly OR yl           either word
  NOT ft8, -ft8      without it
  (ly OR yl) -cw     brackets group
  "san marino"       phrase with spaces
  band:20m mode:cw   field: call name qth country grid notes comment band mode cont state iota date
  call:ly*           * is a wildcard; band mode cont iota match exactly otherwise
  date:2025-05       date starts with it (May 2025)

Keywords are case-insensitive. Incomplete input while typing ("ly OR", "(ly") never fails.
"""
import re

TEXT = ("call", "name", "qth", "country", "gridsquare", "notes", "comment", "band", "mode")
FIELDS = {"call": "call", "name": "name", "qth": "qth", "country": "country", "grid": "gridsquare",
          "notes": "notes", "note": "notes", "comment": "comment", "band": "band", "mode": "mode",
          "cont": "cont", "state": "state", "iota": "iota", "date": "qso_date"}
EXACT = {"band", "mode", "cont", "iota"}                 # equal unless a * is given
UPPER = {"call", "mode", "cont", "iota", "gridsquare"}

TOKEN = re.compile(r'\s*(?:(-(?=\())|(\()|(\))|(-)?(?:(\w+):)?(?:"([^"]*)"?|([^\s()"]+)))')


def _tokens(q: str):
    for m in TOKEN.finditer(q):
        not_, lp, rp, neg, field, phrase, word = m.groups()
        if not_:                                          # -( ... )
            yield ("NOT", None, None)
        elif lp or rp:
            yield (lp or rp, None, None)
        elif field and field.lower() not in FIELDS:       # unknown "x:y" is just a word
            yield ("term", neg, f"{field}:{phrase if phrase is not None else word}")
        else:
            value = phrase if phrase is not None else word
            if field is None and phrase is None and value.upper() in ("AND", "OR", "NOT") and not neg:
                yield (value.upper(), None, None)
            elif value:
                yield ("term", neg, (FIELDS[field.lower()], value) if field else value)


def _like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _term(value) -> tuple[str, list]:
    if isinstance(value, str):                           # anywhere in the text fields
        p = f"%{_like(value)}%"
        return "(" + " OR ".join(f"ifnull({c},'') LIKE ? ESCAPE '\\'" for c in TEXT) + ")", [p] * len(TEXT)
    col, v = value
    if col == "band":
        v = v.lower()
    elif col in UPPER:
        v = v.upper()
    c = f"ifnull({col},'')"                              # NULL would make NOT drop the row
    if "*" in v:
        return f"{c} LIKE ? ESCAPE '\\'", [_like(v).replace("*", "%")]
    if col in EXACT:
        return f"{c}=? COLLATE NOCASE", [v]
    return f"{c} LIKE ? ESCAPE '\\'", [_like(v) + "%" if col == "qso_date" else f"%{_like(v)}%"]


class _Parser:
    def __init__(self, q: str):
        self.t, self.i = list(_tokens(q)), 0

    def peek(self):
        return self.t[self.i][0] if self.i < len(self.t) else None

    def take(self):
        self.i += 1
        return self.t[self.i - 1]

    def expr(self):                                       # a OR b OR ...
        parts = [p for p in [self.conj()] if p]
        while self.peek() == "OR":
            self.take()
            if p := self.conj():
                parts.append(p)
        return _join(parts, "OR")

    def conj(self):                                       # a [AND] b ...
        parts = []
        while self.peek() not in (None, "OR", ")"):
            if self.peek() == "AND":
                self.take()
                continue
            if p := self.unary():
                parts.append(p)
        return _join(parts, "AND")

    def unary(self):
        kind = self.peek()
        if kind == "NOT":
            self.take()
            if self.peek() in (None, "OR", ")"):
                return None
            inner = self.unary()
            return inner and (f"NOT {inner[0]}", inner[1])
        if kind == "(":
            self.take()
            inner = self.expr()
            if self.peek() == ")":
                self.take()
            return inner
        _, neg, value = self.take()
        sql, args = _term(value)
        return (f"NOT {sql}" if neg else sql, args)

    def parse(self):
        parts = []
        while self.i < len(self.t):                       # a stray ")" ends expr(): skip it, go on
            if p := self.expr():
                parts.append(p)
            if self.peek() == ")":
                self.take()
        return _join(parts, "AND")


def _join(parts, op):
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    return "(" + f" {op} ".join(p[0] for p in parts) + ")", [a for p in parts for a in p[1]]


def where(q: str) -> tuple[str, list] | None:
    """SQL condition and its arguments for the search text, None when it holds nothing."""
    return _Parser(q).parse()
