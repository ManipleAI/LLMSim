"""The same systems, as the tools an agent reaches over MCP.

Six tools a system, the same six everywhere, so an agent that has learnt one has learnt all:
what is here, search, read one, add up, create, change. A system with a query language of
its own has that too, and a warehouse has only that. Each call is made with the account's own
permissions, and one that is not allowed says which permission is missing.
"""

from . import data, dialects, engine
from .catalogue import SYSTEMS, WAREHOUSES, table
from .engine import Refused, need

OPS = {"=": "=", "!=": "!=", ">": ">", ">=": ">=", "<": "<", "<=": "<=", "contains": "like", "in": "in"}


def _filters(names):
    return {"type": "array", "description": "Conditions that must all hold. Leave out for everything.",
            "items": {"type": "object", "required": ["field", "value"], "additionalProperties": False,
                      "properties": {"field": {"type": "string"}, "op": {"type": "string", "enum": list(OPS), "default": "="},
                                     "value": {"description": "The value to compare with; for in, a list separated by commas", "type": "string"}}}}


def listing(system):
    spec, name = SYSTEMS[system], SYSTEMS[system]["name"]
    read = {"readOnlyHint": True}
    out = [{"name": system + "_describe", "description": "What this account can see in %s (%s): the records, their fields and what codes mean. Call this first." % (name, spec["kind"]),
            "inputSchema": {"type": "object", "properties": {}}, "annotations": read}]
    if spec.get("sql"):
        out.append({"name": system + "_query", "annotations": read,
                    "description": "Run one read-only SQL SELECT (%s) against %s. Tables: %s. Today is %s." % (spec["sql"], name, ", ".join(_table(system, o) for o in spec["objects"]), data.TODAY),
                    "inputSchema": {"type": "object", "required": ["sql"], "properties": {"sql": {"type": "string", "description": "The SELECT statement"}}}})
    if system == "salesforce":
        out.append({"name": "salesforce_query", "annotations": read, "description": "Run one SOQL query against Salesforce, for example SELECT Name, Amount FROM Opportunity WHERE IsClosed = false. Today is %s." % data.TODAY,
                    "inputSchema": {"type": "object", "required": ["soql"], "properties": {"soql": {"type": "string", "description": "The SOQL query"}}}})
    if system in WAREHOUSES:
        return out
    objects = {o["tool"]: o for o in spec["objects"].values()}
    record = {"type": "string", "enum": list(objects), "description": "; ".join("%s: %s" % (t, o["about"]) for t, o in objects.items())}
    writable = [t for t, o in objects.items() if o["write"]]
    out += [
        {"name": system + "_search", "annotations": read, "description": "Find records in %s. Returns the matching records and how many there are in all. Today is %s." % (name, data.TODAY),
         "inputSchema": {"type": "object", "required": ["record"], "properties": {
             "record": record, "filters": _filters(objects), "order_by": {"type": "string", "description": "A field to sort by; add desc for highest first"},
             "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}}}},
        {"name": system + "_get", "annotations": read, "description": "Read one record in %s by its id or number." % name,
         "inputSchema": {"type": "object", "required": ["record", "id"], "properties": {"record": record, "id": {"type": "string"}}}},
        {"name": system + "_summarize", "annotations": read, "description": "Count records in %s and add up a number field, for all of them or for each value of a field. Use it for totals rather than adding up a list." % name,
         "inputSchema": {"type": "object", "required": ["record"], "properties": {
             "record": record, "filters": _filters(objects), "sum": {"type": "string", "description": "The number field to add up"}, "group_by": {"type": "string", "description": "A field to split the result by"}}}},
        {"name": system + "_create", "annotations": {"readOnlyHint": False, "destructiveHint": False}, "description": "Create a record in %s. Needs write permission." % name,
         "inputSchema": {"type": "object", "required": ["record", "fields"], "properties": {
             "record": {"type": "string", "enum": writable, "description": "; ".join("%s needs %s" % (t, ", ".join(objects[t]["required"]) or "at least one field") for t in writable)},
             "fields": {"type": "object", "description": "Field names and values"}}}},
        {"name": system + "_update", "annotations": {"readOnlyHint": False, "destructiveHint": True}, "description": "Change fields of one record in %s. Needs write permission." % name,
         "inputSchema": {"type": "object", "required": ["record", "id", "fields"], "properties": {
             "record": {"type": "string", "enum": writable}, "id": {"type": "string"}, "fields": {"type": "object", "description": "The fields to change and their new values"}}}}]
    return out


def _table(system, obj):
    catalog = SYSTEMS[system].get("catalog")
    return "%s.%s" % (catalog, obj) if catalog else obj


def _object(system, word):
    for o, spec in SYSTEMS[system]["objects"].items():
        if str(word or "").lower() in (spec["tool"].lower(), o.lower()):
            return o
    raise Refused("bad", "record is one of %s." % ", ".join(s["tool"] for s in SYSTEMS[system]["objects"].values()))


def _where(system, obj, filters):
    cols, where, params = {c.lower(): (c, t) for c, t in engine.columns(system, obj)}, [], []
    if isinstance(filters, dict):                # {field: value}, which models write as often as the list
        filters = [{"field": k, "value": v} for k, v in filters.items()]
    for f in filters or []:
        if not isinstance(f, dict) or str(f.get("field", "")).lower() not in cols:
            raise Refused("bad", "No such field: %s. The fields are %s." % (f.get("field") if isinstance(f, dict) else f, ", ".join(c for c, _ in cols.values())))
        op, (name, kind), v = f.get("op") or "=", cols[str(f["field"]).lower()], f.get("value")
        if op not in OPS:
            raise Refused("bad", "op is one of %s." % ", ".join(OPS))

        def number(x):
            if isinstance(x, bool) or str(x).lower() in ("true", "false"):
                return int(str(x).lower() == "true")
            try:
                return float(x)
            except (TypeError, ValueError):
                raise Refused("bad", "%s is a number." % name)
        if op == "in":
            values = v if isinstance(v, list) else str(v).split(",")
            where.append('"%s" in (%s)' % (name, ",".join("?" * len(values))))
            params += [number(x) if kind != "TEXT" else str(x).strip() for x in values]
        elif op == "contains":
            where.append('"%s" like ?' % name)
            params.append("%%%s%%" % v)
        elif v is None:
            where.append('"%s" is %snull' % (name, "not " if op == "!=" else ""))
        elif kind != "TEXT":
            where.append('"%s" %s ?' % (name, op))
            params.append(number(v))
        else:
            # Text without regard to case, as these systems search it.
            where.append('"%s" %s ? collate nocase' % (name, op))
            params.append(str(v))
    return " and ".join(where), params


def describe(account):
    system, out = account["system"], []
    for obj, spec in SYSTEMS[system]["objects"].items():
        if not engine.allowed(account, obj):
            out.append({"record": spec["tool"] or _table(system, obj), "access": "none", "needs": spec["scope"] + ".Read"})
            continue
        out.append({"record": spec["tool"] or _table(system, obj), "about": spec["about"], "access": "read and write" if spec["write"] and engine.allowed(account, obj, "Write") else "read",
                    "fields": [c for c, _ in engine.columns(system, obj)]})
    return {"system": SYSTEMS[system]["name"], "account": account["name"], "today": data.TODAY.isoformat(), "records": out}


def _grid(cols, rows, more):
    return {"columns": cols, "rows": [dict(zip(cols, r)) for r in rows], "count": len(rows), "more": more}


def call(account, name, args):
    """(object it was about, result) of one tool call."""
    system = account["system"]
    verb, args = name[len(system) + 1:], args if isinstance(args, dict) else {}
    if name not in [t["name"] for t in listing(system)]:
        raise Refused("missing", "Unknown tool: %s" % name)
    if verb == "describe":
        return "", describe(account)
    if verb == "query" and system == "salesforce":
        ask = dialects.Ask(system, "POST", "", {}, {}, b"", "", account)
        out = dialects.soql_answer(ask, str(args.get("soql") or args.get("query") or ""))

        def plain(v):
            return {k: plain(x) for k, x in v.items() if k != "attributes"} if isinstance(v, dict) else v
        return ask.object, {"totalSize": out["totalSize"], "records": [plain(r) for r in out["records"]][:200]}
    if verb == "query":
        return "", _grid(*engine.warehouse(system, str(args.get("sql") or args.get("query") or ""), lambda o: engine.allowed(account, o), None, 200))
    obj = _object(system, args.get("record"))
    if verb in ("create", "update"):
        need(account, obj, "Write")
        if not SYSTEMS[system]["objects"][obj]["write"]:
            raise Refused("forbidden", "%s cannot be changed." % obj, object=obj)
        if verb == "create":
            return obj, {"created": engine.create(system, obj, args.get("fields"))}
        row = engine.update(system, obj, args.get("id"), args.get("fields"))
        if not row:
            raise Refused("missing", "There is no %s %s." % (args.get("record"), args.get("id")))
        return obj, {"updated": row}
    need(account, obj)
    if verb == "get":
        row = engine.find(system, obj, args.get("id"))
        if not row:
            raise Refused("missing", "There is no %s %s." % (args.get("record"), args.get("id")))
        return obj, row
    where, params = _where(system, obj, args.get("filters"))
    if verb == "search":
        order = str(args.get("order_by") or "")
        try:
            limit = max(1, min(int(args.get("limit") or 20), 100))
        except (TypeError, ValueError):
            raise Refused("bad", "limit is a whole number.")
        rows, total = engine.select(system, obj, where, params, dialects.query.ordering(system, obj, order) if order else "", limit)
        return obj, {"total": total, "returned": len(rows), "records": rows}
    cols = {c.lower(): (c, t) for c, t in engine.columns(system, obj)}
    picked, group = ["count(*) as count"], str(args.get("group_by") or "")
    for field in [f for f in (args.get("sum"), group) if f]:
        if str(field).lower() not in cols:
            raise Refused("bad", "No such field: %s. The fields are %s." % (field, ", ".join(c for c, _ in cols.values())))
    if args.get("sum"):
        c, kind = cols[str(args["sum"]).lower()]
        if kind == "TEXT":
            raise Refused("bad", "%s is not a number field." % c)
        picked.append('round(coalesce(sum("%s"), 0), 2) as "sum_%s"' % (c, c))
    if group:
        picked.insert(0, '"%s"' % cols[group.lower()][0])
    sql = 'select %s from "%s"%s' % (", ".join(picked), table(obj), " where " + where if where else "")
    names, rows, _ = engine.ask(system, sql + (" group by 1 order by %d desc" % len(picked) if group else ""), params, lambda o: engine.allowed(account, o), 200)
    return obj, {"groups": [dict(zip(names, r)) for r in rows]} if group else dict(zip(names, rows[0]))
