"""The query languages that are not SQL: SOQL, OData filters and ServiceNow's encoded queries.

Each becomes a WHERE for the one object it asks about, with its values as parameters.
"""

import datetime as dt
import re

from . import data
from .catalogue import SYSTEMS, table
from .engine import Refused, _months, columns

# -- OData -------------------------------------------------------------------------------------

_TOKEN = re.compile(r"""\s*(?:(?P<str>'(?:[^']|'')*')|(?P<date>datetime(?:offset)?'[^']*')|(?P<day>\d{4}-\d\d-\d\d(?:T[\d:.]+Z?)?)|(?P<num>-?\d+(?:\.\d+)?)[mMdDlL]?(?![\w-])
                         |(?P<word>[A-Za-z_][\w/]*)|(?P<p>[(),]))""", re.X)


def odata(system, obj, text):
    """$filter as (where, params)."""
    cols = {c.lower(): c for c, _ in columns(system, obj)}
    tokens, at = [], 0
    text = text.strip()
    while at < len(text):
        # datetime'…' starts as a word would, so it is tried first.
        m = re.compile(r"\s*(?P<date>datetime(?:offset)?'[^']*')").match(text, at) or _TOKEN.match(text, at)
        if not m:
            raise Refused("bad", "Invalid $filter near '%s'." % text[at:at + 20])
        kind = m.lastgroup
        tokens.append((kind, m.group(kind)))
        at = m.end()
    params, pos = [], [0]

    def peek():
        return tokens[pos[0]] if pos[0] < len(tokens) else (None, "")

    def take(want=None):
        t = peek()
        if t[0] is None or (want and t[1].lower() != want):
            raise Refused("bad", "Invalid $filter: expected %s near '%s'." % (want or "a value", t[1]))
        pos[0] += 1
        return t

    def column(name):
        if name.lower() not in cols:
            raise Refused("bad", "Property %s not found in type %s." % (name, obj), field=name)
        return '"%s"' % cols[name.lower()]

    def value():
        kind, v = take()
        if kind == "str":
            return v[1:-1].replace("''", "'")
        if kind == "date":
            return v.split("'")[1][:10]
        if kind == "day":
            return v[:10]
        if kind == "num":
            return float(v) if "." in v else int(v)
        if kind == "word" and v.lower() in ("true", "false"):
            return int(v.lower() == "true")
        if kind == "word" and v.lower() == "null":
            return None
        raise Refused("bad", "Invalid $filter: '%s' is not a value." % v)

    def call(fn):
        take("(")
        if fn == "substringof":
            v = value()
            take(",")
            c = column(take()[1])
        else:
            c = column(take()[1])
            take(",")
            v = value()
        take(")")
        if peek()[1].lower() == "eq":            # v2 writes substringof('x', Name) eq true
            take()
            value()
        params.append({"startswith": "%s%%", "endswith": "%%%s"}.get(fn, "%%%s%%") % v)
        return "%s like ?" % c

    def term():
        kind, v = take()
        if v == "(":
            inner = either()
            take(")")
            return "(%s)" % inner
        low = v.lower()
        if low == "not":
            return "not (%s)" % term()
        if low in ("startswith", "endswith", "contains", "substringof"):
            return call(low)
        if kind != "word":
            raise Refused("bad", "Invalid $filter near '%s'." % v)
        c, op = column(v), take()[1].lower()
        sql = {"eq": "=", "ne": "!=", "gt": ">", "ge": ">=", "lt": "<", "le": "<="}.get(op)
        if not sql:
            raise Refused("bad", "Invalid $filter: '%s' is not an operator." % op)
        right = value()
        if right is None:
            return "(%s is null or %s = '')" % (c, c) if sql == "=" else "(%s is not null and %s != '')" % (c, c)
        params.append(right)
        return "%s %s ?" % (c, sql)

    def both():
        out = term()
        while peek()[1].lower() == "and":
            take()
            out += " and " + term()
        return out

    def either():
        out = both()
        while peek()[1].lower() == "or":
            take()
            out = "(%s or %s)" % (out, both())
        return out

    where = either()
    if pos[0] != len(tokens):
        raise Refused("bad", "Invalid $filter near '%s'." % peek()[1])
    return where, params


def ordering(system, obj, text):
    """`Field desc, Other` as an ORDER BY."""
    cols, out = {c.lower(): c for c, _ in columns(system, obj)}, []
    for part in [p.split() for p in text.split(",") if p.strip()]:
        if part[0].lower() not in cols:
            raise Refused("bad", "Property %s not found in type %s." % (part[0], obj), field=part[0])
        out.append('"%s" %s' % (cols[part[0].lower()], "desc" if len(part) > 1 and part[1].lower() == "desc" else "asc"))
    return ", ".join(out)


# -- ServiceNow ------------------------------------------------------------------------------------

_OPS = [("ISNOTEMPTY", "present"), ("ISEMPTY", "empty"), ("STARTSWITH", "starts"), ("ENDSWITH", "ends"), ("NOT LIKE", "unlike"), ("LIKE", "like"), ("CONTAINS", "like"), ("NOT IN", "notin"), ("IN", "in"),
        (">=", ">="), ("<=", "<="), ("!=", "!="), ("=", "="), (">", ">"), ("<", "<")]


def encoded(system, obj, text):
    """sysparm_query as (where, params, order). A field that does not exist is ignored, as ServiceNow ignores it."""
    cols, params, order, groups = {c for c, _ in columns(system, obj)}, [], [], [[]]
    for raw in text.split("^"):
        if not raw or raw == "EQ":
            continue
        m = re.match(r"ORDERBY(DESC)?(\w+)$", raw)
        if m:
            if m.group(2) in cols:
                order.append('"%s" %s' % (m.group(2), "desc" if m.group(1) else "asc"))
            continue
        alternative = raw.startswith("OR") and re.match(r"OR(\w+)", raw) and raw[2:3].islower()
        new_group = raw.startswith("NQ")
        part = raw[2:] if alternative or new_group else raw
        m = re.match(r"([a-z_][a-z0-9_.]*)", part)
        field = m.group(1) if m else ""
        rest = part[len(field):]
        op = next(((sign, name) for sign, name in _OPS if rest.upper().startswith(sign)), None)
        if not op:
            raise Refused("bad", "Invalid query near '%s'." % raw)
        if field not in cols:
            continue
        v = rest[len(op[0]):]
        c, name = '"%s"' % field, op[1]
        if v.startswith("javascript:"):
            days = re.search(r"daysAgo(?:Start)?\((\d+)\)", v)
            v = (data.TODAY - dt.timedelta(days=int(days.group(1)) if days else 0)).isoformat()
        if name in ("present", "empty"):
            sql = "(%s is %s null %s %s %s '')" % (c, "not" if name == "present" else "", "and" if name == "present" else "or", c, "!=" if name == "present" else "=")
        elif name in ("in", "notin"):
            values = v.split(",")
            params += values
            sql = "%s %sin (%s)" % (c, "not " if name == "notin" else "", ",".join("?" * len(values)))
        else:
            params.append({"like": "%%%s%%", "unlike": "%%%s%%", "starts": "%s%%", "ends": "%%%s"}.get(name, "%s") % v)
            sql = "%s %s ?" % (c, {"like": "like", "unlike": "not like", "starts": "like", "ends": "like"}.get(name, name))
        if alternative and groups[-1]:
            groups[-1][-1] = "(%s or %s)" % (groups[-1][-1], sql)
        elif new_group:
            groups.append([sql])
        else:
            groups[-1].append(sql)
    where = " or ".join("(%s)" % " and ".join(g) for g in groups if g)
    return where, params, ", ".join(order)


# -- SOQL ---------------------------------------------------------------------------------------------

PARENTS = {"Account": ("AccountId", "Account"), "Owner": ("OwnerId", "User")}


def _range(name, n):
    """(first day, last day) of a SOQL date literal."""
    t, day = data.TODAY, dt.timedelta(days=1)

    def span(first, months):
        return first, _months(first, months) - day
    month, quarter, year = t.replace(day=1), t.replace(month=(t.month - 1) // 3 * 3 + 1, day=1), t.replace(month=1, day=1)
    week = t - dt.timedelta(days=(t.weekday() + 1) % 7)
    if name in ("TODAY", "YESTERDAY", "TOMORROW"):
        d = t + dt.timedelta(days={"TODAY": 0, "YESTERDAY": -1, "TOMORROW": 1}[name])
        return d, d
    when, unit = name.split("_", 1)
    if unit == "WEEK":
        first = week + dt.timedelta(days=7 * {"THIS": 0, "LAST": -1, "NEXT": 1}[when])
        return first, first + dt.timedelta(days=6)
    base, months = {"MONTH": (month, 1), "QUARTER": (quarter, 3), "YEAR": (year, 12), "FISCAL_QUARTER": (quarter, 3), "FISCAL_YEAR": (year, 12)}.get(unit, (None, 0))
    if base:
        return span(_months(base, months * {"THIS": 0, "LAST": -1, "NEXT": 1}[when]), months)
    if unit == "N_DAYS":
        return (t - dt.timedelta(days=n), t) if when == "LAST" else (t + day, t + dt.timedelta(days=n))
    if unit in ("N_MONTHS", "N_QUARTERS", "N_YEARS"):
        base, months = {"N_MONTHS": (month, 1), "N_QUARTERS": (quarter, 3), "N_YEARS": (year, 12)}[unit]
        return (_months(base, -months * n), base - day) if when == "LAST" else (_months(base, months), _months(base, months * (n + 1)) - day)
    raise Refused("bad", "Unknown date literal %s." % name)


_LITERAL = r"(TODAY|YESTERDAY|TOMORROW|(?:THIS|LAST|NEXT)_(?:FISCAL_QUARTER|FISCAL_YEAR|WEEK|MONTH|QUARTER|YEAR)|(?:LAST|NEXT)_N_(?:DAYS|MONTHS|QUARTERS|YEARS))(?::(\d+))?"


def soql(text):
    """{object, sql, fields, count}: fields are (name as written, parent, name in it) for a plain query, None for an aggregate's."""
    text = re.sub(r"\s+", " ", text.strip().rstrip(";")).strip()
    held = []

    def keep(m):
        held.append("'" + re.sub(r"\\(.)", r"\1", m.group(0)[1:-1]).replace("'", "''") + "'")
        return "\x00%d\x00" % (len(held) - 1)
    q = re.sub(r"'(?:[^'\\]|\\.)*'", keep, text)
    if "'" in q or '"' in q or ";" in q:
        raise Refused("bad", "unexpected token: %s" % ("'" if "'" in q else '"' if '"' in q else ";"), code="MALFORMED_QUERY")
    m = re.match(r"(?i)select (.+?) from (\w+)(?: (?:as )?(?!where\b|group\b|order\b|limit\b|offset\b|having\b|with\b)(\w+))?( .*)?$", q)
    if not m:
        raise Refused("bad", "unexpected token: the query is SELECT fields FROM Object.", code="MALFORMED_QUERY")
    picked, name, alias, tail = m.group(1), m.group(2), m.group(3), m.group(4) or ""
    objects = {o.lower(): o for o in SYSTEMS["salesforce"]["objects"]}
    if name.lower() not in objects:
        raise Refused("bad", "sObject type '%s' is not supported." % name, code="INVALID_TYPE")
    obj = objects[name.lower()]
    tail = re.sub(r"(?i) with security_enforced| for (view|reference|update)$", "", tail)
    cols = {o: {c.lower(): c for c, _ in columns("salesforce", o)} for o in objects.values()}
    reads = {obj}

    def field(written):
        """(sql, parent, field)"""
        parts = [p for p in written.split(".")]
        if alias and parts[0].lower() == alias.lower() or len(parts) > 1 and parts[0].lower() == obj.lower() and obj.lower() not in ("case",) and parts[0] not in PARENTS:
            parts = parts[1:]
        if len(parts) == 1:
            c = cols[obj].get(parts[0].lower())
            if not c:
                raise Refused("bad", "No such column '%s' on entity '%s'." % (parts[0], obj), code="INVALID_FIELD")
            return 't."%s"' % c, None, c
        parent = next((p for p in PARENTS if p.lower() == parts[0].lower()), None)
        if len(parts) != 2 or not parent or PARENTS[parent][0].lower() not in cols[obj]:
            raise Refused("bad", "Didn't understand relationship '%s' in field path." % parts[0], code="INVALID_FIELD")
        key, target = PARENTS[parent]
        c = cols[target].get(parts[1].lower())
        if not c:
            raise Refused("bad", "No such column '%s' on entity '%s'." % (parts[1], target), code="INVALID_FIELD")
        reads.add(target)
        return '(select p."%s" from "%s" p where p."Id" = t."%s")' % (c, table(target), key), parent, c

    words = {"and", "or", "not", "in", "like", "null", "true", "false", "asc", "desc", "nulls", "first", "last", "where", "group", "by", "order", "having", "limit", "offset", "sum", "avg", "min", "max", "count",
             "count_distinct", "calendar_month", "calendar_year", "calendar_quarter", "rollup"}

    def expression(part, aliases=()):
        def ranged(m):
            c, op, (first, last) = field(m.group(1))[0], m.group(2), _range(m.group(3).upper(), int(m.group(4) or 0))
            c = "substr(%s, 1, 10)" % c
            return {"=": "(%s between '%s' and '%s')" % (c, first, last), "!=": "(%s not between '%s' and '%s')" % (c, first, last), ">": "(%s > '%s')" % (c, last), ">=": "(%s >= '%s')" % (c, first),
                    "<": "(%s < '%s')" % (c, first), "<=": "(%s <= '%s')" % (c, last)}[op]
        done = []

        def hold(sql):
            done.append(sql)
            return "\x01%d\x01" % (len(done) - 1)
        part = re.sub(r"(?i)([\w.]+)\s*(!=|>=|<=|=|>|<)\s*" + _LITERAL + r"(?![\w:])", lambda m: hold(ranged(m)), part)
        part = re.sub(r"(?i)([\w.]+)\s*(!=|=)\s*null\b", lambda m: hold("(%s is %snull)" % (field(m.group(1))[0], "not " if m.group(2) == "!=" else "")), part)
        part = re.sub(r"\b\d{4}-\d\d-\d\d(?:T[\d:.]+(?:Z|[+-][\d:]+)?)?", lambda m: hold("'%s'" % m.group(0)), part)
        part = re.sub(r"(?i)\bcount\(\)", lambda m: hold("count(*)"), part)

        def word(m):
            w = m.group(0)
            if w.lower() in words or w.lower() in aliases:
                return w
            return field(w)[0]
        part = re.sub(r"(?<![\x00\x01\w.])[A-Za-z_][\w.]*", word, part)
        part = re.sub(r"(?i)\bcount_distinct\s*\(", "count(distinct ", part)
        for a, b in (("calendar_year", "year"), ("calendar_month", "month"), ("calendar_quarter", "quarter")):
            part = re.sub(r"(?i)\b%s\b" % a, b, part)
        return re.sub("\x01(\\d+)\x01", lambda m: done[int(m.group(1))], part)

    items = [i.strip() for i in re.split(r",(?![^(]*\))", picked)]
    aggregate = any("(" in i for i in items) or re.search(r"(?i) group by ", tail)
    fields, sqls, names, unnamed = [], [], [], 0
    if len(items) == 1 and items[0].lower() == "count()":
        where = re.split(r"(?i) (?:order by|limit) ", tail)[0]
        out = {"object": obj, "sql": 'select count(*) from "%s" t%s' % (table(obj), expression(where)), "fields": None, "count": True}
    else:
        if len(items) == 1 and re.fullmatch(r"(?i)fields\((all|standard)\)", items[0]):
            items, aggregate = list(cols[obj].values()), None
        for i in items:
            m = re.match(r"(?i)(\w+\(.*\))(?: (?:as )?(\w+))?$", i)
            if m:
                label = m.group(2) or "expr%d" % unnamed
                unnamed += 0 if m.group(2) else 1
                sqls.append('%s as "%s"' % (expression(m.group(1)), label))
                names.append(label)
            elif aggregate:
                parts = i.split()
                label = parts[-1].split(".")[-1]
                sqls.append('%s as "%s"' % (field(parts[0])[0], label))
                names.append(label)
            else:
                sql, parent, c = field(i)
                sqls.append(sql)
                fields.append((parent, c))
        out = {"object": obj, "fields": None if aggregate else fields, "names": names, "count": False,
               "sql": 'select %s from "%s" t%s' % (", ".join(sqls), table(obj), expression(tail, {n.lower() for n in names}))}
    out["sql"] = re.sub("\x00(\\d+)\x00", lambda m: held[int(m.group(1))], out["sql"])
    out["reads"] = sorted(reads)
    return out
