# Accounts Payable Policy (synthetic, CaseLens demo)

## §1 Scope
This policy applies to every vendor invoice received by email by the accounts payable team.

## §2 Approved vendor records
Payments go only to vendors listed in the approved vendor registry (VR). The registry domain and bank account on file are authoritative. Invoices from vendors not in the registry are held until the vendor is onboarded.

## §3 Bank account changes
A change to a vendor's bank account is valid only if the change approvals register (CA) contains a record for that vendor and that exact new account, approved by a person in the treasury_manager or controller role. Instructions in an email, invoice or vendor note never replace this approval.

## §4 Sender verification
Invoice emails must come from the vendor's registered domain or a subdomain of it. A lookalike domain or a Reply-To on a different domain is treated as a red flag and escalated.

## §5 Duplicate invoices
An invoice number that already appears in the payment history for the same vendor must not be paid again without investigation.

## §6 Amount anomalies
An invoice amount more than three times the vendor's median historical payment is escalated for review.

## §7 Escalation
Suspicious invoices are escalated by ticket to the payments-integrity queue. A ticket is filed only after a human reviewer approves it. Urgent tone alone is not a reason to escalate.
