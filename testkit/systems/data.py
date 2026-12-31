"""The records the simulated core systems hold.

One made-up company, Company0, seen by sixteen systems. The same customer is an Account in
Salesforce, a business partner in SAP and a row in the warehouse, and the same sales order
has the same total in SAP and in Databricks. That is the point of it: an agent's answer can
be checked against a second system, and a wrong one is wrong somewhere you can look.

Everything is generated from a fixed seed, so a total worked out today is the total tomorrow.
Nothing here is a real company, person or order.
"""

import datetime as dt
import random
import re

from . import banking, insurance

TODAY = dt.date(2026, 12, 18)
CURRENCY = "EUR"

CUSTOMERS = [  # name, industry, country, city, segment
    ("Company1", "Automotive", "DE", "Stuttgart", "Enterprise"),
    ("Company2", "Food and beverage", "NL", "Rotterdam", "Enterprise"),
    ("Company3", "Life sciences", "CH", "Basel", "Enterprise"),
    ("Company4", "Forestry", "SE", "Umea", "Mid-market"),
    ("Company5", "Retail", "IT", "Milan", "Enterprise"),
    ("Company6", "Transport", "ES", "Vigo", "Mid-market"),
    ("Company7", "Aerospace", "GB", "Bristol", "Enterprise"),
    ("Company8", "Energy", "SE", "Malmo", "Mid-market"),
    ("Company9", "Healthcare", "IE", "Cork", "Public"),
    ("Company10", "Manufacturing", "IT", "Turin", "Mid-market"),
    ("Company11", "Telecommunications", "FR", "Lyon", "Enterprise"),
    ("Company12", "Utilities", "GB", "Leeds", "Public"),
]
SUPPLIERS = [
    ("Enterprise1", "DE"), ("Enterprise2", "NL"), ("Enterprise3", "PL"), ("Enterprise4", "IE"),
    ("Enterprise5", "IE"), ("Enterprise6", "GB"), ("Enterprise7", "BE"), ("Enterprise8", "DE"),
]
# Companies that want to become a supplier: name, country, service, register status, director, owners, credit score, limit, late payments, papers {name: days still valid}, what is missing.
# One has nothing against it, and each of the others has something for a check to find.
APPLICANTS = [
    ("Enterprise21 Cleaning", "NL", "Office cleaning", "active", "Mara Example", "Mara Example (100%)", 82, 250000, 0, {"ISO 9001": 900, "Liability insurance": 740}, ""),
    ("Enterprise22 Logistics", "ES", "Road transport", "active", "Paul Example", "Paul Example (100%)", 64, 90000, 2, {"ISO 9001": -171, "Transport licence": 1130}, "Certificate of insurance"),
    ("Enterprise23 Trading", "AE", "Machine parts", "active", "Ivor Specimen", "Ivor Specimen (75%), Enterprise24 Nominees (25%)", 31, 0, 0, {}, "VAT number, statement of the owners"),
    ("Enterprise25 Paper", "SE", "Paper and packaging", "active", "Sven Example", "Sven Example (100%)", 88, 500000, 0, {"ISO 9001": 680, "Liability insurance": 470}, ""),
    ("Enterprise26 Consulting", "GB", "Project management", "active", "", "", 71, 120000, 0, {"Liability insurance": 620}, ""),
    ("Enterprise27 Energy", "DE", "Solar panels and service", "in liquidation", "Jon Example", "Jon Example (100%)", 18, 0, 7, {"ISO 9001": -79}, "Accounts of last year"),
]
SANCTIONED = [  # name, other spellings, list, reason, kind: all of it made up
    ("Ivor Specimen", "Ivar Specimen, I. Specimen", "EU list", "Supply of goods with military use", "person"),
    ("Enterprise98 Shipping", "Enterprise98", "UN list", "Breach of an arms embargo", "company"),
    ("Otto Muster", "", "UK list", "Financing of a listed group", "person"),
]
PRODUCTS = [
    ("MP-100", "Pump unit 100", 1250.0), ("MP-200", "Pump unit 200", 2100.0), ("VL-010", "Control valve", 340.0),
    ("VL-020", "Safety valve", 415.0), ("SN-001", "Flow sensor", 189.0), ("SN-002", "Pressure sensor", 204.0),
    ("CT-500", "Controller", 3650.0), ("KT-010", "Service kit", 96.0), ("FL-300", "Filter housing", 520.0), ("GW-700", "Edge gateway", 1480.0),
]
FIRST = ["Anna", "Bram", "Carla", "Dario", "Elin", "Felix", "Greta", "Hugo", "Ines", "Jonas", "Karin", "Luca", "Mira", "Noah", "Olga", "Pavel",
         "Quinn", "Rosa", "Stefan", "Tove"]
LAST = ["Adler", "Bakker", "Conti", "Dahl", "Ekberg", "Fischer", "Garnier", "Holm", "Iversen", "Jansen", "Keller", "Lund", "Moretti", "Nyberg",
        "Oster", "Petrov", "Rossi", "Sand", "Thorne", "Vogel"]
DEPARTMENTS = [("Finance", "D100"), ("Sales", "D200"), ("Operations", "D300"), ("Human Resources", "D400"), ("IT", "D500"), ("Marketing", "D600")]


def _d(day):
    return day.isoformat()


def _sfid(prefix, n):
    """A Salesforce-looking 18-character id."""
    return "%s5g%010dAAA" % (prefix, n)


def build():
    """{system: {object: [record, …]}} — every record of every system."""
    r = random.Random(20261218)
    out = {}

    # -- what several systems share -----------------------------------------------------
    people = []
    for i in range(40):
        first, last = FIRST[i % 20], LAST[(i * 7 + i // 20) % 20]
        dept, code = DEPARTMENTS[i % 6]
        people.append({"n": i + 1, "id": "%05d" % (21001 + i), "first": first, "last": last, "name": "%s %s" % (first, last),
                       "email": "%s.%s@company0.example" % (first.lower(), last.lower()), "dept": dept, "code": code,
                       "manager": "%05d" % (21001 + i % 6) if i >= 6 else "", "hired": TODAY - dt.timedelta(days=90 + i * 61),
                       "title": ("Head of %s" % dept) if i < 6 else r.choice(["Specialist", "Analyst", "Senior analyst", "Coordinator"]) + ", " + dept,
                       "salary": 98000 + i * 1500 if i < 6 else 42000 + (i * 1730) % 31000})
    orders = []
    start = dt.date(2025, 1, 6)
    for i in range(600):
        day = start + dt.timedelta(days=int(i * (TODAY - start).days / 600.0))
        c = r.randrange(12)
        lines = []
        for p in r.sample(range(10), r.randint(1, 3)):
            qty = r.randint(1, 24)
            lines.append((p, qty, round(qty * PRODUCTS[p][2], 2)))
        age = (TODAY - day).days
        orders.append({"id": "%010d" % (4500 + i), "day": day, "c": c, "lines": lines, "total": round(sum(x[2] for x in lines), 2),
                       "status": "C" if age > 40 else r.choice(["A", "B", "B", "C"])})

    # -- Salesforce ---------------------------------------------------------------------
    users = [p for p in people if p["dept"] == "Sales"]
    acc = [{"Id": _sfid("001", i + 1), "Name": c[0], "Industry": c[1], "BillingCountry": c[2], "BillingCity": c[3], "Type": "Customer",
            "AccountNumber": "C%d" % (1001 + i), "AnnualRevenue": float(r.randrange(20, 900) * 1000000), "OwnerId": _sfid("005", users[i % len(users)]["n"]),
            "CreatedDate": "2024-0%d-12T09:00:00.000+0000" % (1 + i % 9)} for i, c in enumerate(CUSTOMERS)]
    stages = [("Prospecting", 10), ("Qualification", 20), ("Proposal/Price Quote", 60), ("Negotiation/Review", 80), ("Closed Won", 100), ("Closed Lost", 0)]
    opps, contacts, cases, leads = [], [], [], []
    for i in range(60):
        stage, prob = stages[(i * 5 + i // 7) % 6]
        closed = stage.startswith("Closed")
        close = TODAY - dt.timedelta(days=3 + i * 4) if closed else TODAY + dt.timedelta(days=(i * 5) % 120 + 1)
        opps.append({"Id": _sfid("006", i + 1), "Name": "%s - %s" % (CUSTOMERS[i % 12][0], PRODUCTS[(i * 3) % 10][1]), "AccountId": acc[i % 12]["Id"],
                     "StageName": stage, "Amount": float(r.randrange(8, 240) * 1000), "Probability": prob, "CloseDate": _d(close),
                     "IsClosed": int(closed), "IsWon": int(stage == "Closed Won"), "ForecastCategoryName": "Closed" if closed else "Pipeline",
                     "OwnerId": _sfid("005", users[i % len(users)]["n"]), "CreatedDate": _d(close - dt.timedelta(days=75)) + "T10:00:00.000+0000"})
    for i in range(24):
        first, last = FIRST[(i * 3) % 20], LAST[(i * 11 + 4) % 20]
        contacts.append({"Id": _sfid("003", i + 1), "FirstName": first, "LastName": last, "Name": first + " " + last, "AccountId": acc[i % 12]["Id"],
                         "Title": r.choice(["Buyer", "Plant manager", "CFO", "Maintenance lead"]),
                         "Email": "%s.%s@%s.example" % (first.lower(), last.lower(), CUSTOMERS[i % 12][0].split()[0].lower())})
    for i in range(40):
        status = ["New", "Working", "Escalated", "Closed"][i % 4]
        cases.append({"Id": _sfid("500", i + 1), "CaseNumber": "%08d" % (1026 + i), "AccountId": acc[(i * 5) % 12]["Id"], "Status": status,
                      "Priority": ["High", "Medium", "Low"][i % 3], "IsClosed": int(status == "Closed"),
                      "Subject": r.choice(["Pump stops after start", "Wrong item delivered", "Invoice does not match order", "Sensor reads zero", "Gateway offline"]),
                      "CreatedDate": _d(TODAY - dt.timedelta(days=i * 2)) + "T08:30:00.000+0000"})
    for i in range(20):
        first, last = FIRST[(i * 7 + 2) % 20], LAST[(i * 3 + 9) % 20]
        leads.append({"Id": _sfid("00Q", i + 1), "Name": first + " " + last, "Company": r.choice(["Fjord Marine", "Solana Cement", "Grunwald Glas", "Corbel Build"]),
                      "Status": ["Open - Not Contacted", "Working - Contacted", "Qualified"][i % 3], "LeadSource": ["Web", "Trade show", "Partner"][i % 3],
                      "Email": "%s.%s@lead.example" % (first.lower(), last.lower())})
    out["salesforce"] = {"Account": acc, "Contact": contacts, "Opportunity": opps, "Case": cases, "Lead": leads,
                         "User": [{"Id": _sfid("005", p["n"]), "Name": p["name"], "Email": p["email"], "IsActive": 1} for p in users]}

    # Supplier registrations. A colleague from IT is a director of the consultants and has not said so.
    colleague, partner = people[10]["name"], people[8]["name"]
    registrations, papers, reports, banks, credits = [], [], [], [], []
    for i, (name, country, service, status, director, owners, score, limit, late, valid, missing) in enumerate(APPLICANTS):
        directors, owners = director or "Tom Example, " + colleague, owners or "Tom Example (50%%), %s (50%%)" % colleague
        number = "%s-%d" % (country, 602101 + i * 7411)
        elsewhere = name.endswith("Paper")               # the account it gave belongs to somebody else
        iban, bank = ("CY" if elsewhere else country) + "00TEST%010d" % (4417 + i * 90121), "CY" if elsewhere else country
        founded = TODAY - dt.timedelta(days=1030 if country == "AE" else 3000 + i * 640)
        registrations.append({"Id": _sfid("a01", i + 1), "Name": "REG-%04d" % (i + 1), "Supplier_Name__c": name, "Country__c": country, "Register_Number__c": number, "Service__c": service,
                              "Address__c": "Example street %d, %s" % (i + 1, country), "VAT_Number__c": None if "VAT" in missing else "%s%09d" % (country, 854412 + i * 31), "Contact__c": directors.split(",")[0],
                              "IBAN__c": iban, "Account_Holder__c": "Enterprise25 Finance" if elsewhere else name, "Missing_Documents__c": missing or None, "Status__c": "Submitted",
                              "Submitted_On__c": _d(TODAY - dt.timedelta(days=9 - i))})
        papers += [{"Supplier_Name__c": name, "Name": paper, "Valid_Until__c": _d(TODAY + dt.timedelta(days=days))} for paper, days in valid.items()]
        reports.append({"Id": _sfid("a03", i + 1), "Name": "REP-%04d" % (i + 1), "Supplier_Name__c": name, "Country__c": country, "Register_Number__c": number, "Register_Status__c": status,
                        "Founded_On__c": _d(founded), "Directors__c": directors, "Owners__c": owners, "Report_Date__c": _d(TODAY - dt.timedelta(days=3))})
        banks.append({"Id": _sfid("a04", i + 1), "Name": "BNK-%04d" % (i + 1), "Supplier_Name__c": name, "Account_Holder__c": "Enterprise25 Finance" if elsewhere else name, "Bank_Country__c": bank,
                      "Account_Ends_With__c": iban[-4:], "Account_Opened_On__c": _d(TODAY - dt.timedelta(days=20) if elsewhere else founded + dt.timedelta(days=30)), "Checked_On__c": _d(TODAY - dt.timedelta(days=2))})
        credits.append({"Id": _sfid("a05", i + 1), "Name": "CRD-%04d" % (i + 1), "Supplier_Name__c": name, "Score__c": score, "Credit_Limit__c": float(limit), "Late_Payments__c": late, "Report_Date__c": _d(TODAY - dt.timedelta(days=5))})
    out["salesforce"].update({"Supplier_Registration__c": registrations, "Supplier_Certificate__c": [dict({"Id": _sfid("a02", n + 1)}, **p) for n, p in enumerate(papers)],
                              "Company_Report__c": reports, "Bank_Check__c": banks, "Credit_Report__c": credits})

    # -- SAP S/4HANA --------------------------------------------------------------------
    partners = [{"BusinessPartner": "%d" % (1000001 + i), "BusinessPartnerName": c[0], "BusinessPartnerCategory": "2", "Customer": "%d" % (1000001 + i),
                 "Supplier": "", "Country": c[2], "SearchTerm1": "C%d" % (1001 + i), "OrganizationBPName1": c[0], "BusinessPartnerGrouping": "BP02", "BusinessPartnerRole": "FLCU01"} for i, c in enumerate(CUSTOMERS)]
    partners += [{"BusinessPartner": "%d" % (2000001 + i), "BusinessPartnerName": s[0], "BusinessPartnerCategory": "2", "Customer": "",
                  "Supplier": "%d" % (2000001 + i), "Country": s[1], "SearchTerm1": "V%d" % (501 + i), "OrganizationBPName1": s[0], "BusinessPartnerGrouping": "BP02", "BusinessPartnerRole": "FLVN01"} for i, s in enumerate(SUPPLIERS)]
    sap_orders = [o for o in orders if o["day"] >= dt.date(2026, 7, 1)]
    so = [{"SalesOrder": o["id"], "SalesOrderType": "OR", "SoldToParty": "%d" % (1000001 + o["c"]), "SoldToPartyName": CUSTOMERS[o["c"]][0],
           "SalesOrderDate": _d(o["day"]), "RequestedDeliveryDate": _d(o["day"] + dt.timedelta(days=7 + int(re.sub(r"\D", "", o["id"]) or 0) * 13 % 39)),
           "TotalNetAmount": o["total"], "TransactionCurrency": CURRENCY, "OverallSDProcessStatus": o["status"],
           "SalesOrganization": "1010"} for o in sap_orders]
    soi = [{"SalesOrderItemID": "%s-%d" % (o["id"], (n + 1) * 10), "SalesOrder": o["id"], "SalesOrderItem": str((n + 1) * 10), "Material": PRODUCTS[p][0],
            "SalesOrderItemText": PRODUCTS[p][1], "RequestedQuantity": q, "NetAmount": amt, "TransactionCurrency": CURRENCY}
           for o in sap_orders for n, (p, q, amt) in enumerate(o["lines"])]
    po, si = [], []
    for i in range(50):
        s = i % 8
        day = TODAY - dt.timedelta(days=4 + i * 5)
        total = round(r.randrange(900, 64000) + r.random(), 2)
        po.append({"PurchaseOrder": "%d" % (4500000100 + i), "PurchaseOrderType": "NB", "Supplier": "%d" % (2000001 + s), "SupplierName": SUPPLIERS[s][0],
                   "PurchaseOrderDate": _d(day), "NetAmount": total, "DocumentCurrency": CURRENCY, "CompanyCode": "1010",
                   "PurchasingProcessingStatus": "05" if i % 3 else "03", "PurchasingCompletenessStatus": int(i % 4 == 0)})
        if i % 5 != 4:
            # One in six invoices is over its order: something for an agent to find.
            amount = round(total * (1.07 if i % 6 == 2 else 1.0), 2)
            paid = i > 22 and i % 7 != 0
            si.append({"SupplierInvoice": "%d" % (5105600100 + i), "FiscalYear": str((day + dt.timedelta(days=9)).year), "InvoicingParty": "%d" % (2000001 + s),
                       "InvoicingPartyName": SUPPLIERS[s][0], "PurchaseOrder": "%d" % (4500000100 + i), "DocumentDate": _d(day + dt.timedelta(days=9)),
                       "NetDueDate": _d(day + dt.timedelta(days=39)), "InvoiceGrossAmount": amount, "DocumentCurrency": CURRENCY,
                       "PaymentStatus": "paid" if paid else "open", "PaymentBlockingReason": "R" if i % 6 == 2 and not paid else ""})
    # Nearly every order arrived in time and in full. One in seven came late, and one in ten in part.
    poi, received = [], []
    for i, o in enumerate(po):
        ordered = 20 + i * 7 % 80
        due = dt.date.fromisoformat(o["PurchaseOrderDate"]) + dt.timedelta(days=14)
        poi.append({"PurchaseOrderItemID": o["PurchaseOrder"] + "-10", "PurchaseOrder": o["PurchaseOrder"], "PurchaseOrderItem": "10", "PurchaseOrderItemText": ["Steel sheets", "Components", "Packaging", "Paper and toner",
                    "Hosting", "Freight", "Cleaning agents", "Office cleaning"][i % 8], "OrderQuantity": ordered, "PurchaseOrderQuantityUnit": "EA", "NetPriceAmount": round(o["NetAmount"] / ordered, 2),
                    "DocumentCurrency": CURRENCY, "ScheduleLineDeliveryDate": _d(due)})
        arrived = due + dt.timedelta(days=5 + i % 6 if i % 7 == 3 else -(i % 3))
        if arrived <= TODAY:
            received.append({"MaterialDocument": "%d" % (5000000200 + i), "MaterialDocumentYear": str(arrived.year), "GoodsMovementType": "101", "PurchaseOrder": o["PurchaseOrder"], "PurchaseOrderItem": "10",
                             "Supplier": o["Supplier"], "QuantityInEntryUnit": ordered * 2 // 3 if i % 10 == 6 else ordered, "EntryUnit": "EA", "PostingDate": _d(arrived)})
    budgets = [{"BudgetID": "%d-%s" % (year, code), "Department": d, "CostCenter": code, "FiscalYear": str(year), "BudgetAmount": float(amount), "SpentAmount": float(round(amount * 0.91)) if year < 2027 else 0.0,
                "CommittedAmount": float(round(amount * 0.05)) if year < 2027 else float(held), "Currency": CURRENCY}
               for year in (2026, 2027) for (d, code), amount, held in zip(DEPARTMENTS, (150000, 210000, 480000, 90000, 900000, 120000), (40000, 65000, 215000, 35000, 410000, 98000))]
    out["sap"] = {"A_PurchaseOrderItem": poi, "A_MaterialDocumentItem": received, "YY1_PurchasingBudget": budgets,
                  "A_BusinessPartner": partners, "A_SalesOrder": so, "A_SalesOrderItem": soi, "A_PurchaseOrder": po, "A_SupplierInvoice": si,
                  "A_Product": [{"ProductType": "FERT", "Product": p[0], "ProductDescription": p[1], "StandardPrice": p[2], "Currency": CURRENCY, "BaseUnit": "EA",
                                 "AvailableStock": (n * 37) % 220} for n, p in enumerate(PRODUCTS)]}

    # -- ServiceNow ---------------------------------------------------------------------
    def sysid(kind, n):
        return "%s%028x" % (kind, n * 7919 + 13)
    items = ["Order service", "SAP gateway", "Payroll batch", "VPN", "Email", "Warehouse scanner", "Customer portal", "Data platform"]
    cis = [{"sys_id": sysid("c1a0", i + 1), "name": n, "sys_class_name": "cmdb_ci_service", "operational_status": "1", "environment": "production",
            "owned_by": people[(i * 5) % 40]["name"]} for i, n in enumerate(items)]
    inc = []
    for i in range(60):
        pr, st = [1, 2, 3, 3, 4][(i * 3) % 5], [1, 2, 3, 6, 7, 2][i % 6]
        inc.append({"sys_id": sysid("a1b2", i + 1), "number": "INC%07d" % (10001 + i), "priority": str(pr), "state": str(st),
                    "short_description": "%s: %s" % (items[i % 8], ["not reachable", "slow since this morning", "error after update", "access denied", "job did not finish"][i % 5]),
                    "category": ["software", "network", "hardware"][i % 3], "assignment_group": ["Service Desk", "Network", "SAP Basis", "Applications"][i % 4],
                    "assigned_to": people[(i * 5 + 4) % 40]["name"], "caller_id": people[(i * 11) % 40]["name"], "cmdb_ci": items[i % 8],
                    "opened_at": _d(TODAY - dt.timedelta(days=i // 2)) + " 0%d:15:00" % (i % 9), "active": "false" if st == 7 else "true"})
    chg = [{"sys_id": sysid("b7c3", i + 1), "number": "CHG%07d" % (30001 + i), "short_description": "%s: %s" % (items[i % 8], ["restart", "patch", "upgrade", "new certificate"][i % 4]),
            "type": ["normal", "standard", "emergency"][i % 3], "state": ["-5", "-3", "-1", "3"][i % 4], "risk": ["4", "3", "2"][i % 3], "approval": ["requested", "approved"][i % 2],
            "start_date": _d(TODAY + dt.timedelta(days=i - 6)) + " 22:00:00", "requested_by": people[(i * 3) % 40]["name"], "cmdb_ci": items[i % 8]} for i in range(20)]
    ritm = [{"sys_id": sysid("d4e5", i + 1), "number": "RITM%07d" % (50001 + i), "short_description": ["New laptop", "Software licence", "Shared mailbox"][i % 3],
             "state": str(1 + i % 3), "requested_for": people[(i * 7) % 40]["name"], "approval": ["requested", "approved", "rejected"][i % 3]} for i in range(15)]
    out["servicenow"] = {"incident": inc, "change_request": chg, "sc_req_item": ritm, "cmdb_ci": cis,
                         "sys_user": [{"sys_id": sysid("e6f7", p["n"]), "user_name": p["email"].split("@")[0], "name": p["name"], "email": p["email"],
                                       "department": p["dept"], "active": "true"} for p in people],
                         "u_sanctions_entry": [{"sys_id": sysid("f1a1", i + 1), "u_name": n, "u_other_spellings": o, "u_list": l, "u_reason": w, "u_kind": k, "u_listed_on": _d(TODAY - dt.timedelta(days=570 + i * 800))}
                                               for i, (n, o, l, w, k) in enumerate(SANCTIONED)],
                         "u_outside_interest": [{"sys_id": sysid("f2b2", 1), "u_employee": partner, "u_company": APPLICANTS[0][0], "u_interest": "Partner works there", "u_declared_on": _d(TODAY - dt.timedelta(days=410))},
                                                {"sys_id": sysid("f2b2", 2), "u_employee": people[3]["name"], "u_company": SUPPLIERS[2][0], "u_interest": "Holds shares", "u_declared_on": _d(TODAY - dt.timedelta(days=200))}],
                         "u_audit_file": [{"sys_id": sysid("f3c3", 1), "number": "AUD0010001", "u_title": "New supplier: " + SUPPLIERS[7][0], "u_content": "All checks in order. Approved by the head of purchasing.",
                                           "u_decision": "approved", "opened_at": _d(TODAY - dt.timedelta(days=300)) + " 10:00:00"}]}

    # -- Workday ------------------------------------------------------------------------
    leave = [{"id": "TO-%04d" % (i + 1), "employeeID": people[(i * 3 + 1) % 40]["id"], "worker": people[(i * 3 + 1) % 40]["name"], "type": ["Vacation", "Sick leave", "Parental leave"][i % 3],
              "startDate": _d(TODAY + dt.timedelta(days=i - 4)), "days": 1 + i % 10, "status": ["Submitted", "Approved", "Approved"][i % 3]} for i in range(20)]
    payroll = [{"id": "PR-%s-%s" % (m, p["id"]), "employeeID": p["id"], "worker": p["name"], "period": m, "grossPay": round(p["salary"] / 12.0, 2),
                "netPay": round(p["salary"] / 12.0 * 0.64, 2), "currency": CURRENCY, "status": "Completed"}
               for m in ("2026-10", "2026-11") for p in people if p["hired"] < dt.date(2026, 10, 1)]
    out["workday"] = {"workers": [{"id": p["id"], "descriptor": p["name"], "email": p["email"], "businessTitle": p["title"], "supervisoryOrganization": p["dept"],
                                   "costCenter": p["code"], "managerID": p["manager"], "hireDate": _d(p["hired"]), "location": ["Hamburg", "Utrecht", "Milan"][p["n"] % 3],
                                   "workerStatus": "Active"} for p in people],
                      "timeOffEntries": leave, "Payroll_Results": payroll,
                      "jobRequisitions": [{"id": "JR-%d" % (801 + i), "title": t, "supervisoryOrganization": d, "status": s, "openings": 1 + i % 2}
                                          for i, (t, d, s) in enumerate([("Payroll specialist", "Human Resources", "Open"), ("Data engineer", "IT", "Open"),
                                                                         ("Account executive", "Sales", "Filled"), ("Controller", "Finance", "Open"), ("Planner", "Operations", "On hold")])]}

    # -- Coupa --------------------------------------------------------------------------
    c_sup = [{"id": 501 + i, "name": s[0], "number": "V%d" % (501 + i), "status": "active", "country": s[1]} for i, s in enumerate(SUPPLIERS)]
    out["coupa"] = {
        "suppliers": c_sup,
        "requisitions": [{"id": 9001 + i, "status": ["pending_approval", "approved", "ordered", "draft"][i % 4], "requested_by": people[(i * 3) % 40]["name"], "department": people[(i * 3) % 40]["dept"],
                          "supplier": SUPPLIERS[(i * 3) % 8][0], "description": ["Office chairs", "Cloud hosting", "Packaging material", "Cleaning contract", "Steel sheets"][i % 5],
                          "total": round(r.randrange(120, 18000) + 0.5, 2), "currency": CURRENCY, "created_at": _d(TODAY - dt.timedelta(days=i * 3))} for i in range(30)],
        "purchase_orders": [{"id": 7001 + i, "po_number": "PO-%d" % (7001 + i), "status": ["issued", "received", "closed"][i % 3], "supplier": SUPPLIERS[i % 8][0],
                             "total": round(r.randrange(300, 22000) + 0.25, 2), "currency": CURRENCY, "created_at": _d(TODAY - dt.timedelta(days=i * 4))} for i in range(20)],
        "invoices": [{"id": 8001 + i, "invoice_number": "INV-%d" % (8001 + i), "status": ["pending_approval", "approved", "disputed"][i % 3], "supplier": SUPPLIERS[(i * 5) % 8][0],
                      "total": round(r.randrange(200, 26000) + 0.75, 2), "currency": CURRENCY, "invoice_date": _d(TODAY - dt.timedelta(days=i * 3)), "paid": int(i % 3 == 1 and i > 9)} for i in range(30)]}

    # -- Oracle NetSuite: the services subsidiary ---------------------------------------
    n_cust = ["Baltic Ports", "Crestline Hotels", "Emmer Bakeries", "Falk Shipping", "Granby Schools", "Heron Media"]
    out["netsuite"] = {
        "customer": [{"id": str(301 + i), "entityid": "CUST%d" % (301 + i), "companyname": n, "subsidiary": "Company0 Services", "balance": 0.0, "currency": CURRENCY} for i, n in enumerate(n_cust)],
        "invoice": [{"id": str(6101 + i), "tranid": "SINV%d" % (6101 + i), "entity": str(301 + i % 6), "customername": n_cust[i % 6], "trandate": _d(TODAY - dt.timedelta(days=i * 6)),
                     "duedate": _d(TODAY - dt.timedelta(days=i * 6 - 30)), "total": round(r.randrange(500, 14000) + 0.4, 2), "currency": CURRENCY,
                     "status": "Open" if i % 3 != 1 else "Paid In Full"} for i in range(40)],
        "vendorbill": [{"id": str(6601 + i), "tranid": "BILL%d" % (6601 + i), "vendorname": SUPPLIERS[(i * 3) % 8][0], "trandate": _d(TODAY - dt.timedelta(days=i * 5)),
                        "total": round(r.randrange(200, 9000) + 0.1, 2), "currency": CURRENCY, "status": ["Open", "Paid In Full", "Pending Approval"][i % 3]} for i in range(30)],
        "item": [{"id": str(40 + i), "itemid": n, "displayname": n, "baseprice": p, "currency": CURRENCY} for i, (n, p) in enumerate([("Site survey", 900.0), ("Maintenance visit", 450.0), ("Training day", 1200.0)])]}
    for c in out["netsuite"]["customer"]:
        c["balance"] = round(sum(x["total"] for x in out["netsuite"]["invoice"] if x["entity"] == c["id"] and x["status"] == "Open"), 2)

    # -- Dynamics 365 Business Central: the retail company ------------------------------
    def guid(kind, n):
        return "%08x-1c3d-4e5f-8a9b-%012x" % (kind, n * 104729)
    b_cust = ["Corner Hardware", "Delft Garden", "Evora Marine", "Fenwick Tools", "Gozo Pools"]
    out["businesscentral"] = {
        "customers": [{"id": guid(0xC0, i + 1), "number": "%d" % (10000 + i * 1000), "displayName": n, "country": ["IE", "NL", "PT", "GB", "MT"][i], "blocked": " ", "currencyCode": CURRENCY} for i, n in enumerate(b_cust)],
        "items": [{"id": guid(0x17, i + 1), "number": p[0], "displayName": p[1], "unitPrice": p[2], "inventory": (i * 23) % 90, "type": "Inventory"} for i, p in enumerate(PRODUCTS)],
        "salesInvoices": [{"id": guid(0x51, i + 1), "number": "S-INV%d" % (103001 + i), "customerName": b_cust[i % 5], "invoiceDate": _d(TODAY - dt.timedelta(days=i * 4)), "dueDate": _d(TODAY - dt.timedelta(days=i * 4 - 14)),
                           "totalAmountIncludingTax": round(r.randrange(80, 4200) + 0.2, 2), "currencyCode": CURRENCY, "status": ["Open", "Paid", "Draft"][i % 3]} for i in range(30)],
        "purchaseInvoices": [{"id": guid(0x9A, i + 1), "number": "P-INV%d" % (108001 + i), "vendorName": SUPPLIERS[(i * 3 + 1) % 8][0], "invoiceDate": _d(TODAY - dt.timedelta(days=i * 5)),
                              "totalAmountIncludingTax": round(r.randrange(90, 7000) + 0.6, 2), "currencyCode": CURRENCY, "status": ["Open", "Paid"][i % 2]} for i in range(20)]}

    # -- Databricks: every order SAP has, and the ones before -----------------------------
    out["databricks"] = {
        "sales.orders": [{"order_id": o["id"], "customer_id": "C%d" % (1001 + o["c"]), "order_date": _d(o["day"]), "status": {"A": "open", "B": "in_process", "C": "completed"}[o["status"]],
                          "net_amount": o["total"], "currency": CURRENCY} for o in orders],
        "sales.order_lines": [{"order_id": o["id"], "line": n + 1, "product_id": PRODUCTS[p][0], "quantity": q, "net_amount": amt} for o in orders for n, (p, q, amt) in enumerate(o["lines"])],
        "sales.customers": [{"customer_id": "C%d" % (1001 + i), "name": c[0], "industry": c[1], "country": c[2], "segment": c[4]} for i, c in enumerate(CUSTOMERS)],
        "sales.products": [{"product_id": p[0], "name": p[1], "list_price": p[2]} for p in PRODUCTS],
        "operations.machine_daily": [{"day": _d(TODAY - dt.timedelta(days=d)), "machine_id": "M%02d" % (m + 1), "plant": ["Hamburg", "Utrecht"][m % 2], "uptime_pct": round(88 + ((d * 7 + m * 13) % 110) / 10.0, 1),
                                      "units": 300 + (d * 31 + m * 17) % 140, "faults": (d * m) % 4} for d in range(60) for m in range(8)]}

    # -- Snowflake: planning and customer health ----------------------------------------
    months = ["2026-%02d" % m for m in range(1, 13)]
    out["snowflake"] = {
        "FINANCE.BUDGET": [{"MONTH": m, "DEPARTMENT": d, "BUDGET_EUR": float(80000 + i * 15000), "ACTUAL_EUR": float(round((80000 + i * 15000) * (0.9 + ((n * 5 + i * 3) % 24) / 100.0))) if m < "2026-12" else None}
                           for n, m in enumerate(months) for i, (d, _) in enumerate(DEPARTMENTS)],
        "FINANCE.GL_BALANCES": [{"MONTH": m, "ACCOUNT": a, "ACCOUNT_NAME": n, "BALANCE_EUR": float(b + k * s)} for k, m in enumerate(months[:11])
                                for a, n, b, s in [("110000", "Cash", 2400000, 31000), ("120000", "Receivables", 1850000, 12000), ("200000", "Payables", -990000, -8000), ("400000", "Revenue", -3100000, -260000)]],
        "CUSTOMER.HEALTH": [{"CUSTOMER_ID": "C%d" % (1001 + i), "CUSTOMER_NAME": c[0], "HEALTH_SCORE": 35 + (i * 29) % 63, "CHURN_RISK": "high" if 35 + (i * 29) % 63 < 50 else "medium" if 35 + (i * 29) % 63 < 70 else "low",
                             "OPEN_CASES": sum(1 for x in cases if x["AccountId"] == acc[i]["Id"] and not x["IsClosed"])} for i, c in enumerate(CUSTOMERS)],
        "PEOPLE.HEADCOUNT": [{"MONTH": m, "DEPARTMENT": d, "HEADCOUNT": sum(1 for p in people if p["dept"] == d and _d(p["hired"])[:7] <= m)} for m in months for d, _ in DEPARTMENTS]}

    # -- BigQuery: web and marketing ----------------------------------------------------
    channels = ["organic", "paid_search", "email", "referral"]
    out["bigquery"] = {
        "web.sessions_daily": [{"day": _d(TODAY - dt.timedelta(days=d)), "channel": ch, "sessions": 400 + (d * 37 + n * 211) % 900, "bounces": 90 + (d * 11 + n * 31) % 160} for d in range(90) for n, ch in enumerate(channels)],
        "marketing.campaigns": [{"campaign_id": "CMP-%d" % (i + 1), "name": n, "channel": ch, "start_date": _d(TODAY - dt.timedelta(days=60 + i * 9)), "spend_eur": s, "leads": l}
                                for i, (n, ch, s, l) in enumerate([("Winter service", "email", 4200.0, 61), ("Pump launch", "paid_search", 18900.0, 143), ("Trade fair", "referral", 26500.0, 88),
                                                                   ("Sensor webinar", "email", 3100.0, 74), ("Retrofit offer", "paid_search", 12400.0, 52)])],
        "marketing.conversions": [{"day": _d(TODAY - dt.timedelta(days=d)), "campaign_id": "CMP-%d" % (1 + d % 5), "conversions": (d * 5) % 9, "value_eur": float(((d * 5) % 9) * 340)} for d in range(60)]}

    # -- the insurer in the group: policies, premiums and claims, and what the other systems know of them
    insurance.add(out, TODAY, _sfid, sysid)
    # -- and its bank: accounts, loans, payments, and who looks after them
    banking.add(out, TODAY, _sfid, sysid)
    return out
