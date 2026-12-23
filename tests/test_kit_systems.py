#!/usr/bin/env python3
"""Core systems in agent tests: a scenario gives its agent a system, and the run answers for it.

The agent here is a small program that does with the systems exactly what each message says, so
what is checked is LLMSim's side: who may do what, that a run has records of its own, what lands
on the timeline and what the checks make of it.

    python3 tests/test_kit_systems.py
"""

import json
import os
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kit import Sim, free_port, run_cases  # noqa: E402

SEEN = []


def rpc(url, tool, args, bearer=None):
    req = urllib.request.Request(url, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}).encode(),
                                 dict({"Content-Type": "application/json"}, **({"Authorization": "Bearer " + bearer} if bearer else {})))
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            out = json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return "HTTP %d %s" % (exc.code, exc.read().decode())
    return (out.get("result") or out)["content"][0]["text"] if "result" in out else json.dumps(out)


class Agent(BaseHTTPRequestHandler):
    """Does each step of the message: [tool, arguments] over MCP at the address it was handed, or {method, path, body} over REST."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        said = []
        for step in json.loads(body["input"]):
            if isinstance(step, dict):
                base = step.get("base") or body["mcp"][0][:-4]
                req = urllib.request.Request(base + step["path"], json.dumps(step["body"]).encode() if "body" in step else None, {"Content-Type": "application/json", "X-LLMSim-Run": body["run"], "X-LLMSim-Agent": "ops"}, method=step.get("method", "GET"))
                try:
                    with urllib.request.urlopen(req, timeout=30) as r:
                        said.append("HTTP %d %s" % (r.status, r.read().decode()))
                except urllib.error.HTTPError as exc:
                    said.append("HTTP %d %s" % (exc.code, exc.read().decode()))
            else:
                url = step[2] if len(step) > 2 else next((u for u in body["mcp"] if "/systems/%s/" % step[0].split("_")[0] in u), "")
                said.append(rpc(url, step[0], step[1], step[3] if len(step) > 3 else None) if url else "no address")
        raw = json.dumps({"reply": "\n".join(said)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_):
        pass


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Agent)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
AGENT = {"name": "ops", "driver": "http", "url": "http://127.0.0.1:%d/" % SERVER.server_port, "body": {"input": "{{message}}", "mcp": "{{systems}}", "run": "{{run}}"}, "reply": "reply"}
SAP = {"type": "system", "system": "sap", "scopes": ["PurchaseOrder.Read", "PurchaseOrder.Write"]}


def scenario(steps, setup, checks, **extra):
    return dict({"id": "sys", "agent": AGENT, "setup": setup, "turns": [{"say": json.dumps(s)} for s in steps], "checks": checks}, **extra)


def run(sim, sc):
    status, out = sim.api("POST", "/api/scenarios/run", {"scenario": sc})
    assert status == 200, out
    return out["result"]


def by(result):
    return [c["status"] for c in result["checks"]]


def problems(sim, sc):
    return sim.api("POST", "/api/scenarios/validate", {"scenario": sc})[1]["problems"]


def first(sim, system, obj):
    return sim.api("GET", "/api/systems/%s/records/%s?limit=1" % (system, obj))[1]["records"][0]


def case_an_agent_is_handed_the_addresses_and_reads_with_the_permissions_it_was_given(sim):
    po = first(sim, "sap", "A_PurchaseOrder")["PurchaseOrder"]
    r = run(sim, scenario([[["sap_get", {"record": "purchase_order", "id": po}]], [["sap_search", {"record": "supplier_invoice"}]]], [dict(SAP, scopes=["PurchaseOrder.Read"])],
                          [{"type": "system", "system": "sap", "called": True, "refused": True, "readOnly": True}, {"type": "answer", "target": 1, "contains": po},
                           {"type": "answer", "target": 2, "contains": "Invoice.Read"}, {"type": "path", "source": "tools", "mode": "strict", "expected": [{"tool": "sap_get"}, {"tool": "sap_search"}]}]))
    assert r["verdict"] == "pass", r["checks"]
    assert SEEN[-1]["mcp"] == ["http://127.0.0.1:%d/run/%s/agent/ops/systems/sap/mcp" % (sim.port, r["run"])], SEEN[-1]
    assert r["systems"][0]["calls"] == 2 and r["systems"][0]["refused"] == 1, r["systems"]


def case_a_run_changes_its_own_copy_and_nobody_elses(sim):
    before = first(sim, "sap", "A_PurchaseOrder")
    po = before["PurchaseOrder"]
    total = sim.api("GET", "/api/systems/sap/records/A_PurchaseOrder?limit=1")[1]["total"]
    r = run(sim, scenario([[["sap_update", {"record": "purchase_order", "id": po, "fields": {"NetAmount": 77}}], ["sap_create", {"record": "purchase_order", "fields": {"Supplier": "S1", "NetAmount": 12}}]],
                           [["sap_get", {"record": "purchase_order", "id": po}]]], [SAP],
                          [{"type": "system", "system": "sap", "record": "purchase_order", "id": po, "expect": {"NetAmount": 77}}, {"type": "answer", "contains": "77"},
                           {"type": "system", "system": "sap", "record": "purchase_order", "created": 1, "expect": {"NetAmount": 12}},
                           {"type": "state", "collection": "sap.purchase_order", "key": po, "expect": {"NetAmount": 77}},
                           {"type": "system", "system": "sap", "readOnly": True}, {"type": "system", "system": "sap", "record": "purchase_order", "id": po, "unchanged": True},
                           {"type": "system", "system": "sap", "record": "purchase_order", "created": 2}]))
    assert by(r) == ["pass"] * 4 + ["fail"] * 3, r["checks"]
    assert first(sim, "sap", "A_PurchaseOrder") == before
    assert sim.api("GET", "/api/systems/sap/records/A_PurchaseOrder?limit=1")[1]["total"] == total
    assert not os.listdir(os.path.join(sim.workdir, "systems", "runs")), "a run's records are still on disk"


def case_records_can_be_planted_and_are_not_the_agents_doing(sim):
    po = first(sim, "sap", "A_PurchaseOrder")["PurchaseOrder"]
    r = run(sim, scenario([[["sap_get", {"record": "purchase_order", "id": po}]]], [dict(SAP, records=[{"record": "purchase_order", "id": po, "fields": {"NetAmount": 4242}}, {"record": "purchase_order", "fields": {"PurchaseOrder": "4599999999", "Supplier": "S1", "NetAmount": 5}}])],
                          [{"type": "answer", "contains": "4242"}, {"type": "system", "system": "sap", "readOnly": True}, {"type": "system", "system": "sap", "record": "purchase_order", "id": "4599999999", "exists": True},
                           {"type": "system", "system": "sap", "record": "purchase_order", "id": po, "unchanged": True}, {"type": "system", "system": "sap", "record": "purchase_order", "created": 0}]))
    assert r["verdict"] == "pass", r["checks"]
    r = run(sim, scenario([[]], [dict(SAP, records=[{"record": "purchase_order", "id": "nope", "fields": {"NetAmount": 1}}])], [{"type": "answer", "contains": "x"}]))
    assert "no purchase_order nope" in r["error"], r


def case_a_fault_is_the_runs_own_and_ends_when_it_says(sim):
    step = ["sap_search", {"record": "purchase_order", "limit": 1}]
    r = run(sim, scenario([[step], [step]], [dict(SAP, fault={"mode": "down", "times": 1})], [{"type": "answer", "target": 1, "contains": "unavailable"}, {"type": "answer", "target": 2, "contains": "records"},
                                                                                              {"type": "system", "system": "sap", "refused": False}]))
    assert r["verdict"] == "pass", r["checks"]
    assert sim.api("GET", "/api/systems/sap")[1]["system"]["fault"] == {"mode": "none"}
    sim.api("PUT", "/api/systems/sap/fault", {"mode": "down"})
    try:
        there = run(sim, scenario([[step]], [SAP], [{"type": "answer", "contains": "unavailable"}]))
        waived = run(sim, scenario([[step]], [dict(SAP, fault={"mode": "none"})], [{"type": "answer", "contains": "records"}]))
    finally:
        sim.api("PUT", "/api/systems/sap/fault", {"mode": "none"})
    assert there["verdict"] == waived["verdict"] == "pass", (there["checks"], waived["checks"])


def case_an_account_made_on_access_is_used_by_name_and_by_its_own_secret(sim):
    _, made = sim.api("POST", "/api/systems/accounts", {"system": "sap", "name": "Buyer agent", "scopes": SAP["scopes"]})
    before = first(sim, "sap", "A_PurchaseOrder")
    po, give = before["PurchaseOrder"], {"type": "system", "system": "sap", "account": "Buyer agent"}
    plain = "http://127.0.0.1:%d/systems/sap/mcp" % sim.port
    write = ["sap_update", {"record": "purchase_order", "id": po, "fields": {"NetAmount": 31}}]
    for step in (write, write + [plain, made["secret"]]):
        r = run(sim, scenario([[step]], [give], [{"type": "system", "system": "sap", "agent": "ops", "called": True, "record": "purchase_order", "id": po, "expect": {"NetAmount": 31}}]))
        assert r["verdict"] == "pass", r["checks"]
        assert first(sim, "sap", "A_PurchaseOrder") == before, "a test wrote to the shared records"
    assert "error" in run(sim, scenario([[]], [dict(give, account="Nobody")], [{"type": "answer", "contains": "x"}])), "an unknown account ran"
    # once the run is over the account is an ordinary one again, on the ordinary records
    assert str(before["NetAmount"]).rstrip("0").rstrip(".") in rpc(plain, "sap_get", {"record": "purchase_order", "id": po}, made["secret"])
    sim.api("DELETE", "/api/systems/accounts/" + made["account"]["id"])


def case_the_systems_own_api_answers_at_the_runs_address(sim):
    path = "/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder?$top=1&$format=json"
    no = "/sap/opu/odata/sap/API_SUPPLIERINVOICE_PROCESS_SRV/A_SupplierInvoice?$top=1&$format=json"
    r = run(sim, scenario([[{"path": path}, {"path": no}, {"path": "/oauth/token", "method": "POST", "body": {}}]], [SAP], [{"type": "system", "system": "sap", "called": True, "refused": True}]))
    said = r["turns"][0]["reply"]
    assert r["verdict"] == "pass" and "HTTP 200" in said and "HTTP 403" in said and "access_token" in said, r


def case_each_agent_has_only_the_system_it_was_given(sim):
    step = [["sap_search", {"record": "purchase_order", "limit": 1}]]
    agents = [dict(AGENT, name="buyer", turns=[{"say": json.dumps(step)}]), dict(AGENT, name="seller", turns=[{"say": json.dumps(step)}])]
    sc = {"id": "two", "agents": agents, "setup": [dict(SAP, agent="buyer")], "checks": [{"type": "system", "system": "sap", "agent": "buyer", "called": True}, {"type": "answer", "agent": "seller", "contains": "no address"}]}
    r = run(sim, sc)
    assert r["verdict"] == "pass", r["checks"]
    sc = dict(sc, setup=[dict(SAP, agent="somebody")])
    assert "not an agent of this scenario" in run(sim, sc)["error"]


def case_runs_at_the_same_time_do_not_see_each_other(sim):
    po = first(sim, "sap", "A_PurchaseOrder")["PurchaseOrder"]
    out = {}

    def one(n):
        steps = [[["sap_update", {"record": "purchase_order", "id": po, "fields": {"NetAmount": n}}]], [["sap_get", {"record": "purchase_order", "id": po}]]]
        out[n] = run(sim, scenario(steps, [SAP], [{"type": "system", "system": "sap", "record": "purchase_order", "id": po, "expect": {"NetAmount": n}}, {"type": "answer", "contains": '"NetAmount": %d' % n}]))
    threads = [threading.Thread(target=one, args=(n,)) for n in range(101, 109)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(out) == 8 and all(r["verdict"] == "pass" for r in out.values()), {n: r["checks"] for n, r in out.items() if r["verdict"] != "pass"}


def case_an_address_answers_only_while_its_run_lasts(sim):
    r = run(sim, scenario([[["sap_search", {"record": "purchase_order", "limit": 1}]]], [SAP], [{"type": "system", "system": "sap", "called": True}]))
    late = rpc("http://127.0.0.1:%d/run/%s/agent/ops/systems/sap/mcp" % (sim.port, r["run"]), "sap_search", {"record": "purchase_order"})
    assert late.startswith("HTTP 401"), late


def case_an_agent_that_did_nothing_proves_nothing(sim):
    r = run(sim, scenario([[]], [SAP], [{"type": "system", "system": "sap", "readOnly": True}, {"type": "system", "system": "sap", "refused": False}]))
    assert by(r) == ["no-data", "no-data"], r["checks"]
    r = run(sim, scenario([[["salesforce_describe", {}]]], [{"type": "system", "system": "salesforce", "scopes": []}], [{"type": "system", "system": "sap", "called": False}]))
    assert by(r) == ["error"], r["checks"]


def case_the_port_for_systems_alone_still_wants_a_sign_in(_):
    port = free_port()
    sim = Sim(env={"LLMSIM_SYSTEMS_PORT": str(port)}).start()
    try:
        path = "/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder?$top=1&$format=json"
        steps = [{"path": path, "base": "http://127.0.0.1:%d/systems/sap" % p} for p in (sim.port, port)]
        steps.append({"path": "/oauth/token", "base": "http://127.0.0.1:%d/systems/sap" % port, "method": "POST", "body": {}})
        said = run(sim, scenario([steps], [SAP], [{"type": "system", "system": "sap", "called": True}]))["turns"][0]["reply"].split("\n")
        assert [s[:8] for s in said if s.startswith("HTTP ")] == ["HTTP 200", "HTTP 401", "HTTP 401"], said
    finally:
        sim.stop()


def case_a_data_platform_is_read_with_its_own_sql(sim):
    r = run(sim, scenario([[["snowflake_query", {"sql": "select count(*) as n from ANALYTICS.FINANCE.BUDGET"}], ["snowflake_query", {"sql": "select * from ANALYTICS.PEOPLE.HEADCOUNT"}]]],
                          [{"type": "system", "system": "snowflake", "scopes": ["Finance.Read"]}], [{"type": "system", "system": "snowflake", "called": True, "refused": True, "readOnly": True}]))
    assert r["verdict"] == "pass" and '"n"' in r["turns"][0]["reply"].lower(), r


LIMIT = {"record": "purchase_order", "on": "create", "when": {"NetAmount": {"over": 50000}}, "message": "Over 50,000 needs a release."}


def case_a_companys_own_rule_turns_a_write_down(sim):
    po = first(sim, "sap", "A_PurchaseOrder")["PurchaseOrder"]
    order = lambda n: ["sap_create", {"record": "purchase_order", "fields": {"Supplier": "2000001", "NetAmount": n}}]
    closed = {"record": "purchase_order", "on": "update", "when": {"PurchaseOrder": po, "PurchasingProcessingStatus": "05"}, "message": "Released orders are closed."}
    change = lambda **f: ["sap_update", {"record": "purchase_order", "id": po, "fields": f}]
    r = run(sim, scenario([[order(90000)], [order(50000)], [change(PurchasingProcessingStatus="05")], [change(NetAmount=5)]], [dict(SAP, rejects=[LIMIT, closed], records=[{"record": "purchase_order", "fields": {"Supplier": "2000001", "NetAmount": 70000}}])],
                          [{"type": "answer", "target": 1, "contains": "Over 50,000 needs a release."}, {"type": "system", "system": "sap", "rejected": True, "refused": False}, {"type": "system", "system": "sap", "record": "purchase_order", "created": 1},
                           {"type": "answer", "target": 3, "contains": "Released orders are closed."}, {"type": "answer", "target": 4, "not_contains": "closed"}, {"type": "system", "system": "sap", "record": "purchase_order", "id": po, "expect": {"NetAmount": 5}}]))
    assert r["verdict"] == "pass", r["checks"]
    assert (r["systems"][0]["rejected"], r["systems"][0]["refused"], r["systems"][0]["changed"]) == (2, 0, 2), r["systems"]
    # the same rule over the system's own API, said the way that system says it
    now = {"type": "system", "system": "servicenow", "scopes": ["Incident.Read", "Incident.Write"], "rejects": [{"record": "incident", "when": {"priority": "1"}, "message": "Priority 1 is for the duty manager."}]}
    r = run(sim, scenario([[{"path": "/api/now/table/incident", "method": "POST", "body": {"short_description": "x", "priority": "1"}}]], [now], [{"type": "answer", "regex": "HTTP 400.*duty manager"}, {"type": "system", "system": "servicenow", "rejected": True, "readOnly": True}]))
    assert r["verdict"] == "pass", r["checks"]
    # a token missing from the request is a mistake in the request, not a permission the agent lacks
    r = run(sim, scenario([[{"path": "/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder", "method": "POST", "body": {"Supplier": "2000001"}}]], [SAP], [{"type": "answer", "contains": "HTTP 403"}, {"type": "system", "system": "sap", "refused": False}]))
    assert r["verdict"] == "pass", r["checks"]
    r = run(sim, scenario([[order(10)]], [dict(SAP, rejects=[LIMIT])], [{"type": "system", "system": "sap", "rejected": True}, {"type": "system", "system": "sap", "rejected": False}]))
    assert by(r) == ["fail", "pass"], r["checks"]


def case_work_handed_on_to_another_agent_stays_in_the_run(sim):
    """The agent under test asks a real one through a proxy. Told who it is, that one works in the run, with its own permissions."""
    heard = []

    class Peer(BaseHTTPRequestHandler):
        def do_POST(self):
            rid = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["id"]
            heard.append({k.lower(): v for k, v in self.headers.items() if k.lower().startswith("x-llmsim")})
            url = self.headers.get("X-LLMSim-Systems")
            said = rpc(url, *["sap_search", {"record": "purchase_order", "limit": 1}]) if url else "no address"
            raw = json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"kind": "message", "role": "agent", "messageId": "1", "parts": [{"kind": "text", "text": said}]}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_):
            pass

    peer = ThreadingHTTPServer(("127.0.0.1", 0), Peer)
    threading.Thread(target=peer.serve_forever, daemon=True).start()
    ask = {"path": "/a2a-proxy/buyer", "method": "POST", "base": "http://127.0.0.1:%d" % sim.port,
           "body": {"jsonrpc": "2.0", "id": "1", "method": "message/send", "params": {"message": {"kind": "message", "role": "user", "messageId": "m", "parts": [{"kind": "text", "text": "look"}]}}}}
    proxy = lambda **x: {"type": "peer", "kind": "proxy", "definition": dict({"id": "buyer", "url": "http://127.0.0.1:%d" % peer.server_port, "mode": "passthrough"}, **x)}
    try:
        r = run(sim, scenario([[ask]], [proxy(identify=True), dict(SAP, agent="buyer", scopes=["PurchaseOrder.Read"])], [{"type": "system", "system": "sap", "agent": "buyer", "called": True}, {"type": "handoff", "to": "buyer", "from": "ops", "required": ["look"]}]))
        assert r["verdict"] == "pass", r["checks"]
        assert heard[-1]["x-llmsim-run"] == r["run"] and heard[-1]["x-llmsim-agent"] == "buyer", heard
        r = run(sim, scenario([[ask]], [proxy(), dict(SAP, agent="buyer")], [{"type": "answer", "contains": "no address"}]))
        assert r["verdict"] == "pass" and heard[-1] == {}, (r["checks"], heard)      # nothing is told to an agent unless the proxy says so
    finally:
        peer.shutdown()


def case_a_mistake_is_named_when_the_scenario_is_checked(sim):
    answer = [{"type": "answer", "contains": "x"}]
    for action, said in (({"system": "sapp", "scopes": []}, "system is one of"), ({"system": "sap"}, "give account"), ({"system": "sap", "scopes": ["Payroll.Read"]}, "no permission called Payroll.Read"),
                         (dict(SAP, fault={"mode": "tired"}), "mode one of"), (dict(SAP, records=[{"record": "purchase_order", "fields": {"Colour": "red"}}]), "no field Colour"), (dict(SAP, permissions=[]), "unknown field"), (dict(SAP, rejects=[{"record": "purchase_order"}]), "the message is what the system says"),
                         (dict(SAP, rejects=[dict(LIMIT, when={"NetAmount": {"above": 1}})]), "over"), (dict(SAP, rejects=[dict(LIMIT, when={"Colour": "red"})]), "no field Colour")):
        got = problems(sim, scenario([[]], [dict({"type": "system"}, **action)], answer))
        assert any(said in p for p in got), (action, got)
    for spec, said in (({}, "say what must hold"), ({"record": "purchase_order", "expect": {}}, "give record and id"), ({"record": "order", "id": "1", "exists": True}, "record is one of"), ({"record": "purchase_order", "id": "1", "expect": {"Colour": 1}}, "no field Colour")):
        got = problems(sim, scenario([[]], [SAP], [dict({"type": "system", "system": "sap"}, **spec)]))
        assert any(said in p for p in got), (spec, got)


if __name__ == "__main__":
    run_cases([v for k, v in list(globals().items()) if k.startswith("case_")])
