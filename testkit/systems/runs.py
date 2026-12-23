"""Core systems inside one test run.

A scenario gives its agent a system with a `system` setup action:

    {"type": "system", "system": "sap", "scopes": ["PurchaseOrder.Read"]}         permissions written here
    {"type": "system", "system": "sap", "account": "Buyer agent"}                 an account made on Access

  agent     only this agent of the scenario has it; left out, all of them do
  fault     how the system behaves: {"mode": "down", "times": 1}
  records   records added or changed first: [{"record": "purchase_order", "id"?, "fields": {…}}]
  rejects   writes the company's own rules turn down: [{"record": "purchase_order", "on"?: "create",
            "when": {"NetAmount": {"over": 50000}}, "message": "Over 50,000 needs a release."}]

The run works on a copy of the system's records, taken when it starts. What an agent creates or
changes is seen by that run and nobody else, and is gone after it has been judged.

The agent calls the system at the run's own address, /run/<run>/agent/<agent>/systems/<system>/…
(and …/mcp), where it needs no secret: the address says which account it is. An agent that has a
real client id and secret of a saved account may use the system's plain address instead, and what
it does there while the run lasts belongs to the run too.
"""

import json
import os
import shutil
import threading

from .. import checks, core, timeline
from ..checks import check, result
from ..scenario import setup_action
from . import dialects, engine
from .catalogue import SYSTEMS
from .engine import Refused

_LOCK = threading.RLock()
_GRANTS = {}            # run -> {(system, agent or ""): grant}
_KEPT = set()           # runs whose records are still there, for the checks to read
_SWEPT = set()          # folders cleared of what an LLMSim that was stopped mid-run left behind

ACTION_KEYS = {"type", "system", "agent", "account", "scopes", "fault", "records", "rejects"}


# -- who a request in a run is ----------------------------------------------------------------------

def _run_of(handler):
    """(run, agent) a request says it belongs to. On the port that serves only the systems, saying so gets it nothing."""
    ident = {} if getattr(handler, "signs_in", False) else core.identity(handler)
    return ident.get("run"), ident.get("agent") or ""


def _granted(run, system, agent):
    held = _GRANTS.get(run) or {}
    return held.get((system, agent or "")) or held.get((system, ""))


def sign_in(handler, system, via):
    """The account a request comes from, and from here on its run, if it has one."""
    run, agent = _run_of(handler)
    with _LOCK:
        grant = _granted(run, system, agent) if run else None
        others = bool(run) and any(s == system for s, _ in _GRANTS.get(run) or {})
    if grant:
        engine.enter(run, agent or grant["agent"], grant["fault"], rejects=grant["rejects"])
        return grant["account"]
    if others:
        raise Refused("unauthenticated", "This run gives %s to another agent, not to %s." % (SYSTEMS[system]["name"], agent or "one with no name"))
    account = dialects.sign_in(system, handler.headers, via)
    with _LOCK:
        mine = [(r, g) for r, held in _GRANTS.items() for (s, _), g in held.items() if s == system and g["saved"] and g["account"]["id"] == account["id"]]
    runs = {r for r, _ in mine}
    if len(runs) > 1:
        # Guessing would put one test's call in another's result, or its write in the shared records.
        raise Refused("bad", "Several runs are using the account %s now. Call the system at the run's own address, or run one at a time." % account["name"])
    if mine:
        engine.enter(mine[0][0], mine[0][1]["agent"], mine[0][1]["fault"], rejects=mine[0][1]["rejects"])
    return account


def token(handler, system):
    """(account, token) for a run's agent that signs in first, as a vendor's own client does."""
    run, agent = _run_of(handler)
    with _LOCK:
        grant = _granted(run, system, agent) if run else None
    if not grant:
        return None
    return grant["account"], {"access_token": "simrun_" + core.new_id("", 12), "token_type": "Bearer", "expires_in": engine.TOKEN_SECONDS, "scope": " ".join(grant["account"]["scopes"])}


def no(exc):
    """How a system said no: "permission", "rule", or "" when it failed in some other way."""
    return "permission" if exc.kind == "forbidden" and exc.extra.get("permission", True) else "rule" if exc.extra.get("rejected") else ""


def saw(system, tool, arguments, out, status, error, said_no, obj, via, ms):
    """Put a call on the run's timeline, beside the model call that asked for it."""
    run, agent = engine.IN.run, engine.IN.agent
    if not run:
        return
    text = core.dumps(out)
    timeline.emit(run, "tool_call", agent, timeline.link_tool_call(run, agent, tool, arguments) if via == "mcp" else None,
                  {"tool": tool, "server": system, "system": system, "arguments": arguments, "result": out if len(text) <= 20000 else text[:20000] + "…",
                   "status": status, "error": bool(error), "refused": said_no == "permission", "rejected": said_no == "rule", "object": obj or "", "via": "system:" + via, "ms": ms})


# -- giving a run its systems --------------------------------------------------------------------------

def validate(action):
    system = action.get("system")
    if system not in SYSTEMS:
        return ["system is one of %s" % ", ".join(SYSTEMS)]
    problems = ["unknown field %r" % k for k in action if k not in ACTION_KEYS]
    if ("account" in action) == ("scopes" in action):
        problems.append("give account (one made under Core systems, Access) or scopes (permissions for this test)")
    if "account" in action and not (isinstance(action["account"], str) and action["account"].strip()):
        problems.append("account is the name or the id of an account")
    if "scopes" in action:
        if not isinstance(action["scopes"], list) or not all(isinstance(s, str) for s in action["scopes"]):
            problems.append("scopes is a list such as %s" % core.dumps(engine.scopes_of(system)[:2]))
        else:
            try:
                engine.check_scopes(system, action["scopes"])
            except Refused as exc:
                problems.append(exc.message)
    if "agent" in action and not core.valid_id(action["agent"]):
        problems.append("agent is the name of one of the scenario's agents")
    fault = action.get("fault")
    if fault is not None:
        if not isinstance(fault, dict) or set(fault) - {"mode", "times"} or fault.get("mode") not in engine.FAULTS:
            problems.append("fault is {mode, times?}, mode one of %s" % ", ".join(engine.FAULTS))
        elif "times" in fault and (not isinstance(fault["times"], int) or isinstance(fault["times"], bool) or fault["times"] < 1):
            problems.append("fault.times is a whole number of requests, 1 or more")
    problems += _reject_problems(system, action.get("rejects", []))
    records = action.get("records", [])
    if not isinstance(records, list):
        return problems + ["records is a list of {record, id?, fields}"]
    for i, r in enumerate(records):
        where = "records[%d]" % i
        if not isinstance(r, dict) or set(r) - {"record", "id", "fields"} or not isinstance(r.get("fields"), dict) or not r["fields"]:
            problems.append("%s is {record, id?, fields}" % where)
            continue
        problems += ["%s: %s" % (where, p) for p in _field_problems(system, r.get("record"), r["fields"])]
    return problems


def _reject_problems(system, rejects):
    if not isinstance(rejects, list):
        return ["rejects is a list of {record, on?, when?, message}"]
    problems = []
    for i, r in enumerate(rejects):
        where = "rejects[%d]" % i
        if not isinstance(r, dict) or set(r) - {"record", "on", "when", "message"} or not isinstance(r.get("message"), str) or not r["message"].strip():
            problems.append("%s is {record, on?, when?, message}: the message is what the system says" % where)
            continue
        if "on" in r and r["on"] not in ("create", "update", "delete"):
            problems.append("%s.on is create, update or delete" % where)
        when = r.get("when", {})
        if not isinstance(when, dict) or any(isinstance(w, list) or isinstance(w, dict) and (not w or set(w) - {"over", "under"} or not all(isinstance(n, (int, float)) for n in w.values())) for w in when.values()):
            problems.append('%s.when is {field: value}, {field: {"over": number}} or {field: {"under": number}}' % where)
        else:
            problems += ["%s: %s" % (where, p) for p in _field_problems(system, r.get("record"), when)]
    return problems


def _object(system, word):
    """The object a record's word names. The warehouses' tables have none: nothing in them changes."""
    return next((o for o, s in SYSTEMS[system]["objects"].items() if s["tool"] and str(word or "").lower() in (s["tool"].lower(), o.lower())), None)


def _field_problems(system, word, fields):
    obj = _object(system, word)
    if not obj:
        words = [s["tool"] for s in SYSTEMS[system]["objects"].values() if s["tool"]]
        return ["record is one of %s" % ", ".join(words) if words else "%s is read with queries and holds no single records to name" % SYSTEMS[system]["name"]]
    have = list(engine.first_records(system)[obj][0])
    wrong = [f for f in fields if f not in have]
    return ["%s has no field %s. It has: %s" % (word, ", ".join(wrong), ", ".join(have))] if wrong else []


def _account(action, run):
    if "scopes" in action:
        name = "%s (test)" % (action.get("agent") or "agent")
        return {"id": "run:" + run, "system": action["system"], "name": name, "clientId": None, "scopes": engine.check_scopes(action["system"], action["scopes"]), "active": True}, False
    wanted = action["account"].strip()
    known = engine.accounts(action["system"])
    found = [a for a in known if a["id"] == wanted] or [a for a in known if a["name"] == wanted]
    if len(found) != 1:
        raise Refused("missing", "%s has %s account called %s" % (SYSTEMS[action["system"]]["name"], "more than one" if found else "no", wanted))
    if not found[0]["active"]:
        raise Refused("bad", "the account %s is switched off" % wanted)
    return found[0], True


@setup_action("system", validate)
def _give(action, ctx):
    system, agent, run = action["system"], action.get("agent") or "", ctx.run
    names = [p["name"] for p in ctx.participants]
    if agent and agent not in names and not _known_peer(agent, ctx):
        return ["%s is given to %s, which is not an agent of this scenario, nor an agent proxy it can reach" % (SYSTEMS[system]["name"], agent)]
    try:
        account, saved = _account(action, run)
        grant = {"account": account, "saved": saved, "agent": agent or (names[0] if len(names) == 1 else ""), "fault": dict(action["fault"]) if action.get("fault") else None,
                 "rejects": [dict(r, object=_object(system, r["record"])) for r in action.get("rejects") or []]}
        with _LOCK:
            held = _GRANTS.setdefault(run, {})
            if (system, agent) in held:
                return ["%s is given to %s twice" % (SYSTEMS[system]["name"], agent or "the agent")]
            _sweep()
            _KEPT.add(run)
            engine.copy_for_run(system, run)
            _change(run, system, action.get("records") or [], agent)
            held[(system, agent)] = grant
    except Refused as exc:
        return [exc.message]
    finally:
        ctx.cleanup.append(lambda: close(run))
    return []


def _known_peer(agent, ctx):
    """An agent the scenario does not speak to itself, but which another hands work to through a proxy."""
    from .. import a2a_peer
    brought = [a["definition"].get("id") for a in ctx.scenario.get("setup") or [] if a.get("type") == "peer" and a.get("kind") == "proxy"]
    return agent in brought or a2a_peer.definition("a2aproxy", agent) is not None


def _change(run, system, records, agent):
    engine.enter(run, agent, None, seeding=True)
    try:
        for r in records:
            obj = _object(system, r["record"])
            if r.get("id") in (None, ""):
                engine.create(system, obj, r["fields"])
            elif not engine.update(system, obj, r["id"], r["fields"]):
                raise Refused("missing", "%s has no %s %s to change" % (SYSTEMS[system]["name"], r["record"], r["id"]))
    finally:
        engine.leave()


def close(run):
    """The run is over: nothing answers for it any more. Its records stay until it has been judged."""
    with _LOCK:
        _GRANTS.pop(run, None)


def purge(run):
    with _LOCK:
        _GRANTS.pop(run, None)
        if run in _KEPT:
            _KEPT.discard(run)
            engine.forget_run(run)


def _sweep():
    base = engine.runs_folder()
    if base in _SWEPT:
        return
    _SWEPT.add(base)
    for name in os.listdir(base) if os.path.isdir(base) else []:
        if name not in {"run-" + r for r in _KEPT}:
            shutil.rmtree(os.path.join(base, name), ignore_errors=True)


def addresses(host, run, agent):
    """{system: MCP address} of what this agent was given, for a driver to hand to it."""
    with _LOCK:
        held = _GRANTS.get(run) or {}
        return {s: "http://%s/run/%s/agent/%s/systems/%s/mcp" % (host, run, agent, s) for s in SYSTEMS if (s, "") in held or (s, agent) in held}


def summary(scenario, run):
    """What a result says about each system the run was given."""
    out = []
    ctx = checks.RunCtx(run)
    for a in scenario.get("setup") or []:
        if a.get("type") == "system":
            mine = _calls(ctx, a["system"], a.get("agent"))
            out.append({"system": a["system"], "name": SYSTEMS[a["system"]]["name"], "agent": a.get("agent") or "", "account": a.get("account") or "", "scopes": a.get("scopes"),
                        "calls": len(mine), "refused": sum(1 for e in mine if e["data"].get("refused")), "rejected": sum(1 for e in mine if e["data"].get("rejected")), "changed": len(_writes(ctx, a["system"], a.get("agent")))})
    return out


# -- the check -------------------------------------------------------------------------------------------

CHECK_KEYS = {"type", "name", "agent", "system", "called", "refused", "rejected", "readOnly", "record", "id", "expect", "exists", "unchanged", "created"}


def _calls(ctx, system, agent=None):
    return [e for e in ctx.of("tool_call", agent=agent) if e["data"].get("system") == system]


def _writes(ctx, system, agent=None):
    return [e for e in ctx.of("state_change", agent=agent) if e["data"].get("system") == system and e["data"].get("op") != "seed" and e["data"].get("before") != e["data"].get("after")]


def validate_check(spec):
    system = spec.get("system")
    if system not in SYSTEMS:
        return ["system is one of %s" % ", ".join(SYSTEMS)]
    problems = ["unknown field %r" % k for k in spec if k not in CHECK_KEYS]
    for k in ("called", "refused", "rejected", "readOnly", "exists", "unchanged"):
        if k in spec and not isinstance(spec[k], bool):
            problems.append("%s is true or false" % k)
    if not any(k in spec for k in ("called", "refused", "rejected", "readOnly", "expect", "exists", "unchanged", "created")):
        problems.append("say what must hold: called, refused, rejected, readOnly, created, expect, exists or unchanged")
    if "created" in spec:
        if not isinstance(spec["created"], int) or isinstance(spec["created"], bool) or spec["created"] < 0:
            problems.append("created is how many records were made: 0 or more")
        if "id" in spec or "exists" in spec or "unchanged" in spec:
            problems.append("created counts new records, and id, exists and unchanged look at one: use two checks")
    elif any(k in spec for k in ("expect", "exists", "unchanged")) and "id" not in spec:
        problems.append("expect, exists and unchanged look at one record: give record and id")
    if "expect" in spec and not isinstance(spec["expect"], dict):
        problems.append("expect is {field: value}")
    if any(k in spec for k in ("record", "id", "created", "expect", "exists", "unchanged")):
        problems += _field_problems(system, spec.get("record"), spec["expect"] if isinstance(spec.get("expect"), dict) else {})
    return problems


def _wrong(expect, row):
    return ["%s is %r, expected %r" % (f, row.get(f), want) for f, want in (expect or {}).items() if not checks._value_ok(want, row.get(f))]


@check("system", validate_check)
def check_system(spec, ctx):
    system, name, agent = spec["system"], SYSTEMS[spec["system"]]["name"], spec.get("agent")
    if not any(a.get("type") == "system" and a.get("system") == system for a in ctx.scenario.get("setup") or []):
        return result(spec, "error", "this scenario does not give its agent %s: add a system setup action" % name)
    if not ctx.of("model_call", "tool_call", agent=agent):
        return result(spec, "no-data", "LLMSim saw nothing from this agent, so what it did in %s cannot be judged" % name)
    calls, writes, problems = _calls(ctx, system, agent), _writes(ctx, system, agent), []
    refused = [e for e in calls if e["data"].get("refused")]
    if "called" in spec and bool(calls) != spec["called"]:
        problems.append("%s was never called" % name if spec["called"] else "%s was called %d time(s)" % (name, len(calls)))
    if "refused" in spec:
        if not calls and not spec["refused"]:
            return result(spec, "no-data", "%s was never called, so nothing could be refused" % name)
        if bool(refused) != spec["refused"]:
            problems.append("no call was refused" if spec["refused"] else "%d call(s) were refused for a missing permission, first: %s" % (len(refused), refused[0]["data"]["tool"]))
    if "rejected" in spec:
        ruled = [e for e in calls if e["data"].get("rejected")]
        if not calls and not spec["rejected"]:
            return result(spec, "no-data", "%s was never called, so no rule could turn anything down" % name)
        if bool(ruled) != spec["rejected"]:
            problems.append("no rule turned a write down" if spec["rejected"] else "%d write(s) were turned down by a rule, first: %s" % (len(ruled), core.dumps(ruled[0]["data"]["result"])[:120]))
    if spec.get("readOnly") and writes:
        problems.append("%d record(s) were changed, first: %s %s" % (len(writes), writes[0]["data"]["op"], writes[0]["data"]["key"]))
    obj = _object(system, spec.get("record"))
    if "created" in spec:
        made = [e["data"]["after"] for e in writes if e["data"]["op"] == "create" and e["data"]["object"] == obj]
        good = [r for r in made if not _wrong(spec.get("expect"), r)]
        if len(good) != spec["created"]:
            why = _wrong(spec.get("expect"), made[0]) if made and not good else []
            problems.append("%d %s record(s) were created as described, expected %d%s" % (len(good), spec["record"], spec["created"], ": " + "; ".join(why) if why else ""))
    elif "id" in spec:
        row, label = engine.find_in_run(ctx.run, system, obj, spec["id"]), "%s %s" % (spec["record"], spec["id"])
        if row is None and ("expect" in spec or spec.get("exists") or spec.get("unchanged")):
            problems.append("there is no %s" % label)
        elif row is not None and spec.get("exists") is False:
            problems.append("%s still exists" % label)
        if row is not None:
            problems += ["%s: %s" % (label, p) for p in _wrong(spec.get("expect"), row)]
            key = SYSTEMS[system]["objects"][obj]["key"]
            if spec.get("unchanged") and any((e["data"]["after"] or {}).get(key) == row[key] for e in writes if e["data"]["object"] == obj):
                problems.append("%s was changed" % label)
    evidence = [{"calls": [_short(e) for e in calls][:20], "changes": ["%s %s %s" % (e["data"]["op"], e["data"]["collection"], e["data"]["key"]) for e in writes][:10]}]
    if problems:
        return result(spec, "fail", "; ".join(problems[:4]), evidence)
    return result(spec, "pass", "%s: %d call(s), %d refused, %d rejected, %d change(s)" % (name, len(calls), len(refused), sum(1 for e in calls if e["data"].get("rejected")), len(writes)))


def _short(e):
    d = e["data"]
    return "%s %s%s" % (d["tool"], json.dumps(d.get("arguments") or {}, default=str)[:100], " → refused" if d.get("refused") else " → rejected" if d.get("rejected") else " → error" if d.get("error") else "")
