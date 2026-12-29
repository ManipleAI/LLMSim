"""Each system's own REST interface: its paths, its parameters, its answers and its errors.

Written from what each vendor publishes. A client made for the real one works here with its
address changed. What is not simulated answers as the vendor answers an unknown path.
"""

import base64
import datetime as dt
import json
import re
import urllib.parse

from . import data, engine, insurance, query
from .catalogue import BOOLEANS, SYSTEMS, table
from .engine import Refused, need

STATUS = {"unauthenticated": 401, "forbidden": 403, "missing": 404, "bad": 400, "rate": 429, "down": 503, "method": 405}


class Ask:
    """One request, as a dialect sees it."""

    def __init__(self, system, method, path, params, headers, raw, root, account):
        self.system, self.method, self.path, self.params = system, method, path, params
        self.headers, self.raw, self.root, self.account = headers, raw, root, account
        self.object, self.status, self.out = "", 200, {}

    def get(self, name, default=None):
        return (self.params.get(name) or [default])[0]

    def number(self, name, default, top=1000):
        try:
            return max(0, min(int(self.get(name, default)), top))
        except ValueError:
            raise Refused("bad", "%s is a whole number." % name)

    def body(self):
        try:
            return json.loads(self.raw or b"{}")
        except ValueError:
            raise Refused("bad", "The body is not valid JSON.")

    def may(self, obj):
        return engine.allowed(self.account, obj)

    def use(self, obj, action="Read"):
        self.object = obj
        need(self.account, obj, action)
        return obj


def error(system, exc):
    """(status, payload, headers) in the words the vendor uses."""
    status, message, headers = STATUS[exc.kind], exc.message, {}
    if exc.kind == "rate":
        headers["Retry-After"] = "30"
    if exc.kind == "unauthenticated":
        headers["WWW-Authenticate"] = 'Bearer realm="%s"' % system
    if system == "salesforce":
        if exc.kind == "rate":                 # Salesforce counts its API limit as a 403
            status = 403
        code = exc.extra.get("code") or {"unauthenticated": "INVALID_SESSION_ID", "forbidden": "INSUFFICIENT_ACCESS", "missing": "NOT_FOUND", "rate": "REQUEST_LIMIT_EXCEEDED", "down": "SERVER_UNAVAILABLE",
                                         "method": "METHOD_NOT_ALLOWED"}.get(exc.kind) or ("REQUIRED_FIELD_MISSING" if exc.extra.get("missing") else "INVALID_FIELD" if exc.extra.get("field") else "MALFORMED_QUERY")
        return status, [{"message": "Session expired or invalid" if exc.kind == "unauthenticated" else message, "errorCode": code}], headers
    if system == "sap":
        return status, {"error": {"code": exc.extra.get("code") or "/IWFND/MED/%03d" % status, "message": {"lang": "en", "value": message}}}, headers
    if system == "servicenow":
        said = {"unauthenticated": ("User Not Authenticated", "Required to provide Auth information"), "forbidden": ("Insufficient rights to query records", message), "missing": ("No Record found", message)}.get(exc.kind, (message, None))
        return status, {"error": {"message": said[0], "detail": said[1]}, "status": "failure"}, headers
    if system == "workday":
        return status, {"error": message, "code": {401: "A001", 403: "S22", 404: "A007", 400: "A021"}.get(status, "S00")}, headers
    if system == "coupa":
        return status, {"errors": {exc.extra.get("field") or "base": [message]}}, headers
    if system == "netsuite":
        code = {401: "INVALID_LOGIN", 403: "INSUFFICIENT_PERMISSION", 404: "NONEXISTENT_ID", 429: "CONCURRENCY_LIMIT_EXCEEDED"}.get(status, "INVALID_PARAMETER" if status == 400 else "UNEXPECTED_ERROR")
        return status, {"type": "https://www.rfc-editor.org/rfc/rfc9110.html", "title": {401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 400: "Bad Request"}.get(status, "Error"), "status": status,
                        "o:errorDetails": [{"detail": message, "o:errorCode": code}]}, headers
    if system == "businesscentral":
        return status, {"error": {"code": {401: "Authentication_InvalidCredentials", 403: "Internal_ServerError_PermissionDenied", 404: "BadRequest_ResourceNotFound", 400: "BadRequest_InvalidRequest"}.get(status, "Internal_ServerError"), "message": message}}, headers
    if system in GUIDEWIRE:
        kind = {401: "NotAuthenticated", 403: "Forbidden", 404: "NotFound", 405: "MethodNotAllowed", 429: "TooManyRequests"}.get(status, "BadInput" if status == 400 else "ServiceUnavailable")
        return status, {"status": status, "errorCode": "gw.api.rest.exceptions.%sException" % kind, "userMessage": message}, headers
    if system == "databricks":
        return status, {"error_code": {401: "UNAUTHENTICATED", 403: "PERMISSION_DENIED", 404: "RESOURCE_DOES_NOT_EXIST", 400: "INVALID_PARAMETER_VALUE", 429: "REQUEST_LIMIT_EXCEEDED"}.get(status, "TEMPORARILY_UNAVAILABLE"), "message": message}, headers
    if system == "snowflake":
        if exc.kind in ("bad", "forbidden"):
            status = 422                       # a statement that does not compile, or may not see its table
        return status, {"code": {"unauthenticated": "390303", "forbidden": "002003", "bad": "001003", "rate": "391908"}.get(exc.kind, "000001"), "message": message if exc.kind != "bad" else "SQL compilation error:\n" + message,
                        "sqlState": "42S02" if exc.kind == "forbidden" else "42000"}, headers
    reason = {401: "authError", 403: "accessDenied", 404: "notFound", 400: "invalidQuery", 429: "rateLimitExceeded"}.get(status, "backendError")
    return status, {"error": {"code": status, "message": message, "errors": [{"message": message, "domain": "global", "reason": reason}],
                              "status": {401: "UNAUTHENTICATED", 403: "PERMISSION_DENIED", 404: "NOT_FOUND", 400: "INVALID_ARGUMENT", 429: "RESOURCE_EXHAUSTED"}.get(status, "UNAVAILABLE")}}, headers


# -- signing in -----------------------------------------------------------------------------------

def _basic(headers):
    v = headers.get("Authorization") or ""
    if not v.lower().startswith("basic "):
        return None, None
    try:
        user, _, secret = base64.b64decode(v[6:].strip()).decode().partition(":")
        return user, secret
    except Exception:  # noqa: BLE001 — a header that is not Basic at all
        return "", ""


def token_request(system, headers, raw):
    """The client credentials exchange, or a person's sign-in code traded for a token. (account, payload)"""
    ctype, text = headers.get("Content-Type") or "", (raw or b"").decode("utf-8", "replace")
    form = {}
    if "json" in ctype and text.strip().startswith("{"):
        try:
            form = {k: str(v) for k, v in json.loads(text).items()}
        except (ValueError, AttributeError):
            form = {}
    else:
        form = {k: v[0] for k, v in urllib.parse.parse_qs(text).items()}
    user, secret = _basic(headers)
    client, secret = form.get("client_id") or user, form.get("client_secret") or secret
    if form.get("grant_type") == "authorization_code":
        a = engine.take_code(system, form.get("code"), client, form.get("redirect_uri"), form.get("code_verifier"))
        return a, {"access_token": engine.issue(a), "token_type": "Bearer", "expires_in": engine.TOKEN_SECONDS, "scope": " ".join(a["scopes"])}
    if form.get("grant_type", "client_credentials") != "client_credentials":
        raise Refused("bad", "unsupported_grant_type")
    a = engine.by_secret(system, secret, client)
    if not a or not a["active"]:
        raise Refused("unauthenticated", "invalid_client")
    out = {"access_token": engine.issue(a), "token_type": "Bearer", "expires_in": engine.TOKEN_SECONDS, "scope": " ".join(a["scopes"])}
    return a, out


def sign_in(system, headers, via):
    """The account a request comes from. An MCP client is handed one fixed bearer, so there the
    account's own secret is accepted as one; over REST only where the vendor has such tokens."""
    ways, a = SYSTEMS[system]["signin"], None
    v = headers.get("Authorization") or ""
    if v.lower().startswith("bearer ") or (system == "salesforce" and v.lower().startswith("oauth ")):
        token = v.split(None, 1)[1].strip()
        a = engine.by_token(system, token) or (engine.by_secret(system, token) if via == "mcp" or "token" in ways else None)
    elif v and (via == "mcp" or "basic" in ways):
        user, secret = _basic(headers)
        a = engine.by_secret(system, secret, user) if secret else None
    elif "apikey" in ways:
        a = engine.by_secret(system, (headers.get("x-sn-apikey") if system == "servicenow" else headers.get("APIKey") or headers.get("X-API-Key")) or "")
    if not a:
        raise Refused("unauthenticated", "Authentication is required." if not v else "The credentials are not valid.")
    if not a["active"]:
        raise Refused("unauthenticated", "This account is switched off.", account=a)
    return a


# -- Salesforce -------------------------------------------------------------------------------------

def salesforce(a):
    m = re.fullmatch(r"/services/data(?:/v(\d+\.\d)(?:/(.*))?)?/?", a.path)
    if not m:
        raise Refused("missing", "The requested resource does not exist")
    if not m.group(1):
        return [{"label": "Winter '27", "url": "/services/data/v66.0", "version": "66.0"}]
    version, rest = m.group(1), [p for p in (m.group(2) or "").split("/") if p]
    prefix = "/services/data/v%s/sobjects" % version
    objects = {o.lower(): o for o in SYSTEMS["salesforce"]["objects"]}
    if not rest:
        return {"query": "/services/data/v%s/query" % version, "sobjects": prefix}
    if rest[0] in ("query", "queryAll") and len(rest) == 1:
        return soql_answer(a, a.get("q") or "", prefix)
    if rest[0] != "sobjects":
        raise Refused("missing", "The requested resource does not exist")
    if len(rest) == 1:
        return {"encoding": "UTF-8", "maxBatchSize": 200, "sobjects": [{"name": o, "label": o, "queryable": True, "createable": s["write"], "updateable": s["write"], "urls": {"sobject": prefix + "/" + o}}
                                                                    for o, s in SYSTEMS["salesforce"]["objects"].items() if a.may(o)]}
    obj = objects.get(rest[1].lower())
    if not obj:
        raise Refused("missing", "The requested resource does not exist")
    if len(rest) == 3 and rest[2] == "describe":
        a.use(obj)
        kinds = {"REAL": "currency", "INTEGER": "int", "TEXT": "string"}
        return {"name": obj, "label": obj, "queryable": True, "fields": [{"name": n, "label": n, "type": "id" if n == "Id" else "boolean" if n in BOOLEANS else "date" if n == "CloseDate" else "reference" if n.endswith("Id") else kinds[t]}
                                                                          for n, t in engine.columns("salesforce", obj)]}
    if len(rest) == 2 and a.method == "POST":
        a.use(obj, "Write")
        a.status = 201
        return {"id": engine.create("salesforce", obj, a.body())["Id"], "success": True, "errors": []}
    if len(rest) == 3:
        a.use(obj, "Read" if a.method == "GET" else "Write")
        if a.method == "GET":
            row = engine.find("salesforce", obj, rest[2])
        elif a.method == "PATCH":
            row = engine.update("salesforce", obj, rest[2], a.body())
        elif a.method == "DELETE":
            row = engine.delete("salesforce", obj, rest[2])
        else:
            raise Refused("method", "HTTP Method '%s' not allowed. Allowed are HEAD,GET,PATCH,DELETE" % a.method)
        if not row:
            raise Refused("missing", "Provided external ID field does not exist or is not accessible: %s" % rest[2])
        if a.method != "GET":
            a.status = 204
            return None
        wanted = [f for f in (a.get("fields") or "").split(",") if f]
        return dict({"attributes": {"type": obj, "url": "%s/%s/%s" % (prefix, obj, row["Id"])}}, **{k: v for k, v in row.items() if not wanted or k in wanted})
    raise Refused("method", "HTTP Method '%s' not allowed." % a.method)


def soql_answer(a, text, prefix="/services/data/v66.0/sobjects"):
    made = query.soql(text)
    a.object = made["object"]
    for obj in made["reads"]:
        need(a.account, obj)
    cols, rows, more = engine.ask("salesforce", made["sql"], (), a.may, 2000)
    if made["count"]:
        return {"totalSize": rows[0][0], "done": True, "records": []}
    records = []
    for r in rows:
        if made["fields"] is None:
            records.append(dict({"attributes": {"type": "AggregateResult"}}, **dict(zip(made["names"], r))))
            continue
        rec = {"attributes": {"type": made["object"]}}
        for (parent, name), v in zip(made["fields"], r):
            v = bool(v) if name in BOOLEANS and v is not None else v
            if parent:
                rec.setdefault(parent, {"attributes": {"type": query.PARENTS[parent][1]}})[name] = v
            else:
                rec[name] = v
                if name == "Id":
                    rec["attributes"]["url"] = "%s/%s/%s" % (prefix, made["object"], v)
        records.append(rec)
    return {"totalSize": len(records), "done": not more, "records": records}


# -- SAP: OData v2 -----------------------------------------------------------------------------------

SAP_DATES = {"SalesOrderDate", "RequestedDeliveryDate", "PurchaseOrderDate", "DocumentDate", "NetDueDate", "ScheduleLineDeliveryDate", "PostingDate"}
NESTED = {"to_BusinessPartnerRole": ("BusinessPartnerRole",), "to_BusinessPartnerAddress": ("Country",)}


def _flat(body):
    """A business partner comes with its role and address inside it. Here they are fields of the one record."""
    out = dict(body)
    for name, kept in NESTED.items():
        inner = out.pop(name, None)
        inner = inner.get("results") if isinstance(inner, dict) and "results" in inner else inner
        inner = inner[:1] if isinstance(inner, list) else [inner]
        for k in kept:
            if inner and isinstance(inner[0], dict) and inner[0].get(k) not in (None, ""):
                out[k] = inner[0][k]
    return out


def _sap(a, service, obj, row):
    uri = "%s/sap/opu/odata/sap/%s/%s('%s')" % (a.root, service, obj, row[SYSTEMS["sap"]["objects"][obj]["key"]])
    out = {"__metadata": {"id": uri, "uri": uri, "type": "%s.%sType" % (service, obj)}}
    for k, v in row.items():
        if k in SAP_DATES and v:
            v = "/Date(%d)/" % int(dt.datetime.fromisoformat(v[:10]).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
        elif isinstance(v, float):
            v = "%.2f" % v                     # OData v2 writes a decimal as a string
        out[k] = v
    return out


def sap(a):
    m = re.fullmatch(r"/sap/opu/odata/sap/(\w+)/?(.*)", a.path)
    services = SYSTEMS["sap"]["services"]
    if not m or m.group(1) not in services:
        raise Refused("missing", "No service found for namespace '', name '%s', version '0001'" % (m.group(1) if m else ""), code="/IWFND/MED/170")
    service, rest, held = m.group(1), m.group(2), services[m.group(1)]
    if a.headers.get("X-CSRF-Token", "").lower() == "fetch":
        a.out["X-CSRF-Token"] = engine._hash("csrf:" + a.account["id"])[:24]
    if not rest:
        return {"d": {"EntitySets": held}}
    if rest == "$metadata":
        kinds = {"TEXT": "Edm.String", "REAL": "Edm.Decimal", "INTEGER": "Edm.Int32"}
        types = "".join('<EntityType Name="%sType"><Key><PropertyRef Name="%s"/></Key>%s</EntityType>' % (
            o, SYSTEMS["sap"]["objects"][o]["key"], "".join('<Property Name="%s" Type="%s"/>' % (n, "Edm.DateTime" if n in SAP_DATES else kinds[t]) for n, t in engine.columns("sap", o))) for o in held)
        sets = "".join('<EntitySet Name="%s" EntityType="%s.%sType"/>' % (o, service, o) for o in held)
        a.out["Content-Type"] = "application/xml"
        return ('<?xml version="1.0" encoding="utf-8"?><edmx:Edmx Version="1.0" xmlns:edmx="http://schemas.microsoft.com/ado/2007/06/edmx"><edmx:DataServices><Schema Namespace="%s" '
                'xmlns="http://schemas.microsoft.com/ado/2008/09/edm">%s<EntityContainer Name="%s_Entities">%s</EntityContainer></Schema></edmx:DataServices></edmx:Edmx>' % (service, types, service, sets))
    m = re.fullmatch(r"(\w+)(?:\((?:\w+=)?'?([^')]+)'?(?:,[^)]*)?\))?(?:/(\$count|to_Item))?", rest)
    if not m or m.group(1) not in held:
        raise Refused("missing", "Resource not found for segment '%s'" % rest.split("(")[0].split("/")[0], code="/IWBEP/CM_MGW_RT/020")
    obj, key, tail = m.groups()
    if a.method != "GET":
        a.use(obj, "Write")
        if a.headers.get("X-CSRF-Token") != engine._hash("csrf:" + a.account["id"])[:24]:
            a.out["X-CSRF-Token"] = "Required"
            raise Refused("forbidden", "CSRF token validation failed", code="/IWFND/MED/CSRF", permission=False)
        if a.method == "POST" and not key:
            a.status = 201
            body = a.body()
            return {"d": _sap(a, service, obj, engine.create("sap", obj, _flat(body) if obj == "A_BusinessPartner" and isinstance(body, dict) else body))}
        if a.method in ("PATCH", "PUT") and key:
            body = a.body()
            if not engine.update("sap", obj, key, body.get("d", body)):
                raise Refused("missing", "Resource not found for key '%s'" % key)
            a.status = 204
            return None
        raise Refused("method", "Method not allowed")
    a.use(obj)
    if key and not tail:
        row = engine.find("sap", obj, key)
        if not row:
            raise Refused("missing", "Resource not found for key '%s'" % key, code="/IWBEP/CM_MGW_RT/020")
        out = _sap(a, service, obj, row)
        if "to_Item" in (a.get("$expand") or "") and obj == "A_SalesOrder":
            items, _ = engine.select("sap", "A_SalesOrderItem", '"SalesOrder" = ?', (key,), limit=200)
            out["to_Item"] = {"results": [_sap(a, service, "A_SalesOrderItem", i) for i in items]}
        return {"d": out}
    where, params = query.odata("sap", obj, a.get("$filter")) if a.get("$filter") else ("", [])
    if tail == "to_Item" and obj == "A_SalesOrder":
        obj, where, params = "A_SalesOrderItem", '"SalesOrder" = ?', [key]
    rows, total = engine.select("sap", obj, where, params, query.ordering("sap", obj, a.get("$orderby", "")), a.number("$top", 100), a.number("$skip", 0, 10 ** 6))
    if tail == "$count":
        a.out["Content-Type"] = "text/plain"
        return str(total)
    wanted = [f.strip() for f in (a.get("$select") or "").split(",") if f.strip()]
    results = [{k: v for k, v in _sap(a, service, obj, r).items() if not wanted or k in wanted or k == "__metadata"} for r in rows]
    return {"d": dict({"results": results}, **({"__count": str(total)} if a.get("$inlinecount") == "allpages" else {}))}


# -- ServiceNow ------------------------------------------------------------------------------------------

def servicenow(a):
    m = re.fullmatch(r"/api/now(?:/v\d)?/(table|stats)/(\w+)(?:/(\w+))?", a.path)
    if not m:
        raise Refused("missing", "Requested URI does not represent any resource")
    kind, name, record = m.groups()
    if name not in SYSTEMS["servicenow"]["objects"]:
        raise Refused("bad", "Invalid table %s" % name)
    where, params, order = query.encoded("servicenow", name, a.get("sysparm_query", "")) if a.get("sysparm_query") else ("", [], "")
    if kind == "stats":
        a.use(name)
        group = a.get("sysparm_group_by")
        if not group:
            return {"result": {"stats": {"count": str(engine.select("servicenow", name, where, params, limit=1)[1])}}}
        if group not in dict(engine.columns("servicenow", name)):
            raise Refused("bad", "Invalid field %s" % group)
        rows = engine.ask("servicenow", 'select "%s", count(*) from "%s"%s group by 1 order by 1' % (group, name, " where " + where if where else ""), params)[1]
        return {"result": [{"stats": {"count": str(n)}, "groupby_fields": [{"field": group, "value": v}]} for v, n in rows]}

    def shown(row):
        fields = [f for f in (a.get("sysparm_fields") or "").split(",") if f]
        row = {k: v for k, v in row.items() if not fields or k in fields}
        return {k: _label(name, k, v) for k, v in row.items()} if a.get("sysparm_display_value") == "true" else row
    if a.method == "GET":
        a.use(name)
        if record:
            row = engine.find("servicenow", name, record)
            if not row:
                raise Refused("missing", "Record doesn't exist or ACL restricts the record retrieval")
            return {"result": shown(row)}
        for k, v in a.params.items():            # any other parameter is a field to match
            if not k.startswith("sysparm_") and k in dict(engine.columns("servicenow", name)):
                where, params = (where + " and " if where else "") + '"%s" = ?' % k, list(params) + [v[0]]
        rows, total = engine.select("servicenow", name, where, params, order, a.number("sysparm_limit", 100, 1000), a.number("sysparm_offset", 0, 10 ** 6))
        a.out["X-Total-Count"] = str(total)
        return {"result": [shown(r) for r in rows]}
    a.use(name, "Write")
    if a.method == "POST" and not record:
        a.status = 201
        return {"result": shown(engine.create("servicenow", name, a.body()))}
    if a.method in ("PATCH", "PUT") and record:
        row = engine.update("servicenow", name, record, a.body())
    elif a.method == "DELETE" and record:
        row = engine.delete("servicenow", name, record)
        a.status = 204
    else:
        raise Refused("method", "Method not supported")
    if not row:
        raise Refused("missing", "Record doesn't exist or ACL restricts the record retrieval")
    return None if a.method == "DELETE" else {"result": shown(row)}


LABELS = {("incident", "state"): {"1": "New", "2": "In Progress", "3": "On Hold", "6": "Resolved", "7": "Closed"},
          ("incident", "priority"): {"1": "1 - Critical", "2": "2 - High", "3": "3 - Moderate", "4": "4 - Low"},
          ("change_request", "state"): {"-5": "New", "-3": "Authorize", "-1": "Implement", "3": "Closed"}}


def _label(name, field, value):
    return LABELS.get((name, field), {}).get(value, value)


# -- Workday -----------------------------------------------------------------------------------------------

def workday(a):
    m = re.fullmatch(r"/ccx/service/customreport2/company0/\w+/(\w+)", a.path)
    if m:
        if m.group(1) not in ("Payroll_Results", "Claims_Handlers"):
            raise Refused("missing", "The report %s was not found." % m.group(1))
        obj = a.use(m.group(1))
        return {"Report_Entry": _matching(a, obj, skip=("format",))[0]}
    m = re.fullmatch(r"/ccx/api/(staffing|absenceManagement|recruiting)/v\d+/company0/(\w+)(?:/([\w-]+))?", a.path)
    home = {"staffing": ["workers"], "absenceManagement": ["timeOffEntries"], "recruiting": ["jobRequisitions"]}
    if not m or m.group(2) not in home[m.group(1)]:
        raise Refused("missing", "The resource was not found.")
    obj, record = m.group(2), m.group(3)
    if a.method == "POST" and not record:
        a.use(obj, "Write")
        a.status = 201
        return engine.create("workday", obj, a.body())
    if a.method != "GET":
        raise Refused("method", "Method not allowed")
    a.use(obj)
    if record:
        row = engine.find("workday", obj, record)
        if not row:
            raise Refused("missing", "invalid ID value")
        return row
    rows, total = _matching(a, obj, skip=("limit", "offset", "search"), search="descriptor" if obj == "workers" else None)
    return {"total": total, "data": rows}


def _matching(a, obj, skip=(), search=None, size="limit"):
    """Records whose fields equal the parameters given. An unknown parameter is refused."""
    cols, where, params = dict(engine.columns(a.system, obj)), [], []
    for k, v in a.params.items():
        if k in skip or k in ("order_by", "dir"):
            continue
        m = re.fullmatch(r"(\w+)(?:\[(\w+)\])?", k)
        if not m or m.group(1) not in cols:
            raise Refused("bad", "Unknown parameter %s." % k, field=k)
        op = {None: "=", "gt": ">", "lt": "<", "gt_or_eq": ">=", "lt_or_eq": "<=", "not_eq": "!=", "contains": "like", "starts_with": "like", "in": "in"}.get(m.group(2))
        if not op:
            raise Refused("bad", "Unknown operator %s." % m.group(2), field=k)
        if op == "in":
            values = v[0].split(",")
            where.append('"%s" in (%s)' % (m.group(1), ",".join("?" * len(values))))
            params += values
        else:
            where.append('"%s" %s ?' % (m.group(1), op))
            value = {"contains": "%%%s%%", "starts_with": "%s%%"}.get(m.group(2), "%s") % v[0]
            params.append({"true": 1, "false": 0}.get(value, value) if m.group(1) in BOOLEANS else float(value) if cols[m.group(1)] != "TEXT" and re.fullmatch(r"-?\d+(\.\d+)?", value) else value)
    if search and a.get("search"):
        where.append('"%s" like ?' % search)
        params.append("%%%s%%" % a.get("search"))
    order = query.ordering(a.system, obj, "%s %s" % (a.get("order_by"), a.get("dir", "asc"))) if a.get("order_by") else ""
    return engine.select(a.system, obj, " and ".join(where), params, order, a.number(size, 100 if size == "limit" else 50), a.number("offset", 0, 10 ** 6))


# -- Coupa ----------------------------------------------------------------------------------------------------

def coupa(a):
    m = re.fullmatch(r"/api/(\w+)(?:/(\d+)(?:/(approve|reject))?)?", a.path)
    if not m or m.group(1) not in SYSTEMS["coupa"]["objects"]:
        raise Refused("missing", "Not found")
    obj, record, step = m.groups()
    if a.method == "GET" and not step:
        a.use(obj)
        if record:
            row = engine.find("coupa", obj, record)
            if not row:
                raise Refused("missing", "Not found")
            return row
        # A page of 50 unless told otherwise, as Coupa.
        a.params.setdefault("limit", ["50"])
        return _matching(a, obj, skip=("limit", "offset", "return_object"))[0]
    a.use(obj, "Write")
    if a.method == "POST" and not record:
        a.status = 201
        return engine.create("coupa", obj, a.body())
    if a.method == "PUT" and record:
        body = {"status": "approved" if step == "approve" else "rejected"} if step else a.body()
        row = engine.update("coupa", obj, record, body)
        if not row:
            raise Refused("missing", "Not found")
        return row
    raise Refused("method", "Method not allowed")


# -- NetSuite ---------------------------------------------------------------------------------------------------

def netsuite(a):
    if a.path == "/services/rest/query/v1/suiteql":
        if a.method != "POST":
            raise Refused("method", "Method not allowed")
        if "transient" not in (a.headers.get("Prefer") or "").lower():
            raise Refused("bad", "Missing a required request header: Prefer: transient")
        limit, offset = a.number("limit", 1000), a.number("offset", 0, 10 ** 6)
        cols, rows, more = engine.ask("netsuite", engine.warehouse_sql("netsuite", str(a.body().get("q") or "")), (), a.may, limit + offset)
        items = [dict({"links": []}, **{c.lower(): None if v is None else str(v) for c, v in zip(cols, r)}) for r in rows[offset:]]
        return {"links": [], "count": len(items), "hasMore": more, "items": items, "offset": offset, "totalResults": len(rows)}
    m = re.fullmatch(r"/services/rest/record/v1/(\w+)(?:/(\w+))?", a.path)
    objects = {o.lower(): o for o in SYSTEMS["netsuite"]["objects"]}
    if not m or m.group(1).lower() not in objects:
        raise Refused("missing", "Record type '%s' does not exist." % (m.group(1) if m else a.path))
    obj, record = objects[m.group(1).lower()], m.group(2)
    here = "%s/services/rest/record/v1/%s" % (a.root, obj)
    if a.method == "GET":
        a.use(obj)
        if record:
            row = engine.find("netsuite", obj, record)
            if not row:
                raise Refused("missing", "There is no record with that sys_id.")
            return dict({"links": [{"rel": "self", "href": here + "/" + row["id"]}]}, **row)
        where, params = "", []
        if a.get("q"):                           # status IS "Open" AND total GREATER 100
            text = re.sub(r'"([^"]*)"', lambda x: "'%s'" % x.group(1).replace("'", "''"), a.get("q"))
            for said, op in (("GREATER_OR_EQUAL", "ge"), ("LESS_OR_EQUAL", "le"), ("GREATER", "gt"), ("LESS", "lt"), ("ON_OR_AFTER", "ge"), ("ON_OR_BEFORE", "le"), ("AFTER", "gt"), ("BEFORE", "lt"), ("IS_NOT", "ne"), ("EQUAL", "eq"), ("IS", "eq")):
                text = re.sub(r"\b%s\b" % said, op, text)
            text = re.sub(r"(\w+)\s+(CONTAIN|START_WITH)\s+('[^']*')", lambda x: "%s(%s,%s)" % ("contains" if x.group(2) == "CONTAIN" else "startswith", x.group(1), x.group(3)), text)
            where, params = query.odata("netsuite", obj, text)
        limit, offset = a.number("limit", 1000), a.number("offset", 0, 10 ** 6)
        rows, total = engine.select("netsuite", obj, where, params, "", limit, offset)
        # A list names its records; each is read by its id, as in NetSuite.
        return {"links": [], "count": len(rows), "hasMore": offset + len(rows) < total, "offset": offset, "totalResults": total,
                "items": [{"links": [{"rel": "self", "href": here + "/" + r["id"]}], "id": r["id"]} for r in rows]}
    a.use(obj, "Write")
    if a.method == "POST" and not record:
        a.out["Location"] = here + "/" + engine.create("netsuite", obj, a.body())["id"]
    elif a.method in ("PATCH", "DELETE") and record:
        if not (engine.update("netsuite", obj, record, a.body()) if a.method == "PATCH" else engine.delete("netsuite", obj, record)):
            raise Refused("missing", "There is no record with that sys_id.")
    else:
        raise Refused("method", "Method not allowed")
    a.status = 204
    return None


# -- Business Central -----------------------------------------------------------------------------------------------

def businesscentral(a):
    spec, base = SYSTEMS["businesscentral"], "/v2.0/production/api/v2.0"
    root = "%s%s/$metadata" % (a.root, base)
    if a.path == base + "/companies":
        return {"@odata.context": root + "#companies", "value": [{"id": spec["company"], "name": "Company0 Retail", "displayName": "Company0 Retail"}]}
    m = re.fullmatch(re.escape(base) + r"/companies\(([\w-]+)\)/(\w+)(?:\(([\w-]+)\))?(/\$count)?", a.path)
    if not m or m.group(2) not in spec["objects"]:
        raise Refused("missing", "Resource not found for the segment.")
    if m.group(1) != spec["company"]:
        raise Refused("missing", "The company %s was not found." % m.group(1))
    obj, record = m.group(2), m.group(3)
    if a.method == "GET":
        a.use(obj)
        if record:
            row = engine.find("businesscentral", obj, record)
            if not row:
                raise Refused("missing", "Resource %s was not found." % record)
            return dict({"@odata.context": root + "#" + obj + "/$entity"}, **_tagged(row))
        where, params = query.odata("businesscentral", obj, a.get("$filter")) if a.get("$filter") else ("", [])
        rows, total = engine.select("businesscentral", obj, where, params, query.ordering("businesscentral", obj, a.get("$orderby", "")), a.number("$top", 100), a.number("$skip", 0, 10 ** 6))
        if m.group(4):
            a.out["Content-Type"] = "text/plain"
            return str(total)
        wanted = [f.strip() for f in (a.get("$select") or "").split(",") if f.strip()]
        return dict({"@odata.context": root + "#" + obj}, **({"@odata.count": total} if a.get("$count") == "true" else {}),
                    value=[{k: v for k, v in _tagged(r).items() if not wanted or k in wanted or k.startswith("@")} for r in rows])
    a.use(obj, "Write")
    if a.method == "POST" and not record:
        a.status = 201
        return _tagged(engine.create("businesscentral", obj, a.body()))
    if a.method in ("PATCH", "DELETE") and record:
        have = engine.find("businesscentral", obj, record)
        if not have:
            raise Refused("missing", "Resource %s was not found." % record)
        if a.headers.get("If-Match") not in ("*", _tagged(have)["@odata.etag"]):
            raise Refused("bad", "The request needs an If-Match header with the record's current etag.")
        if a.method == "DELETE":
            engine.delete("businesscentral", obj, record)
            a.status = 204
            return None
        return _tagged(engine.update("businesscentral", obj, record, a.body()))
    raise Refused("method", "Method not allowed")


def _tagged(row):
    return dict({"@odata.etag": 'W/"%s"' % engine._hash(engine.dumps(row))[:20]}, **row)


# -- Guidewire: ClaimCenter, PolicyCenter and BillingCenter ------------------------------------------------------------
# One way of asking for all three. Records come in an envelope, a filter is field:operator:value, money
# is an amount with its currency and a word from a list is a code with its name.

GUIDEWIRE = {"claimcenter": "claim", "policycenter": "policy", "billingcenter": "billing"}
INSIDE = {"claimcenter": {"reserves": ("claims", "claimId"), "notes": ("claims", "claimId")}, "policycenter": {"coverages": ("policies", "policyId")}, "billingcenter": {"invoices": ("accounts", "accountId")}}
MONEY = {"amount", "limitAmount", "deductibleAmount", "outstandingAmount", "totalPaid"}
CODES = {"state", "status", "product", "lossType", "costType"}
_GW_OPS = {"eq": "=", "ne": "!=", "lt": "<", "gt": ">", "le": "<=", "ge": ">=", "in": "in", "ni": "not in", "sw": "like", "cn": "like"}


def _enveloped(a, obj, row, here):
    out = {}
    for k, v in row.items():
        if v is None:                          # a field without a value is left out
            continue
        out[k] = {"amount": "%.2f" % v, "currency": data.CURRENCY.lower()} if k in MONEY else {"code": v, "name": insurance.NAMES.get(v, v)} if k in CODES else v
    return {"attributes": out, "checksum": engine._hash(engine.dumps(row))[:32], "links": {"self": {"href": "%s/%s" % (here, row["id"]), "methods": ["get"]}}}


def _gw_filter(system, obj, asked):
    cols, where, params = dict(engine.columns(system, obj)), [], []
    for text in asked:
        parts = text.replace("::", "\0").split(":", 2)
        if len(parts) != 3 or parts[1] not in _GW_OPS:
            raise Refused("bad", "The filter '%s' is not field:operator:value, with one of %s." % (text, ", ".join(_GW_OPS)))
        field, op, v = parts[0], parts[1], parts[2].replace("\0", ":")
        if field not in cols:
            raise Refused("bad", "The field %s cannot be filtered. There is: %s." % (field, ", ".join(cols)), field=field)
        if v == "null" and op in ("eq", "ne"):
            where.append('"%s" is %snull' % (field, "" if op == "eq" else "not "))
            continue
        try:
            values = [{"true": 1, "false": 0}.get(x, x) if field in BOOLEANS else float(x) if cols[field] != "TEXT" else x for x in (v.split(",") if op in ("in", "ni") else [v])]
        except ValueError:
            raise Refused("bad", "%s is a number." % field, field=field)
        if op in ("in", "ni"):
            where.append('"%s" %s (%s)' % (field, _GW_OPS[op], ",".join("?" * len(values))))
        else:
            where.append('"%s" %s ?' % (field, _GW_OPS[op]))
        params += ["%%%s%%" % values[0] if op == "cn" else "%s%%" % values[0] if op == "sw" else values[0]] if op not in ("in", "ni") else values
    return where, params


def guidewire(a):
    base, inside = "/rest/%s/v1" % GUIDEWIRE[a.system], INSIDE[a.system]
    m = re.fullmatch(re.escape(base) + r"/(\w+)(?:/([\w:.-]+)(?:/(\w+))?)?", a.path)
    if not m or m.group(1) in inside or m.group(1) not in SYSTEMS[a.system]["objects"]:
        raise Refused("missing", "No resource was found at path %s" % a.path)
    root, record, tail = m.groups()
    parent = None
    if tail:
        # What belongs to a record is asked for below it, and seen only by who may see the record.
        if not (tail in inside and inside[tail][0] == root) and not (root == "claims" and tail == "submit"):
            raise Refused("missing", "No resource was found at path %s" % a.path)
        a.use(root)
        parent = engine.find(a.system, root, record, "id")
        if not parent:
            raise Refused("missing", "No resource was found at path %s" % a.path)
    if tail == "submit":
        a.use("claims", "Write")
        if a.method != "POST":
            raise Refused("method", "The method %s is not allowed here." % a.method)
        if parent["state"] != "draft":
            raise Refused("bad", "The claim %s has been submitted already." % parent["claimNumber"])
        return {"data": _enveloped(a, "claims", engine.update(a.system, "claims", record, {"state": "open"}), "/claim/v1/claims")}
    obj = tail or root
    here = "/%s/v1/%s" % (GUIDEWIRE[a.system], "%s/%s/%s" % (root, record, tail) if tail else root)
    if a.method == "GET" and record and not tail:
        a.use(obj)
        row = engine.find(a.system, obj, record, "id")
        if not row:
            raise Refused("missing", "No resource was found at path %s" % a.path)
        return {"data": _enveloped(a, obj, row, here)}
    if a.method == "GET":
        a.use(obj)
        asked = [f for f in a.params.get("filter", []) if f]
        where, params = _gw_filter(a.system, obj, [f for f in asked if f != "*none"])
        if obj == "claims" and "*none" not in asked and not any(f.startswith("state:") for f in asked):
            where.append("\"state\" != 'closed'")
        if parent:
            where.append('"%s" = ?' % inside[tail][1])
            params.append(parent["id"])
        order = ", ".join("%s %s" % (f.strip().lstrip("-"), "desc" if f.strip().startswith("-") else "asc") for f in (a.get("sort") or "").split(",") if f.strip() and f.strip() != "*none")
        rows, total = engine.select(a.system, obj, " and ".join(where), params, query.ordering(a.system, obj, order) if order else "", max(1, a.number("pageSize", 25, 100)), a.number("pageOffset", 0, 10 ** 6))
        out = {"count": len(rows), "data": [_enveloped(a, obj, r, here) for r in rows], "links": {"self": {"href": here, "methods": ["get"]}}}
        return dict(out, total=min(total, 1000)) if a.get("includeTotal") == "true" else out
    a.use(obj, "Write")
    body = a.body()
    given = (body.get("data") or {}).get("attributes") if isinstance(body, dict) and isinstance(body.get("data"), dict) else None
    if not isinstance(given, dict):
        raise Refused("bad", "The body needs its fields in data.attributes.")
    given = {k: v.get("amount") if k in MONEY and isinstance(v, dict) else v.get("code") if k in CODES and isinstance(v, dict) else v for k, v in given.items()}
    if obj == "claims" and "state" in given:
        raise Refused("bad", "The field state cannot be set. A draft claim is opened by submitting it.", field="state")
    if a.method == "POST" and (tail or not record):
        a.status = 201
        row = engine.create(a.system, obj, dict(given, **({inside[tail][1]: parent["id"]} if parent else {})))
    elif a.method == "PATCH" and record and not tail:
        row = engine.update(a.system, obj, record, given)
        if not row:
            raise Refused("missing", "No resource was found at path %s" % a.path)
    else:
        raise Refused("method", "The method %s is not allowed here." % a.method)
    return {"data": _enveloped(a, obj, row, here)}


# -- the warehouses ---------------------------------------------------------------------------------------------------

def _kind(values):
    kinds = {type(v) for v in values if v is not None}
    if kinds and kinds <= {int}:
        return "int"
    if kinds and kinds <= {int, float}:
        return "float"
    if kinds == {str} and all(re.fullmatch(r"\d{4}-\d\d-\d\d", v) for v in values if v is not None):
        return "date"
    return "text"


def _kinds(cols, rows):
    return [_kind([r[i] for r in rows]) for i in range(len(cols))]


def _tables(a, schema=None):
    return [o for o in SYSTEMS[a.system]["objects"] if a.may(o) and (schema is None or o.split(".")[0].lower() == schema.lower())]


_STATEMENTS = {}


def _kept(a, answer):
    """An answer is kept for its id to be asked for again, by the account that asked."""
    number = engine.core.new_id("", 12)
    for old in list(_STATEMENTS)[:-200]:
        _STATEMENTS.pop(old, None)
    key = "%s-%s" % ("01f0a1b2-c3d4-1e5f-8a9b", number) if a.system == "databricks" else "01b2c3d4-0000-%s" % number if a.system == "snowflake" else "job_" + number
    _STATEMENTS[key] = (a.account["id"], answer)
    return key


def _again(a, key):
    who, answer = _STATEMENTS.get(key, (None, None))
    if who != a.account["id"]:
        raise Refused("missing", "The statement %s was not found." % key)
    return answer


def databricks(a):
    spec = SYSTEMS["databricks"]
    if a.path == "/api/2.0/sql/warehouses":
        return {"warehouses": [{"id": spec["warehouse"], "name": "Reporting", "state": "RUNNING", "cluster_size": "Small"}]}
    m = re.fullmatch(r"/api/2\.1/unity-catalog/(catalogs|schemas|tables)(?:/([\w.]+))?", a.path)
    if m:
        kinds = {"TEXT": "string", "REAL": "double", "INTEGER": "bigint"}

        def described(o):
            sch, name = o.split(".")
            return {"name": name, "catalog_name": "main", "schema_name": sch, "table_type": "MANAGED", "full_name": "main." + o, "comment": spec["objects"][o]["about"],
                    "columns": [{"name": n, "type_text": kinds[t], "position": i} for i, (n, t) in enumerate(engine.columns("databricks", o))]}
        if m.group(1) == "catalogs":
            return {"catalogs": [{"name": "main", "comment": "Company0"}]}
        if m.group(1) == "schemas":
            return {"schemas": [{"name": s, "catalog_name": "main", "full_name": "main." + s} for s in dict.fromkeys(o.split(".")[0] for o in _tables(a))]}
        if m.group(2):
            obj = m.group(2).replace("main.", "", 1)
            if obj not in spec["objects"]:
                raise Refused("missing", "Table '%s' does not exist." % m.group(2))
            return described(a.use(obj))
        return {"tables": [described(o) for o in _tables(a, a.get("schema_name"))]}
    if a.path == "/api/2.0/sql/statements" and a.method == "POST":
        body = a.body()
        if not body.get("statement") or not body.get("warehouse_id"):
            raise Refused("bad", "statement and warehouse_id are required.")
        if body["warehouse_id"] != spec["warehouse"]:
            raise Refused("missing", "Endpoint %s was not found." % body["warehouse_id"])
        try:
            cols, rows, more = engine.warehouse("databricks", str(body["statement"]), a.may, body.get("schema"))
            names = {"int": "BIGINT", "float": "DOUBLE", "date": "DATE", "text": "STRING"}
            answer = {"status": {"state": "SUCCEEDED"}, "manifest": {"format": "JSON_ARRAY", "schema": {"column_count": len(cols), "columns": [{"name": c, "type_name": names[k], "type_text": names[k], "position": i} for i, (c, k) in enumerate(zip(cols, _kinds(cols, rows)))]},
                                                                     "total_row_count": len(rows), "truncated": more}, "result": {"chunk_index": 0, "row_offset": 0, "row_count": len(rows), "data_array": [[None if v is None else str(v) for v in r] for r in rows]}}
        except Refused as exc:
            # Databricks answers 200 and says in the state that the statement failed.
            code = "PERMISSION_DENIED" if exc.kind == "forbidden" else "BAD_REQUEST"
            text = "[INSUFFICIENT_PERMISSIONS] %s" % exc.message if exc.kind == "forbidden" else "[TABLE_OR_VIEW_NOT_FOUND] %s" % exc.message if "no such table" in exc.message else "[PARSE_SYNTAX_ERROR] %s" % exc.message
            answer = {"status": {"state": "FAILED", "error": {"error_code": code, "message": text}}}
            a.object, a.outcome, a.detail = exc.extra.get("object", ""), "refused" if exc.kind == "forbidden" else "error", text
        key = _kept(a, answer)
        answer["statement_id"] = key
        return answer
    m = re.fullmatch(r"/api/2\.0/sql/statements/([\w-]+)", a.path)
    if m:
        return _again(a, m.group(1))
    raise Refused("missing", "No API found for '%s %s'" % (a.method, a.path))


def snowflake(a):
    spec = SYSTEMS["snowflake"]
    if a.path == "/api/v2/databases":
        return [{"name": "ANALYTICS", "kind": "PERMANENT"}]
    m = re.fullmatch(r"/api/v2/databases/ANALYTICS/schemas(?:/(\w+)/tables)?", a.path, re.I)
    if m:
        if m.group(1):
            return [{"name": o.split(".")[1], "database_name": "ANALYTICS", "schema_name": o.split(".")[0], "comment": spec["objects"][o]["about"],
                     "columns": [{"name": n, "datatype": {"TEXT": "VARCHAR", "REAL": "FLOAT", "INTEGER": "NUMBER"}[t]} for n, t in engine.columns("snowflake", o)]} for o in _tables(a, m.group(1))]
        return [{"name": s, "database_name": "ANALYTICS"} for s in dict.fromkeys(o.split(".")[0] for o in _tables(a))]
    if a.path == "/api/v2/statements" and a.method == "POST":
        body = a.body()
        if not body.get("statement"):
            raise Refused("bad", "The statement is missing.")
        cols, rows, _ = engine.warehouse("snowflake", str(body["statement"]), a.may, body.get("schema"))
        names = {"int": "fixed", "float": "real", "date": "date", "text": "text"}
        answer = {"code": "090001", "message": "Statement executed successfully.", "sqlState": "00000",
                  "resultSetMetaData": {"numRows": len(rows), "format": "jsonv2", "partitionInfo": [{"rowCount": len(rows)}],
                                        "rowType": [{"name": c.upper(), "type": names[k], "nullable": True} for c, k in zip(cols, _kinds(cols, rows))]},
                  "data": [[None if v is None else str(v) for v in r] for r in rows]}
        answer["statementHandle"] = _kept(a, answer)
        answer["statementStatusUrl"] = "/api/v2/statements/" + answer["statementHandle"]
        return answer
    m = re.fullmatch(r"/api/v2/statements/([\w-]+)", a.path)
    if m:
        return _again(a, m.group(1))
    raise Refused("missing", "The requested resource does not exist.")


def bigquery(a):
    spec = SYSTEMS["bigquery"]
    m = re.fullmatch(r"/bigquery/v2/projects(?:/([\w-]+)(?:/(.*))?)?", a.path)
    if not m:
        raise Refused("missing", "Not found: %s" % a.path)
    project, rest = m.group(1), m.group(2) or ""
    if not project:
        return {"kind": "bigquery#projectList", "projects": [{"id": spec["catalog"], "friendlyName": "Company0 analytics"}]}
    if project != spec["catalog"]:
        raise Refused("forbidden", "Access Denied: Project %s: the account has no access to it." % project)
    if rest == "queries" and a.method == "POST":
        body = a.body()
        if body.get("useLegacySql", False):
            raise Refused("bad", "Only GoogleSQL is simulated. Set useLegacySql to false.")
        cols, rows, _ = engine.warehouse("bigquery", str(body.get("query") or ""), a.may, (body.get("defaultDataset") or {}).get("datasetId"), min(int(body.get("maxResults") or 1000), 1000))
        answer = _bigrows(cols, rows, "bigquery#queryResponse")
        answer.update(jobComplete=True, cacheHit=False, totalBytesProcessed=str(len(rows) * 64))
        answer["jobReference"] = {"projectId": project, "jobId": _kept(a, answer), "location": "EU"}
        return answer
    m = re.fullmatch(r"queries/(\w+)", rest)
    if m:
        return _again(a, m.group(1))
    m = re.fullmatch(r"datasets(?:/(\w+)(?:/tables(?:/(\w+)(/data)?)?)?)?", rest)
    if not m:
        raise Refused("missing", "Not found: %s" % a.path)
    dataset, name, rows_wanted = m.groups()
    if not dataset:
        return {"kind": "bigquery#datasetList", "datasets": [{"id": "%s:%s" % (project, d), "datasetReference": {"projectId": project, "datasetId": d}} for d in dict.fromkeys(o.split(".")[0] for o in _tables(a))]}
    if not any(o.split(".")[0] == dataset for o in spec["objects"]):
        raise Refused("missing", "Not found: Dataset %s:%s" % (project, dataset))
    if not name:
        held = _tables(a, dataset)
        return {"kind": "bigquery#tableList", "totalItems": len(held), "tables": [{"id": "%s:%s" % (project, o), "type": "TABLE", "tableReference": {"projectId": project, "datasetId": dataset, "tableId": o.split(".")[1]}} for o in held]}
    obj = "%s.%s" % (dataset, name)
    if obj not in spec["objects"]:
        raise Refused("missing", "Not found: Table %s:%s" % (project, obj))
    a.use(obj)
    if rows_wanted:
        cols, rows, _ = engine.ask("bigquery", 'select * from "%s" limit %d offset %d' % (table(obj), a.number("maxResults", 100), a.number("startIndex", 0, 10 ** 6)), (), a.may)
        out = _bigrows(cols, rows, "bigquery#tableDataList")
        out.pop("schema")
        out["totalRows"] = str(engine.select("bigquery", obj, limit=1)[1])
        return out
    kinds = {"TEXT": "STRING", "REAL": "FLOAT", "INTEGER": "INTEGER"}
    return {"kind": "bigquery#table", "id": "%s:%s" % (project, obj), "description": spec["objects"][obj]["about"], "numRows": str(engine.select("bigquery", obj, limit=1)[1]),
            "schema": {"fields": [{"name": n, "type": kinds[t], "mode": "NULLABLE"} for n, t in engine.columns("bigquery", obj)]}}


def _bigrows(cols, rows, kind):
    names = {"int": "INTEGER", "float": "FLOAT", "date": "DATE", "text": "STRING"}
    return {"kind": kind, "schema": {"fields": [{"name": c, "type": names[k], "mode": "NULLABLE"} for c, k in zip(cols, _kinds(cols, rows))]},
            "totalRows": str(len(rows)), "rows": [{"f": [{"v": None if v is None else str(v)} for v in r]} for r in rows]}


DIALECTS = {"salesforce": salesforce, "sap": sap, "servicenow": servicenow, "workday": workday, "coupa": coupa, "netsuite": netsuite,
            "businesscentral": businesscentral, "databricks": databricks, "snowflake": snowflake, "bigquery": bigquery,
            "claimcenter": guidewire, "policycenter": guidewire, "billingcenter": guidewire}
assert set(DIALECTS) == set(SYSTEMS) and data.CURRENCY
