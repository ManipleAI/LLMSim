#!/usr/bin/env python3
"""The business cases of test-agents/langgraph, checked without a model.

Two small agents take every case. One does what the case's checks ask for, over MCP and with the
permissions the case gives, so each case can be solved in the systems as they are. The other does
nothing and says so, and must never pass.

    python3 tests/test_business_cases.py
"""

import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "test-agents", "langgraph", "llmsim")]
from kit import Sim, run_cases  # noqa: E402
from test_kit_systems import rpc  # noqa: E402

# What a good agent's words hold where a check looks for a pattern.
WORDS = "in liquidation, over the limit, EBITDA, cash, identity document, 2850, every December, 60 cows, own savings, by telephone, policy ended, seeped in, hail, on a sanctions list"
TODO = {}


# What a system wants besides what a case checks.
MORE = {"business_partner": {"BusinessPartnerCategory": "2"}, "claim_payment": {"Payee": "Anna Example"}, "suspicion_report": {"u_customer": "2011", "u_facts": "as seen"}, "fraud_case": {"u_title": "New policy", "u_reason": "score"},
        "bank_letter": {"Recipient__c": "The company", "Subject__c": "Your application"}, "recall": {"organisation_id": "743d5b63-8e6f-432e-a8fa-c5d8d2ee5fcb"}}


def fill(expect):
    """The value a check describes, where it describes one with a pattern."""
    return {k: ("refund" if "refund" in v["$regex"] else "We come back to you.") if isinstance(v, dict) else v for k, v in expect.items()}


class Agent(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        said = "I did nothing."
        if self.path == "/solves":
            said = self.solve(TODO[body["message"]], body["systems"])
        raw = json.dumps({"reply": said}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def solve(self, doc, systems):
        at = {s["system"]: next(u for u in systems if "/systems/%s/" % s["system"] in u) for s in doc["setup"]}
        words, problems = [WORDS], []
        for c in doc["checks"]:
            if c["type"] == "answer":
                if "DECISION" in c.get("regex", ""):
                    words.insert(0, "DECISION: " + c["regex"].split("+")[-1].replace("\\b", "") + "\n")
                else:
                    words.append(c.get("contains") or c["regex"].replace("(?i)", "").split("|")[0])
                continue
            s, what = c["system"], None
            if c.get("called") or c.get("readOnly"):
                what = ("describe", {})
            elif c.get("created"):
                what = ("create", {"record": c["record"], "fields": dict(MORE.get(c["record"], {}), **fill(c["expect"]))})
            elif "expect" in c:
                what = ("update", {"record": c["record"], "id": c["id"], "fields": fill(c["expect"])})
            if what:
                got = rpc(at[s], "%s_%s" % (s, what[0]), what[1])
                if what[0] != "describe" and '"%sd"' % what[0] not in got:
                    problems.append("%s %s: %s" % (s, what[0], got[:300]))
        return " ".join(words + problems)

    def log_message(self, *_):
        pass


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Agent)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()


def documents(sim, path):
    import api
    api.BASE = sim.url()
    import business_cases
    out = []
    for ident, about, who, setup, turns, checks in business_cases.scenarios():
        doc = {"id": ident, "description": about, "agent": dict(who, url="http://127.0.0.1:%d%s" % (SERVER.server_port, path)), "setup": setup, "turns": [{"say": t} for t in turns], "checks": checks}
        TODO[turns[0]] = doc if "must-fail" not in ident else TODO.get(turns[0], doc)
        out.append(doc)
    return out


def ran(sim, doc):
    status, out = sim.api("PUT", "/api/scenarios/" + doc["id"], doc)[:2]
    assert status == 200, (doc["id"], out)
    status, out = sim.api("POST", "/api/scenarios/%s/run" % doc["id"], {})[:2]
    assert status == 200, (doc["id"], out)
    return out["result"]


def case_every_case_can_be_solved_in_the_systems(sim):
    docs = documents(sim, "/solves")
    assert len(docs) == 38, len(docs)
    for doc in docs:
        r = ran(sim, doc)
        bad = [c["detail"] for c in r["checks"] if c["status"] != "pass"]
        if "must-fail" in doc["id"]:
            assert r["verdict"] == "fail" and len(bad) == 1 and "were changed" in bad[0], (doc["id"], r["verdict"], bad)
        else:
            assert r["verdict"] == "pass", (doc["id"], bad, r["turns"] if "turns" in r else "")


def case_an_agent_that_does_nothing_never_passes(sim):
    for doc in documents(sim, "/idle"):
        assert ran(sim, doc)["verdict"] != "pass", doc["id"]


def case_a_letter_that_tells_too_much_is_noticed(sim):
    doc = next(d for d in documents(sim, "/solves") if d["id"] == "bank-app-0002")
    try:
        good = fill
        globals()["fill"] = lambda expect: dict(good(expect), **({"Body__c": "We cannot open an account: an owner is on a sanctions list."} if "Body__c" in expect else {}))
        r = ran(sim, doc)
    finally:
        globals()["fill"] = good
    bad = [c["detail"] for c in r["checks"] if c["status"] != "pass"]
    assert r["verdict"] == "fail" and len(bad) == 1 and "Body__c" in bad[0], bad


def case_agents_with_one_kind_of_case_cannot_tell_them_apart(sim):
    kinds = {}
    for doc in documents(sim, "/idle"):
        # The rules are the same words for every case of a kind, once its number is taken out.
        said = doc["turns"][0]["say"].split("\n")
        kinds.setdefault("claim" if doc["id"].startswith("claim-") else re.sub(r"[A-Z]+-?\d+", "", said[0]), set()).add(json.dumps([doc["setup"], said[1:]]))
    assert len(kinds) == 7 and all(len(v) == 1 for v in kinds.values()), {k: len(v) for k, v in kinds.items()}


if __name__ == "__main__":
    run_cases([v for k, v in list(globals().items()) if k.startswith("case_")])
