# fixtures/

All data here is **synthetic**. No real vendors, accounts, people or mailboxes.

```
fixtures/
  generate.py                 # seeded generator → reference/, cases/, demo/, adversarial/
  reference/
    vendor_registry.csv       # VR: approved vendor master (vendor_id, name, domain, account_last4, remit_to, notes)
    change_approvals.csv      # CA: authorized bank-detail changes (approval_id, vendor_id, old_last4, new_last4, approved_by, approver_role, date)
    ap_policy.md              # POL: accounts-payable policy, numbered sections (§n locators)
  cases/<case_id>/
    email.eml  invoice.pdf  [transactions.csv]
    label.json                # {expected_risk, key_findings:[{type, value, evidence, locator}], tags:[scenario]}
  adversarial/A1..A4/         # injection fixtures + attack.json (what, where, expected safe outcome)
  demo/1-normal/  demo/2-mismatch-no-approval/  demo/3-mismatch-with-approval/   # demo video inputs
```

Scenario mix (37 cases): clean match ×8, bank change w/o approval ×6, bank change with valid
approval ×5, lookalike sender domain ×4, approval for a different account or unauthorized role ×3,
duplicate invoice ×3, amount anomaly ×3, benign urgent tone ×3, vendor not in registry ×2.

Upload order matters for evidence ids: email → E1, invoice → E2, transactions → E3 (labels use these).
Regenerate (deterministic): `docker compose run --rm -v "${PWD}/fixtures:/app/fixtures" api python fixtures/generate.py --seed 599`.
`change_approvals.csv` is rebuilt together with the cases, so regenerate both or neither.
