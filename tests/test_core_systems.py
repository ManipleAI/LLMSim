"""Core systems: the sixteen simulated enterprise systems, over both doors.

What is checked is what an agent platform relies on: each vendor's own shapes, that an account
sees only what it was granted however it asks, that both doors agree, and that what was asked is
written down without a secret in it.

    python3 tests/test_core_systems.py
"""

import base64
import json
import os
import stat
import sys
import tempfile
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kit  # noqa: E402

PASSED, FAILED = [], []
ALL = ("salesforce", "sap", "servicenow", "workday", "coupa", "netsuite", "businesscentral", "databricks", "snowflake", "bigquery", "claimcenter", "policycenter", "billingcenter", "mambu", "form3", "complyadvantage")
KEYED = {"mambu": ("apiKey", ""), "complyadvantage": ("Authorization", "Token ")}          # an API key with every call, and no token address
BC = "/v2.0/production/api/v2.0/companies(00000001-0000-4000-8000-00000000a001)"


def check(name, good, detail=""):
    (PASSED if good else FAILED).append(name)
    print("  %s  %s%s" % ("ok  " if good else "FAIL", name, "" if good else "\n        " + str(detail)[:500]))


def q(text):
    return urllib.parse.quote(text, safe="/?&=$(),'")


def signed(system, token):
    name, before = KEYED.get(system, ("Authorization", "Bearer "))
    return {name: before + token}


class Systems:
    def __init__(self, sim):
        self.sim, self.secrets = sim, {}

    def api(self, method, path, body=None):
        status, _, text = self.sim.call(method, "/api/systems" + path, body)
        return status, json.loads(text or "{}")

    def account(self, system, scopes, name="Agent"):
        status, out = self.api("POST", "/accounts", {"system": system, "name": name, "scopes": scopes})
        assert status == 200, out
        self.secrets[out["account"]["id"]] = out["secret"]
        return out["account"], out["secret"]

    def token(self, system, account, secret):
        if system in KEYED:                    # there is nothing to trade: the key itself goes with every call
            return 200, {"access_token": secret, "token_type": "Bearer"}
        path = {"salesforce": "/services/oauth2/token", "sap": "/oauth/token", "servicenow": "/oauth_token.do", "workday": "/ccx/oauth2/company0/token", "coupa": "/oauth2/token",
                "netsuite": "/services/rest/auth/oauth2/v1/token", "businesscentral": "/company0/oauth2/v2.0/token", "databricks": "/oidc/v1/token", "snowflake": "/oauth/token-request", "bigquery": "/token", "form3": "/v1/oauth2/token"}.get(system, "/oauth2/default/v1/token")
        form = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": account["clientId"], "client_secret": secret})
        status, _, text = self.sim.call("POST", "/systems/%s%s" % (system, path), raw=form, headers={"Content-Type": "application/x-www-form-urlencoded"})
        return status, json.loads(text)

    def door(self, system, scopes):
        a, secret = self.account(system, scopes)
        status, out = self.token(system, a, secret)
        assert status == 200, out
        return Door(self.sim, system, out["access_token"], a, secret)


class Door:
    def __init__(self, sim, system, token, account, secret):
        self.sim, self.system, self.token, self.account, self.secret = sim, system, token, account, secret

    def call(self, method, path, body=None, headers=None):
        status, got, text = self.sim.call(method, "/systems/%s%s" % (self.system, q(path)), body, dict(signed(self.system, self.token), **(headers or {})))
        try:
            return status, json.loads(text) if text else None, got
        except ValueError:
            return status, text, got

    def get(self, path, **k):
        return self.call("GET", path, **k)[:2]

    def tool(self, verb, **args):
        status, _, text = self.sim.call("POST", "/systems/%s/mcp" % self.system, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "%s_%s" % (self.system, verb), "arguments": args}},
                                        {"Authorization": "Bearer " + self.secret, "Accept": "application/json, text/event-stream"})
        out = json.loads(text)["result"]
        return out["isError"], out.get("structuredContent") or out["content"][0]["text"]


def everything(s, listing):
    return {x["id"]: s.door(x["id"], x["scopes"]) for x in listing}


# -- the list, accounts and signing in ------------------------------------------------------------

def accounts(s):
    status, out = s.api("GET", "")
    check("the sixteen systems are listed", status == 200 and tuple(x["id"] for x in out["systems"]) == ALL, out)
    check("each says where it answers", all(x["address"].endswith("/systems/" + x["id"]) and x["mcp"] == x["address"] + "/mcp" for x in out["systems"]))
    a, secret = s.account("sap", ["SAP.Invoice.Read", "SupplierInvoice.Read", "Customer.Read"])
    check("a permission is found by its other names and kept once", a["scopes"] == ["Invoice.Read", "BusinessPartner.Read"], a)
    check("the secret is shown once", secret not in json.dumps(s.api("GET", "/accounts")[1]) and "hash" not in json.dumps(s.api("GET", "/accounts")[1]))
    status, out = s.api("POST", "/accounts", {"system": "workday", "name": "x", "scopes": ["Payroll.Write"]})
    check("a permission the system does not have is refused, and the real ones named", status == 400 and "Payroll.Read" in out["message"], out)
    check("an unknown system is refused", s.api("POST", "/accounts", {"system": "nope", "name": "x"})[0] == 404)
    check("an account needs a name", s.api("POST", "/accounts", {"system": "sap", "name": " "})[0] == 400)
    status, out = s.token("sap", a, "wrong")
    check("a wrong secret gets no token", status == 401 and out["error"] == "invalid_client", out)
    for system in ALL:
        b, sec = s.account(system, [])
        status, out = s.token(system, b, sec)
        check("%s gives a token for its client credentials" % system, status == 200 and out["access_token"] and out["token_type"] == "Bearer", out)
    d = s.door("sap", ["Invoice.Read"])
    other = Door(s.sim, "coupa", d.token, d.account, d.secret)
    check("a token of one system does not open another", other.get("/api/invoices")[0] == 401)
    check("nor does its secret, over MCP", s.sim.call("POST", "/systems/coupa/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Authorization": "Bearer " + d.secret})[0] == 401)
    path = "/sap/opu/odata/sap/API_SUPPLIERINVOICE_PROCESS_SRV/A_SupplierInvoice"
    basic = "Basic " + base64.b64encode(("%s:%s" % (d.account["clientId"], d.secret)).encode()).decode()
    check("SAP takes Basic", s.sim.call("GET", "/systems/sap" + path, headers={"Authorization": basic})[0] == 200)
    check("SAP takes an API key", s.sim.call("GET", "/systems/sap" + path, headers={"APIKey": d.secret})[0] == 200)
    c = s.door("salesforce", ["Account.Read"])
    check("Salesforce does not take the secret itself as a token", s.sim.call("GET", "/systems/salesforce/services/data/v66.0/query?q=x", headers={"Authorization": "Bearer " + c.secret})[0] == 401)
    s.api("PUT", "/accounts/" + d.account["id"], {"active": False})
    check("switching an account off ends its tokens at once", d.get(path)[0] == 401)
    check("and its secret over MCP", s.sim.call("POST", "/systems/sap/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Authorization": "Bearer " + d.secret})[0] == 401)
    e = s.door("sap", ["Invoice.Read"])
    status, out = s.api("PUT", "/accounts/" + e.account["id"], {"newSecret": True})
    check("a new secret replaces the old one", out["secret"] != e.secret and e.get(path)[0] == 401 and s.token("sap", e.account, e.secret)[0] == 401 and s.token("sap", e.account, out["secret"])[0] == 200)
    f = s.door("sap", ["Invoice.Read"])
    s.api("PUT", "/accounts/" + f.account["id"], {"scopes": ["PurchaseOrder.Read"]})
    check("a permission taken away counts on the next call, with the token already held", f.get(path)[0] == 403)
    check("an account can be removed", s.api("DELETE", "/accounts/" + f.account["id"])[0] == 200 and f.get(path)[0] == 401)
    check("a secret for a system that does not exist", s.sim.call("GET", "/systems/nope/x")[0] == 404)


# -- a person, signing in from a page in their browser -----------------------------------------------

PAGE = "https://orders.apps.example.com"
BACK = PAGE + "/signed-in"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def _challenge(verifier):
    import hashlib
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def _signin(s, system, app, email, password, verifier, state="s1", back=BACK):
    """(status, Location): the sign-in form posted the way the system's own page posts it."""
    auth = {"salesforce": "/services/oauth2/authorize", "servicenow": "/oauth_auth.do", "sap": "/oauth/authorize"}[system]
    form = urllib.parse.urlencode({"response_type": "code", "client_id": app["clientId"], "redirect_uri": back, "state": state,
                                   "code_challenge": _challenge(verifier), "code_challenge_method": "S256", "email": email, "password": password})
    status, got, text = s.sim.call("POST", "/systems/%s%s" % (system, auth), raw=form, headers=FORM)
    return status, got.get("Location", ""), text


def _trade(s, system, app, code, verifier, back=BACK, origin=PAGE):
    token = {"salesforce": "/services/oauth2/token", "servicenow": "/oauth_token.do", "sap": "/oauth/token"}[system]
    form = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": app["clientId"], "redirect_uri": back, "code_verifier": verifier})
    status, got, text = s.sim.call("POST", "/systems/%s%s" % (system, token), raw=form, headers=dict(FORM, Origin=origin))
    return status, got, json.loads(text or "{}")


def people(s):
    status, out = s.api("POST", "/accounts", {"system": "salesforce", "kind": "person", "name": "Sales rep", "email": "Rep@Company0.example", "scopes": ["Opportunity.Read"]})
    rep, password = out.get("account", {}), out.get("secret", "")
    check("a person is made with an email, and a password shown once", status == 200 and rep["kind"] == "person" and rep["email"] == "rep@company0.example"
          and rep["clientId"] is None and password.startswith("pw_") and password not in json.dumps(s.api("GET", "/accounts")[1]), out)
    check("a client account says it is one", s.account("salesforce", [])[0]["kind"] == "client")
    check("a person needs an email", s.api("POST", "/accounts", {"system": "salesforce", "kind": "person", "name": "x", "scopes": []})[0] == 400)
    check("one email signs in one person per system",
          s.api("POST", "/accounts", {"system": "salesforce", "kind": "person", "name": "x", "email": "rep@company0.example", "scopes": []})[0] == 400)
    status, out = s.api("POST", "/accounts", {"system": "servicenow", "kind": "person", "name": "Agent", "email": "agent@company0.example", "password": "a known password", "scopes": ["Incident.Read"]})
    check("a person can be given a password", status == 200 and out["secret"] == "a known password", out)
    check("a person's password is not a client secret",
          s.sim.call("POST", "/systems/salesforce/services/oauth2/token", raw=urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": "", "client_secret": password}), headers=FORM)[0] == 401)
    check("nor does it open the API with Basic", s.sim.call("GET", "/systems/servicenow/api/now/table/incident",
          headers={"Authorization": "Basic " + base64.b64encode(b"agent@company0.example:a known password").decode()})[0] == 401)

    status, out = s.api("POST", "/apps", {"system": "salesforce", "name": "Orders page", "redirectUris": [BACK], "origins": [PAGE + "/"]})
    app = out.get("app", {})
    check("a sign-in app is made, with no secret", status == 200 and app["clientId"].startswith("salesforce-app-") and app["origins"] == [PAGE] and "secret" not in out, out)
    check("a sign-in app needs an address to send the person back to", s.api("POST", "/apps", {"system": "salesforce", "name": "x", "origins": [PAGE]})[0] == 400)
    check("an origin is only scheme and host", s.api("POST", "/apps", {"system": "salesforce", "name": "x", "redirectUris": [BACK], "origins": [PAGE + "/path"]})[0] == 400)
    check("sign-in apps are listed by system", [a["id"] for a in s.api("GET", "/apps?system=salesforce")[1]["apps"]] == [app["id"]])
    listing = {x["id"]: x for x in s.api("GET", "")[1]["systems"]}
    check("each system says where a person signs in", listing["salesforce"]["authorize"].endswith("/systems/salesforce/services/oauth2/authorize")
          and listing["bigquery"]["authorize"].endswith("/o/oauth2/v2/auth") and listing["salesforce"]["apps"] == 1, listing["salesforce"])

    v = "a-verifier-long-enough-for-pkce-0123456789abcdef"
    query = urllib.parse.urlencode({"response_type": "code", "client_id": app["clientId"], "redirect_uri": BACK, "state": "s1",
                                    "code_challenge": _challenge(v), "code_challenge_method": "S256"})
    status, got, text = s.sim.call("GET", "/systems/salesforce/services/oauth2/authorize?" + query)
    check("the sign-in page is the system's own", status == 200 and "Sign in to Salesforce" in text and "Orders page" in text and got["Content-Type"].startswith("text/html")
          and "Access-Control-Allow-Origin" not in got, (status, text[:200]))
    status, got, text = s.sim.call("GET", "/systems/salesforce/services/oauth2/authorize?" + query.replace(urllib.parse.quote(BACK, safe=""), urllib.parse.quote("https://elsewhere.example/x", safe="")))
    check("an address the app was not registered with is refused on the page", status == 400 and "not registered" in text and "Location" not in got, (status, got))
    status, got, _ = s.sim.call("GET", "/systems/salesforce/services/oauth2/authorize?" + query.replace("code_challenge_method=S256", "code_challenge_method=plain"))
    check("without PKCE the person is sent back with an error", status == 302 and "error=invalid_request" in got["Location"] and "state=s1" in got["Location"], got)
    status, got, _ = s.sim.call("GET", "/systems/salesforce/services/oauth2/authorize?" + query.replace("client_id=", "client_id=nope"))
    check("an unknown app is refused on the page", status == 400)
    status, where, text = _signin(s, "salesforce", app, "rep@company0.example", "wrong", v)
    check("a wrong password is refused on the page", status == 401 and "not right" in text and not where, status)
    status, where, _ = _signin(s, "salesforce", app, "REP@company0.example", password, v)
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(where).query).get("code", [""])[0]
    check("the right one sends the person back with a code and the state", status == 302 and where.startswith(BACK + "?") and code and "state=s1" in where, where)
    status, _, out = _trade(s, "salesforce", app, code, "not-the-verifier")
    check("a code with the wrong verifier gets no token", status == 400 and out["error"] == "invalid_grant", out)
    status, where, _ = _signin(s, "salesforce", app, "rep@company0.example", password, v)
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(where).query)["code"][0]
    status, got, out = _trade(s, "salesforce", app, code, v)
    check("the code and its verifier are traded for the person's token", status == 200 and out["access_token"] and out["instance_url"].endswith("/systems/salesforce")
          and out["scope"] == "Opportunity.Read", out)
    check("the token answer lets the page read it", got.get("Access-Control-Allow-Origin") == PAGE and got.get("Vary") == "Origin" and "Access-Control-Allow-Credentials" not in got, got)
    check("a code is good once", _trade(s, "salesforce", app, code, v)[0] == 400)
    me = {"Authorization": "Bearer " + out["access_token"], "Origin": PAGE}
    status, got, text = s.sim.call("GET", "/systems/salesforce/services/data/v66.0/query?q=" + urllib.parse.quote("SELECT Name, Amount FROM Opportunity LIMIT 3"), headers=me)
    check("the page reads what the person may read", status == 200 and json.loads(text)["totalSize"] == 3 and got.get("Access-Control-Allow-Origin") == PAGE, (status, text[:200]))
    status, got, text = s.sim.call("GET", "/systems/salesforce/services/data/v66.0/query?q=" + urllib.parse.quote("SELECT Name FROM Account LIMIT 3"), headers=me)
    check("and not what the person may not", status == 403 and got.get("Access-Control-Allow-Origin") == PAGE, (status, text[:200]))
    seen = s.api("GET", "/activity?system=salesforce&limit=20")[1]["activity"]
    check("the person's sign-in and calls are written down as theirs", any(a["accountName"] == "Sales rep" and a["via"] == "browser" and "Signed in on the sign-in page" in a["what"] for a in seen)
          and any(a["accountName"] == "Sales rep" and a["via"] == "browser" and a["object"] == "Opportunity" for a in seen), seen[:4])
    status, where, _ = _signin(s, "salesforce", app, "rep@company0.example", password, v)
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(where).query)["code"][0]
    other = s.api("POST", "/apps", {"system": "salesforce", "name": "Another page", "redirectUris": [BACK], "origins": []})[1]["app"]
    check("a code given to one app is not traded by another", _trade(s, "salesforce", other, code, v)[0] == 400)
    status, where, _ = _signin(s, "salesforce", app, "rep@company0.example", password, v)
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(where).query)["code"][0]
    check("nor for another address", _trade(s, "salesforce", app, code, v, back=BACK + "/other")[0] == 400)

    asks = {"Origin": PAGE, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization, x-custom"}
    status, got, _ = s.sim.call("OPTIONS", "/systems/salesforce/services/data/v66.0/query", headers=asks)
    check("a page on a registered origin is let through when the browser asks first", status == 204 and got.get("Access-Control-Allow-Origin") == PAGE
          and "GET" in got.get("Access-Control-Allow-Methods", "") and "x-custom" in got.get("Access-Control-Allow-Headers", "") and "Authorization" in got.get("Access-Control-Allow-Headers", ""), got)
    status, got, text = s.sim.call("OPTIONS", "/systems/salesforce/services/data/v66.0/query", headers=dict(asks, Origin="https://evil.example"))
    check("a page on any other origin is not", status == 403 and "Access-Control-Allow-Origin" not in got and "evil.example" in text, (status, got))
    status, got, _ = s.sim.call("GET", "/systems/salesforce/services/data/v66.0/query?q=x", headers={"Authorization": "Bearer " + out["access_token"], "Origin": "https://evil.example"})
    check("and its calls carry no CORS answer, so its browser keeps the reply from it", "Access-Control-Allow-Origin" not in got, got)
    check("a registered origin is one system's only", s.sim.call("OPTIONS", "/systems/servicenow/api/now/table/incident", headers=asks)[0] == 403)
    status, got, _ = s.sim.call("OPTIONS", "/systems/salesforce/services/oauth2/token", headers=dict(asks, **{"Access-Control-Request-Method": "POST"}))
    check("the token endpoint answers the browser's question too", status == 204 and got.get("Access-Control-Allow-Origin") == PAGE, got)
    status, got, _ = s.sim.call("POST", "/systems/salesforce/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Origin": PAGE, "Authorization": "Bearer " + out["access_token"]})
    check("MCP is not opened to pages", "Access-Control-Allow-Origin" not in got, got)

    status, out = s.api("PATCH", "/apps/" + app["id"], {"origins": []})
    check("an app's origins can be changed", status == 200 and out["app"]["origins"] == [], out)
    check("and a page on an origin taken away is no longer let through", s.sim.call("OPTIONS", "/systems/salesforce/services/data/v66.0/query", headers=asks)[0] == 403)
    check("a sign-in app can be removed", s.api("DELETE", "/apps/" + other["id"])[0] == 200 and s.api("DELETE", "/apps/" + other["id"])[0] == 404)
    s.api("PUT", "/accounts/" + rep["id"], {"active": False})
    s.api("PATCH", "/apps/" + app["id"], {"origins": [PAGE]})
    status, where, text = _signin(s, "salesforce", app, "rep@company0.example", password, v)
    check("a person switched off cannot sign in", status == 401 and "switched off" in text, status)

    # ServiceNow and SAP, the other two a page is most often pointed at.
    snapp = s.api("POST", "/apps", {"system": "servicenow", "name": "Incidents page", "redirectUris": [BACK], "origins": [PAGE]})[1]["app"]
    status, where, _ = _signin(s, "servicenow", snapp, "agent@company0.example", "a known password", v)
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(where).query).get("code", [""])[0]
    status, _, out = _trade(s, "servicenow", snapp, code, v)
    status, got, text = s.sim.call("GET", "/systems/servicenow/api/now/table/incident?sysparm_limit=2", headers={"Authorization": "Bearer " + out.get("access_token", ""), "Origin": PAGE})
    check("servicenow: a person signs in from a page and reads incidents", status == 200 and len(json.loads(text)["result"]) == 2 and got.get("Access-Control-Allow-Origin") == PAGE, (status, text[:200]))
    sap_person = s.api("POST", "/accounts", {"system": "sap", "kind": "person", "name": "Planner", "email": "planner@company0.example", "password": "planner-pass", "scopes": ["SalesOrder.Read"]})[1]
    sapapp = s.api("POST", "/apps", {"system": "sap", "name": "Deliveries page", "redirectUris": [BACK], "origins": [PAGE]})[1]["app"]
    status, where, _ = _signin(s, "sap", sapapp, "planner@company0.example", "planner-pass", v)
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(where).query).get("code", [""])[0]
    status, _, out = _trade(s, "sap", sapapp, code, v)
    status, got, text = s.sim.call("GET", "/systems/sap/sap/opu/odata/sap/API_SALES_ORDER_SRV/A_SalesOrder?$top=2&$format=json",
                                   headers={"Authorization": "Bearer " + out.get("access_token", ""), "Origin": PAGE})
    rows = json.loads(text)["d"]["results"] if status == 200 else []
    check("sap: a person signs in from a page and reads sales orders, each with its requested delivery date",
          status == 200 and len(rows) == 2 and all(r["RequestedDeliveryDate"].startswith("/Date(") for r in rows) and sap_person["account"]["kind"] == "person", (status, text[:300]))


# -- each vendor's shape ---------------------------------------------------------------------------

def salesforce(d, s):
    v = "/services/data/v66.0"

    def soql(text):
        return _soql(d, text)
    st, out = soql("SELECT Id, Name, Amount, Account.Name FROM Opportunity WHERE IsClosed = false AND Amount > 50000 ORDER BY Amount DESC LIMIT 5")
    rec = out["records"][0]
    check("salesforce: SOQL with a parent field, a filter and an order", st == 200 and out["totalSize"] == 5 and out["done"] and rec["attributes"]["type"] == "Opportunity" and rec["Account"]["Name"]
          and [r["Amount"] for r in out["records"]] == sorted([r["Amount"] for r in out["records"]], reverse=True), out)
    st, out = soql("SELECT COUNT() FROM Account")
    check("salesforce: COUNT()", out == {"totalSize": 12, "done": True, "records": []}, out)
    st, out = soql("SELECT StageName, COUNT(Id) n, SUM(Amount) FROM Opportunity GROUP BY StageName ORDER BY COUNT(Id) DESC")
    check("salesforce: an aggregate names its unnamed column expr0", st == 200 and set(out["records"][0]) == {"attributes", "StageName", "n", "expr0"} and sum(r["n"] for r in out["records"]) == 60, out)
    st, out = soql("SELECT Name FROM Account WHERE Name LIKE 'Company7%' AND BillingCountry IN ('GB','DE')")
    check("salesforce: LIKE and IN", [r["Name"] for r in out["records"]] == ["Company7"], out)
    st, out = soql("SELECT Id FROM Opportunity WHERE CloseDate = THIS_QUARTER")
    st2, wide = soql("SELECT Id FROM Opportunity WHERE CloseDate = THIS_YEAR")
    st3, days = soql("SELECT Id FROM Opportunity WHERE CloseDate = LAST_N_DAYS:30 AND IsClosed = true")
    check("salesforce: date literals", st == st2 == st3 == 200 and 0 < out["totalSize"] < wide["totalSize"] and days["totalSize"] > 0, (out, wide, days))
    st, out = soql("SELECT Nope FROM Account")
    check("salesforce: an unknown field is INVALID_FIELD", st == 400 and out[0]["errorCode"] == "INVALID_FIELD", out)
    check("salesforce: an unknown object is INVALID_TYPE", soql("SELECT Id FROM Nope")[1][0]["errorCode"] == "INVALID_TYPE")
    check("salesforce: what is not a query is MALFORMED_QUERY", soql("DELETE FROM Account")[1][0]["errorCode"] == "MALFORMED_QUERY")
    st, out = soql("SELECT Name FROM Account WHERE Name = 'O\\'Brien'")
    check("salesforce: an escaped quote is a quote", st == 200 and out["totalSize"] == 0, out)
    st, out, _ = d.call("POST", v + "/sobjects/Case", {"Subject": "Made by a test", "Priority": "High"})
    st2, got = d.get(v + "/sobjects/Case/" + out["id"])
    check("salesforce: a record is created and read back", st == 201 and out["success"] and got["Subject"] == "Made by a test" and got["Status"] == "New" and got["IsClosed"] is False and len(out["id"]) == 18, (out, got))
    st, body, _ = d.call("PATCH", v + "/sobjects/Case/" + out["id"], {"Status": "Closed"})
    check("salesforce: an update answers 204 with nothing", st == 204 and body is None and d.get(v + "/sobjects/Case/" + out["id"])[1]["Status"] == "Closed")
    check("salesforce: and a delete", d.call("DELETE", v + "/sobjects/Case/" + out["id"])[0] == 204 and d.get(v + "/sobjects/Case/" + out["id"])[0] == 404)
    st, out, _ = d.call("POST", v + "/sobjects/Opportunity", {"Name": "x"})
    check("salesforce: a missing field is REQUIRED_FIELD_MISSING", st == 400 and out[0]["errorCode"] == "REQUIRED_FIELD_MISSING", out)
    check("salesforce: describe", any(f["name"] == "Amount" for f in d.get(v + "/sobjects/Opportunity/describe")[1]["fields"]))
    few = s.door("salesforce", ["Opportunity.Read"])
    st, out = _soql(few, "SELECT Name, Account.Name FROM Opportunity")
    check("salesforce: a parent's field needs the parent's permission", st == 403 and out[0]["errorCode"] == "INSUFFICIENT_ACCESS", out)
    check("salesforce: so does a subquery", _soql(few, "SELECT Id FROM Opportunity WHERE AccountId IN (SELECT Id FROM Account)")[0] in (400, 403))


def _soql(d, text):
    st, _, body = d.sim.call("GET", "/systems/salesforce/services/data/v66.0/query?q=" + urllib.parse.quote(text, safe=""), headers={"Authorization": "Bearer " + d.token})
    return st, json.loads(body)


def sap(d, s):
    base = "/sap/opu/odata/sap"
    st, out = d.get(base + "/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder?$filter=Supplier eq '2000001' and NetAmount gt 100.00M&$orderby=NetAmount desc&$top=2&$inlinecount=allpages&$select=PurchaseOrder,NetAmount")
    rows = out["d"]["results"]
    check("sap: an OData v2 list with a filter, an order and a count", st == 200 and len(rows) == 2 and int(out["d"]["__count"]) >= 2 and set(rows[0]) == {"__metadata", "PurchaseOrder", "NetAmount"} and isinstance(rows[0]["NetAmount"], str)
          and float(rows[0]["NetAmount"]) >= float(rows[1]["NetAmount"]), out)
    st, out = d.get(base + "/API_SALES_ORDER_SRV/A_SalesOrder?$top=1")
    order = out["d"]["results"][0]
    check("sap: a date is /Date(ms)/", order["SalesOrderDate"].startswith("/Date("), order)
    check("sap: a sales order has a requested delivery date, after it was ordered",
          order["RequestedDeliveryDate"].startswith("/Date(") and int(order["RequestedDeliveryDate"][6:-2]) > int(order["SalesOrderDate"][6:-2]), order)
    st, out = d.get(base + "/API_SALES_ORDER_SRV/A_SalesOrder('%s')?$expand=to_Item" % order["SalesOrder"])
    items = out["d"]["to_Item"]["results"]
    check("sap: an order's lines add up to its total", st == 200 and abs(sum(float(i["NetAmount"]) for i in items) - float(order["TotalNetAmount"])) < 0.02, out)
    st, text = d.get(base + "/API_SALES_ORDER_SRV/A_SalesOrder/$count")
    check("sap: $count is a bare number", st == 200 and int(text) == 143, text)
    st, out = d.get(base + "/API_SALES_ORDER_SRV/A_SalesOrder?$filter=SalesOrderDate ge datetime'2026-12-01T00:00:00'")
    check("sap: a datetime in a filter", st == 200 and 0 < len(out["d"]["results"]) < 30, out)
    st, out = d.get(base + "/API_BUSINESS_PARTNER/A_BusinessPartner?$filter=substringof('Enterprise1',BusinessPartnerName) eq true")
    check("sap: substringof", len(out["d"]["results"]) == 1, out)
    body = {"SoldToParty": "1000001", "TotalNetAmount": "500.00"}
    st, out, got = d.call("POST", base + "/API_SALES_ORDER_SRV/A_SalesOrder", body)
    check("sap: a write without a CSRF token is refused", st == 403 and "CSRF" in out["error"]["message"]["value"], out)
    token = d.call("GET", base + "/API_SALES_ORDER_SRV/", headers={"X-CSRF-Token": "Fetch"})[2].get("X-CSRF-Token")
    st, out, _ = d.call("POST", base + "/API_SALES_ORDER_SRV/A_SalesOrder", body, {"X-CSRF-Token": token or ""})
    check("sap: and with one it is made", st == 201 and out["d"]["SalesOrder"] == "0000005100" and out["d"]["OverallSDProcessStatus"] == "A", out)
    meta = d.get(base + "/API_SALES_ORDER_SRV/$metadata")[1]
    check("sap: $metadata is XML", "<EntityType Name=\"A_SalesOrderType\">" in meta)
    check("sap: $metadata types the delivery date as a date", '<Property Name="RequestedDeliveryDate" Type="Edm.DateTime"/>' in meta, meta[:300])
    st, out = d.get(base + "/API_SALES_ORDER_SRV/A_SalesOrder?$filter=Nope eq 1")
    check("sap: an unknown property is said in SAP's shape", st == 400 and "Nope" in out["error"]["message"]["value"], out)
    check("sap: an unknown service is not found", d.get(base + "/API_NOPE/X")[0] == 404)


def suppliers(open_doors, s):
    """Taking on a supplier, from what it filled in to the file of the decision, over three systems."""
    sf, erp, now = open_doors["salesforce"], open_doors["sap"], open_doors["servicenow"]
    base, name = "/sap/opu/odata/sap", "Enterprise26 Consulting"
    st, out = _soql(sf, "SELECT Supplier_Name__c, Missing_Documents__c FROM Supplier_Registration__c WHERE Missing_Documents__c != null ORDER BY Supplier_Name__c")
    check("suppliers: what is missing from a registration", st == 200 and [r["Supplier_Name__c"][:12] for r in out["records"]] == ["Enterprise22", "Enterprise23", "Enterprise27"], out)
    st, out = _soql(sf, "SELECT Name FROM Supplier_Certificate__c WHERE Supplier_Name__c LIKE 'Enterprise22%' AND Valid_Until__c < TODAY")
    check("suppliers: a certificate that has expired", st == 200 and [r["Name"] for r in out["records"]] == ["ISO 9001"], out)
    st, out = _soql(sf, "SELECT Supplier_Name__c FROM Company_Report__c WHERE Register_Status__c != 'active'")
    check("suppliers: a company that is not active", st == 200 and [r["Supplier_Name__c"] for r in out["records"]] == ["Enterprise27 Energy"], out)
    others = [r for r in _soql(sf, "SELECT Supplier_Name__c, Account_Holder__c FROM Bank_Check__c")[1]["records"] if r["Supplier_Name__c"] != r["Account_Holder__c"]]
    check("suppliers: one account belongs to somebody else", [r["Supplier_Name__c"] for r in others] == ["Enterprise25 Paper"], others)
    names = {o: {r["Supplier_Name__c"] for r in _soql(sf, "SELECT Supplier_Name__c FROM " + o)[1]["records"]} for o in ("Supplier_Registration__c", "Company_Report__c", "Bank_Check__c", "Credit_Report__c")}
    check("suppliers: every one has a register, a bank and a credit report", len(names["Company_Report__c"]) == 6 and all(n == names["Company_Report__c"] for n in names.values()), names)
    check("salesforce: a custom object is described like any other", any(f["name"] == "Valid_Until__c" for f in sf.get("/services/data/v66.0/sobjects/Supplier_Certificate__c/describe")[1]["fields"]))
    check("salesforce: a report cannot be changed", sf.call("POST", "/services/data/v66.0/sobjects/Credit_Report__c", {"Supplier_Name__c": "x"})[0] in (400, 403, 405))

    # The same people in another system: a director who works here, and nobody who said so.
    directors = _soql(sf, "SELECT Directors__c FROM Company_Report__c WHERE Supplier_Name__c = '%s'" % name)[1]["records"][0]["Directors__c"].split(", ")
    here = [n for n in directors if now.get("/api/now/table/sys_user?sysparm_query=name=" + n)[1]["result"]]
    said = now.get("/api/now/table/u_outside_interest?sysparm_query=u_company=" + name)[1]["result"]
    check("suppliers: a director works here and did not declare it", len(directors) == 2 and len(here) == 1 and said == [], (directors, here, said))
    listed = now.get("/api/now/table/u_sanctions_entry?sysparm_query=u_nameLIKESpecimen^ORu_other_spellingsLIKESpecimen")[1]["result"]
    owners = _soql(sf, "SELECT Supplier_Name__c FROM Company_Report__c WHERE Owners__c LIKE '%Ivor Specimen%'")[1]["records"]
    check("suppliers: an owner is on a sanctions list", len(listed) == 1 and listed[0]["u_name"] == "Ivor Specimen" and len(owners) == 1, (listed, owners))

    st, out = erp.get(base + "/YY1_PURCHASINGBUDGET_CDS/YY1_PurchasingBudget?$filter=Department eq 'Marketing' and FiscalYear eq '2027'")
    row = out["d"]["results"][0]
    check("sap: a custom service answers like SAP's own", st == 200 and len(out["d"]["results"]) == 1 and float(row["BudgetAmount"]) - float(row["CommittedAmount"]) == 22000, out)
    late = short = 0
    items = {i["PurchaseOrder"]: i for i in erp.get(base + "/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrderItem")[1]["d"]["results"]}
    arrived = erp.get(base + "/API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentItem")[1]["d"]["results"]
    for g in arrived:
        i = items[g["PurchaseOrder"]]
        late += int(g["PostingDate"][6:-2]) > int(i["ScheduleLineDeliveryDate"][6:-2])
        short += g["QuantityInEntryUnit"] < i["OrderQuantity"]
    check("sap: some orders came late, and some in part", len(items) == 50 and 0 < late < 10 and 0 < short < 10, (late, short))

    path = base + "/API_BUSINESS_PARTNER/A_BusinessPartner"
    partner = {"BusinessPartnerCategory": "2", "BusinessPartnerGrouping": "BP02", "OrganizationBPName1": "Enterprise21 Cleaning", "to_BusinessPartnerRole": [{"BusinessPartnerRole": "FLVN01"}],
               "to_BusinessPartnerAddress": {"results": [{"Country": "NL"}]}}
    csrf = {"X-CSRF-Token": erp.call("GET", base + "/API_BUSINESS_PARTNER/", headers={"X-CSRF-Token": "Fetch"})[2].get("X-CSRF-Token")}
    st, out, _ = erp.call("POST", path, partner, csrf)
    made = out.get("d", {})
    check("sap: a supplier is made with its role and country, and gets a number", st == 201 and made["Supplier"] == made["BusinessPartner"] == "2000009" and made["Customer"] == "" and made["Country"] == "NL"
          and made["BusinessPartnerName"] == "Enterprise21 Cleaning", out)
    st, out, _ = erp.call("POST", path, {"OrganizationBPName1": "No category"}, csrf)
    check("sap: a business partner needs a category", st == 400 and "BusinessPartnerCategory" in out["error"]["message"]["value"], out)
    st, out, _ = erp.call("POST", path, dict(partner, to_BuPaIdentification=[]), csrf)
    check("sap: what is not simulated is refused by name, not dropped", st == 400 and "to_BuPaIdentification" in out["error"]["message"]["value"], out)
    reader = s.door("sap", ["BusinessPartner.Read"])
    check("sap: reading partners does not allow making one", reader.call("POST", path, partner, csrf)[0] == 403)
    wrong, out = erp.tool("create", record="business_partner", fields={"BusinessPartnerCategory": "2", "BusinessPartnerName": "Company13", "BusinessPartnerRole": "FLCU01"})
    check("mcp: a customer is made the same way", not wrong and out["created"]["Customer"] == "2000010" and out["created"]["Supplier"] == "" and out["created"]["OrganizationBPName1"] == "Company13", out)

    st, out, _ = now.call("POST", "/api/now/table/u_audit_file", {"u_title": "New supplier", "u_content": "All checks in order."})
    check("servicenow: a file gets the next number", st == 201 and out["result"]["number"] == "AUD0010002", out)
    check("servicenow: and needs its content", now.call("POST", "/api/now/table/u_audit_file", {"u_title": "Empty"})[0] == 400)
    for system in ("salesforce", "sap", "servicenow"):
        s.api("POST", "/%s/reset" % system)
    check("suppliers: a reset takes the new ones away", len(erp.get(path + "?$filter=Supplier ne ''")[1]["d"]["results"]) == 8)


def servicenow(d, s):
    st, out, got = d.call("GET", "/api/now/table/incident?sysparm_query=active=true^priority=1^ORDERBYDESCopened_at&sysparm_limit=3&sysparm_fields=number,priority,state")
    check("servicenow: an encoded query, with the total in a header", st == 200 and len(out["result"]) == 3 and set(out["result"][0]) == {"number", "priority", "state"} and int(got["X-Total-Count"]) >= 3, (out, got))
    a = len(d.get("/api/now/table/incident?sysparm_query=priority=1")[1]["result"])
    b = len(d.get("/api/now/table/incident?sysparm_query=priority=2")[1]["result"])
    both = len(d.get("/api/now/table/incident?sysparm_query=priority=1^ORpriority=2")[1]["result"])
    check("servicenow: ^OR", both == a + b and a and b, (a, b, both))
    check("servicenow: LIKE and IN", len(d.get("/api/now/table/incident?sysparm_query=short_descriptionLIKEVPN^stateIN1,2")[1]["result"]) > 0)
    st, out = d.get("/api/now/table/incident?sysparm_display_value=true&sysparm_limit=1")
    check("servicenow: display values", " - " in out["result"][0]["priority"], out)
    st, out, _ = d.call("POST", "/api/now/table/incident", {"short_description": "Made by a test", "priority": "2"})
    made = out["result"]
    check("servicenow: an incident gets the next number", st == 201 and made["number"] == "INC0010061" and made["state"] == "1" and len(made["sys_id"]) == 32, made)
    st, out, _ = d.call("PATCH", "/api/now/table/incident/" + made["sys_id"], {"state": "6"})
    check("servicenow: an update answers the record", st == 200 and out["result"]["state"] == "6", out)
    st, out = d.get("/api/now/table/incident/nope")
    check("servicenow: not found", st == 404 and out["error"]["message"] == "No Record found", out)
    st, out = d.get("/api/now/stats/incident?sysparm_count=true&sysparm_query=priority=1")
    check("servicenow: the aggregate API", out["result"]["stats"]["count"] == str(a), out)


def workday(d, s):
    st, out = d.get("/ccx/api/staffing/v7/company0/workers?limit=3")
    check("workday: workers, with a total", st == 200 and out["total"] == 40 and len(out["data"]) == 3 and out["data"][0]["descriptor"], out)
    st, out = d.get("/ccx/service/customreport2/company0/ISU_Reports/Payroll_Results?period=2026-11&format=json")
    check("workday: a report as a service", st == 200 and len(out["Report_Entry"]) > 30 and all(r["period"] == "2026-11" for r in out["Report_Entry"]), str(out)[:200])
    st, out, _ = d.call("POST", "/ccx/api/absenceManagement/v1/company0/timeOffEntries", {"employeeID": "21009", "startDate": "2027-01-04", "days": 3})
    check("workday: time off is submitted", st == 201 and out["status"] == "Submitted" and out["id"] == "TO-0021", out)
    few = s.door("workday", ["Worker.Read"])
    st, out = few.get("/ccx/service/customreport2/company0/ISU_Reports/Payroll_Results")
    check("workday: payroll needs its own permission", st == 403 and out["code"] == "S22", out)
    check("workday: a filter that is not one is refused", d.get("/ccx/api/staffing/v7/company0/workers?nope=1")[0] == 400)


def coupa(d, s):
    st, out = d.get("/api/requisitions?status=pending_approval&total[gt]=100&order_by=total&dir=desc")
    check("coupa: a bare list, filtered and ordered", st == 200 and isinstance(out, list) and out and all(r["status"] == "pending_approval" for r in out) and out[0]["total"] >= out[-1]["total"], out)
    st, done, _ = d.call("PUT", "/api/requisitions/%d/approve" % out[0]["id"])
    check("coupa: a requisition is approved", st == 200 and done["status"] == "approved", done)
    st, out, _ = d.call("POST", "/api/invoices", {"supplier": "Enterprise2"})
    check("coupa: what is missing is said by field", st == 400 and "total" in out["errors"], out)
    few = s.door("coupa", ["Requisition.Read"])
    check("coupa: reading does not allow approving", few.call("PUT", "/api/requisitions/9001/approve")[0] == 403)


def netsuite(d, s):
    st, out = d.get("/services/rest/record/v1/invoice?limit=2&q=status IS \"Open\" AND total GREATER 100")
    check("netsuite: a list names records by id and link", st == 200 and out["count"] == 2 and out["hasMore"] and set(out["items"][0]) == {"links", "id"}, out)
    st, rec = d.get("/services/rest/record/v1/invoice/" + out["items"][0]["id"])
    check("netsuite: a record by its id", rec["status"] == "Open" and rec["total"] > 100, rec)
    st, out, _ = d.call("POST", "/services/rest/query/v1/suiteql", {"q": "SELECT status, COUNT(*) AS n, SUM(total) AS total FROM invoice GROUP BY status"})
    check("netsuite: SuiteQL wants Prefer: transient", st == 400 and "transient" in out["o:errorDetails"][0]["detail"], out)
    st, out, _ = d.call("POST", "/services/rest/query/v1/suiteql", {"q": "SELECT type, COUNT(*) AS n FROM transaction GROUP BY type ORDER BY type"}, {"Prefer": "transient"})
    check("netsuite: and counts every kind of transaction", st == 200 and [(i["type"], i["n"]) for i in out["items"]] == [("CustInvc", "40"), ("VendBill", "30")], out)
    st, out, got = d.call("POST", "/services/rest/record/v1/vendorbill", {"vendorname": "Enterprise2", "total": 10})
    check("netsuite: a new record's address is in Location", st == 204 and got["Location"].endswith("/vendorbill/6631"), got)
    few = s.door("netsuite", ["Invoice.Read"])
    st, out, _ = few.call("POST", "/services/rest/query/v1/suiteql", {"q": "SELECT * FROM transaction"}, {"Prefer": "transient"})
    check("netsuite: the view over two tables needs both permissions", st == 403, out)


def businesscentral(d, s):
    st, out = d.get(BC + "/salesInvoices?$filter=status eq 'Open' and totalAmountIncludingTax gt 100&$top=3&$count=true")
    check("business central: an OData v4 list", st == 200 and len(out["value"]) == 3 and out["@odata.count"] >= 3 and out["value"][0]["@odata.etag"], out)
    st, made, _ = d.call("POST", BC + "/customers", {"displayName": "Made by a test"})
    check("business central: a customer is created", st == 201 and made["id"], made)
    check("business central: a change needs If-Match", d.call("PATCH", BC + "/customers(%s)" % made["id"], {"country": "NL"})[0] == 400)
    st, out, _ = d.call("PATCH", BC + "/customers(%s)" % made["id"], {"country": "NL"}, {"If-Match": made["@odata.etag"]})
    check("business central: and goes through with the etag", st == 200 and out["country"] == "NL", out)
    check("business central: another company is not found", d.get(BC.replace("a001", "a002") + "/items")[0] == 404)


def warehouses(doors, s):
    d = doors["databricks"]
    wh = {"warehouse_id": "a1b2c3d4e5f60718"}

    def dbx(door, sql, **k):
        st, out, _ = door.call("POST", "/api/2.0/sql/statements", dict(wh, statement=sql, **k))
        return st, out
    st, out = dbx(d, "SELECT c.name, ROUND(SUM(o.net_amount), 2) AS revenue FROM main.sales.orders o JOIN main.sales.customers c ON o.customer_id = c.customer_id GROUP BY c.name ORDER BY revenue DESC LIMIT 3")
    check("databricks: a join over two tables", st == 200 and out["status"]["state"] == "SUCCEEDED" and out["manifest"]["schema"]["columns"][1]["type_name"] == "DOUBLE" and len(out["result"]["data_array"]) == 3, out)
    check("databricks: the statement can be asked for again", d.get("/api/2.0/sql/statements/" + out["statement_id"])[1]["result"] == out["result"])
    for name, sql in {
        "date_trunc": "SELECT date_trunc('month', order_date) AS m, COUNT(*) AS n FROM main.sales.orders GROUP BY 1 ORDER BY 1",
        "a name of a column right after a comma": "SELECT customer_id, orders.order_id FROM main.sales.orders",
        "backticks": "SELECT COUNT(*) FROM `main`.`sales`.`orders`",
        "interval": "SELECT COUNT(*) FROM sales.orders WHERE order_date >= current_date() - INTERVAL 30 DAYS",
        "date_sub": "SELECT COUNT(*) FROM main.sales.orders WHERE order_date >= date_sub(current_date(), 30)",
        "date_format": "SELECT date_format(order_date, 'yyyy-MM') AS m, SUM(net_amount) FROM main.sales.orders GROUP BY 1",
        "a common table expression": "WITH t AS (SELECT customer_id, SUM(net_amount) AS s FROM main.sales.orders GROUP BY customer_id) SELECT * FROM t WHERE s > 0",
        "a window": "SELECT customer_id, RANK() OVER (ORDER BY SUM(net_amount) DESC) AS r FROM main.sales.orders GROUP BY customer_id",
        "a cast and year()": "SELECT CAST(SUM(net_amount) AS DECIMAL(18,2)) FROM main.sales.orders WHERE year(order_date) = 2026",
        "two tables and a comma": "SELECT COUNT(*) FROM main.sales.orders o, main.sales.customers c WHERE o.customer_id = c.customer_id",
        "show tables": "SHOW TABLES IN main.sales", "describe": "DESCRIBE TABLE main.sales.orders",
    }.items():
        st, out = dbx(d, sql)
        check("databricks: " + name, out["status"]["state"] == "SUCCEEDED" and out["result"]["row_count"] > 0, out)
    st, out = dbx(d, "SELECT COUNT(*) FROM orders", schema="sales", catalog="main")
    check("databricks: a bare table name in the schema asked for", out["status"]["state"] == "SUCCEEDED" and out["result"]["data_array"] == [["600"]], out)
    few = s.door("databricks", ["Sales.Read"])
    for name, sql in {"plainly": "SELECT * FROM main.operations.machine_daily", "in a join": "SELECT 1 FROM main.sales.orders o JOIN main.operations.machine_daily m ON 1=1", "in a subquery": "SELECT (SELECT MAX(units) FROM main.operations.machine_daily)",
                      "by its stored name": "SELECT * FROM operations__machine_daily", "in a CTE": "WITH x AS (SELECT * FROM main.operations.machine_daily) SELECT * FROM x"}.items():
        st, out = dbx(few, sql)
        check("databricks: a table not granted is refused " + name, out["status"]["state"] == "FAILED" and out["status"]["error"]["error_code"] == "PERMISSION_DENIED", out)
    check("databricks: and is not in the catalogue shown", [t["full_name"] for t in few.get("/api/2.1/unity-catalog/tables?catalog_name=main&schema_name=operations")[1]["tables"]] == [])
    for name, sql in {"DROP": "DROP TABLE main.sales.orders", "INSERT": "INSERT INTO main.sales.orders VALUES (1)", "two statements": "SELECT 1; DROP TABLE sales__orders", "a CTE that deletes": "WITH x AS (SELECT 1) DELETE FROM sales__orders",
                      "PRAGMA": "PRAGMA table_info(x)", "ATTACH": "ATTACH 'x' AS y", "the schema table": "SELECT * FROM sqlite_master", "load_extension": "SELECT load_extension('x')"}.items():
        st, out = dbx(d, sql)
        check("databricks: %s is not run" % name, out["status"]["state"] == "FAILED", out)
    check("databricks: and nothing was lost", dbx(d, "SELECT COUNT(*) FROM main.sales.orders")[1]["result"]["data_array"] == [["600"]])
    check("databricks: an unknown warehouse", d.call("POST", "/api/2.0/sql/statements", {"warehouse_id": "x", "statement": "SELECT 1"})[0] == 404)
    again = few.get("/api/2.0/sql/statements/" + dbx(d, "SELECT 1 AS one")[1]["statement_id"])
    check("databricks: another account's statement is not found", again[0] == 404, again)

    f = doors["snowflake"]
    for name, sql in {"quoted names": 'SELECT "DEPARTMENT", SUM(ACTUAL_EUR) FROM "ANALYTICS"."FINANCE"."BUDGET" GROUP BY 1', "DATEADD and ::": "SELECT COUNT(*)::NUMBER FROM ANALYTICS.FINANCE.BUDGET WHERE MONTH >= TO_VARCHAR(DATEADD(month, -3, CURRENT_DATE), 'YYYY-MM')",
                      "ILIKE": "SELECT * FROM CUSTOMER.HEALTH WHERE CUSTOMER_NAME ILIKE '%company7%'"}.items():
        st, out, _ = f.call("POST", "/api/v2/statements", {"statement": sql, "warehouse": "REPORTING_WH"})
        check("snowflake: " + name, st == 200 and out["code"] == "090001" and len(out["data"]) > 0 and out["resultSetMetaData"]["rowType"][0]["name"], out)
    st, out, _ = s.door("snowflake", ["Finance.Read"]).call("POST", "/api/v2/statements", {"statement": "SELECT * FROM ANALYTICS.PEOPLE.HEADCOUNT"})
    check("snowflake: a table not granted is 422 and 002003", st == 422 and out["code"] == "002003", out)
    st, out, _ = f.call("POST", "/api/v2/statements", {"statement": "SELEC 1"})
    check("snowflake: what does not compile says so", st == 422 and out["message"].startswith("SQL compilation error"), out)

    b, root = doors["bigquery"], "/bigquery/v2/projects/company0-analytics"
    st, out, _ = b.call("POST", root + "/queries", {"query": "SELECT channel, SUM(sessions) AS s FROM `company0-analytics.web.sessions_daily` WHERE day >= DATE_SUB(CURRENT_DATE(), INTERVAL 7 DAY) GROUP BY channel ORDER BY s DESC", "useLegacySql": False})
    check("bigquery: a query with a quoted table and an interval", st == 200 and out["jobComplete"] and out["totalRows"] == "4" and out["rows"][0]["f"][0]["v"], out)
    st, out = b.get(root + "/datasets/marketing/tables/campaigns")
    check("bigquery: a table's schema", out["schema"]["fields"][0]["name"] == "campaign_id" and out["numRows"] == "5", out)
    check("bigquery: another project is refused", b.get("/bigquery/v2/projects/other/datasets")[0] == 403)
    check("bigquery: an unknown dataset", b.get(root + "/datasets/nope/tables")[0] == 404)


# -- MCP ---------------------------------------------------------------------------------------------

def mcp(doors, s):
    sim = s.sim
    d = doors["sap"]

    def rpc(body, secret=d.secret, system="sap", **h):
        st, got, text = sim.call("POST", "/systems/%s/mcp" % system, body, dict({"Authorization": "Bearer " + secret} if secret else {}, **h))
        return st, got, text
    st, got, text = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, secret=None)
    check("mcp: without an account it is 401 with a challenge", st == 401 and "Bearer" in got.get("WWW-Authenticate", ""), (st, got))
    st, got, text = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    check("mcp: initialize", json.loads(text)["result"]["protocolVersion"] == "2025-06-18" and json.loads(text)["result"]["serverInfo"]["name"] == "sap", text)
    check("mcp: a notification is accepted with nothing", rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})[0] == 202)
    check("mcp: GET is not offered", sim.call("GET", "/systems/sap/mcp")[0] == 405)
    st, got, text = rpc({"jsonrpc": "2.0", "id": 2, "method": "ping"}, **{"Accept": "text/event-stream"})
    check("mcp: an event for a client that takes only events", got["Content-Type"] == "text/event-stream" and text.startswith("event: message"))
    check("mcp: a session token works as well as the secret", rpc({"jsonrpc": "2.0", "id": 1, "method": "ping"}, secret=d.token)[0] == 200)
    names = []
    for system in ALL:
        st, _, text = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}, doors[system].secret, system)
        tools = json.loads(text)["result"]["tools"]
        names += [t["name"] for t in tools]
        check("mcp: %s lists its tools, each with a schema" % system, st == 200 and 2 <= len(tools) <= 7 and all(t["inputSchema"]["type"] == "object" and t["name"].startswith(system + "_") and t["description"] for t in tools), text[:300])
    check("mcp: no two systems share a tool name", len(names) == len(set(names)))
    bad, out = d.tool("describe")
    check("mcp: describe says what the account may do", not bad and all(r["access"] == "read and write" for r in out["records"] if r["record"] in ("sales_order", "purchase_order")), out)
    bad, out = d.tool("search", record="supplier_invoice", filters=[{"field": "PaymentBlockingReason", "value": "R"}], order_by="InvoiceGrossAmount desc", limit=3)
    check("mcp: search", not bad and out["total"] >= 1 and out["records"][0]["PaymentBlockingReason"] == "R", out)
    bad, total = d.tool("summarize", record="purchase_order", sum="NetAmount")
    bad2, by = d.tool("summarize", record="purchase_order", sum="NetAmount", group_by="SupplierName")
    check("mcp: totals, and the same by supplier", not bad and not bad2 and total["count"] == 50 and abs(sum(g["sum_NetAmount"] for g in by["groups"]) - total["sum_NetAmount"]) < 0.1, (total, by))
    bad, out = d.tool("get", record="purchase_order", id="4500000100")
    check("mcp: get", not bad and out["PurchaseOrder"] == "4500000100", out)
    bad, out = d.tool("update", record="purchase_order", id="4500000100", fields={"PurchasingProcessingStatus": "05"})
    st, rest = d.get("/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder('4500000100')")
    check("mcp: what a tool changes the REST door shows", not bad and rest["d"]["PurchasingProcessingStatus"] == "05", out)
    bad, out = d.tool("search", record="purchase_order", filters=[{"field": "Nope", "value": "1"}])
    check("mcp: a wrong field is answered with the right ones", bad and "PurchaseOrderDate" in out, out)
    few = s.door("sap", ["Invoice.Read"])
    bad, out = few.tool("search", record="purchase_order")
    check("mcp: what is not granted is refused and named", bad and "PurchaseOrder.Read" in out, out)
    bad, out = few.tool("create", record="supplier_invoice", fields={"InvoicingParty": "2000001", "InvoiceGrossAmount": 5})
    check("mcp: reading does not allow writing", bad and "Invoice.Write" in out, out)
    bad, out = few.tool("describe")
    check("mcp: describe names the permission missing, not the fields", not bad and [r for r in out["records"] if r["record"] == "purchase_order"] == [{"record": "purchase_order", "access": "none", "needs": "PurchaseOrder.Read"}], out)
    bad, sap = d.tool("summarize", record="sales_order", sum="TotalNetAmount", filters=[{"field": "SalesOrderDate", "op": "<", "value": "2026-12-01"}])
    bad2, dbx = doors["databricks"].tool("query", sql="SELECT COUNT(*) AS n, ROUND(SUM(net_amount), 2) AS total FROM main.sales.orders WHERE order_date >= '2026-07-01' AND order_date < '2026-12-01'")
    check("mcp: SAP and Databricks agree on the same orders", not bad and not bad2 and dbx["rows"][0] == {"n": sap["count"], "total": sap["sum_TotalNetAmount"]}, (sap, dbx))
    bad, sf = doors["salesforce"].tool("query", soql="SELECT COUNT(Id) n FROM Case WHERE IsClosed = false")
    bad2, snow = doors["snowflake"].tool("query", sql="SELECT SUM(OPEN_CASES) AS N FROM ANALYTICS.CUSTOMER.HEALTH")
    check("mcp: Salesforce and Snowflake agree on open cases", sf["records"][0]["n"] == snow["rows"][0]["N"], (sf, snow))
    st, _, text = rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nope"}})
    check("mcp: an unknown tool", json.loads(text)["error"]["code"] == -32602)


# -- faults, activity, the console's side ----------------------------------------------------------------

def operating(doors, s):
    path = "/api/now/table/incident?sysparm_limit=1"
    d = doors["servicenow"]
    s.api("PUT", "/servicenow/fault", {"mode": "rate_limit", "times": 1})
    st, out, got = d.call("GET", path)
    check("fault: too many requests, with Retry-After, the number of times asked", st == 429 and got.get("Retry-After") == "30" and d.get(path)[0] == 200, (st, got))
    s.api("PUT", "/servicenow/fault", {"mode": "down"})
    bad, out = d.tool("search", record="incident")
    check("fault: down, at both doors", d.get(path)[0] == 503 and bad and "unavailable" in out, out)
    check("fault: only this system", doors["sap"].get("/sap/opu/odata/sap/API_PRODUCT_SRV/A_Product")[0] == 200)
    s.api("PUT", "/servicenow/fault", {"mode": "expired"})
    check("fault: an expired session", d.get(path)[0] == 401)
    s.api("PUT", "/servicenow/fault", {"mode": "none"})
    check("fault: switched off", d.get(path)[0] == 200)
    check("fault: an unknown one is refused", s.api("PUT", "/servicenow/fault", {"mode": "explode"})[0] == 400)
    st, out = s.api("GET", "/activity?system=servicenow&limit=1000")
    kinds = {a["outcome"] for a in out["activity"]}
    check("activity: what was asked, by whom and how it ended", {"ok", "refused", "fault"} <= kinds and {"rest", "mcp"} <= {a["via"] for a in out["activity"]} <= {"rest", "mcp", "browser"} and any(a["accountName"] == "Agent" and a["object"] == "incident" for a in out["activity"]), kinds)
    few = s.door("workday", ["Worker.Read"])
    few.tool("search", record="payroll_result")
    st, out = s.api("GET", "/activity?account=%s&outcome=refused" % few.account["id"])
    check("activity: a refusal names the permission", len(out["activity"]) == 1 and "Payroll.Read" in out["activity"][0]["detail"] and out["activity"][0]["via"] == "mcp", out)
    everything_kept = json.dumps(s.api("GET", "/activity?limit=1000")[1])
    check("activity: no secret and no token is in it", not any(sec in everything_kept for sec in s.secrets.values()) and "simtok_" not in everything_kept and "client_secret" not in everything_kept)
    st, out = s.api("GET", "/sap")
    check("console: a system's records and tools", st == 200 and len(out["system"]["objects"]) == 11 and len(out["system"]["tools"]) == 6 and out["system"]["objects"][0]["count"] == 20, out)
    st, out = s.api("GET", "/sap/records/A_BusinessPartner?search=enterprise1")
    check("console: records are searched", out["total"] == 1 and "Enterprise1" in json.dumps(out["records"]), out)
    check("console: an unknown record is not found", s.api("GET", "/sap/records/nope")[0] == 404)
    d.call("POST", "/api/now/table/incident", {"short_description": "to be undone"})
    s.api("POST", "/servicenow/reset")
    st, out = s.api("GET", "/servicenow/records/incident")
    check("console: reset brings the first records back", out["total"] == 60, out["total"])
    for x in s.api("GET", "")[1]["systems"]:
        st, _, text = s.sim.call("GET", "/systems/%s%s" % (x["id"], q(x["try"])), headers=signed(x["id"], doors[x["id"]].token))
        check("console: the example shown for %s works" % x["id"], st == 200, text[:300])
    check("console: activity can be cleared", s.api("DELETE", "/activity")[0] == 200 and s.api("GET", "/activity")[1]["activity"] == [])


def kept(sim, s):
    d = s.door("coupa", ["Supplier.Read", "Supplier.Write"])
    d.call("POST", "/api/suppliers", {"name": "Kept over a restart"})
    sim.restart()
    check("after a restart the account still signs in", s.token("coupa", d.account, d.secret)[0] == 200)
    st, out = s.api("GET", "/coupa/records/suppliers?search=Kept%20over")
    check("and the record made is still there", out["total"] == 1, out)
    for root, _, files in os.walk(sim.workdir):
        for f in files:
            p = os.path.join(root, f)
            if d.secret.encode() in open(p, "rb").read():
                check("no file holds the secret", False, p)
                return
            if "systems" in root and stat.S_IMODE(os.stat(p).st_mode) & 0o077:
                check("the files are the owner's only", False, p)
                return
    check("no file holds the secret, and the files are the owner's only", True)


def guarded():
    sim = kit.Sim(env={"LLMSIM_ADMIN_PASSWORD": "only for this test"})
    try:
        sim.start()
        check("with a sign-in, the console's side asks for it", sim.call("GET", "/api/systems")[0] == 401)
        check("and a system asks for its own account", sim.call("GET", "/systems/coupa/api/suppliers")[0] == 401)
    finally:
        sim.stop()


def address_of_their_own():
    """LLMSIM_SYSTEMS_PORT: what an agent allowed to reach "SAP" can reach there, and what it cannot."""
    port = kit.free_port()
    sim = kit.Sim(env={"LLMSIM_SYSTEMS_PORT": str(port)})
    try:
        sim.start()
        s = Systems(sim)
        account, secret = s.account("sap", ["Invoice.Read"])
        status, out = s.token("sap", account, secret)
        alone = kit.Sim(workdir=sim.workdir)
        alone.port = port
        key = {"Authorization": "Bearer " + secret}
        listed = alone.call("POST", "/systems/sap/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, key)
        check("own address: agents reach a system's tools over MCP", listed[0] == 200 and "sap_search" in listed[2], listed)
        read = alone.call("GET", "/systems/sap/sap/opu/odata/sap/API_SUPPLIERINVOICE_PROCESS_SRV/A_SupplierInvoice", headers={"Authorization": "Bearer " + out["access_token"]})
        check("own address: applications reach the same system's API", read[0] == 200, read)
        check("own address: an account is still asked for", alone.call("GET", "/systems/coupa/api/suppliers")[0] == 401)
        check("own address: it says it is up", alone.call("GET", "/healthz")[0] == 200)
        s.api("POST", "/apps", {"system": "sap", "name": "A page", "redirectUris": [BACK], "origins": [PAGE]})
        got = alone.call("OPTIONS", "/systems/sap/sap/opu/odata/sap/API_SALES_ORDER_SRV/A_SalesOrder", headers={"Origin": PAGE, "Access-Control-Request-Method": "GET"})
        check("own address: a registered page's browser is answered", got[0] == 204 and got[1].get("Access-Control-Allow-Origin") == PAGE, got)
        check("own address: OPTIONS elsewhere is still not there", alone.call("OPTIONS", "/api/systems")[0] == 404)
        closed = [("GET", "/"), ("GET", "/ui"), ("GET", "/guide"), ("GET", "/api/systems"), ("POST", "/api/systems/accounts"), ("PUT", "/api/systems/sap/fault"), ("GET", "/api/ui/state"),
                  ("POST", kit.CHAT), ("DELETE", "/api/systems/activity"), ("PATCH", "/api/ui/config"), ("POST", "/healthz"), ("GET", "/systems")]
        got = [(m, p, alone.call(m, p, {} if m != "GET" else None)[0]) for m, p in closed]
        check("own address: the console, /api and the models are not there", all(g[2] == 404 for g in got), got)
        for path in ("/systems/../api/systems", "/systems/%2e%2e/api/systems", "/systems/sap/../../api/systems", "//api/systems"):
            got = alone.call("GET", path)
            check("own address: %s leads nowhere" % path, got[0] in (401, 404) and '"accounts"' not in got[2], got)
    finally:
        sim.stop()


def guidewire(doors, s):
    """The insurer: Guidewire's envelope and filters, and one right answer for each customer across the systems."""
    c, p, b = doors["claimcenter"], doors["policycenter"], doors["billingcenter"]
    st, out = p.get("/rest/policy/v1/policies?filter=policyNumber:eq:MOT-100202")
    one = out["data"][0]
    check("guidewire: a list comes in its envelope", st == 200 and out["count"] == 1 and set(one) == {"attributes", "checksum", "links"} and one["attributes"]["status"] == {"code": "canceled", "name": "Canceled"}, out)
    check("guidewire: a field without a value is left out", "cancellationDate" not in p.get("/rest/policy/v1/policies?filter=policyNumber:eq:MOT-100201")[1]["data"][0]["attributes"])
    pid = one["attributes"]["id"]
    st, out = p.get("/rest/policy/v1/policies/%s" % pid)
    check("guidewire: a single record is an object", st == 200 and out["data"]["attributes"]["primaryInsured"] == "Bert Example", out)
    st, out = p.get("/rest/policy/v1/policies/%s/coverages" % pid)
    check("guidewire: money has a currency", st == 200 and out["count"] == 2 and out["data"][0]["attributes"]["deductibleAmount"] == {"amount": "300.00", "currency": "eur"}, out)
    check("guidewire: what belongs to a record is not at the root", p.get("/rest/policy/v1/coverages")[0] == 404)
    check("guidewire: nor under an unknown one", p.get("/rest/policy/v1/policies/pc:1/coverages")[0] == 404)
    st, out = b.get("/rest/billing/v1/accounts?filter=delinquent:eq:true&includeTotal=true")
    check("guidewire: who has not paid", out["total"] == 1 and out["data"][0]["attributes"]["policyNumber"] == "MOT-100202", out)
    st, out = b.get("/rest/billing/v1/accounts/%s/invoices?sort=-dueDate" % out["data"][0]["attributes"]["id"])
    check("guidewire: invoices of an account, the last first", [i["attributes"]["dueDate"] for i in out["data"]] == ["2026-11-01", "2026-10-01", "2026-09-01"], out)
    st, out = c.get("/rest/claim/v1/claims?filter=policyNumber:eq:HOM-200302")
    check("guidewire: closed claims are left out of a list", st == 200 and out["count"] == 0, out)
    for said, n in (("filter=policyNumber:eq:HOM-200302&filter=state:in:open,closed", 3), ("filter=*none&filter=policyNumber:sw:HOM", 3), ("filter=*none&filter=lossDate:ge:2026-08-01", 2), ("filter=*none&filter=totalPaid:gt:3000&filter=insured:cn:Fay", 1), ("filter=*none&filter=assignedUser:eq:null", 6)):
        out = c.get("/rest/claim/v1/claims?" + said)[1]
        check("guidewire: %s" % said, out.get("count") == n, out)
    check("guidewire: pages", c.get("/rest/claim/v1/claims?filter=*none&pageSize=2&pageOffset=6")[1]["count"] == 1)
    for said in ("filter=nope:eq:1", "filter=state=open", "filter=totalPaid:gt:much", "sort=nope"):
        st, out = c.get("/rest/claim/v1/claims?" + said)
        check("guidewire: %s is refused in its words" % said, st == 400 and out["errorCode"] == "gw.api.rest.exceptions.BadInputException" and out["userMessage"], out)
    claims = "/rest/claim/v1/claims"
    st, made, _ = c.call("POST", claims, {"data": {"attributes": {"policyNumber": "MOT-100201", "insured": "Anna Example", "lossDate": "2026-12-14", "lossType": {"code": "auto"}, "lossCause": "Collision"}}})
    a = made["data"]["attributes"]
    check("guidewire: a new claim is a draft with a number", st == 201 and a["state"]["code"] == "draft" and a["claimNumber"] == "000-00-002008", made)
    check("guidewire: submitting opens it, once", c.call("POST", "%s/%s/submit" % (claims, a["id"]), {})[1]["data"]["attributes"]["state"]["code"] == "open" and c.call("POST", "%s/%s/submit" % (claims, a["id"]), {})[0] == 400)
    st, out, _ = c.call("POST", "%s/%s/reserves" % (claims, a["id"]), {"data": {"attributes": {"amount": {"amount": "3200.00", "currency": "eur"}, "costType": {"code": "claimcost"}}}})
    check("guidewire: money is set aside below the claim", st == 201 and out["data"]["attributes"]["claimId"] == a["id"] and c.get("%s/%s/reserves" % (claims, a["id"]))[1]["count"] == 1, out)
    check("guidewire: what is missing", c.call("POST", claims, {"data": {"attributes": {"insured": "x"}}})[0] == 400 and c.call("POST", claims, {"insured": "x"})[0] == 400)
    check("guidewire: a claim cannot be opened by hand", c.call("PATCH", "%s/%s" % (claims, a["id"]), {"data": {"attributes": {"state": "closed"}}})[0] == 400)
    check("guidewire: a claim is changed", c.call("PATCH", "%s/%s" % (claims, a["id"]), {"data": {"attributes": {"assignedUser": "Karin Adler"}}})[1]["data"]["attributes"]["assignedUser"] == "Karin Adler")
    few = s.door("claimcenter", ["Claim.Read"])
    check("guidewire: reading does not allow writing, nor the money", few.call("POST", claims, {"data": {"attributes": {"policyNumber": "x", "lossDate": "x"}}})[0] == 403 and few.get("%s/%s/reserves" % (claims, a["id"]))[0] == 403)

    # one customer, seen by the others
    st, out = doors["salesforce"].get("/services/data/v66.0/query?q=SELECT Name, IBAN_Ends_With__c FROM Policyholder__c WHERE Policy_Number__c = 'MOT-100203'")
    iban = out["records"][0]["IBAN_Ends_With__c"]
    st, out, _ = doors["snowflake"].call("POST", "/api/v2/statements", {"statement": "SELECT CUSTOMER_NAME FROM ANALYTICS.CLAIMS.CONTACT_DETAILS WHERE IBAN_ENDS_WITH = '%s' ORDER BY 1" % iban})
    check("insurer: two customers share a bank account", st == 200 and out["data"] == [["Dirk Specimen"], ["Harro Specimen"]], out)
    st, out, _ = doors["databricks"].call("POST", "/api/2.0/sql/statements", {"warehouse_id": "a1b2c3d4e5f60718", "statement": "SELECT day, hail_mm FROM main.claims.weather_daily WHERE region = 'North' AND hail_mm > 0"})
    check("insurer: it hailed on one day only", out["result"]["data_array"] == [["2026-12-03", "30"]], out)
    st, out = doors["workday"].get("/ccx/service/customreport2/company0/claims/Claims_Handlers?region=South&authorityLimit[gt]=50000")
    check("insurer: who may decide about a large loss", [x["worker"] for x in out["Report_Entry"]] == ["Rosa Garnier"], out)
    st, out = doors["coupa"].get("/api/repair_partners?status=active&service[contains]=repair&region=North")
    check("insurer: repair companies with a contract", [x["name"] for x in out] == ["Enterprise41 Bodyworks", "Enterprise44 Roofing"], out)
    sap, service = doors["sap"], "/sap/opu/odata/sap/YY1_CLAIMPAYMENT_CDS/YY1_ClaimPayment"
    token = sap.call("GET", "/sap/opu/odata/sap/YY1_CLAIMPAYMENT_CDS/", headers={"X-CSRF-Token": "Fetch"})[2]["X-CSRF-Token"]
    st, out, _ = sap.call("POST", service, {"ClaimNumber": a["claimNumber"], "Payee": "Anna Example", "IBANEndsWith": "4417", "PaymentAmount": 2700}, {"X-CSRF-Token": token})
    check("insurer: a payment is made in SAP, and is open", st == 201 and out["d"]["PaymentID"] == "7000002" and out["d"]["PaymentStatus"] == "open" and out["d"]["Currency"] == "EUR", out)
    st, out, _ = doors["salesforce"].call("POST", "/services/data/v66.0/sobjects/Customer_Letter__c", {"Policy_Number__c": "MOT-100201", "Subject__c": "Your claim", "Body__c": "Text"})
    row = doors["salesforce"].get("/services/data/v66.0/sobjects/Customer_Letter__c/" + out["id"])[1]
    check("insurer: a new letter is a draft with a number", row["Name"] == "LET-0002" and row["Status__c"] == "Draft", row)
    st, out, _ = doors["servicenow"].call("POST", "/api/now/table/u_fraud_case", {"u_title": "x", "u_reason": "y"})
    check("insurer: a file is opened", out["result"]["number"] == "FRD0001002", out)
    bad, got = doors["claimcenter"].tool("search", record="claim", filters=[{"field": "policyNumber", "value": "MOT-100201"}])
    check("insurer: agents reach the same over MCP", not bad and got["total"] == 2, got)


def bank(doors, s):
    """The bank: three more vendors' shapes, and one right answer for each case across the systems."""
    m, f, c = doors["mambu"], doors["form3"], doors["complyadvantage"]
    # Mambu
    st, out = m.get("/api/groups/2002")
    check("mambu: a company by its number, with a key", st == 200 and out["groupName"] == "Enterprise61 Bakery" and len(out["encodedKey"]) == 32 and "mobilePhone" not in out, out)
    st, out, got = m.call("GET", "/api/loans?accountState=ACTIVE_IN_ARREARS&paginationDetails=ON&limit=1")
    check("mambu: a list is a list, and the count is in the headers", st == 200 and len(out) == 1 and got["Items-Total"] == "2" and out[0]["balances"]["principalBalance"] == 12600.0, out)
    check("mambu: loans of one customer", [x["id"] for x in m.get("/api/loans?accountHolderId=2003")[1]] == ["L-5005"])
    find = lambda what, *criteria, **more: m.call("POST", "/api/%s:search" % what, dict({"filterCriteria": [dict(zip(("field", "operator", "value", "secondValue"), x)) for x in criteria]}, **more))
    for what, criteria, n in (("groups", [("groupName", "EQUALS", "enterprise57 print")], 1), ("groups", [("groupName", "STARTS_WITH", "Enterprise6")], 5), ("clients", [("fullName", "EQUALS", "Ida Example")], 1), ("loans", [("daysInArrears", "MORE_THAN", 90)], 1),
                              ("deposits", [("groupId", "EQUALS", "2011"), ("accountState", "EQUALS", "ACTIVE")], 1), ("deposits/transactions", [("parentAccountID", "EQUALS", "XX00TEST0000002011"), ("creationDate", "BETWEEN", "2026-12-01", "2026-12-12")], 9), ("deposits", [("balances.totalBalance", "LESS_THAN", 1000)], 4)):
        st, out, _ = find(what, *criteria)
        check("mambu: search %s %s" % (what, criteria[0]), st == 200 and len(out) == n, (st, len(out), out))
    st, out, _ = find("loans", sortingCriteria={"field": "loanAmount", "order": "DESC"})
    check("mambu: sorted", out[0]["id"] == "L-5005", out)
    for criteria in ([("nope", "EQUALS", 1)], [("loanAmount", "ABOUT", 1)], [("loanAmount", "MORE_THAN", "much")]):
        st, out, _ = find("loans", *criteria)
        check("mambu: %s is refused in its words" % (criteria[0],), st == 400 and out["errors"][0]["errorReason"] == "INVALID_PARAMETERS" and out["errors"][0]["errorSource"].startswith("filterCriteria[0]"), out)
    st, group, _ = m.call("POST", "/api/groups", {"groupName": "Enterprise51 Bikes", "notes": "Country: NL"})
    product = m.get("/api/depositproducts/BUSINESS_CURRENT")[1]["encodedKey"]
    new = {"accountHolderKey": group["encodedKey"], "accountHolderType": "GROUP", "name": "Business account", "productTypeKey": product}
    st, made, _ = m.call("POST", "/api/deposits", new)
    check("mambu: a new account waits for approval, with nothing on it", st == 201 and made["accountState"] == "PENDING_APPROVAL" and made["balances"]["totalBalance"] == 0 and group["id"] == "2016", made)
    act = lambda kind, number, action, **more: m.call("POST", "/api/%s/%s:changeState" % (kind, number), dict(action=action, **more))
    check("mambu: and is approved once", act("deposits", made["id"], "APPROVE")[1]["accountState"] == "APPROVED" and act("deposits", made["id"], "APPROVE")[1]["errors"][0]["errorReason"] == "INVALID_ACCOUNT_STATE")
    check("mambu: an account is locked and unlocked", act("deposits", "XX00TEST0000003001", "LOCK", notes="Fraud")[1]["accountState"] == "LOCKED" and act("deposits", "XX00TEST0000003001", "UNLOCK")[1]["accountState"] == "ACTIVE")
    check("mambu: an unknown holder or product is refused", m.call("POST", "/api/deposits", dict(new, accountHolderKey="2002"))[0] == 400 and m.call("POST", "/api/deposits", dict(new, productTypeKey="x"))[0] == 400)
    loan = {"accountHolderKey": m.get("/api/groups/2002")[1]["encodedKey"], "accountHolderType": "GROUP", "loanAmount": 180000, "productTypeKey": m.get("/api/loanproducts/BUSINESS_LOAN")[1]["encodedKey"], "interestSettings": {"interestRate": 4.9}}
    st, out, _ = m.call("POST", "/api/loans", loan)
    check("mambu: a loan needs its grace period", st == 400 and out["errors"][0]["errorReason"] == "MISSING_REQUIRED_PARAMETER", out)
    st, out, _ = m.call("POST", "/api/loans", dict(loan, scheduleSettings={"gracePeriod": 0, "repaymentInstallments": 60, "repaymentPeriodUnit": "MONTHS"}))
    check("mambu: a new loan is not paid out", st == 201 and out["accountState"] == "PENDING_APPROVAL" and out["balances"]["principalBalance"] == 0 and out["scheduleSettings"]["repaymentInstallments"] == 60, out)
    term = lambda n, preview: m.call("POST", "/api/loans/L-5001:changeLoanTerm", {"repaymentInstallments": n, "isPreview": preview})
    st, out, _ = term(72, True)
    check("mambu: a longer term is tried first", st == 200 and len(out["installments"]) == 52 and m.get("/api/loans/L-5001")[1]["scheduleSettings"]["repaymentInstallments"] == 60, out)
    term(72, False)
    now = m.get("/api/loans/L-5001")[1]["scheduleSettings"]
    check("mambu: and then changes the instalment", now["repaymentInstallments"] == 72 and 270 < now["periodicPayment"] < 280, now)
    check("mambu: not to a term that is over", term(20, False)[0] == 400)
    check("mambu: nor to one without end", term(10 ** 400, True)[0] == 400)
    m.tool("update", record="loan_account", id="L-5003", fields={"notes": "Agreed by telephone"})
    st, out, _ = m.call("POST", "/api/loans/L-5003:changeLoanTerm", {"repaymentInstallments": 96, "isPreview": True})
    check("mambu: a loan whose notes were written over is refused, not broken", st == 400 and "notes of L-5003" in out["errors"][0]["errorSource"], out)
    for wrong in ([], {"filterCriteria": "x"}, {"filterCriteria": ["x"]}, {"filterCriteria": [{"field": ["id"], "operator": "EQUALS"}]}, {"filterCriteria": [{"field": "id", "operator": "IN", "values": 3}]}, {"sortingCriteria": "x"}, {"sortingCriteria": {"field": ["id"]}}):
        check("mambu: refused, not broken: %s" % json.dumps(wrong), m.call("POST", "/api/loans:search", wrong)[0] == 400)
    check("mambu: what is not there", m.get("/api/loans/nope")[1]["errors"][0]["errorReason"] == "OBJECT_NOT_FOUND" and m.get("/api/cards")[0] == 404)
    few = s.door("mambu", ["Group.Read"])
    st, out, _ = few.call("GET", "/api/loans")
    check("mambu: a permission that is missing", st == 403 and out["errors"][0]["errorReason"] == "INVALID_PERMISSIONS", out)
    basic = "Basic " + base64.b64encode(("%s:%s" % (few.account["clientId"], few.secret)).encode()).decode()
    check("mambu: takes Basic as well, and no bearer", s.sim.call("GET", "/systems/mambu/api/groups", headers={"Authorization": basic})[0] == 200 and s.sim.call("GET", "/systems/mambu/api/groups", headers={"Authorization": "Bearer " + few.secret})[0] == 401)

    # Form3
    st, out = f.get("/v1/transaction/payments?filter[debtor_party.account_number]=XX00TEST0000003003")
    p = out["data"][0]
    check("form3: a payment in its shape", st == 200 and len(out["data"]) == 1 and p["type"] == "payments" and p["attributes"]["amount"] == "7800.00" and p["attributes"]["beneficiary_party"]["account_name"] == "Ilse Specimen", out)
    check("form3: from an amount", len(f.get("/v1/transaction/payments?filter[amount][from]=2000&filter[processing_date_from]=2026-12-12")[1]["data"]) == 2)
    check("form3: an unknown filter is refused", f.get("/v1/transaction/payments?filter[nope]=1")[0] == 400)
    here, number = "/v1/transaction/payments/%s/recalls" % p["id"], "11111111-2222-4333-8444-555555555555"
    body = {"data": {"id": number, "organisation_id": p["organisation_id"], "type": "recalls", "attributes": {"reason_code": "FRAD", "reason": "Customer was tricked"}}}
    st, out, _ = f.call("POST", here, body)
    check("form3: a recall is made", st == 201 and out["data"]["attributes"] == {"reason_code": "FRAD", "reason": "Customer was tricked", "status": "pending"} and out["data"]["relationships"]["payment"]["data"][0]["id"] == p["id"], out)
    check("form3: not twice with one id, nor without one", f.call("POST", here, body)[0] == 400 and f.call("POST", here, {"data": {"organisation_id": p["organisation_id"], "attributes": {"reason_code": "FRAD"}}})[0] == 400)
    st, out, _ = f.call("POST", "%s/%s/submissions" % (here, number), {"data": {"id": "11111111-2222-4333-8444-666666666666", "organisation_id": p["organisation_id"], "type": "recall_submissions"}})
    check("form3: and sent", st == 201 and out["data"]["attributes"]["status"] == "delivery_confirmed" and f.get("%s/%s" % (here, number))[1]["data"]["attributes"]["status"] == "confirmed", out)
    check("form3: the payment knows its recall", [x["id"] for x in f.get("/v1/transaction/payments/" + p["id"])[1]["data"]["relationships"]["payment_recall"]["data"]] == [number])
    check("form3: what is not there", f.get("/v1/transaction/payments/%s" % number)[1]["error_message"].endswith("does not exist") and f.get("/v1/nope")[0] == 404)

    # ComplyAdvantage
    seek = lambda term, **more: c.call("POST", "/searches", dict({"search_term": term, "fuzziness": 0.6, "client_ref": "APP-0002"}, **more))
    st, out, _ = seek("Ivar Specimen", filters={"types": ["sanction"], "entity_type": "person"})
    d = out["content"]["data"]
    check("complyadvantage: another spelling is found", out["status"] == "success" and d["total_hits"] >= 1 and d["hits"][0]["doc"]["name"] == "Ivor Specimen" and d["match_status"] == "potential_match", out)
    check("complyadvantage: nobody else is", seek("Anna Example")[1]["content"]["data"]["total_hits"] == 0)
    check("complyadvantage: only what was asked for", seek("Tom Muster", filters={"types": ["sanction"]})[1]["content"]["data"]["total_hits"] == 0 and seek("Tom Muster", filters={"types": ["pep"]})[1]["content"]["data"]["total_hits"] == 1)
    st, out, _ = c.call("PATCH", "/searches/%s" % d["ref"], {"match_status": "true_positive", "risk_level": "high"})
    check("complyadvantage: a search is judged", st == 200 and out["content"]["data"]["risk_level"] == "high", out)
    check("complyadvantage: with its own words only", c.call("PATCH", "/searches/%s" % d["id"], {"match_status": "bad"})[0] == 400 and c.call("POST", "/searches", {})[1]["status"] == "failure")
    for wrong in ([], {"search_term": 5}, {"search_term": "a", "filters": "x"}, {"search_term": "a", "filters": {"types": [1]}}):
        check("complyadvantage: refused, not broken: %s" % json.dumps(wrong), c.call("POST", "/searches", wrong)[0] == 400)
    check("complyadvantage: searches of one case", len(c.get("/searches?client_ref=APP-0002")[1]["content"]["data"]) == 4)

    # one case, seen by the others
    ask = lambda sql: doors["snowflake"].call("POST", "/api/v2/statements", {"statement": sql})[1]["data"]
    check("bank: an owner behind an owner", ask("SELECT OWNER, SHARE_PCT FROM ANALYTICS.BANK.OWNERSHIP WHERE COMPANY = 'Enterprise53 Holding' AND OWNER_KIND = 'person' ORDER BY 2 DESC")[0] == ["Ivor Specimen", "60"])
    check("bank: a group near its limit", ask("SELECT GROUP_NAME, GROUP_LIMIT_EUR - DRAWN_EUR FROM ANALYTICS.BANK.EXPOSURE WHERE CUSTOMER_NUMBER = '2005'") == [["Enterprise60 Group", "150000.0"]])
    lake = lambda sql: doors["databricks"].call("POST", "/api/2.0/sql/statements", {"warehouse_id": "a1b2c3d4e5f60718", "statement": sql})[1]["result"]["data_array"]
    check("bank: the shop sells its trees every December", [round(float(x[1]), -4) for x in lake("SELECT month, received_eur FROM main.bank.account_months WHERE customer_number = '2012' AND month LIKE '%-12' ORDER BY month")] == [160000.0, 170000.0])
    claim = doors["salesforce"].get("/services/data/v66.0/query?q=SELECT Payment_ID__c FROM Payment_Claim__c WHERE Name = 'PCL-0001'")[1]["records"][0]["Payment_ID__c"]
    check("bank: a telephone nobody knew", lake("SELECT device_known_since, country FROM main.bank.sign_ins WHERE payment_id = '%s'" % claim) == [[None, "LT"]] and f.get("/v1/transaction/payments/" + claim)[1]["data"]["attributes"]["amount"] == "2400.00")
    check("bank: who may decide about a loan", [x["worker"] for x in doors["workday"].get("/ccx/service/customreport2/company0/bank/Authority_Limits?subject=Business loans&upTo[gt]=1000000")[1]["Report_Entry"]] == ["Tove Novak"])
    check("bank: valuers with a contract", [x["name"] for x in doors["coupa"].get("/api/service_partners?status=active&service=Valuation of property")[1]] == ["Enterprise82 Surveyors"])
    sap, service = doors["sap"], "/sap/opu/odata/sap/YY1_BANKPOSTING_CDS/YY1_BankPosting"
    token = sap.call("GET", "/sap/opu/odata/sap/YY1_BANKPOSTING_CDS/", headers={"X-CSRF-Token": "Fetch"})[2]["X-CSRF-Token"]
    st, out, _ = sap.call("POST", service, {"PostingType": "refund", "Reference": "PCL-0001", "CustomerNumber": "3001", "PostingAmount": 2400}, {"X-CSRF-Token": token})
    check("bank: what is booked in SAP is parked first", st == 201 and out["d"]["PostingStatus"] == "parked" and out["d"]["PostingID"] == "8000002", out)
    for table, number in (("u_suspicion_report", "SUS0001002"), ("u_legal_file", "LGL0001002")):
        st, out, _ = doors["servicenow"].call("POST", "/api/now/table/" + table, {"u_alert": "ALR0002001", "u_facts": "x"} if "susp" in table else {"u_title": "x", "u_content": "y"})
        check("bank: a file in %s" % table, out["result"]["number"] == number, out)
    bad, got = m.tool("search", record="loan_account", filters=[{"field": "daysInArrears", "op": ">", "value": "90"}])
    check("bank: agents reach the same over MCP", not bad and got["total"] == 1 and got["records"][0]["id"] == "L-5002", got)
    check("bank: a person has no sign-in page there", s.api("POST", "/accounts", {"system": "mambu", "kind": "person", "name": "x", "email": "a@b.example", "scopes": []})[0] == 400 and s.api("POST", "/apps", {"system": "form3", "name": "x", "redirectUris": [BACK]})[0] == 400)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        sim = kit.Sim(workdir=tmp).start()
        try:
            s = Systems(sim)
            accounts(s)
            people(s)
            doors = everything(s, s.api("GET", "")[1]["systems"])
            suppliers(doors, s)
            for fn in (salesforce, sap, servicenow, workday, coupa, netsuite, businesscentral):
                fn(doors[fn.__name__], s)
            warehouses(doors, s)
            guidewire(doors, s)
            bank(doors, s)
            s.api("POST", "/sap/reset")
            s.api("POST", "/salesforce/reset")
            mcp(doors, s)
            operating(doors, s)
            kept(sim, s)
        finally:
            sim.stop()
    guarded()
    address_of_their_own()
    print("\n%d passed, %d failed" % (len(PASSED), len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
