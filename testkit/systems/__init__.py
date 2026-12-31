"""Core systems: sixteen enterprise systems to point an agent at.

    /systems/<system>/…       the system's own REST interface, in the vendor's shape
    /systems/<system>/mcp     the same system as MCP tools
    /api/systems              what a person does: accounts, sign-in apps, records, faults, activity

An account belongs to one system and holds permissions such as Invoice.Read. Both doors open with
the same account and refuse the same things, and everything asked is written down.

An application reaches a system the way it would reach the real one, with nothing in between:
its server with a client account of its own (client credentials, Basic or a key), or a page in a
person's browser with that person's own sign-in (authorization code with PKCE, through a sign-in
app whose origins the system's CORS answers let through).
"""

import html

import json
import time
import urllib.parse

from .. import core, rest_area, route
from ..core import fail, ok
from . import data, dialects, engine, query, runs, tools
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
    try:
        return _serve(handler, system, method, tail, raw)
    finally:
        engine.leave()                # the thread serves other requests, which are not this run's


def _serve(handler, system, method, tail, raw):
    if tail == "/mcp":
        return _mcp(handler, system, method, raw)
    if SYSTEMS[system]["authorize"] and tail == SYSTEMS[system]["authorize"]:
        return _authorize(handler, system, method, raw)
    origin = handler.headers.get("Origin")
    allowed = bool(origin) and engine.origin_allowed(system, origin)
    if method == "OPTIONS":
        if not allowed:
            return core.reply_json(handler, 403, {"error": "%s does not let pages on %s call it. Add the origin to one of its sign-in apps." % (SYSTEMS[system]["name"], origin or "an unnamed origin")})
        asked = [h.strip() for h in (handler.headers.get("Access-Control-Request-Headers") or "").split(",") if h.strip()]
        return core.reply_raw(handler, 204, b"", "text/plain", dict(_cors(origin), **{
            "Access-Control-Allow-Methods": "GET, POST, PATCH, PUT, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": ", ".join(dict.fromkeys(["Authorization", "Content-Type", "Accept"] + asked)),
            "Access-Control-Max-Age": "600"}))
    # Every answer below carries the CORS headers when the page's origin is let through; one from
    # any other origin is answered all the same, and the browser keeps it from the page.
    handler.cors_headers = _cors(origin) if allowed else None
    try:
        return _door(handler, system, method, tail, raw)
    finally:
        handler.cors_headers = None


def _cors(origin):
    return {"Access-Control-Allow-Origin": origin, "Vary": "Origin",
            "Access-Control-Expose-Headers": "Location, ETag, X-CSRF-Token, Retry-After, Sforce-Limit-Info, X-Total-Count"}


def _door(handler, system, method, tail, raw):
    """The system's own REST interface: the token endpoint, then everything a signed-in account asks."""
    via = "browser" if handler.headers.get("Origin") else "rest"
    started, account, split, denied = time.time(), None, urllib.parse.urlsplit(handler.path), ""
    said = "%s %s%s" % (method, tail, "?" + urllib.parse.unquote_plus(split.query) if split.query else "")
    ask, outcome, detail = None, "ok", ""
    try:
        if SYSTEMS[system]["token"] and tail == SYSTEMS[system]["token"]:
            said = "POST " + tail
            if method != "POST":
                raise Refused("method", "POST the client credentials here.")
            try:
                account, payload = runs.token(handler, system) or dialects.token_request(system, handler.headers, raw)
            except Refused as exc:
                # OAuth has its own error shape, the same at every vendor.
                status = 401 if exc.kind == "unauthenticated" else 400
                described = exc.extra.get("description") or ("The client credentials are not valid." if status == 401 else "Only client_credentials and authorization_code are offered.")
                engine.note(system, None, via, said, "", status, "refused", "%s: %s" % (exc.message, described), _ms(started))
                return core.reply_json(handler, status, {"error": exc.message, "error_description": described})
            if system == "salesforce":
                payload = dict(payload, instance_url=_root(handler, system), id=_root(handler, system) + "/id", issued_at=str(int(time.time() * 1000)))
                payload.pop("expires_in")
            engine.note(system, account, via, said, "", 200, "ok", "Signed in as a person" if engine.is_person(account) else "Signed in", _ms(started))
            return core.reply_json(handler, 200, payload, {"Cache-Control": "no-store"})
        account = runs.sign_in(handler, system, "rest")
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
        outcome, detail, denied = OUTCOME.get(exc.kind, "error"), exc.message, runs.no(exc)
    if raw and method == "POST" and ask and not tail.endswith(("/token",)):
        said += " " + _statement(raw)
    engine.note(system, account, via, said.strip(), ask.object if ask else "", status, outcome, detail, _ms(started))
    runs.saw(system, "%s %s" % (method, tail), {"query": dict(urllib.parse.parse_qsl(split.query)), "body": _sent(raw)}, payload, status, status >= 400, denied, ask.object if ask else "", via, _ms(started))
    if payload is None:
        return core.reply_raw(handler, status, b"", "application/json", headers)
    ctype = headers.pop("Content-Type", None)
    if ctype:
        return core.reply_raw(handler, status, payload.encode(), ctype, headers)
    core.reply_json(handler, status, payload, headers)


# -- a person's sign-in ------------------------------------------------------------------------------

_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in to %(name)s</title><style>
body{font:15px/1.45 system-ui,sans-serif;background:#f3f4f6;color:#1f2933;margin:0;display:grid;place-items:center;min-height:100vh}
form,.box{background:#fff;border:1px solid #d9dde3;border-radius:8px;padding:28px 30px;width:320px}
h1{font-size:19px;margin:0 0 4px}p{margin:0 0 16px;color:#52606d;font-size:13.5px}label{display:block;font-size:13px;margin:12px 0 4px}
input[type=email],input[type=password]{width:100%%;box-sizing:border-box;padding:8px 9px;border:1px solid #c4cad3;border-radius:5px;font:inherit}
button{margin-top:18px;width:100%%;padding:9px;border:0;border-radius:5px;background:#1f4fd1;color:#fff;font:inherit;cursor:pointer}
.no{color:#b42318;background:#fef3f2;border-radius:5px;padding:7px 9px;margin:0 0 10px;font-size:13px}</style></head><body>%(body)s</body></html>"""


def _form(raw):
    try:
        return {k: v[0] for k, v in urllib.parse.parse_qs((raw or b"").decode("utf-8", "replace")).items()}
    except Exception:  # noqa: BLE001 — a body that is not a form is an empty one
        return {}


def _page(handler, status, system, body):
    out = _PAGE % {"name": html.escape(SYSTEMS[system]["name"]), "body": body}
    core.reply_raw(handler, status, out.encode(), "text/html; charset=utf-8", {"Cache-Control": "no-store", "X-Frame-Options": "DENY"})


def _back(redirect_uri, **params):
    return redirect_uri + ("&" if "?" in redirect_uri else "?") + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})


def _authorize(handler, system, method, raw):
    """The system's own sign-in page. An app sends the person here with its client id, the address
    to come back to and a PKCE challenge; the person signs in with their own email and password,
    and the app is sent a code it trades for a token on the person's behalf."""
    if method not in ("GET", "POST"):
        return core.reply_json(handler, 405, {"error": "Open this page, or post the sign-in form to it."}, {"Allow": "GET, POST"})
    p = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(handler.path).query))
    if method == "POST":
        p.update(_form(raw))
    name = SYSTEMS[system]["name"]
    app = engine.app_by_client(system, p.get("client_id"))
    # Until the app and its address are known, nothing can be sent back: the person is told here.
    if not app:
        return _page(handler, 400, system, '<div class="box"><h1>This app is not known</h1><p>%s has no sign-in app with the client id %s.</p></div>'
                     % (html.escape(name), html.escape(p.get("client_id") or "(none)")))
    redirect_uri = p.get("redirect_uri") or ""
    if redirect_uri not in app["redirectUris"]:
        return _page(handler, 400, system, '<div class="box"><h1>This address is not registered</h1><p>%s may send a person back only to an address it was registered with.</p></div>'
                     % html.escape(app["name"]))
    state = p.get("state")
    if p.get("response_type") != "code":
        return core.reply_raw(handler, 302, b"", "text/plain", {"Location": _back(redirect_uri, error="unsupported_response_type", state=state)})
    if not p.get("code_challenge") or p.get("code_challenge_method") != "S256":
        return core.reply_raw(handler, 302, b"", "text/plain", {"Location": _back(redirect_uri, error="invalid_request",
                              error_description="A page signs a person in with PKCE: send code_challenge with code_challenge_method=S256.", state=state)})
    problem = ""
    if method == "POST":
        person = engine.by_person(system, p.get("email"), p.get("password"))
        if person and person["active"]:
            code = engine.issue_code(person, app, redirect_uri, p["code_challenge"])
            engine.note(system, person, "browser", "Signed in on the sign-in page for %s" % app["name"], "", 302, "ok", "Code sent back to %s" % redirect_uri)
            return core.reply_raw(handler, 302, b"", "text/plain", {"Location": _back(redirect_uri, code=code, state=state), "Cache-Control": "no-store"})
        problem = "This person is switched off." if person else "The email or the password is not right."
        engine.note(system, person, "browser", "Sign-in for %s" % app["name"], "", 401, "refused", problem)
    keep = "".join('<input type="hidden" name="%s" value="%s">' % (k, html.escape(p.get(k) or "", quote=True))
                   for k in ("response_type", "client_id", "redirect_uri", "state", "scope", "code_challenge", "code_challenge_method"))
    body = ('<form method="post"><h1>Sign in to %s</h1><p>Simulated. %s is asking to use %s as you.</p>%s'
            '<label for="email">Email</label><input id="email" name="email" type="email" autocomplete="username" value="%s" required>'
            '<label for="password">Password</label><input id="password" name="password" type="password" autocomplete="current-password" required>%s'
            '<button type="submit">Sign in</button></form>') % (
        html.escape(name), html.escape(app["name"]), html.escape(name), '<div class="no">%s</div>' % html.escape(problem) if problem else "",
        html.escape(p.get("email") or "", quote=True), keep)
    return _page(handler, 401 if problem else 200, system, body)


def _sent(raw):
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return raw.decode("utf-8", "replace")[:2000]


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
        account = runs.sign_in(handler, system, "mcp")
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
        runs.saw(system, name, args, {"error": exc.message}, dialects.STATUS[exc.kind], True, runs.no(exc), exc.extra.get("object", ""), "mcp", _ms(started))
        return result({"content": [{"type": "text", "text": exc.message}], "isError": True})
    engine.note(system, account, "mcp", said.strip(), obj, 200, "ok", "", _ms(started))
    runs.saw(system, name, args, out, 200, False, "", obj, "mcp", _ms(started))
    return result({"content": [{"type": "text", "text": engine.dumps(out)}], "structuredContent": out, "isError": False})


# -- the console's side ---------------------------------------------------------------------------

def view(system, host, counts=None, full=False):
    spec, seen = SYSTEMS[system], (counts if counts is not None else engine.counts()).get(system, {})
    address = "http://%s/systems/%s" % (host, system)
    out = {"id": system, "name": spec["name"], "kind": spec["kind"], "api": spec["api"], "address": address, "mcp": address + "/mcp", "token": address + spec["token"] if spec["token"] else None, "authorize": address + spec["authorize"] if spec["authorize"] else None, "key": spec.get("key"), "signin": spec["signin"],
           "try": spec["try"], "scopes": scopes_of(system), "accounts": len(engine.accounts(system)), "apps": len(engine.apps(system)), "calls": seen.get("calls", 0), "refused": seen.get("refused", 0) or 0, "last": seen.get("last"),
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
            account, secret = engine.new_account(body.get("system"), body.get("name"), body.get("scopes"), body.get("kind"), body.get("email"), body.get("password"))
            return ok({"account": engine.account_view(account), "secret": secret},
                      message="Copy the %s now. It is not shown again." % ("password" if engine.is_person(account) else "secret"))
        if len(rest) == 2 and method == "PUT":
            account, secret = engine.change_account(rest[1], body)
            return ok(dict({"account": engine.account_view(account)}, **({"secret": secret} if secret else {})))
        if len(rest) == 2 and method == "DELETE":
            return ok(removed=True) if engine.drop_account(rest[1]) else fail(404, "There is no account %s." % rest[1])
    if rest and rest[0] == "apps":
        if len(rest) == 1 and method == "GET":
            return ok({"apps": [engine.app_view(a) for a in engine.apps((q.get("system") or [None])[0])]})
        if len(rest) == 1 and method == "POST":
            return ok({"app": engine.app_view(engine.new_app(body.get("system"), body.get("name"), body.get("redirectUris"), body.get("origins")))})
        if len(rest) == 2 and method in ("PUT", "PATCH"):
            return ok({"app": engine.app_view(engine.change_app(rest[1], body))})
        if len(rest) == 2 and method == "DELETE":
            return ok(removed=True) if engine.drop_app(rest[1]) else fail(404, "There is no sign-in app %s." % rest[1])
    if rest == ["activity"]:
        if method == "GET":
            first = lambda k: (q.get(k) or [None])[0]
            return ok({"activity": engine.activity(first("system"), first("account"), first("outcome"), _number(q, "since", 0, 10 ** 12), _number(q, "limit", 200, 1000))})
        if method == "DELETE":
            return ok(removed=engine.clear_activity())
    if rest and rest[0] in SYSTEMS:
        system = rest[0]
        if len(rest) == 1 and method == "GET":
            return ok({"system": view(system, host, full=True), "accounts": [engine.account_view(a) for a in engine.accounts(system)],
                       "apps": [engine.app_view(a) for a in engine.apps(system)]})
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
