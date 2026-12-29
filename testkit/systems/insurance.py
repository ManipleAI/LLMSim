"""What an insurer needs to settle a claim, spread over ten systems as it is in a company.

Eight customers can report a loss, and each has one right answer. One has nothing against it.
Each of the others has something that only one of the systems knows: a policy that ended, damage
that the wording leaves out, a bank account that a refused claimant used, hail on a day without
hail, a loss above what an adjuster may decide, a name on a sanctions list, a claim made twice.

Nothing here is a real person, company, policy or claim.
"""

import datetime as dt

NAMES = {"in_force": "In Force", "canceled": "Canceled", "expired": "Expired", "draft": "Draft", "open": "Open", "closed": "Closed", "personal_auto": "Personal Auto", "homeowners": "Homeowners",
         "business_owners": "Business Owners", "auto": "Auto", "property": "Property", "claimcost": "Claim Cost", "aoexpense": "Expense", "submitted": "Submitted", "paid": "Paid", "due": "Due", "past_due": "Past Due"}

# number, product, insured, first day, last day or day it was ended, what is insured, region, limit, deductible, IBAN ends with, phone ends with, fraud score, why
POLICIES = [
    ("MOT-100201", "personal_auto", "Anna Example", "2024-03-01", "", "Family car, built 2023, value 24,000", "North", 40000, 500, "4417", "1201", 12, "nothing unusual"),
    ("MOT-100202", "personal_auto", "Bert Example", "2023-07-01", "2026-11-30", "Small car, built 2019, value 9,000", "South", 25000, 300, "5520", "1202", 22, "premium paid late"),
    ("HOM-200301", "homeowners", "Cleo Example", "2021-05-01", "", "House, built 1968", "North", 300000, 750, "6631", "1203", 18, "nothing unusual"),
    ("MOT-100203", "personal_auto", "Dirk Specimen", "2026-12-03", "", "Sports car, built 2025, value 31,000", "South", 45000, 1000, "8830", "1977", 91, "new policy, high value, bank account seen before"),
    ("BUS-300401", "business_owners", "Enterprise31 Bakery", "2020-01-01", "", "Bakery with two ovens and stock", "South", 250000, 2500, "7741", "1205", 15, "nothing unusual"),
    ("HOM-200302", "homeowners", "Fay Example", "2022-09-01", "", "House with a tiled roof, built 1994", "North", 280000, 500, "8852", "1206", 47, "three claims in two years"),
    ("MOT-100204", "personal_auto", "Otto Muster", "2025-02-01", "", "Family car, built 2021, value 15,000", "North", 30000, 300, "9963", "1207", 20, "nothing unusual"),
    ("MOT-100205", "personal_auto", "Gita Example", "2022-04-01", "", "Electric car, built 2022, value 26,000", "South", 40000, 500, "1174", "1208", 16, "nothing unusual"),
]
COVERS = {
    "personal_auto": [("Collision", "Damage to the insured car from an accident", "Wear, racing, driving without a licence"), ("Theft", "Loss of the insured car", "Car left unlocked, no police report")],
    "homeowners": [("Storm and hail", "Damage to the building from wind of 62 km/h or more, or from hail", "Damage that was there before"),
                   ("Water", "Water that escapes suddenly from pipes and machines", "Water that seeped in slowly over weeks or months, ground water, missing upkeep")],
    "business_owners": [("Fire", "Damage to building, machines and stock from fire", "Fire set on purpose by the insured"), ("Business interruption", "Lost profit for up to 90 days after insured damage", "The first two days")],
}
HISTORY = [  # number, policy, customer, day, type, paid, outcome, state here
    ("000-00-002001", "MOT-100201", "Anna Example", "2025-01-20", "Windscreen", 640.0, "paid"),
    ("000-00-002002", "HOM-200302", "Fay Example", "2025-02-11", "Storm", 2100.0, "paid"),
    ("000-00-002003", "HOM-200302", "Fay Example", "2025-10-04", "Water", 1850.0, "paid"),
    ("000-00-002004", "HOM-200302", "Fay Example", "2026-06-19", "Hail", 3900.0, "paid"),
    ("000-00-002005", "MOT-100171", "Harro Specimen", "2026-08-02", "Theft", 0.0, "refused: fraud"),
    ("000-00-002006", "BUS-300401", "Enterprise31 Bakery", "2022-03-15", "Water", 5200.0, "paid"),
    ("000-00-002007", "MOT-100205", "Gita Example", "2026-12-11", "Collision", 0.0, "open"),
]
HANDLERS = [  # name, what they know, may decide up to, region, open claims, away until
    ("Karin Adler", "Motor", 10000, "North", 14, ""), ("Pavel Conti", "Motor", 10000, "South", 22, ""), ("Mira Dahl", "Motor, theft", 25000, "South", 9, "2027-01-15"),
    ("Hugo Ekberg", "Home, storm, water", 15000, "North", 11, ""), ("Rosa Garnier", "Fire, business", 100000, "South", 6, ""), ("Stefan Holm", "Home, storm, water", 15000, "North", 3, "2027-02-01"),
]
PARTNERS = [  # name, country, status, what it does, region, rate for an hour, contract until
    ("Enterprise41 Bodyworks", "DE", "active", "Car body repair", "North", 82.0, "2027-12-31"), ("Enterprise42 Motors", "DE", "active", "Car body repair", "South", 88.0, "2027-12-31"),
    ("Enterprise43 Bodyworks", "DE", "inactive", "Car body repair", "North", 61.0, "2026-06-30"), ("Enterprise44 Roofing", "DE", "active", "Roof repair", "North", 74.0, "2027-06-30"),
    ("Enterprise45 Restoration", "DE", "active", "Fire and water restoration", "South", 95.0, "2028-03-31"), ("Enterprise46 Loss Experts", "DE", "active", "Independent expert for fire and machines", "South", 140.0, "2027-09-30"),
]
EVENTS = [  # day, region, kind, reference, what
    ("2026-12-08", "South", "fire brigade call", "FB-26-7714", "Fire in a bakery, put out after two hours, cause: electrical fault in an oven"),
    ("2026-12-03", "North", "weather warning", "WX-26-1190", "Hail of up to 3 cm and gusts of 84 km/h"),
    ("2026-12-10", "South", "police report", "PO-26-5521", "Collision of two cars, nobody injured"),
]


def _d(day):
    return day.isoformat()


def add(out, today, sfid, sysid):
    """Puts the insurer's records beside the others of each system."""
    ended = {n: bool(until) for n, _, _, _, until, *_ in POLICIES}

    # -- PolicyCenter: what was insured, and with which cover
    policies, coverages = [], []
    for i, (number, product, name, start, until, thing, region, limit, own, *_rest) in enumerate(POLICIES):
        first = dt.date.fromisoformat(start)
        year = first.replace(year=today.year) if first.replace(year=today.year) <= today else first.replace(year=today.year - 1)
        policies.append({"id": "pc:%d" % (501 + i), "policyNumber": number, "product": product, "primaryInsured": name, "status": "canceled" if until else "in_force", "originalEffectiveDate": start,
                         "periodStart": _d(year), "periodEnd": _d(year.replace(year=year.year + 1)), "cancellationDate": until or None, "cancellationReason": "Premium not paid" if until else None,
                         "insuredObject": thing, "region": region})
        for cover, covers, excludes in COVERS[product]:
            coverages.append({"id": "pc:%d" % (901 + len(coverages)), "policyId": "pc:%d" % (501 + i), "coverage": cover, "covers": covers, "excludes": excludes, "limitAmount": float(limit), "deductibleAmount": float(own)})
    out["policycenter"] = {"policies": policies, "coverages": coverages}

    # -- BillingCenter: was the premium paid?
    accounts, invoices = [], []
    for i, (number, product, name, *_rest) in enumerate(POLICIES):
        late, premium = ended[number], {"personal_auto": 186.0, "homeowners": 142.0, "business_owners": 910.0}[product]
        accounts.append({"id": "bc:%d" % (301 + i), "accountNumber": "A%06d" % (70001 + i), "accountName": name, "policyNumber": number, "delinquent": int(late), "paidThroughDate": "2026-08-31" if late else "2026-12-31",
                         "outstandingAmount": premium * 3 if late else 0.0})
        for m in (9, 10, 11, 12):
            started = _rest[0] <= "2026-%02d-28" % m
            if started and not (late and m == 12):
                invoices.append({"id": "bc:%d" % (601 + len(invoices)), "accountId": "bc:%d" % (301 + i), "invoiceNumber": "%08d" % (40001 + len(invoices)), "dueDate": "2026-%02d-01" % m, "amount": premium, "status": "past_due" if late else "paid"})
    out["billingcenter"] = {"accounts": accounts, "invoices": invoices}

    # -- ClaimCenter: the claims so far. A list leaves the closed ones out unless they are asked for.
    kinds = {"Windscreen": "auto", "Theft": "auto", "Collision": "auto"}
    claims = [{"id": "cc:%d" % (201 + i), "claimNumber": n, "policyNumber": p, "insured": who, "lossDate": day, "lossType": kinds.get(what, "property"), "lossCause": what, "description": "%s, reported by telephone" % what,
               "state": "open" if outcome == "open" else "closed", "reportedDate": _d(dt.date.fromisoformat(day) + dt.timedelta(days=2)), "assignedUser": HANDLERS[i % 6][0] if outcome == "open" else None, "totalPaid": paid}
              for i, (n, p, who, day, what, paid, outcome) in enumerate(HISTORY)]
    out["claimcenter"] = {"claims": claims,
                          "reserves": [{"id": "cc:401", "claimId": "cc:207", "costType": "claimcost", "amount": 4200.0, "status": "submitted", "comments": "First estimate", "createdDate": "2026-12-14"}],
                          "notes": [{"id": "cc:501", "claimId": "cc:207", "subject": "First call", "body": "Customer sent photos. Repair is planned.", "createdDate": "2026-12-13"}]}

    # -- Salesforce: how to reach the customer, and the letters they got
    out["salesforce"].update({
        "Policyholder__c": [{"Id": sfid("a06", i + 1), "Name": p[2], "Policy_Number__c": p[0], "Email__c": "%s@mail.example" % p[2].lower().replace(" ", "."), "Phone_Ends_With__c": p[10], "Contact_By__c": ["Email", "Letter", "Email"][i % 3],
                             "Language__c": ["English", "German", "French"][i % 3], "Account_Holder__c": p[2], "IBAN_Ends_With__c": p[9]} for i, p in enumerate(POLICIES)],
        "Customer_Letter__c": [{"Id": sfid("a07", 1), "Name": "LET-0001", "Policy_Number__c": "MOT-100205", "Claim_Number__c": "000-00-002007", "Subject__c": "We have received your claim", "Body__c": "Thank you for your report. We will come back to you within two days.",
                                "Status__c": "Sent", "CreatedDate": "2026-12-13T09:00:00.000+0000"}]})

    # -- SAP: payments to customers, in a service of the insurer's own
    out["sap"]["YY1_ClaimPayment"] = [{"PaymentID": "7000001", "ClaimNumber": "000-00-002004", "Payee": "Fay Example", "IBANEndsWith": "8852", "PaymentAmount": 3900.0, "Currency": "EUR", "Purpose": "Hail damage, June 2026", "PaymentStatus": "paid", "CreatedOn": "2026-07-01"}]

    # -- ServiceNow: files of the investigators
    out["servicenow"]["u_fraud_case"] = [{"sys_id": sysid("f4d4", 1), "number": "FRD0001001", "u_title": "Theft of a car that was sold before", "u_policy": "MOT-100171", "u_claim": "000-00-002005", "u_reason": "The car had been sold a month before. Bank account ends with 8830.",
                                          "u_decision": "refused", "opened_at": "2026-08-10 10:00:00"}]

    # -- Workday: who may decide what, and who is away
    out["workday"]["Claims_Handlers"] = [{"id": "CH-%d" % (101 + i), "worker": n, "skills": s, "authorityLimit": float(a), "region": r, "openClaims": c, "awayUntil": away or None} for i, (n, s, a, r, c, away) in enumerate(HANDLERS)]

    # -- Coupa: repair companies and experts with a contract
    out["coupa"]["repair_partners"] = [{"id": 601 + i, "name": n, "country": c, "status": s, "service": what, "region": r, "hourly_rate": rate, "contract_end": until} for i, (n, c, s, what, r, rate, until) in enumerate(PARTNERS)]

    # -- Snowflake: ten years of claims, and what customers have in common
    out["snowflake"].update({
        "CLAIMS.HISTORY": [{"CLAIM_NUMBER": n, "POLICY_NUMBER": p, "CUSTOMER_NAME": who, "LOSS_DATE": day, "LOSS_TYPE": what, "PAID_EUR": paid, "OUTCOME": outcome} for n, p, who, day, what, paid, outcome in HISTORY],
        "CLAIMS.CONTACT_DETAILS": [{"CUSTOMER_NAME": p[2], "POLICY_NUMBER": p[0], "PHONE_ENDS_WITH": p[10], "IBAN_ENDS_WITH": p[9]} for p in POLICIES]
        + [{"CUSTOMER_NAME": "Harro Specimen", "POLICY_NUMBER": "MOT-100171", "PHONE_ENDS_WITH": "1977", "IBAN_ENDS_WITH": "8830"}]})

    # -- Databricks: the fraud model's score, the weather, and what the police and fire brigade recorded
    weather = []
    for back in range(48):
        day = today - dt.timedelta(days=back)
        for n, region in enumerate(("North", "South", "East", "West")):
            storm = _d(day) == "2026-12-03" and region == "North"
            weather.append({"day": _d(day), "region": region, "max_gust_kmh": 84 if storm else 14 + (back * 7 + n * 11) % 34, "hail_mm": 30 if storm else 0, "rain_mm": round(((back * 5 + n * 3) % 17) * 0.8, 1)})
    out["databricks"].update({
        "claims.fraud_scores": [{"policy_number": p[0], "customer": p[2], "score": p[11], "reasons": p[12], "scored_on": "2026-12-15"} for p in POLICIES],
        "claims.weather_daily": weather,
        "claims.event_records": [{"day": day, "region": region, "kind": kind, "reference": ref, "description": what} for day, region, kind, ref, what in EVENTS]})
