"""Core systems: ten enterprise systems to point an agent at.

    /systems/<system>/…       the system's own REST interface, in the vendor's shape
    /systems/<system>/mcp     the same system as MCP tools
    /api/systems              what a person does: accounts, records, faults, activity

An account belongs to one system and holds permissions such as Invoice.Read. Both doors open with
the same account and refuse the same things, and everything asked is written down.
"""

import json
import time
import urllib.parse

from .. import core, rest_area, route
from ..core import fail, ok
from . import data, dialects, engine, query, tools
from .catalogue import SYSTEMS, WAREHOUSES, scopes_of
from .engine import Refused

MCP_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
OUTCOME = {"unauthenticated": "refused", "forbidden": "refused", "rate": "fault", "down": "fault"}


def _root(handler, system):
    return "%s://%s/systems/%s" % (handler.headers.get("X-Forwarded-Proto") or "http", handler.headers.get("Host") or "localhost", system)


# -- the two doors -------------------------------------------------------------------------------

@route("/systems/")
def _endpoint(handler, method, path, rest, raw):
    system, _, tail = rest.partition("/")
    if system not in SYSTEMS:
        return core.reply_json(handler, 404, {"error": "There is no simulated system called %s. There is: %s" % (system, ", ".join(SYSTEMS))})
    tail = "/" + urllib.parse.unquote(tail.split("?")[0]).rstrip("/")
    if tail == "/mcp":
        return _mcp(handler, system, method, raw)
    started, account, split = time.time(), None, urllib.parse.urlsplit(handler.path)
    said = "%s %s%s" % (method, tail, "?" + urllib.parse.unquote_plus(split.query) if split.query else "")
    ask, outcome, detail = None, "ok", ""
    try:
        if tail == SYSTEMS[system]["token"]:
            said = "POST " + tail
            if method != "POST":
                raise Refused("method", "POST the client credentials here.")
            try:
                account, payload = dialects.token_request(system, handler.headers, raw)
            except Refused as exc:
                # OAuth has its own error shape, the same at every vendor.
                status = 401 if exc.kind == "unauthenticated" else 400
                engine.note(system, None, "rest", said, "", status, "refused", exc.message, _ms(started))
                return core.reply_json(handler, status, {"error": exc.message, "error_description": "The client credentials are not valid." if status == 401 else "Only client_credentials is offered."})
            if system == "salesforce":
                payload = dict(payload, instance_url=_root(handler, system), id=_root(handler, system) + "/id", issued_at=str(int(time.time() * 1000)))
                payload.pop("expires_in")
            engine.note(system, account, "rest", said, "", 200, "ok", "Signed in", _ms(started))
            return core.reply_json(handler, 200, payload, {"Cache-Control": "no-store"})
        account = dialects.sign_in(system, handler.headers, "rest")
        engine.meet_fault(system)
        ask = dialects.Ask(system, method, tail, urllib.parse.parse_qs(split.query, keep_blank_values=True), handler.headers, raw, _root(handler, system), account)
        payload = dialects.DIALECTS[system](ask)
        status, headers = ask.status, ask.out
        outcome, detail = getattr(ask, "outcome", "ok"), getattr(ask, "detail", "")
    except Refused as exc:
        account = account or exc.extra.get("account")
        status, payload, headers = dialects.error(system, exc)
        if ask:
            headers = dict(ask.out, **headers)
            headers.pop("Content-Type", None)
            ask.object = ask.object or exc.extra.get("object", "")
        outcome, detail = OUTCOME.get(exc.kind, "error"), exc.message
    if raw and method == "POST" and ask and not tail.endswith(("/token",)):
        said += " " + _statement(raw)
    engine.note(system, account, "rest", said.strip(), ask.object if ask else "", status, outcome, detail, _ms(started))
    if payload is None:
        return core.reply_raw(handler, status, b"", "application/json", headers)
    ctype = headers.pop("Content-Type", None)
    if ctype:
        return core.reply_raw(handler, status, payload.encode(), ctype, headers)
    core.reply_json(handler, status, payload, headers)


def _statement(raw):
    """What a body asks, for the activity page: a query's text, or the record sent."""
    try:
        body = json.loads(raw)
        return str(next((body[k] for k in ("statement", "query", "q") if k in body), None) or engine.dumps(body))
    except (ValueError, TypeError):
        return ""


def _ms(started):
    return int((time.time() - started) * 1000)


def _mcp(handler, system, method, raw):
    if method != "POST":
        return core.reply_json(handler, 405, {"error": "POST JSON-RPC here."}, {"Allow": "POST"})
    started = time.time()
    try:
        message = json.loads(raw or b"{}")
    except ValueError:
        return core.reply_json(handler, 400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
    try:
        account = dialects.sign_in(system, handler.headers, "mcp")
    except Refused as exc:
        engine.note(system, exc.extra.get("account"), "mcp", _asked(message), "", 401, "refused", exc.message, _ms(started))
        return core.reply_json(handler, 401, {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": exc.message}}, {"WWW-Authenticate": 'Bearer realm="%s"' % system})
    many = isinstance(message, list)
    answers = [a for a in (_answer(system, account, m) for m in (message if many else [message])) if a]
    if not answers:
        return core.reply_raw(handler, 202, b"", "application/json")
    out = answers if many else answers[0]
    accept = handler.headers.get("Accept", "")
    if "text/event-stream" in accept and "application/json" not in accept:
        return core.reply_raw(handler, 200, ("event: message\ndata: %s\n\n" % engine.dumps(out)).encode(), "text/event-stream")
    core.reply_json(handler, 200, out)


def _asked(m):
    m = m if isinstance(m, dict) else {}
    p = m.get("params") if isinstance(m.get("params"), dict) else {}
    return str(p.get("name") or "") if m.get("method") == "tools/call" else str(m.get("method") or "")


def _answer(system, account, m):
    if not isinstance(m, dict) or not m.get("method"):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    rid, params = m.get("id"), m.get("params") if isinstance(m.get("params"), dict) else {}
    if rid is None:
        return None

    def result(v):
        return {"jsonrpc": "2.0", "id": rid, "result": v}
    if m["method"] == "initialize":
        asked = params.get("protocolVersion")
        return result({"protocolVersion": asked if asked in MCP_VERSIONS else MCP_VERSIONS[1], "capabilities": {"tools": {"listChanged": False}},
                       "serverInfo": {"name": system, "title": SYSTEMS[system]["name"], "version": "1.0.0"},
                       "instructions": "%s, %s. Call %s_describe first to see what this account may use." % (SYSTEMS[system]["name"], SYSTEMS[system]["kind"], system)})
    if m["method"] == "ping":
        return result({})
    if m["method"] == "tools/list":
        listed = tools.listing(system)
        engine.note(system, account, "mcp", "tools/list", "", 200, "ok", "%d tools" % len(listed))
        return result({"tools": listed})
    if m["method"] != "tools/call":
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found: %s" % m["method"]}}
    name, args, started = str(params.get("name") or ""), params.get("arguments") or {}, time.time()
    said = "%s %s" % (name, engine.dumps(args) if args else "")
    if name not in [t["name"] for t in tools.listing(system)]:
        engine.note(system, account, "mcp", said.strip(), "", 404, "error", "Unknown tool", _ms(started))
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Unknown tool: %s" % name}}
    try:
        engine.meet_fault(system)
        obj, out = tools.call(account, name, args)
    except Refused as exc:
        engine.note(system, account, "mcp", said.strip(), exc.extra.get("object", ""), dialects.STATUS[exc.kind], OUTCOME.get(exc.kind, "error"), exc.message, _ms(started))
        return result({"content": [{"type": "text", "text": exc.message}], "isError": True})
    engine.note(system, account, "mcp", said.strip(), obj, 200, "ok", "", _ms(started))
    return result({"content": [{"type": "text", "text": engine.dumps(out)}], "structuredContent": out, "isError": False})


# -- the console's side ---------------------------------------------------------------------------

def view(system, host, counts=None, full=False):
    spec, seen = SYSTEMS[system], (counts if counts is not None else engine.counts()).get(system, {})
    address = "http://%s/systems/%s" % (host, system)
    out = {"id": system, "name": spec["name"], "kind": spec["kind"], "api": spec["api"], "address": address, "mcp": address + "/mcp", "token": address + spec["token"], "signin": spec["signin"],
           "try": spec["try"], "scopes": scopes_of(system), "accounts": len(engine.accounts(system)), "calls": seen.get("calls", 0), "refused": seen.get("refused", 0) or 0, "last": seen.get("last"),
           "fault": engine.fault(system), "queryLanguage": spec.get("sql") or ("SOQL" if system == "salesforce" else None)}
    if full:
        out["objects"] = [{"id": o, "tool": s["tool"], "about": s["about"], "scope": s["scope"], "write": s["write"], "count": engine.select(system, o, limit=1)[1], "fields": [c for c, _ in engine.columns(system, o)]}
                          for o, s in spec["objects"].items()]
        out["tools"] = [{"name": t["name"], "description": t["description"]} for t in tools.listing(system)]
    return out


def _number(q, name, default, top):
    try:
        return max(0, min(int((q.get(name) or [default])[0]), top))
    except (TypeError, ValueError):
        return default


@rest_area("systems")
def _rest(method, rest, body, q, host):
    try:
        return _rest_answer(method, rest, body or {}, q or {}, host)
    except Refused as exc:
        return fail(404 if exc.kind == "missing" else 400, exc.message)


def _rest_answer(method, rest, body, q, host):
    if not rest and method == "GET":
        counts = engine.counts()
        return ok({"systems": [view(s, host, counts) for s in SYSTEMS], "company": "Company0", "today": data.TODAY.isoformat()})
    if rest and rest[0] == "accounts":
        if len(rest) == 1 and method == "GET":
            return ok({"accounts": [engine.account_view(a) for a in engine.accounts((q.get("system") or [None])[0])]})
        if len(rest) == 1 and method == "POST":
            account, secret = engine.new_account(body.get("system"), body.get("name"), body.get("scopes"))
            return ok({"account": engine.account_view(account), "secret": secret}, message="Copy the secret now. It is not shown again.")
        if len(rest) == 2 and method == "PUT":
            account, secret = engine.change_account(rest[1], body)
            return ok(dict({"account": engine.account_view(account)}, **({"secret": secret} if secret else {})))
        if len(rest) == 2 and method == "DELETE":
            return ok(removed=True) if engine.drop_account(rest[1]) else fail(404, "There is no account %s." % rest[1])
    if rest == ["activity"]:
        if method == "GET":
            first = lambda k: (q.get(k) or [None])[0]
            return ok({"activity": engine.activity(first("system"), first("account"), first("outcome"), _number(q, "since", 0, 10 ** 12), _number(q, "limit", 200, 1000))})
        if method == "DELETE":
            return ok(removed=engine.clear_activity())
    if rest and rest[0] in SYSTEMS:
        system = rest[0]
        if len(rest) == 1 and method == "GET":
            return ok({"system": view(system, host, full=True), "accounts": [engine.account_view(a) for a in engine.accounts(system)]})
        if len(rest) == 3 and rest[1] == "records" and method == "GET":
            obj = rest[2]
            if obj not in SYSTEMS[system]["objects"]:
                return fail(404, "%s holds no %s." % (SYSTEMS[system]["name"], obj))
            cols, text = [c for c, _ in engine.columns(system, obj)], (q.get("search") or [""])[0].strip()
            where = " or ".join('cast("%s" as text) like ?' % c for c in cols) if text else ""
            rows, total = engine.select(system, obj, where, ["%%%s%%" % text] * len(cols) if text else [], "", _number(q, "limit", 50, 200) or 50, _number(q, "offset", 0, 10 ** 6))
            return ok({"fields": cols, "records": rows, "total": total})
        if rest[1:] == ["fault"] and method == "PUT":
            return ok({"fault": engine.set_fault(system, body.get("mode"), body.get("times"))})
        if rest[1:] == ["reset"] and method == "POST":
            engine.fill(system)
            return ok(message="%s is back to its first records." % SYSTEMS[system]["name"])
    return fail(404, "No such route: %s /api/systems/%s" % (method, "/".join(rest)))


__all__ = ["SYSTEMS", "WAREHOUSES", "query"]
