"""The sixteen systems: what each one is called, where it answers and what it holds.

`token` is where an application's server signs in with its client id and secret, and where a page
trades a person's sign-in code for a token; `authorize` is the system's own sign-in page for a person.
Both are None where the vendor takes an API key with every call instead.

An object is a kind of record. `scope` is what an account is granted, as Object.Read or
Object.Write, and `tool` is the word an agent's tools use for it. `write` says whether the
system takes changes to it; payroll, stock and the warehouses do not.
"""


def _o(tool, key, scope, about, write=False, required=(), also=(), shown=None):
    return {"tool": tool, "key": key, "scope": scope, "about": about, "write": write, "required": list(required), "also": list(also), "shown": shown}


SYSTEMS = {
    "salesforce": {
        "name": "Salesforce", "kind": "CRM", "api": "REST API v66.0 and SOQL", "base": "", "token": "/services/oauth2/token", "authorize": "/services/oauth2/authorize", "signin": ["oauth"],
        "try": "/services/data/v66.0/query?q=SELECT Name, Amount FROM Opportunity LIMIT 5",
        "objects": {
            "Account": _o("account", "Id", "Account", "Customer companies", True, ["Name"], ["Customer"]),
            "Contact": _o("contact", "Id", "Contact", "People at customers", True, ["LastName"]),
            "Opportunity": _o("opportunity", "Id", "Opportunity", "Deals in the pipeline, open and closed", True, ["Name", "StageName", "CloseDate"], ["Pipeline"]),
            "Case": _o("case", "Id", "Case", "Support cases", True),
            "Lead": _o("lead", "Id", "Lead", "Leads", True, ["Company"]),
            "User": _o("user", "Id", "User", "Salesforce users"),
            # Custom objects of the company's own: how it takes on a supplier.
            "Supplier_Registration__c": _o("supplier_registration", "Id", "SupplierRegistration", "What companies that want to become a supplier filled in, and what is missing", True, ["Supplier_Name__c"]),
            "Supplier_Certificate__c": _o("supplier_certificate", "Id", "SupplierCertificate", "Certificates and insurance papers these companies handed in, and until when they are valid"),
            "Company_Report__c": _o("company_report", "Id", "CompanyReport", "Extracts from the company register: status, directors and owners"),
            "Bank_Check__c": _o("bank_check", "Id", "BankCheck", "What the bank said about the account a company gave: who holds it, where, and since when"),
            "Credit_Report__c": _o("credit_report", "Id", "CreditReport", "Reports of a credit agency: score from 0 to 100, limit and late payments"),
            # And how its insurer talks to customers.
            "Policyholder__c": _o("policyholder", "Id", "Policyholder", "Customers of the insurer, how they want to be reached, and the end of their account number"),
            "Customer_Letter__c": _o("customer_letter", "Id", "CustomerLetter", "Letters to customers of the insurer. A new one is a draft", True, ["Policy_Number__c", "Subject__c", "Body__c"], shown="Name"),
            # And what customers ask of its bank, and get from it.
            "Bank_Customer__c": _o("bank_customer", "Id", "BankCustomer", "Customers of the bank: contact, language, what they do and how they are rated", shown="Name"),
            "Register_Extract__c": _o("register_extract", "Id", "RegisterExtract", "Extracts from the company register that the bank keeps: status, directors and owners", shown="Name"),
            "Account_Application__c": _o("account_application", "Id", "AccountApplication", "Companies that want a business account: what they filled in, and what is missing", True, ["Company_Name__c"], shown="Name"),
            "Loan_Application__c": _o("loan_application", "Id", "LoanApplication", "Customers that want a business loan: amount, purpose and security", True, ["Customer_Number__c", "Amount__c"], shown="Name"),
            "Payment_Claim__c": _o("payment_claim", "Id", "PaymentClaim", "Payments that a customer says were fraud", True, ["Customer_Number__c", "Payment_ID__c"], shown="Name"),
            "Hardship_Request__c": _o("hardship_request", "Id", "HardshipRequest", "Customers who cannot pay an instalment, and what they told the bank", True, ["Customer_Number__c", "Loan_ID__c"], shown="Name"),
            "Bank_Letter__c": _o("bank_letter", "Id", "BankLetter", "Letters of the bank. A new one is a draft", True, ["Reference__c", "Recipient__c", "Subject__c", "Body__c"], shown="Name"),
            "Loan_Contract__c": _o("loan_contract", "Id", "LoanContract", "Loan contracts. A new one is a draft", True, ["Reference__c", "Company_Name__c", "Amount__c", "Text__c"], shown="Name"),
            "Credit_Paper__c": _o("credit_paper", "Id", "CreditPaper", "Papers on which the bank decides about a loan", True, ["Reference__c", "Text__c"], shown="Name")}},
    "sap": {
        "name": "SAP S/4HANA", "kind": "ERP", "api": "OData v2 services", "base": "/sap/opu/odata/sap", "token": "/oauth/token", "authorize": "/oauth/authorize", "signin": ["oauth", "basic", "apikey"],
        "try": "/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder?$top=5&$format=json",
        "services": {"API_BUSINESS_PARTNER": ["A_BusinessPartner"], "API_SALES_ORDER_SRV": ["A_SalesOrder", "A_SalesOrderItem"],
                     "API_PURCHASEORDER_PROCESS_SRV": ["A_PurchaseOrder", "A_PurchaseOrderItem"], "API_MATERIAL_DOCUMENT_SRV": ["A_MaterialDocumentItem"],
                     "API_SUPPLIERINVOICE_PROCESS_SRV": ["A_SupplierInvoice"], "API_PRODUCT_SRV": ["A_Product"],
                     "YY1_PURCHASINGBUDGET_CDS": ["YY1_PurchasingBudget"], "YY1_CLAIMPAYMENT_CDS": ["YY1_ClaimPayment"], "YY1_BANKPOSTING_CDS": ["YY1_BankPosting"]},
        "objects": {
            "A_BusinessPartner": _o("business_partner", "BusinessPartner", "BusinessPartner", "Customers and suppliers. Role FLVN01 is a supplier, FLCU01 a customer", True, ["BusinessPartnerCategory", "BusinessPartnerName"], ["Customer", "Supplier"]),
            "A_SalesOrder": _o("sales_order", "SalesOrder", "SalesOrder", "Sales orders since July 2026. Status A not started, B in process, C completed", True, ["SoldToParty", "TotalNetAmount"]),
            "A_SalesOrderItem": _o("sales_order_item", "SalesOrderItemID", "SalesOrder", "Lines of the sales orders"),
            "A_PurchaseOrder": _o("purchase_order", "PurchaseOrder", "PurchaseOrder", "Purchase orders. Processing status 03 in release, 05 released", True, ["Supplier", "NetAmount"]),
            "A_PurchaseOrderItem": _o("purchase_order_item", "PurchaseOrderItemID", "PurchaseOrder", "Lines of the purchase orders, and the day each was due"),
            "A_MaterialDocumentItem": _o("goods_receipt", "MaterialDocument", "GoodsReceipt", "What arrived for a purchase order, how much and when", also=["MaterialDocument"]),
            "A_SupplierInvoice": _o("supplier_invoice", "SupplierInvoice", "Invoice", "Supplier invoices. Blocking reason R means the amount is over the purchase order", True,
                                    ["InvoicingParty", "InvoiceGrossAmount"], ["SupplierInvoice"]),
            "A_Product": _o("product", "Product", "Product", "Materials, prices and stock", also=["Material", "Inventory"]),
            "YY1_PurchasingBudget": _o("purchasing_budget", "BudgetID", "Budget", "Purchasing budget of each department and year: a custom service of the company's own"),
            "YY1_ClaimPayment": _o("claim_payment", "PaymentID", "ClaimPayment", "Payments of the insurer to its customers, a custom service as well. A new one is open", True, ["ClaimNumber", "Payee", "PaymentAmount"]),
            "YY1_BankPosting": _o("bank_posting", "PostingID", "BankPosting", "What the bank books for its own account: refunds and money set aside for loans. A new one is parked", True, ["PostingType", "Reference", "PostingAmount"])}},
    "servicenow": {
        "name": "ServiceNow", "kind": "IT service management", "api": "Table API", "base": "/api/now", "token": "/oauth_token.do", "authorize": "/oauth_auth.do", "signin": ["oauth", "basic", "apikey"],
        "try": "/api/now/table/incident?sysparm_query=active=true^priority=1&sysparm_limit=5",
        "objects": {
            "incident": _o("incident", "sys_id", "Incident", "Incidents. State 1 new, 2 in progress, 3 on hold, 6 resolved, 7 closed; priority 1 is critical", True, ["short_description"], shown="number"),
            "change_request": _o("change_request", "sys_id", "Change", "Change requests. State -5 new, -3 authorize, -1 implement, 3 closed", True, ["short_description"], ["ChangeRequest"], "number"),
            "sc_req_item": _o("requested_item", "sys_id", "Request", "Requested items from the service catalogue", True, shown="number"),
            "cmdb_ci": _o("service", "sys_id", "Cmdb", "Services in the configuration database", also=["Asset", "Service"], shown="name"),
            "sys_user": _o("user", "sys_id", "User", "ServiceNow users", shown="user_name"),
            # Tables of the company's own, which ServiceNow starts with u_.
            "u_sanctions_entry": _o("sanctions_entry", "sys_id", "Sanctions", "Names on sanctions lists, as they were last loaded. All made up"),
            "u_outside_interest": _o("outside_interest", "sys_id", "OutsideInterest", "Interests in other companies that staff declared"),
            "u_audit_file": _o("audit_file", "sys_id", "AuditFile", "Files kept of decisions", True, ["u_title", "u_content"], shown="number"),
            "u_fraud_case": _o("fraud_case", "sys_id", "FraudCase", "Files of the insurer's investigators", True, ["u_title", "u_reason"], shown="number"),
            "u_transaction_alert": _o("transaction_alert", "sys_id", "TransactionAlert", "Alerts of the bank's monitoring of payments, open and closed", True, ["u_customer", "u_what"], shown="number"),
            "u_suspicion_report": _o("suspicion_report", "sys_id", "SuspicionReport", "Reports of a suspicion of money laundering. A new one is a draft", True, ["u_alert", "u_facts"], shown="number"),
            "u_legal_file": _o("legal_file", "sys_id", "LegalFile", "Files of the bank's lawyers", True, ["u_title", "u_content"], shown="number")}},
    "workday": {
        "name": "Workday", "kind": "HR", "api": "REST services and report as a service", "base": "/ccx", "token": "/ccx/oauth2/company0/token", "authorize": "/ccx/oauth2/company0/authorize", "signin": ["oauth", "basic"],
        "try": "/ccx/api/staffing/v7/company0/workers?limit=5",
        "objects": {
            "workers": _o("worker", "id", "Worker", "Employees and where they work", also=["Employee", "Staffing"]),
            "timeOffEntries": _o("time_off_entry", "id", "Absence", "Time off, submitted and approved", True, ["employeeID", "startDate", "days"], ["TimeOff"]),
            "Payroll_Results": _o("payroll_result", "id", "Payroll", "Payroll results per employee and month"),
            "jobRequisitions": _o("job_requisition", "id", "Recruiting", "Open and filled positions", also=["JobRequisition"]),
            "Claims_Handlers": _o("claims_handler", "id", "ClaimsHandler", "Who settles claims at the insurer: what they know, up to which amount they decide, and until when they are away"),
            "Authority_Limits": _o("authority_limit", "id", "AuthorityLimit", "Who decides about what at the bank, up to which amount, and until when they are away")}},
    "coupa": {
        "name": "Coupa", "kind": "Procurement", "api": "Core REST API", "base": "/api", "token": "/oauth2/token", "authorize": "/oauth2/authorize", "signin": ["oauth"],
        "try": "/api/requisitions?status=pending_approval&limit=5",
        "objects": {
            "suppliers": _o("supplier", "id", "Supplier", "Suppliers", True, ["name"]),
            "requisitions": _o("requisition", "id", "Requisition", "Purchase requisitions", True, ["description", "total"]),
            "purchase_orders": _o("purchase_order", "id", "PurchaseOrder", "Purchase orders"),
            "invoices": _o("invoice", "id", "Invoice", "Supplier invoices and their approval", True, ["supplier", "total"]),
            "repair_partners": _o("repair_partner", "id", "RepairPartner", "Repair companies and experts the insurer has a contract with: a custom object"),
            "service_partners": _o("service_partner", "id", "ServicePartner", "Valuers, lawyers and debt advisers with a contract with the bank: another custom object")}},
    "netsuite": {
        "name": "Oracle NetSuite", "kind": "ERP", "api": "REST record service and SuiteQL", "base": "/services/rest", "token": "/services/rest/auth/oauth2/v1/token", "authorize": "/services/rest/auth/oauth2/v1/authorize", "signin": ["oauth"],
        "try": "/services/rest/record/v1/invoice?limit=5", "sql": "SuiteQL",
        "objects": {
            "customer": _o("customer", "id", "Customer", "Customers of the services subsidiary", True, ["companyname"]),
            "invoice": _o("invoice", "id", "Invoice", "Customer invoices of the services subsidiary", True, ["entity", "total"]),
            "vendorbill": _o("vendor_bill", "id", "VendorBill", "Bills from vendors", True, ["vendorname", "total"], ["Bill"]),
            "item": _o("item", "id", "Item", "Services sold and their price")}},
    "businesscentral": {
        "name": "Dynamics 365 Business Central", "kind": "ERP", "api": "API v2.0, OData v4", "base": "/v2.0/production/api/v2.0", "token": "/company0/oauth2/v2.0/token", "authorize": "/company0/oauth2/v2.0/authorize", "signin": ["oauth"],
        "try": "/v2.0/production/api/v2.0/companies(00000001-0000-4000-8000-00000000a001)/salesInvoices?$top=5",
        "company": "00000001-0000-4000-8000-00000000a001",
        "objects": {
            "customers": _o("customer", "id", "Customer", "Customers of the retail company", True, ["displayName"]),
            "items": _o("item", "id", "Item", "Items, prices and stock", also=["Inventory"]),
            "salesInvoices": _o("sales_invoice", "id", "SalesInvoice", "Sales invoices of the retail company", True, ["customerName"], ["Invoice"]),
            "purchaseInvoices": _o("purchase_invoice", "id", "PurchaseInvoice", "Purchase invoices of the retail company")}},
    "databricks": {
        "name": "Databricks", "kind": "Data platform", "api": "SQL Statement Execution and Unity Catalog", "base": "/api", "token": "/oidc/v1/token", "authorize": "/oidc/v1/authorize", "signin": ["oauth", "token"],
        "try": "/api/2.1/unity-catalog/tables?catalog_name=main&schema_name=sales", "sql": "Databricks SQL", "catalog": "main", "warehouse": "a1b2c3d4e5f60718",
        "objects": {
            "sales.orders": _o("", "order_id", "Sales", "Every sales order since January 2025"),
            "sales.order_lines": _o("", "order_id", "Sales", "Lines of the sales orders"),
            "sales.customers": _o("", "customer_id", "Sales", "Customers, their industry and segment"),
            "sales.products": _o("", "product_id", "Sales", "Products and list prices"),
            "bank.account_months": _o("", "customer_number", "Bank", "What moved on each business account in a month: received, cash, sent on the same day, sent to countries with a high risk"),
            "bank.sign_ins": _o("", "payment_id", "Bank", "How a customer signed in for a payment: device, since when it is known, country and confirmation"),
            "bank.payees": _o("", "account_number", "Bank", "What is known of accounts that customers paid: first seen, reports of fraud and a score from 0 to 100"),
            "claims.fraud_scores": _o("", "policy_number", "Claims", "What the insurer's fraud model says of each policy, from 0 to 100"),
            "claims.weather_daily": _o("", "day", "Claims", "Wind, hail and rain per region and day"),
            "claims.event_records": _o("", "reference", "Claims", "What the police, the fire brigade and the weather service recorded"),
            "operations.machine_daily": _o("", "machine_id", "Operations", "Uptime, output and faults per machine and day")}},
    "snowflake": {
        "name": "Snowflake", "kind": "Data platform", "api": "SQL API", "base": "/api/v2", "token": "/oauth/token-request", "authorize": "/oauth/authorize", "signin": ["oauth", "token"],
        "try": "/api/v2/databases/ANALYTICS/schemas", "sql": "Snowflake SQL", "catalog": "ANALYTICS", "warehouse": "REPORTING_WH",
        "objects": {
            "FINANCE.BUDGET": _o("", "MONTH", "Finance", "Budget and actual cost per department and month of 2026", also=["Budget"]),
            "FINANCE.GL_BALANCES": _o("", "ACCOUNT", "Finance", "General ledger balances per month"),
            "CUSTOMER.HEALTH": _o("", "CUSTOMER_ID", "Customer", "Health score and churn risk per customer"),
            "CLAIMS.HISTORY": _o("", "CLAIM_NUMBER", "Claims", "Every claim at the insurer, what was paid and how it ended"),
            "CLAIMS.CONTACT_DETAILS": _o("", "POLICY_NUMBER", "Claims", "The end of each customer's telephone and account number, to find what customers share"),
            "BANK.OWNERSHIP": _o("", "COMPANY", "Bank", "Who owns a company, with the share of each owner. An owner can be a company again"),
            "BANK.COMPANY_ACCOUNTS": _o("", "CUSTOMER_NUMBER", "Bank", "Yearly accounts of companies that are customers of the bank"),
            "BANK.EXPOSURE": _o("", "CUSTOMER_NUMBER", "Bank", "What a customer's whole group owes the bank, and up to which limit"),
            "BANK.SECURITY_VALUES": _o("", "CUSTOMER_NUMBER", "Bank", "What the security for a loan is worth, as the valuers put it"),
            "PEOPLE.HEADCOUNT": _o("", "MONTH", "People", "Headcount per department and month")}},
    "bigquery": {
        "name": "Google BigQuery", "kind": "Data platform", "api": "REST API v2", "base": "/bigquery/v2", "token": "/token", "authorize": "/o/oauth2/v2/auth", "signin": ["oauth"],
        "try": "/bigquery/v2/projects/company0-analytics/datasets", "sql": "GoogleSQL", "catalog": "company0-analytics",
        "objects": {
            "web.sessions_daily": _o("", "day", "Web", "Website sessions per channel and day"),
            "marketing.campaigns": _o("", "campaign_id", "Marketing", "Campaigns, what they cost and the leads they brought"),
            "marketing.conversions": _o("", "day", "Marketing", "Conversions per campaign and day")}},
    "claimcenter": {
        "name": "Guidewire ClaimCenter", "kind": "Insurance claims", "api": "Cloud API, REST", "base": "/rest/claim/v1", "token": "/oauth2/default/v1/token", "authorize": "/oauth2/default/v1/authorize", "signin": ["oauth"],
        "try": "/rest/claim/v1/claims?filter=policyNumber:eq:MOT-100205&pageSize=5",
        "objects": {
            "claims": _o("claim", "id", "Claim", "Claims. A new one is a draft until it is submitted; a list leaves closed ones out unless its filter names the state", True, ["policyNumber", "lossDate"], shown="claimNumber"),
            "reserves": _o("reserve", "id", "Reserve", "Money set aside for a claim", True, ["claimId", "amount"]),
            "notes": _o("note", "id", "Note", "Notes on a claim", True, ["claimId", "body"])}},
    "policycenter": {
        "name": "Guidewire PolicyCenter", "kind": "Insurance policies", "api": "Cloud API, REST", "base": "/rest/policy/v1", "token": "/oauth2/default/v1/token", "authorize": "/oauth2/default/v1/authorize", "signin": ["oauth"],
        "try": "/rest/policy/v1/policies?filter=status:eq:canceled",
        "objects": {
            "policies": _o("policy", "id", "Policy", "Policies: who and what is insured, since when, and whether the policy is in force", shown="policyNumber"),
            "coverages": _o("coverage", "id", "Policy", "What each policy covers and leaves out, up to which amount, and what the customer pays", also=["Coverage"])}},
    "billingcenter": {
        "name": "Guidewire BillingCenter", "kind": "Insurance billing", "api": "Cloud API, REST", "base": "/rest/billing/v1", "token": "/oauth2/default/v1/token", "authorize": "/oauth2/default/v1/authorize", "signin": ["oauth"],
        "try": "/rest/billing/v1/accounts?filter=delinquent:eq:true",
        "objects": {
            "accounts": _o("account", "id", "Account", "Accounts of policyholders, and until when their premium is paid", shown="accountNumber"),
            "invoices": _o("invoice", "id", "Invoice", "Premium invoices of these accounts, paid or past due", shown="invoiceNumber")}},
    "mambu": {
        "name": "Mambu", "kind": "Core banking", "api": "API v2", "base": "/api", "token": None, "authorize": None, "signin": ["apikey", "basic"], "key": "apiKey",
        "try": "/api/loans?accountState=ACTIVE_IN_ARREARS&limit=5",
        "objects": {
            "groups": _o("group", "id", "Group", "Companies that are customers", True, ["groupName"], ["Company"]),
            "clients": _o("client", "id", "Client", "Persons who are customers", also=["Person"]),
            "deposits": _o("deposit_account", "id", "DepositAccount", "Accounts and their balances. A new one is pending approval", True, ["accountHolderKey", "accountHolderType", "name", "productTypeKey"], ["Account"]),
            "deposit_transactions": _o("deposit_transaction", "id", "DepositTransaction", "Money in and out of the accounts"),
            "loans": _o("loan_account", "id", "LoanAccount", "Loans, what is owed and how late it is. A new one is pending approval, and nothing is paid out", True, ["accountHolderKey", "accountHolderType", "loanAmount", "productTypeKey"], ["Loan"]),
            "depositproducts": _o("deposit_product", "id", "Product", "Kinds of accounts the bank offers"),
            "loanproducts": _o("loan_product", "id", "Product", "Kinds of loans the bank offers")}},
    "form3": {
        "name": "Form3", "kind": "Payments", "api": "Payments API, JSON", "base": "/v1", "token": "/v1/oauth2/token", "authorize": None, "signin": ["oauth"],
        "try": "/v1/transaction/payments?filter[amount]=7800.00",
        "objects": {
            "payments": _o("payment", "id", "Payment", "Payments to other banks"),
            "recalls": _o("recall", "id", "Recall", "Payments that were asked back from the other bank", True, ["payment_id", "organisation_id"]),
            "recall_submissions": _o("recall_submission", "id", "Recall", "Recalls that were sent to the other bank", True, ["recall_id", "organisation_id"], ["RecallSubmission"])}},
    "complyadvantage": {
        "name": "ComplyAdvantage", "kind": "Screening of names", "api": "REST API", "base": "", "token": None, "authorize": None, "signin": ["apikey"], "key": "Authorization: Token",
        "try": "/searches?per_page=5",
        "objects": {
            "searches": _o("search", "id", "Search", "Names that were searched, with what was found and how it was judged", True, ["search_term"], shown="ref"),
            "entities": _o("entity", "id", "Search", "Who is on a list or in the news. All made up", also=["Entity"], shown="name")}},
}

WAREHOUSES = ("databricks", "snowflake", "bigquery")
BOOLEANS = {"delinquent", "IsClosed", "IsWon", "IsActive", "PurchasingCompletenessStatus", "paid"}


def scopes_of(system):
    """Every permission an account of this system can be given, in the order its objects are listed."""
    out = []
    for o in SYSTEMS[system]["objects"].values():
        for s in [o["scope"] + ".Read"] + ([o["scope"] + ".Write"] if o["write"] else []):
            if s not in out:
                out.append(s)
    return out


def scope_named(system, name):
    """The permission a name means: Invoice.Read, SAP.Invoice.Read, or an object's other name."""
    parts = str(name).split(".")
    if len(parts) < 2:
        return None
    action = {"read": "Read", "write": "Write"}.get(parts[-1].lower())
    for o in SYSTEMS[system]["objects"].values():
        if action and parts[-2].lower() in [x.lower() for x in [o["scope"]] + o["also"]] and (action == "Read" or o["write"]):
            return "%s.%s" % (o["scope"], action)
    return None


def table(obj):
    return obj.replace(".", "__")
