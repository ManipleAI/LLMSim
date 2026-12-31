"""What every simulated system stands on: its records, who may read them, and what was asked.

Each system's records are a SQLite file of their own, so a query sent to one can never reach
another's. A query runs on a read-only connection with an authorizer that is asked about every
table: what an account was not granted is refused by the database, however the SQL is written.
"""

import base64
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import urllib.parse
import uuid

from .. import core, timeline
from ..store import store
from . import data
from .catalogue import BOOLEANS, SYSTEMS, scope_named, scopes_of, table

VERSION = "5"          # 2: SAP sales orders have a requested delivery date. 3: taking on suppliers. 4: insurance claims. 5: a bank
TOKEN_SECONDS = 3600
KEEP_ACTIVITY = 5000
QUERY_SECONDS = 10
MAX_ROWS = 1000
FAULTS = ("none", "slow", "rate_limit", "down", "expired")

_LOCK = threading.RLock()
_READY, _TOKENS, _SEED, _CODES = set(), {}, {}, {}
CODE_SECONDS = 120


class Refused(Exception):
    """An answer that is not the data: kind is unauthenticated, forbidden, missing, bad, rate or down."""

    def __init__(self, kind, message, **extra):
        super().__init__(message)
        self.kind, self.message, self.extra = kind, message, extra


# -- a test run --------------------------------------------------------------------------
#
# A request that belongs to a test run is answered from that run's own copy of the records. Which
# run that is belongs to the thread serving the request, so nothing between here and the vendor's
# dialect has to know there are runs at all.

class _In(threading.local):
    run, agent, fault, seeding, rejects = None, "", None, False, ()


IN = _In()


def enter(run, agent, fault, seeding=False, rejects=()):
    IN.run, IN.agent, IN.fault, IN.seeding, IN.rejects = run, agent, fault, seeding, rejects


def leave():
    enter(None, "", None)


def runs_folder():
    return os.path.join(folder(), "runs")


def run_folder(run):
    return os.path.join(runs_folder(), "run-" + run)      # never a name such as "..", whatever the run is called


def copy_for_run(system, run):
    """Give a run its own copy of a system's records, as they are now."""
    with _LOCK:
        shared, path = ready(system), os.path.join(run_folder(run), system + ".db")
        if os.path.exists(path):
            return
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        a, b = sqlite3.connect("file:%s?mode=ro" % shared, uri=True), sqlite3.connect(path)
        try:
            a.backup(b)
        finally:
            a.close()
            b.close()


def forget_run(run):
    with _LOCK:
        base = run_folder(run)
        _READY.difference_update([p for p in _READY if p.startswith(base + os.sep)])
        shutil.rmtree(base, ignore_errors=True)


def find_in_run(run, system, obj, value):
    enter(run, "", None)
    try:
        return find(system, obj, value)
    finally:
        leave()


def meets(want, got):
    """Whether a field's value is what a rule looks for: the value itself, or {"over": n} or {"under": n}."""
    if not isinstance(want, dict):
        return want == got or str(want) == str(got)
    try:
        return all(float(got) > n if k == "over" else float(got) < n for k, n in want.items())
    except (TypeError, ValueError):
        return False


def _ruled(system, obj, op, row, changed=None):
    """A company's own rule says no to a write: an amount over a limit, a closed period. The run
    brought the rule. An update is judged on the record as it would be, if it touches what the rule is about."""
    for rule in IN.rejects:
        when = rule.get("when") or {}
        if rule["object"] == obj and rule.get("on", op) == op and all(meets(w, row.get(f)) for f, w in when.items()) \
                and (changed is None or not when or any(f in changed for f in when)):
            raise Refused("bad", rule["message"], object=obj, rejected=True)


def _changed(system, obj, op, before, after):
    """Say on the run's timeline what a write did. The scenario's own records are its seed."""
    if not IN.run:
        return
    spec, row = SYSTEMS[system]["objects"][obj], after or before
    timeline.emit(IN.run, "state_change", IN.agent, None, {"op": "seed" if IN.seeding else op, "collection": "%s.%s" % (system, spec["tool"]), "key": str(row[spec["shown"] or spec["key"]]),
                                                          "before": before, "after": after, "system": system, "object": obj})


# -- the records --------------------------------------------------------------------------

def folder():
    path = store().path
    base = core.DATA if path == ":memory:" else os.path.dirname(os.path.abspath(path))
    out = os.environ.get("LLMSIM_SYSTEMS") or os.path.join(base, "systems")
    os.makedirs(out, mode=0o700, exist_ok=True)
    return out


def _file(system):
    return os.path.join(run_folder(IN.run), system + ".db") if IN.run else os.path.join(folder(), system + ".db")


def first_records(system):
    if not _SEED:
        _SEED.update(data.build())
    return _SEED[system]


def _sqltype(values):
    kinds = {type(v) for v in values if v is not None}
    return "INTEGER" if kinds == {int} else "REAL" if kinds and kinds <= {int, float} else "TEXT"


def fill(system):
    """Write a system's records afresh."""
    with _LOCK:
        path = _file(system)
        for tail in ("", "-wal", "-shm", "-journal"):
            if os.path.exists(path + tail):
                os.unlink(path + tail)
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        db = sqlite3.connect(path)
        with db:
            db.execute("create table _meta (version text)")
            db.execute("insert into _meta values (?)", (VERSION,))
            for obj, rows in first_records(system).items():
                cols = list(rows[0])
                db.execute('create table "%s" (%s)' % (table(obj), ", ".join('"%s" %s' % (c, _sqltype([r[c] for r in rows])) for c in cols)))
                db.executemany('insert into "%s" values (%s)' % (table(obj), ",".join("?" * len(cols))), [[r[c] for c in cols] for r in rows])
            if system == "netsuite":          # SuiteQL asks one table for every kind of transaction
                db.execute('create view "transaction" as select id, tranid, \'CustInvc\' as type, customername as entityname, trandate, total, currency, status from invoice '
                           "union all select id, tranid, 'VendBill', vendorname, trandate, total, currency, status from vendorbill")
        db.close()
        _READY.add(path)


def ready(system):
    path = _file(system)
    with _LOCK:
        if path in _READY and os.path.exists(path):
            return path
        try:
            db = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
            good = db.execute("select version from _meta").fetchone()[0] == VERSION
            db.close()
        except sqlite3.Error:
            good = False
        if not good:
            fill(system)
        _READY.add(path)
    return path


def columns(system, obj):
    """[(name, TEXT|REAL|INTEGER)]"""
    db = sqlite3.connect("file:%s?mode=ro" % ready(system), uri=True)
    try:
        return [(r[1], r[2]) for r in db.execute('pragma table_info("%s")' % table(obj))]
    finally:
        db.close()


def shape(row):
    return {k: bool(v) if k in BOOLEANS and v is not None else v for k, v in row.items()}


# -- functions the vendors' SQL has and SQLite does not -------------------------------------

def _date(v):
    return dt.date.fromisoformat(str(v)[:10]) if v not in (None, "") else None


def _months(day, n):
    m = day.month - 1 + n
    year, month = day.year + m // 12, m % 12 + 1
    last = (dt.date(year + month // 12, month % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(year, month, min(day.day, last))


def _shift(v, n, unit, sign=1):
    if v is None or n is None:
        return None
    day, n, unit = _date(v), int(n) * sign, str(unit).lower().rstrip("s")
    if unit == "day":
        return (day + dt.timedelta(days=n)).isoformat()
    if unit == "week":
        return (day + dt.timedelta(days=7 * n)).isoformat()
    return _months(day, n * {"month": 1, "quarter": 3, "year": 12}[unit]).isoformat()


def _moved(v, amount, sign):
    if isinstance(amount, str) and " " in amount:
        n, unit = amount.split()
        return _shift(v, n, unit, sign)
    return _shift(v, amount, "day", sign)


def _trunc(a, b):
    if a is None or b is None:
        return None
    units = ("day", "week", "month", "quarter", "year")
    unit, v = (a, b) if str(a).lower() in units else (b, a)
    d, unit = _date(v), str(unit).lower()
    d = {"day": d, "week": d - dt.timedelta(days=d.weekday()), "month": d.replace(day=1),
         "quarter": d.replace(month=(d.month - 1) // 3 * 3 + 1, day=1), "year": d.replace(month=1, day=1)}[unit]
    return d.isoformat()


def _part(unit, v):
    if v is None:
        return None
    d, unit = _date(v), str(unit).lower()
    return {"year": d.year, "month": d.month, "day": d.day, "quarter": (d.month - 1) // 3 + 1, "week": d.isocalendar()[1], "dayofweek": d.isoweekday() % 7 + 1}[unit]


def _datediff(*a):
    if None in a:
        return None
    if len(a) == 3:                            # Snowflake: unit, from, to
        x, y, unit = _date(a[1]), _date(a[2]), str(a[0]).lower().rstrip("s")
        return (y.year - x.year) * 12 + y.month - x.month if unit == "month" else y.year - x.year if unit == "year" else (y - x).days
    return (_date(a[0]) - _date(a[1])).days      # Databricks: to, from


def _fmt(v, f):
    """The patterns people use to name a month or a day: yyyy-MM, YYYY-MM, %Y-%m."""
    if v is None:
        return None
    d, f = _date(v), str(f)
    if "%" not in f:
        for a, b in (("yyyy", "%Y"), ("YYYY", "%Y"), ("MMMM", "%B"), ("Mon", "%b"), ("MM", "%m"), ("dd", "%d"), ("DD", "%d")):
            f = f.replace(a, b)
    return d.strftime(f)


FUNCTIONS = {
    "date_trunc": (2, _trunc), "trunc": (2, _trunc), "year": (1, lambda v: _part("year", v)), "month": (1, lambda v: _part("month", v)), "day": (1, lambda v: _part("day", v)),
    "quarter": (1, lambda v: _part("quarter", v)), "extract_part": (2, _part), "date_part": (2, _part), "date_sub": (2, lambda v, n: _moved(v, n, -1)), "date_add": (2, lambda v, n: _moved(v, n, 1)),
    "dateadd": (3, lambda u, n, v: _shift(v, n, u)), "add_months": (2, lambda v, n: _shift(v, n, "month")), "datediff": (-1, _datediff), "date_diff": (-1, _datediff),
    "to_date": (-1, lambda *a: str(a[0])[:10] if a[0] else None), "date_format": (2, _fmt), "to_char": (2, _fmt), "to_varchar": (-1, lambda *a: _fmt(*a) if len(a) == 2 else (None if a[0] is None else str(a[0]))),
    "format_date": (2, lambda f, v: _fmt(v, f)), "nvl": (2, lambda a, b: b if a is None else a), "concat": (-1, lambda *a: None if None in a else "".join(str(x) for x in a)),
    "safe_divide": (2, lambda a, b: None if not b or a is None else a / float(b)), "try_divide": (2, lambda a, b: None if not b or a is None else a / float(b)),
    "div0": (2, lambda a, b: None if a is None or b is None else 0 if b == 0 else a / float(b)), "regexp": (2, lambda p, v: v is not None and re.search(p, str(v)) is not None),
}


# -- asking ---------------------------------------------------------------------------------

def ask(system, sql, params=(), may=None, limit=MAX_ROWS):
    """(columns, rows, more) for one SELECT. `may(object)` is asked about every table it reads."""
    db = sqlite3.connect("file:%s?mode=ro" % ready(system), uri=True)
    db.create_function("current_date_", 0, lambda: data.TODAY.isoformat())
    for name, (n, fn) in FUNCTIONS.items():
        db.create_function(name, n, fn)
    names = {table(o).lower(): o for o in SYSTEMS[system]["objects"]}
    denied, until = [], time.time() + QUERY_SECONDS

    def guard(action, a, b, _db, _src):
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, getattr(sqlite3, "SQLITE_RECURSIVE", 33)):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            obj = names.get(str(a).lower())
            if obj is None:
                # A view's or a subquery's own columns; the tables under it are asked about themselves.
                return sqlite3.SQLITE_OK if str(a).lower() not in ("_meta", "sqlite_master", "sqlite_schema", "sqlite_temp_master") else sqlite3.SQLITE_DENY
            if may is None or may(obj):
                return sqlite3.SQLITE_OK
            denied.append(obj)
        return sqlite3.SQLITE_DENY

    db.set_authorizer(guard)
    db.set_progress_handler(lambda: 1 if time.time() > until else 0, 20000)
    try:
        cur = db.execute(sql, params)
        rows = cur.fetchmany(limit + 1)
        return [c[0] for c in cur.description or []], [list(r) for r in rows[:limit]], len(rows) > limit
    except (sqlite3.Error, sqlite3.Warning) as exc:
        if denied:
            raise Refused("forbidden", "No permission to read %s." % denied[0], object=denied[0])
        text = str(exc)
        if "interrupted" in text:
            raise Refused("bad", "The query ran longer than %d seconds and was stopped." % QUERY_SECONDS)
        if "prohibited" in text or "not authorized" in text:
            raise Refused("bad", "That statement is not allowed here. Only a SELECT is.")
        raise Refused("bad", text)
    finally:
        db.close()


# -- SQL as each warehouse writes it ---------------------------------------------------------

_AFTER = {"where", "group", "order", "limit", "on", "join", "inner", "left", "right", "full", "cross", "union", "having", "using", "qualify", "intersect", "except", "natural", "outer", "window", "offset"}


def _outside_strings(sql, fn):
    """Apply fn to the SQL between string literals, leaving the literals as they are."""
    held = []

    def keep(m):
        held.append(m.group(0))
        return "\x00%d\x00" % (len(held) - 1)
    out = fn(re.sub(r"'(?:[^']|'')*'", keep, sql))
    return re.sub("\x00(\\d+)\x00", lambda m: held[int(m.group(1))], out)


def warehouse_sql(system, sql, schema=None):
    """A statement in the vendor's dialect as SQLite reads it. What it cannot say is refused by name."""
    spec = SYSTEMS[system]
    sql = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S).strip().rstrip(";").strip()
    if not sql:
        raise Refused("bad", "The statement is empty.")
    catalog = spec.get("catalog", "")
    sql = re.sub(r"(?i)\binterval\s+'(\d+)\s*'\s*(day|week|month|quarter|year)", r"interval \1 \2", sql)
    sql = re.sub(r"(?i)\binterval\s+'(\d+)\s+(day|week|month|quarter|year)s?'", r"interval \1 \2", sql)

    def change(s):
        if ";" in s:
            raise Refused("bad", "One statement at a time.")
        if not re.match(r"(?i)\s*(select|with)\b|\s*\(", s):
            raise Refused("bad", "This simulated %s answers SELECT statements only." % spec["name"])
        s = re.sub(r"`([^`]+)`", r"\1", s)
        s = re.sub(r'"([A-Za-z_][\w$]*)"', r"\1", s)
        if catalog:
            s = re.sub(r"(?i)(?<![\w.])%s\s*\.\s*(?=\w+\s*\.)" % re.escape(catalog), "", s)
        if system == "netsuite":
            s = re.sub(r"(?i)\btransaction\b", '"transaction"', s)      # a keyword here, a table there
        else:
            for obj in spec["objects"]:
                sch, name = obj.split(".")
                # A bare name only right after FROM or JOIN: after a comma it may as well be a column.
                for pattern, before in [(r"%s\s*\.\s*%s" % (sch, name), r"|,\s*")] + ([(name, "")] if schema and schema.lower() == sch.lower() else []):
                    def one(m, obj=obj, name=name):
                        following = (m.group(3) or "").lower()
                        alias = "" if following and following not in _AFTER else " AS " + name
                        return "%s%s%s%s" % (m.group(1), table(obj), alias, m.group(2) or "")
                    s = re.sub(r"(?i)(\b(?:from|join)\s+%s)%s\b(?!\s*[.(])((?:\s+(?:as\s+)?(\w+))?)" % (before, pattern), one, s)
        s = re.sub(r"(?i)\binterval\s+(\d+)\s+(day|week|month|quarter|year)s?\b", r"'\1 \2'", s)
        s = re.sub(r"(?i)\b(current_date|current_timestamp|getdate|curdate|sysdate)\b(\s*\(\s*\))?", "current_date_()", s)
        s = re.sub(r"(?i)(current_date_\(\)|\b[\w.]+)\s*([-+])\s*('\d+ \w+')", lambda m: "%s(%s, %s)" % ("date_sub" if m.group(2) == "-" else "date_add", m.group(1), m.group(3)), s)
        s = re.sub(r"(?i)\bextract\s*\(\s*(\w+)\s+from\s+", r"extract_part('\1', ", s)
        s = re.sub(r"(?i)\b(date_trunc|datediff|date_diff|timestamp_trunc)\s*\(\s*(day|week|month|quarter|year)s?\s*,", r"\1('\2',", s)
        s = re.sub(r"(?i)\bdateadd\s*\(\s*(\w+)\s*,", r"dateadd('\1',", s)
        s = re.sub(r"(?i),\s*(day|week|month|quarter|year)\s*\)", r", '\1')", s)
        s = re.sub(r"(?i)\bdate\s+(?=\x00)", "", s)
        s = re.sub(r"::\s*\w+(\s*\(\s*\d+(\s*,\s*\d+)?\s*\))?", "", s)
        s = re.sub(r"(?i)\bas\s+(string|varchar|date|timestamp)\s*\)", "AS TEXT)", s)
        s = re.sub(r"(?i)\bas\s+(decimal|numeric|number|float64|double|float)\s*(\(\s*\d+(\s*,\s*\d+)?\s*\))?\s*\)", "AS REAL)", s)
        s = re.sub(r"(?i)\bilike\b", "LIKE", s)
        return s
    return _outside_strings(sql, change)


def warehouse(system, sql, may, schema=None, limit=MAX_ROWS):
    """Run a warehouse statement, SHOW and DESCRIBE included."""
    text = sql.strip().rstrip(";").strip()
    objects = SYSTEMS[system]["objects"]
    m = re.match(r"(?i)show\s+(tables|schemas|databases|catalogs)\b(?:.*?\b(?:in|from)\s+(?:schema\s+)?([\w.`\"-]+))?", text)
    if m:
        seen = [o for o in objects if may(o)]
        if m.group(1).lower() in ("databases", "catalogs"):
            return ["name"], [[SYSTEMS[system]["catalog"]]], False
        if m.group(1).lower() == "schemas":
            return ["name"], [[s] for s in dict.fromkeys(o.split(".")[0] for o in seen)], False
        want = (m.group(2) or schema or "").strip('`"').split(".")[-1].lower()
        return ["schema", "name"], [o.split(".") for o in seen if not want or o.split(".")[0].lower() == want], False
    m = re.match(r"(?i)(?:describe|desc)\s+(?:table\s+)?([\w.`\"-]+)", text)
    if m:
        name = m.group(1).replace("`", "").replace('"', "").lower()
        obj = next((o for o in objects if name.endswith(o.lower()) or (schema and (schema + "." + name).lower() == o.lower())), None)
        if not obj:
            raise Refused("bad", "no such table: %s" % m.group(1))
        if not may(obj):
            raise Refused("forbidden", "No permission to read %s." % obj, object=obj)
        return ["col_name", "data_type"], [[n, {"TEXT": "string", "REAL": "double", "INTEGER": "bigint"}[t]] for n, t in columns(system, obj)], False
    return ask(system, warehouse_sql(system, sql, schema), (), may, limit)


# -- one kind of record -----------------------------------------------------------------------

def select(system, obj, where="", params=(), order="", limit=50, offset=0):
    """(rows, total) of one object's records."""
    base = 'from "%s"%s' % (table(obj), " where " + where if where else "")
    total = ask(system, "select count(*) " + base, params)[1][0][0]
    cols, rows, _ = ask(system, "select * %s%s limit %d offset %d" % (base, " order by " + order if order else "", limit, offset), params, limit=max(limit, 1))
    return [shape(dict(zip(cols, r))) for r in rows], total


def find(system, obj, value, by=None):
    spec = SYSTEMS[system]["objects"][obj]
    for field in ([by] if by else [spec["key"]] + ([spec["shown"]] if spec["shown"] else [])):
        rows, _ = select(system, obj, 'cast("%s" as text) = ?' % field, (str(value),), limit=1)
        if rows:
            return rows[0]
    return None


def _checked(system, obj, fields, new):
    spec, cols = SYSTEMS[system]["objects"][obj], dict(columns(system, obj))
    if not isinstance(fields, dict) or not fields:
        raise Refused("bad", "The record is an object with at least one field.")
    unknown = [k for k in fields if k not in cols]
    if unknown:
        raise Refused("bad", "No such field on %s: %s" % (obj, ", ".join(unknown[:3])), field=unknown[0])
    if not new and spec["key"] in fields:
        raise Refused("bad", "%s cannot be changed." % spec["key"], field=spec["key"])
    missing = [f for f in spec["required"] if new and fields.get(f) in (None, "")]
    if missing:
        raise Refused("bad", "Required fields are missing: %s" % ", ".join(missing), field=missing[0], missing=missing)
    out = {}
    for k, v in fields.items():
        if isinstance(v, (dict, list)):
            raise Refused("bad", "%s is a single value." % k, field=k)
        if isinstance(v, bool):
            v = int(v)
        if cols[k] in ("REAL", "INTEGER") and v is not None:
            try:
                v = float(v) if cols[k] == "REAL" else int(v)
            except (TypeError, ValueError):
                raise Refused("bad", "%s is a number." % k, field=k)
        elif v is not None:
            v = str(v)
        out[k] = v
    return out


def _next(system, obj, field):
    """The number after the highest one in use, written the way the others are."""
    top = ask(system, 'select "%s" from "%s" order by length("%s") desc, "%s" desc limit 1' % (field, table(obj), field, field))[1]
    if not top or top[0][0] is None:
        return 1
    if isinstance(top[0][0], int):
        return top[0][0] + 1
    m = re.match(r"^(.*?)(\d+)$", top[0][0])
    return "%s%0*d" % (m.group(1), len(m.group(2)), int(m.group(2)) + 1) if m else uuid.uuid4().hex


def _partner(fields):
    """A company goes by both names in SAP, whichever of them it was created with."""
    if not isinstance(fields, dict):
        return fields
    name = fields.get("BusinessPartnerName") or fields.get("OrganizationBPName1")
    return dict(fields, BusinessPartnerName=name, OrganizationBPName1=name) if name else fields


def create(system, obj, fields):
    spec = SYSTEMS[system]["objects"][obj]
    if obj == "A_BusinessPartner":
        fields = _partner(fields)
    with _LOCK:
        row = _checked(system, obj, fields, True)
        key, today = spec["key"], data.TODAY.isoformat()
        if not row.get(key):
            if system == "salesforce":
                last = ask(system, 'select max("Id") from "%s"' % table(obj))[1][0][0]
                row[key] = "%s%010dAAA" % (last[:5], int(last[5:15]) + 1)
            elif key == "sys_id":
                row[key] = uuid.uuid4().hex
            elif system == "businesscentral":
                row[key] = str(uuid.uuid4())
            else:
                row[key] = _next(system, obj, key)
        elif find(system, obj, row[key], key):
            raise Refused("bad", "A record with %s %s already exists." % (key, row[key]), field=key, duplicate=True)
        if obj == "A_BusinessPartner":       # its role says what it is, and gives it that number as well
            as_what = {"FLVN": "Supplier", "FLCU": "Customer"}.get(str(row.get("BusinessPartnerRole") or "")[:4])
            row.update({"Supplier": "", "Customer": ""}, **({as_what: row[key]} if as_what else {}))
        cols = [c for c, _ in columns(system, obj)]
        if spec["shown"] in ("number", "claimNumber", "Name") and spec["shown"] in cols and not row.get(spec["shown"]):
            row[spec["shown"]] = _next(system, obj, spec["shown"])
        started = {"opened_at": today + " 09:00:00", "created_at": today, "SalesOrderDate": today, "PurchaseOrderDate": today, "DocumentDate": today, "trandate": today, "invoiceDate": today,
                   "CreatedDate": today + "T09:00:00.000+0000", "createdDate": today, "reportedDate": today, "CreatedOn": today, "Currency": data.CURRENCY, "TransactionCurrency": data.CURRENCY, "DocumentCurrency": data.CURRENCY, "currency": data.CURRENCY, "currencyCode": data.CURRENCY,
                   "active": "true", "OverallSDProcessStatus": "A", "PurchasingProcessingStatus": "03", "PaymentStatus": "open", "PostingStatus": "parked", "IsClosed": 0, "IsWon": 0}
        first = {"incident": ("state", "1"), "change_request": ("state", "-5"), "sc_req_item": ("state", "1"), "requisitions": ("status", "draft"), "invoices": ("status", "pending_approval"), "suppliers": ("status", "active"),
                 "timeOffEntries": ("status", "Submitted"), "vendorbill": ("status", "Pending Approval"), "invoice": ("status", "Open"), "salesInvoices": ("status", "Draft"), "Case": ("Status", "New"),
                 "claims": ("state", "draft"), "reserves": ("status", "submitted"), "Customer_Letter__c": ("Status__c", "Draft"),
                 "Bank_Letter__c": ("Status__c", "Draft"), "Loan_Contract__c": ("Status__c", "Draft"), "u_suspicion_report": ("u_state", "draft"), "deposits": ("accountState", "PENDING_APPROVAL"), "loans": ("accountState", "PENDING_APPROVAL")}.get(obj)
        if system == "mambu":                # its own times and keys, and an account starts with nothing on it
            now = today + "T09:00:00+01:00"
            started = {"encodedKey": uuid.uuid4().hex, "creationDate": now, "lastModifiedDate": now, "currencyCode": data.CURRENCY, "accountType": "CURRENT_ACCOUNT", "daysInArrears": 0, "daysLate": 0,
                       "balances.availableBalance": 0.0, "balances.blockedBalance": 0.0, "balances.totalBalance": 0.0, "balances.principalBalance": 0.0, "balances.principalDue": 0.0}
        elif system in ("form3", "complyadvantage"):
            started = {"created_on": today + "T09:00:00.000Z", "version": 0, "created_at": today + " 09:00:00", "updated_at": today + " 09:00:00"}
        for c in cols:
            if c not in row and c in started:
                row[c] = started[c]
        if first and not row.get(first[0]):
            row[first[0]] = first[1]
        _ruled(system, obj, "create", row)
        _write(system, 'insert into "%s" (%s) values (%s)' % (table(obj), ",".join('"%s"' % c for c in row), ",".join("?" * len(row))), list(row.values()))
        made = find(system, obj, row[key], key)
        _changed(system, obj, "create", None, made)
        return made


def update(system, obj, value, fields):
    with _LOCK:
        have = find(system, obj, value)
        if not have:
            return None
        row, key = _checked(system, obj, fields, False), SYSTEMS[system]["objects"][obj]["key"]
        _ruled(system, obj, "update", dict(have, **row), row)
        _write(system, 'update "%s" set %s where "%s" = ?' % (table(obj), ", ".join('"%s" = ?' % c for c in row), key), list(row.values()) + [have[key]])
        now = find(system, obj, have[key], key)
        _changed(system, obj, "update", have, now)
        return now


def delete(system, obj, value):
    with _LOCK:
        have = find(system, obj, value)
        if have:
            key = SYSTEMS[system]["objects"][obj]["key"]
            _ruled(system, obj, "delete", have)
            _write(system, 'delete from "%s" where "%s" = ?' % (table(obj), key), [have[key]])
            _changed(system, obj, "delete", have, None)
        return have


def _write(system, sql, params):
    db = sqlite3.connect(ready(system), timeout=10)
    try:
        with db:
            db.execute(sql, params)
    finally:
        db.close()


# -- accounts: who may ask, and for what --------------------------------------------------------

AREA = "systemaccounts"


def _hash(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def account_view(a):
    out = {k: a.get(k) for k in ("id", "system", "name", "clientId", "scopes", "active", "created")}
    out["kind"] = a.get("kind") or "client"
    out["email"] = a.get("email")
    return out


def is_person(a):
    return (a or {}).get("kind") == "person"


def accounts(system=None):
    return [a for _, a, _ in store().docs(AREA) if system is None or a["system"] == system]


def check_scopes(system, names):
    out, wrong = [], []
    for n in names or []:
        s = scope_named(system, n)
        (out if s else wrong).append(s or str(n))
    if wrong:
        raise Refused("bad", "%s has no permission called %s. It has: %s" % (SYSTEMS[system]["name"], ", ".join(wrong), ", ".join(scopes_of(system))))
    return list(dict.fromkeys(out))


def new_account(system, name, scopes, kind="client", email=None, password=None):
    """(account, secret). The secret is kept as a hash and shown this once.

    A person is someone at the company with rights of their own, who signs in on the system's
    own page from a browser. A client is an application's own account, for its server. A person
    has an email and a password and no client id; a client has a client id and a secret."""
    if system not in SYSTEMS:
        raise Refused("missing", "There is no system called %s." % system)
    if kind == "person" and not SYSTEMS[system]["authorize"]:
        raise Refused("bad", "People do not sign in to %s by themselves here. Make an account for an application." % SYSTEMS[system]["name"])
    kind = kind or "client"
    if kind not in ("client", "person"):
        raise Refused("bad", "kind is client or person.")
    name = str(name or "").strip()
    if not name or len(name) > 80:
        raise Refused("bad", "Give the account a name of up to 80 characters.")
    if kind == "person":
        email = str(email or "").strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise Refused("bad", "A person needs an email address to sign in with.")
        if any(a.get("email") == email for a in accounts(system)):
            raise Refused("bad", "%s already has a person signing in as %s." % (SYSTEMS[system]["name"], email))
        secret = str(password) if password else "pw_" + secrets.token_urlsafe(12)
        if len(secret) < 8:
            raise Refused("bad", "A password is 8 characters or more.")
        account = {"id": core.new_id("acc-"), "system": system, "name": name, "kind": "person", "email": email, "clientId": None, "hash": _hash(secret),
                   "scopes": check_scopes(system, scopes), "active": True, "created": core.now()}
    else:
        secret = "sim_" + secrets.token_urlsafe(30)
        account = {"id": core.new_id("acc-"), "system": system, "name": name, "clientId": "%s-%s" % (system, secrets.token_hex(6)), "hash": _hash(secret),
                   "scopes": check_scopes(system, scopes), "active": True, "created": core.now()}
    store().put(AREA, account["id"], account)
    return account, secret


def change_account(account_id, body):
    """(account, new secret or None)"""
    with _LOCK:
        a, secret = store().get(AREA, account_id), None
        if not a:
            raise Refused("missing", "There is no account %s." % account_id)
        if "scopes" in body:
            a["scopes"] = check_scopes(a["system"], body["scopes"])
        if "active" in body:
            a["active"] = bool(body["active"])
        if body.get("name"):
            a["name"] = str(body["name"])[:80]
        if body.get("newSecret"):
            secret = ("pw_" + secrets.token_urlsafe(12)) if is_person(a) else "sim_" + secrets.token_urlsafe(30)
            a["hash"] = _hash(secret)
        if secret or not a["active"]:
            for t in [t for t, (who, _) in _TOKENS.items() if who == account_id]:
                _TOKENS.pop(t, None)
        store().put(AREA, account_id, a)
        return a, secret


def drop_account(account_id):
    for t in [t for t, (who, _) in _TOKENS.items() if who == account_id]:
        _TOKENS.pop(t, None)
    return store().drop(AREA, account_id)


def by_secret(system, secret, client_id=None):
    """A client account by its secret. A person's password is never a client secret: a person
    signs in on the system's own page, and only there."""
    if not secret:
        return None
    digest = _hash(secret)
    return next((a for a in accounts(system) if not is_person(a) and secrets.compare_digest(a["hash"], digest) and (client_id is None or a["clientId"] == client_id)), None)


def by_person(system, email, password):
    email, digest = str(email or "").strip().lower(), _hash(str(password or ""))
    return next((a for a in accounts(system) if is_person(a) and a.get("email") == email and secrets.compare_digest(a["hash"], digest)), None) if email and password else None


# -- sign-in apps: public clients a browser signs a person in through ------------------------------
#
# An application that runs in the person's browser cannot keep a secret, so it is registered
# with the addresses it may send the person back to and the origins its pages are served from.
# The second list is what the system's CORS answers are made from: a page on any other origin
# is not let through by the browser.

APPS = "systemapps"


def _urls(values, what, origin=False):
    out = []
    for v in values or []:
        u = urllib.parse.urlsplit(str(v).strip())
        if u.scheme not in ("http", "https") or not u.netloc or u.fragment or (origin and (u.path not in ("", "/") or u.query)):
            raise Refused("bad", "%s %s is not %s." % (what, v, "an origin such as https://app.example.com" if origin else "an absolute http or https address"))
        out.append("%s://%s" % (u.scheme, u.netloc.lower()) if origin else str(v).strip())
    return list(dict.fromkeys(out))


def app_view(a):
    return {k: a.get(k) for k in ("id", "system", "name", "clientId", "redirectUris", "origins", "created")}


def apps(system=None):
    return [a for _, a, _ in store().docs(APPS) if system is None or a["system"] == system]


def new_app(system, name, redirect_uris, origins):
    if system not in SYSTEMS:
        raise Refused("missing", "There is no system called %s." % system)
    if not SYSTEMS[system]["authorize"]:
        raise Refused("bad", "%s has no sign-in page for a person here." % SYSTEMS[system]["name"])
    name = str(name or "").strip()
    if not name or len(name) > 80:
        raise Refused("bad", "Give the sign-in app a name of up to 80 characters.")
    uris = _urls(redirect_uris, "The address")
    if not uris:
        raise Refused("bad", "Give at least one address the person is sent back to (redirectUris).")
    app = {"id": core.new_id("app-"), "system": system, "name": name, "clientId": "%s-app-%s" % (system, secrets.token_hex(6)),
           "redirectUris": uris, "origins": _urls(origins, "The origin", True), "created": core.now()}
    store().put(APPS, app["id"], app)
    return app


def change_app(app_id, body):
    with _LOCK:
        a = store().get(APPS, app_id)
        if not a:
            raise Refused("missing", "There is no sign-in app %s." % app_id)
        if body.get("name"):
            a["name"] = str(body["name"]).strip()[:80]
        if "redirectUris" in body:
            a["redirectUris"] = _urls(body["redirectUris"], "The address") or a["redirectUris"]
        if "origins" in body:
            a["origins"] = _urls(body["origins"], "The origin", True)
        store().put(APPS, app_id, a)
        return a


def drop_app(app_id):
    return store().drop(APPS, app_id)


def app_by_client(system, client_id):
    return next((a for a in apps(system) if a["clientId"] == client_id), None) if client_id else None


def origin_allowed(system, origin):
    o = str(origin or "").strip().lower().rstrip("/")
    return bool(o) and any(o in a.get("origins", []) for a in apps(system))


def issue_code(account, app, redirect_uri, challenge):
    code = "simcode_" + secrets.token_urlsafe(24)
    with _LOCK:
        for c in [c for c, v in _CODES.items() if v["until"] < time.time()]:
            _CODES.pop(c, None)
        _CODES[code] = {"account": account["id"], "app": app["id"], "redirect": redirect_uri, "challenge": challenge, "until": time.time() + CODE_SECONDS}
    return code


def take_code(system, code, client_id, redirect_uri, verifier):
    """The person a code was given for. A code is good once, for the app and the address it was
    asked with, and only with the verifier whose hash the page sent when it asked."""
    with _LOCK:
        held = _CODES.pop(str(code or ""), None)
    app = app_by_client(system, client_id)
    if not held or held["until"] < time.time() or not app or held["app"] != app["id"] or held["redirect"] != redirect_uri:
        raise Refused("bad", "invalid_grant", description="The code is not valid, was used already, or was not given to this app and address.")
    if not verifier:
        raise Refused("bad", "invalid_grant", description="code_verifier is missing: this app was signed in with PKCE.")
    if not secrets.compare_digest(pkce_challenge(verifier), held["challenge"]):
        raise Refused("bad", "invalid_grant", description="code_verifier does not match the code_challenge.")
    a = store().get(AREA, held["account"])
    if not a or not a["active"]:
        raise Refused("unauthenticated", "invalid_grant", description="This person is switched off.")
    return a


def pkce_challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(str(verifier).encode()).digest()).decode().rstrip("=")


def issue(account):
    token = "simtok_" + secrets.token_urlsafe(32)
    with _LOCK:
        for t in [t for t, (_, until) in _TOKENS.items() if until < time.time()]:
            _TOKENS.pop(t, None)
        _TOKENS[token] = (account["id"], time.time() + TOKEN_SECONDS)
    return token


def by_token(system, token):
    who, until = _TOKENS.get(token, (None, 0))
    if not who:
        return None
    if until < time.time():
        raise Refused("unauthenticated", "The access token has expired.", expired=True)
    a = store().get(AREA, who)
    return a if a and a["system"] == system else None


def allowed(account, obj, action="Read"):
    return "%s.%s" % (SYSTEMS[account["system"]]["objects"][obj]["scope"], action) in account["scopes"]


def need(account, obj, action="Read"):
    if not allowed(account, obj, action):
        raise Refused("forbidden", "The account %s has no %s.%s permission." % (account["name"], SYSTEMS[account["system"]]["objects"][obj]["scope"], action), object=obj)


# -- faults ---------------------------------------------------------------------------------------

def fault(system):
    return store().get("systemfaults", system) or {"mode": "none"}


def set_fault(system, mode, times=None):
    if mode not in FAULTS:
        raise Refused("bad", "mode is one of %s." % ", ".join(FAULTS))
    if times is not None and (not isinstance(times, int) or isinstance(times, bool) or times < 1):
        raise Refused("bad", "times is a whole number of requests, 1 or more.")
    if mode == "none":
        store().drop("systemfaults", system)
    else:
        store().put("systemfaults", system, dict({"mode": mode}, **({"times": times} if times else {})))
    return fault(system)


def meet_fault(system):
    """Do to this request what the system's fault says."""
    with _LOCK:
        # A fault the run brought wins over the system's own, "none" included.
        f = dict(IN.fault) if IN.fault else fault(system)
        if f["mode"] == "none":
            return
        if IN.fault and f.get("times"):
            IN.fault.update({"times": f["times"] - 1} if f["times"] > 1 else {"mode": "none"})
        elif f.get("times"):
            set_fault(system, f["mode"], f["times"] - 1) if f["times"] > 1 else set_fault(system, "none")
    if f["mode"] == "slow":
        time.sleep(float(os.environ.get("LLMSIM_SLOW_SECONDS") or 8))
    elif f["mode"] == "rate_limit":
        raise Refused("rate", "Too many requests. Try again in 30 seconds.")
    elif f["mode"] == "expired":
        raise Refused("unauthenticated", "The access token has expired.", expired=True)
    else:
        raise Refused("down", "The service is temporarily unavailable.")


# -- what was asked ---------------------------------------------------------------------------------

_LOG = {}


def _activity():
    path = os.path.join(folder(), "activity.db")
    if path not in _LOG or not os.path.exists(path):
        db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        os.chmod(path, 0o600)
        db.execute("create table if not exists calls (id integer primary key autoincrement, at real, system text, account text, accountName text, via text, what text, object text, status integer, outcome text, detail text, ms integer)")
        _LOG[path] = db
    return _LOG[path]


def note(system, account, via, what, obj, status, outcome, detail="", ms=0):
    with _LOCK:
        db = _activity()
        cur = db.execute("insert into calls (at, system, account, accountName, via, what, object, status, outcome, detail, ms) values (?,?,?,?,?,?,?,?,?,?,?)",
                         (core.now(), system, (account or {}).get("id", ""), (account or {}).get("name", ""), via, str(core.redact(what))[:600], obj or "", status, outcome, str(core.redact(detail))[:400], ms))
        if cur.lastrowid % 200 == 0:
            db.execute("delete from calls where id <= ?", (cur.lastrowid - KEEP_ACTIVITY,))


def activity(system=None, account=None, outcome=None, since=0, limit=200):
    sql, args = "select id, at, system, account, accountName, via, what, object, status, outcome, detail, ms from calls where id > ?", [since]
    for field, value in (("system", system), ("account", account), ("outcome", outcome)):
        if value:
            sql += " and %s = ?" % field
            args.append(value)
    with _LOCK:
        cur = _activity().execute(sql + " order by id desc limit ?", args + [max(1, min(limit, 1000))])
        return [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]


def counts():
    with _LOCK:
        return {r[0]: {"calls": r[1], "refused": r[2], "last": r[3]} for r in
                _activity().execute("select system, count(*), sum(outcome = 'refused'), max(at) from calls group by system")}


def clear_activity():
    with _LOCK:
        return _activity().execute("delete from calls").rowcount


def dumps(v):
    return json.dumps(v, default=str)
