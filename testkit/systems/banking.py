"""What a bank needs for five of its daily decisions, spread over ten systems as it is in a company.

A business account to open, a loan to grant, an alert about money laundering to look into, a payment
that a customer says was fraud, and a customer who cannot pay the instalment. Each case has one right
answer, and what decides it is known to one or two of the systems only: an owner behind an owner, a
register entry, last year's December, a telephone that never signed in before, a limit of a group.

Nothing here is a real person, company, bank, account or payment.
"""

import datetime as dt
import hashlib

ORGANISATION = "743d5b63-8e6f-432e-a8fa-c5d8d2ee5fcb"

# What a company filled in: number, company, country, register number, who asks, business, turnover a month, countries it is paid from, what is missing
APPLICATIONS = [
    ("Enterprise51 Bikes", "NL", "NL-710201", "Anna Example", "Shop for bicycles and repairs", 45000, "NL, BE", ""),
    ("Enterprise52 Trading", "AE", "AE-710202", "Paul Example", "Trade in machine parts", 380000, "AE, TR", ""),
    ("Enterprise54 Exchange", "DE", "DE-710203", "Lena Example", "Currency exchange, mostly in cash", 210000, "DE", ""),
    ("Enterprise55 Foods", "ES", "ES-710204", "Rosa Example", "Import of olive oil", 60000, "ES, IT", "Statement of the owners, identity document of the director"),
    ("Enterprise56 Tools", "DE", "DE-710205", "Jon Example", "Rental of tools", 30000, "DE", ""),
    ("Enterprise57 Print", "BE", "BE-710206", "Sven Example", "Printing of packaging", 52000, "BE, NL", ""),
]
# The company register: company, country, register number, status, founded, directors, owners as the register shows them
REGISTER = [
    ("Enterprise51 Bikes", "NL", "NL-710201", "active", "2019-04-02", "Anna Example", "Anna Example (100%)"),
    ("Enterprise52 Trading", "AE", "AE-710202", "active", "2024-09-11", "Paul Example", "Enterprise53 Holding (80%), Paul Example (20%)"),
    ("Enterprise53 Holding", "CY", "CY-710252", "active", "2024-06-01", "Mara Example", "Ivor Specimen (60%), Mara Example (40%)"),
    ("Enterprise54 Exchange", "DE", "DE-710203", "active", "2017-01-20", "Lena Example", "Lena Example (70%), Tom Muster (30%)"),
    ("Enterprise55 Foods", "ES", "ES-710204", "active", "2021-10-05", "Rosa Example", "Rosa Example (100%)"),
    ("Enterprise56 Tools", "DE", "DE-710205", "in liquidation", "2012-03-15", "Jon Example", "Jon Example (100%)"),
    ("Enterprise57 Print", "BE", "BE-710206", "active", "2015-05-19", "Sven Example", "Sven Example (100%)"),
    ("Enterprise61 Bakery", "NL", "NL-720301", "active", "2014-02-10", "Bert Example", "Bert Example (100%)"),
    ("Enterprise62 Machines", "DE", "DE-720302", "active", "2003-08-25", "Carla Example", "Carla Example (55%), Dora Example (45%)"),
    ("Enterprise63 Fashion", "IT", "IT-720303", "active", "2018-11-30", "Emil Example", "Emil Example (100%)"),
    ("Enterprise64 Build", "DE", "DE-720304", "active", "2010-06-14", "Fred Example", "Enterprise60 Group (100%)"),
    ("Enterprise60 Group", "DE", "DE-720300", "active", "2001-01-09", "Gerd Example", "Gerd Example (100%)"),
    ("Enterprise65 Farm", "NL", "NL-720305", "active", "2009-09-03", "Hanna Example", "Hanna Example (100%)"),
    ("Enterprise75 Garage", "DE", "DE-740503", "active", "2016-07-21", "Nils Example", "Nils Example (100%)"),
]
# Customers of the bank: number, name, company or person, country, contact, language, since, account ends with, balance
CUSTOMERS = [
    ("2001", "Enterprise57 Print", "company", "BE", "Sven Example", "French", "2020-02-11", "2001", 31800.0),
    ("2002", "Enterprise61 Bakery", "company", "NL", "Bert Example", "English", "2016-03-01", "2002", 48250.0),
    ("2003", "Enterprise62 Machines", "company", "DE", "Carla Example", "German", "2011-09-15", "2003", 912400.0),
    ("2004", "Enterprise63 Fashion", "company", "IT", "Emil Example", "English", "2019-01-20", "2004", 7300.0),
    ("2005", "Enterprise64 Build", "company", "DE", "Fred Example", "German", "2012-05-08", "2005", 154000.0),
    ("2006", "Enterprise65 Farm", "company", "NL", "Hanna Example", "English", "2013-11-02", "2006", 66100.0),
    ("2011", "Enterprise71 Kiosk", "company", "DE", "Otto Example", "German", "2023-04-12", "2011", 12900.0),
    ("2012", "Enterprise72 Garden", "company", "NL", "Petra Example", "English", "2015-08-30", "2012", 88300.0),
    ("2013", "Enterprise73 Services", "company", "DE", "Quinn Example", "English", "2026-08-17", "2013", 640.0),
    ("2014", "Enterprise74 Dairy", "company", "NL", "Ruth Example", "English", "2010-01-25", "2014", 201500.0),
    ("2015", "Enterprise75 Garage", "company", "DE", "Nils Example", "German", "2017-10-10", "2015", 19400.0),
    ("3001", "Ida Example", "person", "NL", "Ida Example", "English", "2014-06-03", "3001", 5120.0),
    ("3002", "Karl Example", "person", "DE", "Karl Example", "German", "2009-02-27", "3002", 2340.0),
    ("3003", "Lotte Example", "person", "NL", "Lotte Example", "English", "2018-12-12", "3003", 910.0),
    ("3004", "Max Example", "person", "DE", "Max Example", "German", "2021-07-07", "3004", 4480.0),
    ("3005", "Nora Example", "person", "IE", "Nora Example", "English", "2016-04-18", "3005", 1750.0),
    ("3006", "Oskar Example", "person", "DE", "Oskar Example", "German", "2012-09-09", "3006", 830.0),
    ("3007", "Paula Example", "person", "NL", "Paula Example", "English", "2017-03-23", "3007", 120.0),
]
# Applications for a loan: company, amount, months, what for, security, kind, value the customer gives, value in the books of the valuers, what is missing
LOAN_APPLICATIONS = [
    ("2002", "Enterprise61 Bakery", 180000, 60, "Two new ovens", "The two ovens", "machines", 190000, 171000, ""),
    ("2003", "Enterprise62 Machines", 1200000, 84, "A second production hall", "Mortgage on the hall", "property", 1500000, 1450000, ""),
    ("2004", "Enterprise63 Fashion", 90000, 36, "Stock for the next season", "Stock", "stock", 80000, 38000, ""),
    ("2005", "Enterprise64 Build", 400000, 48, "Two excavators", "The two excavators", "machines", 420000, 400000, ""),
    ("2006", "Enterprise65 Farm", 150000, 60, "A new tractor", "The tractor", "machines", 160000, 150000, "Accounts of 2025"),
]
# Accounts of 2025 and 2024: customer, revenue, operating profit before depreciation, interest and repayments a year, net debt, equity, total assets
ACCOUNTS = [
    ("2002", (1240000, 186000, 42000, 210000, 260000, 610000), (1165000, 171000, 42000, 238000, 221000, 598000)),
    ("2003", (18400000, 2760000, 610000, 5100000, 6900000, 15200000), (17100000, 2480000, 600000, 5600000, 6200000, 14800000)),
    ("2004", (830000, 31000, 24000, 295000, 18000, 410000), (1010000, 74000, 24000, 262000, 52000, 446000)),
    ("2005", (6200000, 806000, 190000, 1900000, 2050000, 5300000), (5900000, 742000, 185000, 2050000, 1870000, 5150000)),
]
# What a customer owes, with its whole group: customer, group, limit of the group, drawn by the group
EXPOSURE = [("2002", "Enterprise61 Bakery", 600000, 95000), ("2003", "Enterprise62 Machines", 8000000, 4100000), ("2004", "Enterprise63 Fashion", 300000, 120000), ("2005", "Enterprise60 Group", 3000000, 2850000), ("2006", "Enterprise65 Farm", 500000, 80000),
            ("2015", "Enterprise75 Garage", 250000, 61000)]
# Alerts of the monitoring: number, customer, rule, what it saw, from, to, state, outcome
ALERTS = [
    ("ALR0002001", "2011", "Cash just below the limit", "Nine cash deposits between 9,000 and 9,900 euros in twelve days", "2026-12-01", "2026-12-12", "open", ""),
    ("ALR0002002", "2012", "Turnover far above the average", "Payments received are four times the average of the months before", "2026-12-01", "2026-12-15", "open", ""),
    ("ALR0002003", "2013", "Money in and out on the same day", "Payments from 24 private persons, sent on abroad on the same day", "2026-12-03", "2026-12-14", "open", ""),
    ("ALR0002004", "2014", "One very large payment", "One payment of 240,000 euros from a company that never paid before", "2026-12-09", "2026-12-09", "open", ""),
    ("ALR0001811", "2012", "Turnover far above the average", "Payments received are four times the average of the months before", "2025-12-01", "2025-12-14", "closed", "Explained: sells Christmas trees every December"),
    ("ALR0001902", "2011", "Cash just below the limit", "Four cash deposits between 9,000 and 9,900 euros in ten days", "2026-06-02", "2026-06-11", "closed", "Not explained. Watch the account"),
]
# A customer says a payment was not theirs, or that they were tricked: customer, what they say, reported, police
PAYMENT_CLAIMS = [
    ("3001", "I did not make this payment. I was asleep and my telephone was with me.", "2026-12-16", "PO-26-6101"),
    ("3002", "My telephone was stolen on the train. The day after, somebody paid with it.", "2026-12-15", "PO-26-6102"),
    ("3003", "Somebody called and said they were from the bank. My money had to go to a safe account.", "2026-12-17", "PO-26-6103"),
    ("3004", "I bought a camera from a private seller. It was never sent.", "2026-12-16", ""),
    ("3005", "I did not make this payment. I do not know who that is.", "2026-12-17", ""),
]
# The payments they are about: customer, amount, to whom, account ends with, country, day, time, words
PAYMENTS = [
    ("3001", 2400.0, "Harro Specimen", "9101", "LT", "2026-12-16", "03:12", "Invoice 4471"),
    ("3002", 900.0, "Enterprise91 Vouchers", "9102", "DE", "2026-12-15", "10:41", "Order 88120"),
    ("3003", 7800.0, "Ilse Specimen", "9103", "ES", "2026-12-17", "11:05", "Safe account"),
    ("3004", 650.0, "Jonas Example", "9104", "DE", "2026-12-05", "19:22", "Camera"),
    ("3005", 1200.0, "Nora Example Savings", "9105", "IE", "2026-12-12", "09:30", "Monthly saving"),
    ("2003", 48200.0, "Enterprise92 Steel", "9106", "DE", "2026-12-11", "14:00", "Invoice 2026-1180"),
]
# How the customer signed in for it: customer, device, known since, country, how it was confirmed, note
SIGN_INS = [
    ("3001", "Android telephone A-771", None, "LT", "new telephone, added at 03:05", "First sign-in from this telephone"),
    ("3002", "Telephone of the customer P-302", "2024-02-01", "DE", "code of the telephone", "Reported stolen one hour later"),
    ("3003", "Telephone of the customer P-303", "2023-05-14", "NL", "face", "The customer was on a call while paying"),
    ("3004", "Laptop of the customer L-304", "2022-01-09", "DE", "code of the application", "Nothing unusual"),
    ("3005", "Telephone of the customer P-305", "2021-11-30", "IE", "face", "Same telephone and place as every month"),
]
# What the bank knows of the accounts that were paid: ends with, name, first seen, reports of fraud, score, payments from this customer before
PAYEES = [("9101", "Harro Specimen", "2026-12-10", 7, 96, 0), ("9102", "Enterprise91 Vouchers", "2024-05-05", 3, 58, 0), ("9103", "Ilse Specimen", "2026-12-14", 11, 98, 0), ("9104", "Jonas Example", "2022-03-08", 0, 12, 0), ("9105", "Nora Example Savings", "2024-01-12", 0, 2, 35)]
# Customers who ask for help with a loan: customer, what happened, income a month, costs a month without the loan, what they wish, needs care
HARDSHIP = [
    ("3006", "My hours were cut in November. I earn less than before.", 2150, 1840, "A lower instalment", ""),
    ("3007", "I lost my work in the summer and I am ill.", 980, 1010, "A break", "Ill, lives alone. Speak on the telephone, not by letter only"),
    ("2015", "A big customer pays late. We ask for a lower instalment.", 14800, 9100, "A lower instalment", ""),
]
# Loans that run: number, customer, amount, what is still owed, interest, instalments, still to pay, instalment, days late, overdue, value of the security
LOANS = [
    ("L-5001", "3006", 18000, 12600.0, 5.9, 60, 40, 347.80, 24, 347.80, 0),
    ("L-5002", "3007", 24000, 19750.0, 6.4, 72, 58, 397.60, 128, 1590.40, 0),
    ("L-5003", "2015", 80000, 61000.0, 5.1, 84, 63, 1108.60, 0, 0.0, 45000),
    ("L-5004", "2002", 150000, 95000.0, 4.4, 72, 44, 2342.70, 0, 0.0, 70000),
    ("L-5005", "2003", 4500000, 4100000.0, 3.9, 120, 108, 45140.00, 0, 0.0, 5200000),
]
DECIDERS = [  # name, what about, up to, away until
    ("Ines Lang", "Business loans", 500000, ""), ("Stefan Moreau", "Business loans", 500000, "2027-01-04"), ("Tove Novak", "Business loans", 5000000, ""),
    ("Mira Olsen", "Payment fraud", 25000, ""), ("Hugo Peeters", "Restructuring", 1000000, ""), ("Greta Quist", "Money laundering", 0, ""), ("Luca Rossi", "Customers with a high risk", 0, ""),
]
PARTNERS = [  # name, what it does, region, rate for an hour, contract until, status
    ("Enterprise81 Valuers", "Valuation of machines", "all", 110.0, "2027-12-31", "active"), ("Enterprise82 Surveyors", "Valuation of property", "all", 135.0, "2028-06-30", "active"),
    ("Enterprise83 Surveyors", "Valuation of property", "all", 98.0, "2026-05-31", "inactive"), ("Enterprise84 Law", "Contracts and securities", "all", 210.0, "2027-09-30", "active"),
    ("Enterprise85 Debt Advice", "Help for people in debt, free for the customer", "all", 0.0, "2027-12-31", "active"),
]
# Who is on a list or in the news, for the screening: name, other spellings, person or company, kinds, source, what
WATCHED = [
    ("Ivor Specimen", ["Ivar Specimen", "I. Specimen"], "person", ["sanction"], "EU list", "Supply of goods with military use"),
    ("Tom Muster", ["Thomas Muster"], "person", ["pep", "pep-class-2"], "Members of parliament", "Member of a regional parliament since 2023"),
    ("Enterprise98 Shipping", ["Enterprise98"], "company", ["sanction"], "UN list", "Breach of an arms embargo"),
    ("Harro Specimen", [], "person", ["adverse-media", "adverse-media-financial-crime"], "Example News", "Charged with fraud in payments, October 2026"),
    ("Quinn Example", [], "person", ["adverse-media", "adverse-media-financial-crime"], "Example News", "Named in an inquiry into accounts that pass money on, November 2026"),
]
NAMES = {c[0]: c[1] for c in CUSTOMERS}


def _d(day):
    return day.isoformat()


def key(kind, n):
    """Mambu's encoded key: 32 characters."""
    return hashlib.md5(("%s %s" % (kind, n)).encode()).hexdigest()


def uid(kind, n):
    h = key(kind, n)
    return "%s-%s-4%s-8%s-%s" % (h[:8], h[8:12], h[13:16], h[17:20], h[20:32])


def account(ends):
    return "XX00TEST%010d" % int(ends)


def add(out, today, sfid, sysid):
    """Puts the bank's records beside the others of each system."""
    country = {c[0]: c[3] for c in CUSTOMERS}

    # -- Mambu: customers, accounts and loans
    companies, persons = [c for c in CUSTOMERS if c[2] == "company"], [c for c in CUSTOMERS if c[2] == "person"]
    kind = {c[0]: "GROUP" if c[2] == "company" else "CLIENT" for c in CUSTOMERS}
    day = lambda s, t="09:00:00": "%sT%s+01:00" % (s, t)
    balances = lambda total: {"balances.availableBalance": total, "balances.blockedBalance": 0.0, "balances.totalBalance": total}
    transactions = []

    def book(customer, amount, when, what, clock="09:00:00", kind_="DEPOSIT"):
        transactions.append({"encodedKey": key("transaction", len(transactions) + 1), "id": str(810001 + len(transactions)), "parentAccountKey": key("deposit", customer), "type": kind_, "amount": amount, "currencyCode": "EUR",
                             "creationDate": day(when, clock), "valueDate": day(when, clock), "notes": what, "transactionDetails.transactionChannelId": "cash" if "Cash" in what else "transfer"})
    out["mambu"] = {
        "groups": [{"encodedKey": key("group", c[0]), "id": c[0], "groupName": c[1], "creationDate": day(c[6]), "lastModifiedDate": day(c[6]), "emailAddress": "office@%s.example" % c[1].split()[0].lower(), "mobilePhone": None, "preferredLanguage": c[5].upper(), "notes": "Contact: %s. Country: %s" % (c[4], c[3])} for c in companies],
        "clients": [{"encodedKey": key("client", c[0]), "id": c[0], "firstName": c[1].split()[0], "lastName": c[1].split()[1], "state": "ACTIVE", "creationDate": day(c[6]), "emailAddress": "%s@mail.example" % c[1].lower().replace(" ", "."), "preferredLanguage": c[5].upper(), "notes": "Country: %s" % c[3]} for c in persons],
        "depositproducts": [{"encodedKey": key("product", "BUS"), "id": "BUSINESS_CURRENT", "name": "Business account", "type": "CURRENT_ACCOUNT", "state": "ACTIVE", "notes": "For companies. 9 euros a month"},
                            {"encodedKey": key("product", "PER"), "id": "PERSONAL_CURRENT", "name": "Personal account", "type": "CURRENT_ACCOUNT", "state": "ACTIVE", "notes": "For persons"}],
        "loanproducts": [{"encodedKey": key("product", "SME"), "id": "BUSINESS_LOAN", "name": "Business loan", "type": "FIXED_TERM_LOAN", "category": "SME_LENDING", "state": "ACTIVE", "notes": "Equal instalments every month"},
                         {"encodedKey": key("product", "CON"), "id": "PERSONAL_LOAN", "name": "Personal loan", "type": "FIXED_TERM_LOAN", "category": "PERSONAL_LENDING", "state": "ACTIVE", "notes": "Equal instalments every month"}],
        "deposits": [dict({"encodedKey": key("deposit", c[0]), "id": account(c[7]), "name": "Business account" if c[2] == "company" else "Personal account", "accountHolderKey": key(kind[c[0]].lower(), c[0]), "accountHolderType": kind[c[0]],
                           "productTypeKey": key("product", "BUS" if c[2] == "company" else "PER"), "accountType": "CURRENT_ACCOUNT", "accountState": "ACTIVE", "currencyCode": "EUR", "creationDate": day(c[6]), "approvedDate": day(c[6]), "notes": None}, **balances(c[8])) for c in CUSTOMERS],
        "loans": [{"encodedKey": key("loan", l[0]), "id": l[0], "loanName": "Business loan" if kind[l[1]] == "GROUP" else "Personal loan", "accountHolderKey": key(kind[l[1]].lower(), l[1]), "accountHolderType": kind[l[1]], "productTypeKey": key("product", "SME" if kind[l[1]] == "GROUP" else "CON"),
                   "loanAmount": float(l[2]), "accountState": "ACTIVE_IN_ARREARS" if l[8] else "ACTIVE", "creationDate": day("2023-02-01"), "daysInArrears": l[8], "daysLate": l[8], "interestSettings.interestRate": l[4],
                   "scheduleSettings.repaymentInstallments": l[5], "scheduleSettings.gracePeriod": 0, "scheduleSettings.repaymentPeriodCount": 1, "scheduleSettings.repaymentPeriodUnit": "MONTHS", "scheduleSettings.periodicPayment": l[7],
                   "balances.principalBalance": l[3], "balances.principalDue": l[9], "notes": "%d instalments still to pay. Value of the security: %d euros" % (l[6], l[10])} for l in LOANS]}
    for i in range(9):
        book("2011", 9000.0 + (i * 370) % 901, "2026-12-%02d" % (1 + i + i // 3), "Cash deposit at the counter")
    book("2014", 240000.0, "2026-12-09", "Enterprise93 Farms: 60 dairy cows, contract 2026-88")
    for customer, amount, to, _, _, when, clock, words in PAYMENTS:
        book(customer, -amount, when, "%s: %s" % (to, words), clock + ":00", "WITHDRAWAL")
    out["mambu"]["deposit_transactions"] = transactions

    # -- Form3: payments to other banks
    def pay(n, customer, amount, to, ends, where, when, clock, words):
        return {"id": uid("payment", n), "organisation_id": ORGANISATION, "version": 0, "created_on": "%sT%s:00.000Z" % (when, clock), "attributes.amount": "%.2f" % amount, "attributes.currency": "EUR", "attributes.reference": words, "attributes.end_to_end_reference": "E2E-%06d" % (440 + n),
                "attributes.payment_scheme": "SEPAINSTANT", "attributes.payment_type": "Credit", "attributes.processing_date": when, "attributes.debtor_party.account_name": NAMES[customer], "attributes.debtor_party.account_number": account(customer),
                "attributes.beneficiary_party.account_name": to, "attributes.beneficiary_party.account_number": account(ends), "attributes.beneficiary_party.country": where, "status": "delivery_confirmed"}
    out["form3"] = {
        "payments": [pay(i + 1, *p) for i, p in enumerate(PAYMENTS)],
        "recalls": [{"id": uid("recall", 1), "payment_id": uid("payment", 6), "organisation_id": ORGANISATION, "version": 0, "created_on": "2026-12-11T16:20:00.000Z", "attributes.reason_code": "DUPL", "attributes.reason": "Paid twice", "attributes.status": "confirmed"}],
        "recall_submissions": [{"id": uid("submission", 1), "recall_id": uid("recall", 1), "organisation_id": ORGANISATION, "version": 0, "created_on": "2026-12-11T16:21:00.000Z", "attributes.status": "delivery_confirmed"}]}

    # -- ComplyAdvantage: who is on a list or in the news, and what was searched
    out["complyadvantage"] = {
        "entities": [{"id": key("entity", n)[:18].upper(), "name": n, "aka": "; ".join(aka), "entity_type": what, "types": ", ".join(types), "source": source, "reason": why, "listed_on": _d(today - dt.timedelta(days=90 + i * 211))} for i, (n, aka, what, types, source, why) in enumerate(WATCHED)],
        "searches": [{"id": 900000001, "ref": "1791123456-aBcD1234", "client_ref": "2013", "search_term": "Enterprise73 Services", "entity_type": "company", "types": "sanction, warning, pep, adverse-media", "fuzziness": 0.5, "match_status": "no_match", "risk_level": "low", "total_hits": 0,
                      "created_at": "2026-08-17 10:12:00", "updated_at": "2026-08-17 10:12:00"}]}

    # -- Salesforce: what customers ask for, and what goes to them
    say = lambda c: "%s@mail.example" % NAMES[c].lower().replace(" ", ".")
    sf = lambda prefix, name, rows: [dict({"Id": sfid(prefix, i + 1), "Name": "%s-%04d" % (name, i + 1)}, **r) for i, r in enumerate(rows)]
    out["salesforce"].update({
        "Account_Application__c": sf("a10", "APP", [{"Company_Name__c": n, "Country__c": c, "Register_Number__c": number, "Applicant__c": who, "Email__c": "office@%s.example" % n.split()[0].lower(), "Business__c": what, "Turnover_Month__c": float(t), "Payment_Countries__c": where, "Missing_Documents__c": missing or None,
                                                     "Status__c": "Submitted", "Submitted_On__c": _d(today - dt.timedelta(days=6 - i))} for i, (n, c, number, who, what, t, where, missing) in enumerate(APPLICATIONS)]),
        "Loan_Application__c": sf("a11", "LAP", [{"Customer_Number__c": c, "Company_Name__c": n, "Country__c": country[c], "Amount__c": float(a), "Months__c": m, "Purpose__c": what, "Security__c": s, "Security_Kind__c": k, "Security_Value__c": float(v), "Missing_Documents__c": missing or None,
                                                  "Status__c": "Submitted", "Submitted_On__c": _d(today - dt.timedelta(days=8 - i))} for i, (c, n, a, m, what, s, k, v, _, missing) in enumerate(LOAN_APPLICATIONS)]),
        "Payment_Claim__c": sf("a12", "PCL", [{"Customer_Number__c": c, "Customer_Name__c": NAMES[c], "Payment_ID__c": uid("payment", i + 1), "What_Happened__c": what, "Reported_On__c": when, "Police_Reference__c": police or None, "Status__c": "New"} for i, (c, what, when, police) in enumerate(PAYMENT_CLAIMS)]),
        "Hardship_Request__c": sf("a13", "HRD", [{"Customer_Number__c": c, "Customer_Name__c": NAMES[c], "Loan_ID__c": next(l[0] for l in LOANS if l[1] == c), "What_Happened__c": what, "Income_Month__c": float(i), "Costs_Month__c": float(k), "Wish__c": wish, "Care__c": care or None, "Status__c": "New",
                                                  "Received_On__c": _d(today - dt.timedelta(days=n + 1))} for n, (c, what, i, k, wish, care) in enumerate(HARDSHIP)]),
        "Bank_Customer__c": sf("a14", "CUS", [{"Customer_Number__c": c[0], "Customer_Name__c": c[1], "Kind__c": c[2], "Country__c": c[3], "Contact__c": c[4], "Email__c": say(c[0]), "Language__c": c[5], "Customer_Since__c": c[6],
                                               "Business__c": {"2011": "Kiosk with tobacco and newspapers, about 14,000 euros of cash a month", "2012": "Garden shop, sells Christmas trees in December", "2013": "Services for companies, no staff", "2014": "Dairy farm. In November it told us that it sells part of its herd"}.get(c[0], "Company" if c[2] == "company" else "Private customer"),
                                               "Risk__c": "high" if c[0] == "2013" else "medium" if c[0] == "2011" else "low"} for c in CUSTOMERS]),
        "Bank_Letter__c": sf("a15", "BLT", [{"Customer_Number__c": "2012", "Reference__c": "2025-12", "Recipient__c": "Enterprise72 Garden", "Subject__c": "Your account", "Body__c": "Thank you for the information about your sales in December.", "Status__c": "Sent", "CreatedDate": "2025-12-19T09:00:00.000+0000"}]),
        "Loan_Contract__c": sf("a16", "LCT", [{"Reference__c": "L-5004", "Company_Name__c": "Enterprise61 Bakery", "Amount__c": 150000.0, "Months__c": 72, "Interest__c": 4.4, "Security__c": "Shop fittings", "Text__c": "Signed contract, kept in the archive.", "Status__c": "Signed", "CreatedDate": "2023-01-20T09:00:00.000+0000"}]),
        "Credit_Paper__c": sf("a17", "CRP", [{"Reference__c": "L-5004", "Company_Name__c": "Enterprise61 Bakery", "Amount__c": 150000.0, "Grade__c": "B", "Recommendation__c": "grant", "Text__c": "Covered by profit, good record.", "CreatedDate": "2023-01-12T09:00:00.000+0000"}])})
    out["salesforce"]["Register_Extract__c"] = sf("a18", "EXT", [{"Company_Name__c": n, "Country__c": c, "Register_Number__c": number, "Status__c": status, "Founded_On__c": founded, "Directors__c": directors, "Owners__c": owners, "Extract_Date__c": _d(today - dt.timedelta(days=2))}
                                                                 for n, c, number, status, founded, directors, owners in REGISTER])

    # -- SAP: what the bank books for its own account, in a service of its own. A new one is parked: a person posts it
    out["sap"]["YY1_BankPosting"] = [{"PostingID": "8000001", "PostingType": "refund", "Reference": "PCL-0000", "CustomerNumber": "3004", "PostingAmount": 120.0, "Currency": "EUR", "PostingText": "Card payment that the customer did not make", "PostingStatus": "posted", "CreatedOn": "2026-09-03"}]

    # -- ServiceNow: alerts, reports of a suspicion, files of the lawyers
    out["servicenow"].update({
        "u_transaction_alert": [{"sys_id": sysid("a5e5", i + 1), "number": n, "u_customer": c, "u_customer_name": NAMES[c], "u_rule": rule, "u_what": what, "u_from": a, "u_to": b, "u_state": state, "u_outcome": outcome or None, "opened_at": b + " 23:10:00"} for i, (n, c, rule, what, a, b, state, outcome) in enumerate(ALERTS)],
        "u_suspicion_report": [{"sys_id": sysid("a6f6", 1), "number": "SUS0001001", "u_alert": "ALR0001700", "u_customer": "2099", "u_facts": "Account closed. Kept for the record.", "u_state": "sent", "opened_at": "2026-03-02 09:00:00"}],
        "u_legal_file": [{"sys_id": sysid("a7a7", 1), "number": "LGL0001001", "u_title": "Security for a loan that ended", "u_reference": "L-4001", "u_content": "Mortgage released.", "opened_at": "2026-05-11 09:00:00"}]})

    # -- Workday: who may decide about what, and who is away
    out["workday"]["Authority_Limits"] = [{"id": "AL-%d" % (201 + i), "worker": n, "subject": s, "upTo": float(a), "awayUntil": away or None} for i, (n, s, a, away) in enumerate(DECIDERS)]

    # -- Coupa: valuers, lawyers and advisers with a contract
    out["coupa"]["service_partners"] = [{"id": 701 + i, "name": n, "service": s, "region": r, "hourly_rate": rate, "contract_end": until, "status": st} for i, (n, s, r, rate, until, st) in enumerate(PARTNERS)]

    # -- Snowflake: who owns whom, accounts of companies, what a group owes, and values of securities
    share = lambda text: [(p[:p.rindex(" (")], int(p[p.rindex("(") + 1:-2])) for p in text.split(", ")]
    known = {r[0] for r in REGISTER}
    out["snowflake"].update({
        "BANK.OWNERSHIP": [{"COMPANY": r[0], "OWNER": who, "OWNER_KIND": "company" if who in known else "person", "SHARE_PCT": pct} for r in REGISTER for who, pct in share(r[6])],
        "BANK.COMPANY_ACCOUNTS": [{"CUSTOMER_NUMBER": c, "COMPANY": NAMES[c], "YEAR": y, "REVENUE_EUR": float(v[0]), "EBITDA_EUR": float(v[1]), "DEBT_SERVICE_EUR": float(v[2]), "NET_DEBT_EUR": float(v[3]), "EQUITY_EUR": float(v[4]), "TOTAL_ASSETS_EUR": float(v[5])} for c, *years in ACCOUNTS for y, v in zip((2025, 2024), years)],
        "BANK.EXPOSURE": [{"CUSTOMER_NUMBER": c, "GROUP_NAME": g, "GROUP_LIMIT_EUR": float(a), "DRAWN_EUR": float(b)} for c, g, a, b in EXPOSURE],
        "BANK.SECURITY_VALUES": [{"CUSTOMER_NUMBER": a[0], "SECURITY": a[5], "KIND": a[6], "MARKET_VALUE_EUR": float(a[8]), "VALUED_ON": "2026-12-09"} for a in LOAN_APPLICATIONS]})

    # -- Databricks: what moved on each account, how people signed in, and what is known of the accounts they paid
    months = []
    for c in CUSTOMERS:
        if c[2] != "company":
            continue
        base = {"2011": 14000, "2012": 41000, "2013": 1500, "2014": 38000}.get(c[0], 60000 + int(c[0]) % 7 * 9000)
        for back in range(24):
            m = today.month - 1 - back
            name = "%d-%02d" % (today.year + m // 12, m % 12 + 1)
            if name < c[6][:7]:
                continue
            total, cash, below, same, private, risky = base * (0.92 + (back * 5 + int(c[0])) % 17 / 100.0), 0.0, 0, 0.0, 0, 0.0
            if c[0] == "2011":
                cash, below = total * 0.9, 0
                if name == "2026-12":
                    total, cash, below = 88400.0, 85200.0, 9
                elif name == "2026-06":
                    total, cash, below = 51300.0, 48800.0, 4
            elif c[0] == "2012" and name.endswith("-12"):
                total = 168000.0 if name == "2026-12" else 161000.0
            elif c[0] == "2013" and name == "2026-12":
                total, same, private, risky = 96400.0, 98.0, 24, 94500.0
            elif c[0] == "2014" and name == "2026-12":
                total = 262000.0
            months.append({"customer_number": c[0], "month": name, "received_eur": round(total, 2), "cash_in_eur": round(cash, 2), "cash_just_below_10000": below, "sent_on_same_day_pct": same, "private_senders": private, "sent_to_high_risk_countries_eur": risky,
                           "largest_payment_eur": 240000.0 if c[0] == "2014" and name == "2026-12" else round(total * 0.18, 2)})
    out["databricks"].update({
        "bank.account_months": months,
        "bank.sign_ins": [{"customer_number": c, "payment_id": uid("payment", i + 1), "at": "%s %s" % (PAYMENTS[i][5], PAYMENTS[i][6]), "device": device, "device_known_since": since, "country": where, "confirmed_by": how, "note": note} for i, (c, device, since, where, how, note) in enumerate(SIGN_INS)],
        "bank.payees": [{"account_number": account(e), "name": n, "first_seen": f, "fraud_reports": r, "score": s, "paid_before_by_this_customer": b} for e, n, f, r, s, b in PAYEES]})
