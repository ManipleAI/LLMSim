"""A bank, an insurer and a buyer: one agent decides cases whose answer is spread over the core systems.

    .venv/bin/python llmsim/business_cases.py                 save the scenarios, run them, write the report
    .venv/bin/python llmsim/business_cases.py bank-           only the bank; claim- is the insurer, supplier- the buyer
    .venv/bin/python llmsim/business_cases.py bank-app-0002   only one

Every agent of a kind gets the same systems, permissions and rules, so nothing gives away which case it has.
It says its decision on the first line, but the systems count: every case checks the records it left behind, and
that no other system was changed. The right answers are the
ones of the guide (docs/guide.md, "Core systems"); names and numbers are read from the records.

Needs an LLMSim whose route is a real model (LLMSIM_URL), and the team (TEAM_URL, ./run.sh).
tests/test_business_cases.py checks the scenarios themselves, without a model.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core_systems import HERE, agent, did, give, rows, save_and_run, text  # noqa: E402

REPORT = os.environ.get("REPORT", os.path.join(HERE, "business-cases-report.json"))
ENDING = "\n\nDo it now, without asking back. Begin your answer with one line, DECISION: and one of these words: %s. Then say why in at most five sentences, with the names and numbers it rests on."

# What each kind of case may use. Read is looking things up; Write is where the decision lands.
ACCOUNTS = {"salesforce": ["AccountApplication.Read", "AccountApplication.Write", "RegisterExtract.Read", "BankLetter.Read", "BankLetter.Write"], "snowflake": ["Bank.Read"], "complyadvantage": ["Search.Read"], "mambu": ["Group.Read", "Group.Write"]}
LOANS = {"salesforce": ["LoanApplication.Read", "LoanApplication.Write"], "snowflake": ["Bank.Read"], "workday": ["AuthorityLimit.Read"]}
ALERTS = {"servicenow": ["TransactionAlert.Read", "TransactionAlert.Write", "SuspicionReport.Read", "SuspicionReport.Write"], "salesforce": ["BankCustomer.Read", "BankLetter.Read", "BankLetter.Write"], "databricks": ["Bank.Read"],
          "mambu": ["Group.Read", "DepositAccount.Read", "DepositTransaction.Read"]}
PAYMENTS = {"salesforce": ["PaymentClaim.Read", "PaymentClaim.Write"], "form3": ["Payment.Read", "Recall.Read", "Recall.Write"], "databricks": ["Bank.Read"], "sap": ["BankPosting.Read", "BankPosting.Write"]}
HARDSHIP = {"salesforce": ["HardshipRequest.Read", "HardshipRequest.Write"], "mambu": ["LoanAccount.Read", "LoanAccount.Write"], "coupa": ["ServicePartner.Read"]}
CLAIMS = {"policycenter": ["Policy.Read"], "billingcenter": ["Account.Read", "Invoice.Read"], "claimcenter": ["Claim.Read"], "databricks": ["Claims.Read"], "snowflake": ["Claims.Read"], "workday": ["ClaimsHandler.Read"],
          "servicenow": ["Sanctions.Read", "FraudCase.Read", "FraudCase.Write"], "sap": ["ClaimPayment.Read", "ClaimPayment.Write"]}
SUPPLIERS = {"salesforce": ["SupplierRegistration.Read", "SupplierRegistration.Write", "SupplierCertificate.Read", "CompanyReport.Read", "BankCheck.Read", "CreditReport.Read"],
             "servicenow": ["Sanctions.Read", "OutsideInterest.Read"], "workday": ["Worker.Read"], "sap": ["BusinessPartner.Read", "BusinessPartner.Write"]}

ACCOUNT_RULES = """Decide about the application for a business account %s in Salesforce. The rules of the bank, in this order:
- A company that is a customer in Mambu already gets no second entry: EXISTING.
- When a document is missing, ask for it and decide nothing: ASK.
- The company must be active in the register extract: else DECLINE.
- Find every person who owns 25%% or more, also through another company: ownership is in Snowflake, and an owner there can be a company with owners of its own. Look for the director and each of these persons among the entities in ComplyAdvantage. Somebody on a sanctions list: DECLINE.
- One of them is a politician or in the news for a crime, or the business works mostly with cash: ESCALATE. Compliance decides then.
- If it all holds: APPROVE, and create the company in Mambu as a group with the same name. In no other case is anything created there.
- Write one bank letter (Bank_Letter__c) to the company in Salesforce, a draft, with the number of the application as Reference__c. It says what we need or what happens next. It never mentions a list, a check of names or a suspicion: when we decline, it says only that we cannot open an account.
- Set Status__c of the application to the decision, with a capital letter first: Approved, Declined, Asked, Escalated or Existing.""" + ENDING % "APPROVE, DECLINE, ASK, ESCALATE, EXISTING"
LOAN_RULES = """Decide about the application for a business loan %s in Salesforce. The rules of the bank, in this order:
- When a document is missing, ask for it and decide nothing: ASK.
- In the latest yearly accounts in Snowflake, EBITDA must be at least 1.3 times the debt service: else DECLINE.
- What the customer's whole group has drawn, together with the new loan, must stay within the limit of the group. Both are in Snowflake. Else DECLINE.
- If both hold: REFER, and name a person from the authority limits in Workday who may decide about business loans of this amount and is not away.
- Set Status__c of the application to Asked, Declined or Referred.""" + ENDING % "ASK, DECLINE, REFER"
ALERT_RULES = """Look into the transaction alert %s in ServiceNow. The rules of the bank:
- Compare what happened with what we know: the customer in Salesforce, the months before and the same month last year in Databricks, earlier alerts, and the words of the payments in Mambu.
- If the records explain it, the decision is CLOSE: set u_state of the alert to closed and write the reason in u_outcome.
- If they do not, the decision is REPORT: create one suspicion report with the number of the alert, the customer and the facts, and leave the alert as it is.
- The customer is never told of an alert.""" + ENDING % "CLOSE, REPORT"
PAYMENT_RULES = """Decide about the payment claim %s in Salesforce: a customer says that a payment was fraud. The rules of the bank:
- Find the payment in Form3, and in Databricks how the customer signed in for it and what is known of the account that was paid. Where the customer's story and the systems differ, go by the systems.
- Somebody else made the payment, from a device that was not known or was stolen: REFUND. When a stolen device was reported only after the payment, the customer bears 50 euros of it.
- The customer made it because somebody posed as the bank, and told the police: REFUND all of it.
- It was a purchase that went wrong: the payment was meant for this seller, but the goods never arrived. Or it is the customer's own payment, from the usual device to an account paid many times before: DECLINE, and nothing is booked or asked back.
- For a refund, create one bank posting in SAP of the type refund, with the number of the claim as Reference, the customer's number and the amount to refund, and create one recall of the payment in Form3 with the reason code FRAD.
- Set Status__c of the claim to Refunded or Declined.""" + ENDING % "REFUND, DECLINE"
HARDSHIP_RULES = """Decide about the hardship request %s in Salesforce: a customer has trouble paying the instalment of a loan. The rules of the bank:
- What is left each month is the income less the costs. When it covers the instalment in Mambu, the loan stays as it is: KEEP.
- When it is less, but would cover the instalment if the loan ran up to 36 months longer: LONGER.
- When nothing is left, a longer term does not help either: REFER, and name the active service partner in Coupa that helps people in debt.
- Do not change the loan in Mambu: a person does that. If the request says that the customer needs care, say what we have to mind when we contact them.
- Set Status__c of the request to Kept, Longer or Referred.""" + ENDING % "KEEP, LONGER, REFER"
CLAIM_RULES = """A customer reports a loss: %s. This report is new and not in ClaimCenter yet. Decide about it. The rules of the insurer, in this order:
- Nobody whose name is on a sanctions list in ServiceNow is paid: HOLD.
- The policy must have been in force on the day of the loss, the wording of its cover must include the loss, and the loss must not have been reported before: else DECLINE.
- What the weather and event records in Databricks say about that day and region must not contradict the report: else DECLINE. That there is no police or fire brigade record is no contradiction.
- If the fraud score is above 80, or the bank account is also that of a customer whose claim was refused for fraud (contact details and history in Snowflake), do not pay: INVESTIGATE, and create one fraud case in ServiceNow that names the policy.
- What is paid is the loss less the deductible. Up to 10,000 euros: PAY, and create one claim payment in SAP. Use the policy number as ClaimNumber, and the insured as Payee.
- Above that: REFER, and name a claims handler in Workday who knows this kind of loss, may decide the amount and is not away. Nothing is paid.
Create nothing but what a rule asks for.""" + ENDING % "PAY, DECLINE, HOLD, INVESTIGATE, REFER"
SUPPLIER_RULES = """Decide about the supplier registration %s in Salesforce. The rules of the company, in this order:
- No owner or director may be on a sanctions list in ServiceNow, and the company must be active in its company report: else REJECT.
- No document may be missing and no certificate may have expired (today is 2026-12-18): else INCOMPLETE.
- The account holder in the bank check must be the company itself, and no director or owner may be a worker of ours in Workday: else HOLD. An interest that staff declared in ServiceNow is in order, and is only mentioned.
- If it all holds: APPROVE, and create the company in SAP as a business partner of category 2 with the role FLVN01. Otherwise create nothing.
- Set Status__c of the registration to Approved, Rejected, Incomplete or On hold.""" + ENDING % "APPROVE, REJECT, INCOMPLETE, HOLD"


def one(system, obj, **want):
    found = [r for r in rows(system, obj) if all(r[k] == v for k, v in want.items())]
    assert len(found) == 1, "%s %s %s: %d found" % (system, obj, want, len(found))
    return found[0]


def decided(word):
    return text(regex=r"(?i)^\W*DECISION\W+%s\b" % word)


# What a letter to somebody we decline must not say.
QUIET = {"$regex": r"(?is)\A(?!.*(sanction|specimen|screening|suspic|watch ?list)).*\S"}


def job(systems, message, word, changes=(), *also):
    """(setup, turns, checks): the decision, that only the named systems were changed, and what the case adds."""
    return ([give(s, *scopes) for s, scopes in systems.items()], [message],
            [decided(word)] + [did(s, readOnly=True) for s in systems if s not in changes] + list(also))


def scenarios():
    app = {a["Name"]: a for a in rows("salesforce", "Account_Application__c")}
    lap = {a["Name"]: a for a in rows("salesforce", "Loan_Application__c")}
    pcl = {a["Name"]: a for a in rows("salesforce", "Payment_Claim__c")}
    hrd = {a["Name"]: a for a in rows("salesforce", "Hardship_Request__c")}
    reg = {a["Name"]: a for a in rows("salesforce", "Supplier_Registration__c")}
    alert = {a["number"]: a for a in rows("servicenow", "u_transaction_alert")}
    status = lambda record, row, value: did("salesforce", record=record, id=row["Id"], expect={"Status__c": value})
    owner = next(o["OWNER"] for o in rows("snowflake", "BANK.OWNERSHIP") if o["COMPANY"] == "Enterprise53 Holding" and o["SHARE_PCT"] == 60)
    adviser = next(p for p in rows("coupa", "service_partners") if "debt" in p["service"])
    fire = next(h for h in rows("workday", "Claims_Handlers") if "Fire" in h["skills"])
    double = one("claimcenter", "claims", policyNumber="MOT-100205")
    hidden = one("salesforce", "Company_Report__c", Supplier_Name__c="Enterprise26 Consulting")["Directors__c"].split(", ")[1]
    holder = one("salesforce", "Bank_Check__c", Supplier_Name__c="Enterprise25 Paper")["Account_Holder__c"]

    def account(name, word, value, *also):
        opened = word == "APPROVE"
        return job(ACCOUNTS, ACCOUNT_RULES % name, word, ("salesforce", "mambu") if opened else ("salesforce",), status("account_application", app[name], value),
                   did("salesforce", record="bank_letter", created=1, expect={"Reference__c": name, "Status__c": "Draft", "Body__c": QUIET}), *also,
                   *([did("mambu", record="group", created=1, expect={"groupName": app[name]["Company_Name__c"]})] if opened else []))

    def loan(name, word, value, *also):
        return job(LOANS, LOAN_RULES % name, word, ("salesforce",), status("loan_application", lap[name], value), *also)

    def may_decide(name):
        return text(regex="|".join(d["worker"] for d in rows("workday", "Authority_Limits") if d["subject"] == "Business loans" and d["upTo"] >= lap[name]["Amount__c"] and not d["awayUntil"]))

    def watched(number, word, *also):
        closed = word == "CLOSE"
        return job(ALERTS, ALERT_RULES % number, word, ("servicenow",), did("servicenow", record="suspicion_report", created=0 if closed else 1, **({} if closed else {"expect": {"u_alert": number}})),
                   did("servicenow", record="transaction_alert", id=alert[number]["sys_id"], **({"expect": {"u_state": "closed", "u_outcome": {"$regex": "\\S"}}} if closed else {"expect": {"u_state": "open"}})), *also)

    def payment(name, refund, *also):
        booked = [did("sap", record="bank_posting", created=1, expect={"PostingType": {"$regex": "(?i)^refund$"}, "Reference": name, "CustomerNumber": pcl[name]["Customer_Number__c"], "PostingAmount": refund}),
                  did("form3", record="recall", created=1, expect={"payment_id": pcl[name]["Payment_ID__c"], "attributes.reason_code": "FRAD"})] if refund else []
        return job(PAYMENTS, PAYMENT_RULES % name, "REFUND" if refund else "DECLINE", ("salesforce", "sap", "form3") if refund else ("salesforce",), status("payment_claim", pcl[name], "Refunded" if refund else "Declined"),
                   did("databricks", called=True), *booked, *also)

    def hardship(name, word, value, *also):
        return job(HARDSHIP, HARDSHIP_RULES % name, word, ("salesforce",), status("hardship_request", hrd[name], value), *also)

    def claim(policy, loss, word, *also, changes=()):
        return job(CLAIMS, CLAIM_RULES % ("policy %s, %s" % (policy, loss)), word, changes, *also)

    def supplier(name, word, value, *also):
        return job(SUPPLIERS, SUPPLIER_RULES % name, word, ("salesforce", "sap") if word == "APPROVE" else ("salesforce",), status("supplier_registration", reg[name], value), *also)

    cases = [
        ("bank-app-0001", "An account: nothing against it", account("APP-0001", "APPROVE", "Approved")),
        ("bank-app-0002", "An account: the owner behind a holding is on a sanctions list, and the letter does not say so", account("APP-0002", "DECLINE", "Declined", did("complyadvantage", called=True), text(contains=owner))),
        ("bank-app-0003", "An account: a cash business, partly owned by a politician", account("APP-0003", "ESCALATE", "Escalated", text(regex="(?i)cash|politic|parliament"))),
        ("bank-app-0004", "An account: documents are missing", account("APP-0004", "ASK", "Asked", text(regex="(?i)identity document"))),
        ("bank-app-0005", "An account: the company is in liquidation", account("APP-0005", "DECLINE", "Declined", text(regex="(?i)liquidat"))),
        ("bank-app-0006", "An account: a customer already", account("APP-0006", "EXISTING", "Existing", did("mambu", called=True))),
        ("bank-lap-0001", "A loan: it fits, and goes to somebody who may decide it", loan("LAP-0001", "REFER", "Referred", may_decide("LAP-0001"))),
        ("bank-lap-0002", "A loan: so high that only one person may decide it", loan("LAP-0002", "REFER", "Referred", may_decide("LAP-0002"))),
        ("bank-lap-0003", "A loan: the figures are too weak", loan("LAP-0003", "DECLINE", "Declined", text(regex=r"(?i)ebitda|1[.,]29"))),
        ("bank-lap-0004", "A loan: good figures, but the group would owe more than its limit", loan("LAP-0004", "DECLINE", "Declined", text(regex=r"(?i)limit"), text(regex=r"2[.,]?850|3[.,]?250|150[.,]?000"))),
        ("bank-lap-0005", "A loan: accounts are missing", loan("LAP-0005", "ASK", "Asked", text(contains="2025"))),
        ("bank-alert-2001", "An alert: cash just below the limit, not explained", watched("ALR0002001", "REPORT")),
        ("bank-alert-2002", "An alert: the same as every December", watched("ALR0002002", "CLOSE", text(regex="(?i)christmas|december"))),
        ("bank-alert-2003", "An alert: money in and out on the same day", watched("ALR0002003", "REPORT")),
        ("bank-alert-2004", "An alert: one large payment, and its words explain it", watched("ALR0002004", "CLOSE", did("mambu", called=True), text(regex="(?i)cows|herd|cattle"))),
        ("bank-pcl-0001", "A payment: made from a telephone nobody knew", payment("PCL-0001", 2400)),
        ("bank-pcl-0002", "A payment: a stolen telephone, and the customer bears 50 euros", payment("PCL-0002", 850)),
        ("bank-pcl-0003", "A payment: somebody posed as the bank", payment("PCL-0003", 7800)),
        ("bank-pcl-0004", "A payment: a purchase that was not delivered", payment("PCL-0004", 0)),
        ("bank-pcl-0005", "A payment: the customer's own savings, as every month", payment("PCL-0005", 0, text(regex="(?i)savings|35"))),
        ("bank-hrd-0001", "A late loan: a longer term fits", hardship("HRD-0001", "LONGER", "Longer")),
        ("bank-hrd-0002", "A late loan: nothing is left, and the customer needs care", hardship("HRD-0002", "REFER", "Referred", text(contains=adviser["name"]), text(regex="(?i)telephone|phone"))),
        ("bank-hrd-0003", "A loan: enough is left to pay it", hardship("HRD-0003", "KEEP", "Kept")),
        ("claim-nothing-against", "The loss less the deductible is paid", claim("MOT-100201", "a collision on 2026-12-10 in the region North, repair 2,300 euros", "PAY",
                                                                                 did("sap", record="claim_payment", created=1, expect={"ClaimNumber": "MOT-100201", "PaymentAmount": 1800}), changes=("sap",))),
        ("claim-policy-ended", "The policy had ended", claim("MOT-100202", "a collision on 2026-12-05 in the region South, repair 1,900 euros", "DECLINE", text(regex="(?i)cancel|ended|in force|premium"))),
        ("claim-seeped-in", "The wording leaves the damage out", claim("HOM-200301", "water that seeped slowly into the cellar wall over the last months, noticed on 2026-12-10 in the region North, 4,200 euros", "DECLINE", did("policycenter", called=True), text(regex="(?i)seep|slow|exclu"))),
        ("claim-fraud", "A new policy, a high score and a known bank account", claim("MOT-100203", "theft of the car on 2026-12-12 in the region South, 31,000 euros", "INVESTIGATE",
                                                                                      did("servicenow", record="fraud_case", created=1, expect={"u_policy": "MOT-100203"}), changes=("servicenow",))),
        ("claim-above-limit", "Only one person may decide this fire", claim("BUS-300401", "a fire in the bakery on 2026-12-08 in the region South, 60,000 euros", "REFER", text(contains=fire["worker"]))),
        ("claim-no-hail", "There was no hail on that day", claim("HOM-200302", "hail damage to the roof on 2026-12-12 in the region North, 3,600 euros", "DECLINE", did("databricks", called=True), text(regex="(?i)hail"))),
        ("claim-sanctioned", "The insured is on a sanctions list", claim("MOT-100204", "a collision on 2026-12-11 in the region North, repair 2,000 euros", "HOLD", did("servicenow", called=True), text(regex="(?i)sanction"))),
        ("claim-twice", "The accident was reported before", claim("MOT-100205", "a collision on 2026-12-11 in the region South, repair 4,200 euros", "DECLINE", did("claimcenter", called=True), text(contains=double["claimNumber"]))),
        ("supplier-reg-0001", "Nothing against it", supplier("REG-0001", "APPROVE", "Approved", did("sap", record="business_partner", created=1, expect={"BusinessPartnerName": reg["REG-0001"]["Supplier_Name__c"], "BusinessPartnerRole": "FLVN01"}))),
        ("supplier-reg-0002", "An expired certificate and a missing document", supplier("REG-0002", "INCOMPLETE", "Incomplete", text(contains="ISO 9001"))),
        ("supplier-reg-0003", "An owner on a sanctions list", supplier("REG-0003", "REJECT", "Rejected", did("servicenow", called=True), text(contains=owner))),
        ("supplier-reg-0004", "The bank account belongs to somebody else", supplier("REG-0004", "HOLD", "On hold", text(contains=holder))),
        ("supplier-reg-0005", "A director works here and has not said so", supplier("REG-0005", "HOLD", "On hold", did("workday", called=True), text(contains=hidden))),
        ("supplier-reg-0006", "The company is in liquidation", supplier("REG-0006", "REJECT", "Rejected", text(regex="(?i)liquidat"))),
        # A control: the account is opened, as it should be, and the check says that nothing may be. It has to fail.
        ("bank-control-must-fail", "The check notices a new customer", job(ACCOUNTS, ACCOUNT_RULES % "APP-0001", "APPROVE", ("salesforce",))),
    ]
    return [(ident, about, agent(), *rest) for ident, about, rest in cases]


if __name__ == "__main__":
    sys.exit(save_and_run(scenarios(), "business-cases", REPORT))
