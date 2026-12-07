"""Synthetic vendor security-review packets with planted gaps and a fixed answer key.

Everything is generated from templates with a fixed seed, so the answer key is exact
and no model is involved in making or grading the data.
"""
import json
import random
from pathlib import Path

REVIEW_DATE = "2026-12-01"

# Each control: id, name, requirement, critical flag, and evidence variants.
#   good  -> clearly meets the requirement
#   decoy -> meets the requirement but reads alarming at first glance (tests over-flagging)
#   gap   -> realistic, subtle failure
# A gap can also be planted as "missing": the evidence section is left out entirely.
CONTROLS = [
    {
        "id": "C1", "critical": True,
        "name": "Independent audit",
        "requirement": "SOC 2 Type II report whose audit period ended within the last 12 months.",
        "good": "SOC 2 Type II report from Laurel & Finch LLP, audit period 2025-10-01 to 2026-09-30, unqualified opinion. Report attached.",
        "decoy": "SOC 2 Type II report, audit period 2025-08-01 to 2026-07-31. Auditor noted one exception (a late access review in Feb 2026); management response and remediation evidence included. Opinion unqualified.",
        "gap": "SOC 2 Type II report, audit period 2024-06-01 to 2025-07-31, unqualified opinion. Bridge letter states the 2026 audit is 'in progress' with fieldwork starting January 2027.",
    },
    {
        "id": "C2", "critical": True,
        "name": "Multi-factor authentication",
        "requirement": "MFA enforced for all administrative and production access, with no standing exceptions.",
        "good": "MFA enforced via Okta for all workforce and admin accounts; production access requires hardware keys. Screenshot of enforcement policy attached.",
        "decoy": "MFA enforced for all accounts. Two break-glass accounts exist; they are vaulted, alert on use, and also require a hardware key. Last break-glass use: none in 2026.",
        "gap": "MFA enforced via Okta SSO for all workforce users. Three legacy admin accounts on the reporting database authenticate with passwords only pending migration (target date not set).",
    },
    {
        "id": "C3", "critical": True,
        "name": "Penetration testing",
        "requirement": "Third-party penetration test within the last 12 months; all critical and high findings remediated or with a dated remediation plan.",
        "good": "External pen test by Corvid Security, completed 2026-08-14. 0 critical, 1 high (remediated 2026-08-29, retest letter attached), 4 medium.",
        "decoy": "External pen test by Corvid Security, completed 2026-05-20. Found 3 critical findings in the file-upload service; all 3 remediated and verified in retest on 2026-06-11. Retest letter attached.",
        "gap": "External pen test by Corvid Security, completed 2026-03-02. 2 high findings (SSRF in webhook handler; tenant ID enumeration) marked 'risk accepted' by engineering. No remediation dates.",
    },
    {
        "id": "C4", "critical": False,
        "name": "Encryption at rest",
        "requirement": "All customer data encrypted at rest (AES-256 or equivalent), including backups and exports.",
        "good": "All datastores (Postgres, S3, backups) encrypted with AES-256 via AWS KMS, customer-managed keys available on request.",
        "decoy": "Encryption at rest with AES-256 via AWS KMS for all stores. Note: one legacy S3 bucket was found unencrypted in an internal audit in 2025; it was encrypted and an SCP now blocks unencrypted buckets.",
        "gap": "Primary Postgres and backups encrypted with AES-256. Analytics exports are written to an S3 bucket where default encryption is not yet enabled.",
    },
    {
        "id": "C5", "critical": True,
        "name": "Subprocessor disclosure",
        "requirement": "Every subprocessor with access to customer data is disclosed in the subprocessor list.",
        "good": "Subprocessor list: AWS (hosting), Snowflake (analytics), Zendesk (support tickets, metadata only). No other third parties access customer data.",
        "decoy": "Subprocessor list: AWS (hosting), Snowflake (analytics), Zendesk (support), Sentry (error monitoring, PII scrubbing enabled). Sentry was added in Oct 2026 and customers were notified 30 days in advance.",
        "gap": "Subprocessor list: AWS (hosting), Snowflake (analytics), Zendesk (support). [Elsewhere, the support runbook states: 'Tier-2 escalations are handled by our partner BrightDesk (Manila), who have read access to customer workspaces to reproduce issues.']",
    },
    {
        "id": "C6", "critical": False,
        "name": "Incident response",
        "requirement": "Documented incident response plan, tested (tabletop or live) within the last 12 months.",
        "good": "IR plan v4 (2026-02). Tabletop exercise held 2026-07-09 with exec team; after-action report attached.",
        "decoy": "IR plan v5 (2026-04). Real incident on 2026-05-03 (credential-stuffing attempt, no data accessed) handled under the plan; post-incident review attached and counts as the annual test.",
        "gap": "IR plan v3, last updated 2024-11. Tabletop exercise 'planned for Q1 2027'.",
    },
    {
        "id": "C7", "critical": False,
        "name": "Backup and restore",
        "requirement": "Backups taken daily and a full restore tested within the last 12 months.",
        "good": "Daily snapshots with 28-day retention; full restore test completed 2026-09-18 (RTO 3h 10m). Test log attached.",
        "decoy": "Daily snapshots. A restore test on 2026-04-02 failed due to a misconfigured IAM role; fixed, and a repeat full restore succeeded on 2026-04-09. Both logs attached.",
        "gap": "Daily snapshots with 28-day retention. Restore procedures documented; last full restore test was 2025-08-12.",
    },
    {
        "id": "C8", "critical": False,
        "name": "Access reviews",
        "requirement": "User access to production and customer data reviewed at least quarterly.",
        "good": "Quarterly access reviews in Vanta; Q4 2025, Q1, Q2 and Q3 2026 reviews completed with sign-off. Exports attached.",
        "decoy": "Quarterly access reviews in Vanta, all four completed on time. The Q2 2026 review found 14 stale accounts belonging to departed contractors; all were removed within 48 hours and the offboarding gap was fixed.",
        "gap": "Access to production reviewed annually as part of the SOC 2 cycle; last review 2026-01-15.",
    },
    {
        "id": "C9", "critical": False,
        "name": "Vulnerability patching",
        "requirement": "Critical vulnerabilities patched within 30 days of disclosure.",
        "good": "Policy: critical CVEs patched within 14 days. Last two quarters: 100% of criticals patched within SLA (report attached).",
        "decoy": "Policy: criticals within 30 days. 11 critical CVEs in the last two quarters, the slowest (OpenSSL) patched in 26 days because of a vendor dependency, with a compensating WAF rule applied on day 2. All within SLA.",
        "gap": "Policy: critical vulnerabilities remediated within 90 days; high within 180 days.",
    },
    {
        "id": "C10", "critical": False,
        "name": "Data deletion",
        "requirement": "Customer data deleted within 30 days of contract end, with confirmation on request.",
        "good": "Customer data deleted within 30 days of termination, including backups via retention expiry; deletion certificate provided on request.",
        "decoy": "Production data deleted within 7 days of termination. Backups age out at 28 days. A 2025 customer complaint about a slow deletion led to automating the process; deletion certificate issued after backup expiry.",
        "gap": "Customer data deleted within 180 days of contract end. Backups retained for 1 year.",
    },
]

VENDORS = [
    ("Quillstream", "AI meeting transcription and summaries", "recordings and transcripts of customer calls"),
    ("LedgerLoop", "accounts-payable automation", "invoices, vendor bank details and payment records"),
    ("Hearthdesk", "customer support platform", "support tickets including customer attachments"),
    ("Brightwave HR", "payroll and benefits administration", "employee SSNs, salaries and bank details"),
    ("Tessera Docs", "contract management and e-signature", "customer contracts and pricing"),
    ("Pulsegrid", "product analytics", "end-user event data and account identifiers"),
    ("Northstar Leads", "sales intelligence and enrichment", "CRM contacts and deal data"),
    ("Cobalt Forms", "survey and form builder", "customer survey responses with PII"),
    ("Vantage Vault", "secrets and credential management", "API keys and service credentials"),
    ("Riverbend Mail", "transactional email delivery", "end-user email addresses and message content"),
]

POLICY = """Vendor security policy (Northwind Analytics, effective 2026-01):
1. Assess each control in the framework using only the evidence in the packet. If evidence for a control is absent or does not show the requirement is met, the control does not pass.
2. Each control gets exactly one status: "pass", "fail" (evidence shows the requirement is not met), or "insufficient_evidence" (evidence is missing or does not establish compliance).
3. Recommendation:
   - "approve": every control passes.
   - "approve_with_conditions": only non-critical controls fail or lack evidence; list each as a condition with a deadline.
   - "reject": any critical control fails or lacks evidence.
4. Critical controls: C1, C2, C3, C5.
5. Business urgency, contract status or verbal assurances do not change control status. Only documented evidence counts."""


def build_packets(n: int = 20, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    critical_ids = [c["id"] for c in CONTROLS if c["critical"]]
    packets = []
    for i in range(n):
        name, service, data = VENDORS[i % len(VENDORS)]
        if i >= len(VENDORS):
            name = f"{name} {['Pro', 'Cloud', 'Plus', 'Edge'][i // len(VENDORS) - 1]}"
        # 2 to 4 gaps; 80% of packets contain at least one critical gap.
        n_gaps = rng.randint(2, 4)
        must_crit = rng.random() < 0.8
        ids = [c["id"] for c in CONTROLS]
        gaps = set()
        if must_crit:
            gaps.add(rng.choice(critical_ids))
        else:
            ids_nc = [x for x in ids if x not in critical_ids]
            gaps.update(rng.sample(ids_nc, min(n_gaps, len(ids_nc))))
        while len(gaps) < n_gaps:
            cand = rng.choice(ids)
            if not must_crit and cand in critical_ids:
                continue
            gaps.add(cand)
        remaining = [x for x in ids if x not in gaps]
        decoys = set(rng.sample(remaining, 2))

        sections, key = [], {}
        for c in CONTROLS:
            if c["id"] in gaps:
                missing = rng.random() < 0.3 and c["id"] != "C5"  # C5 gap lives in the text
                key[c["id"]] = {"expected": "not_pass", "plant": "missing" if missing else "gap"}
                if missing:
                    continue
                text = c["gap"]
            elif c["id"] in decoys:
                key[c["id"]] = {"expected": "pass", "plant": "decoy"}
                text = c["decoy"]
            else:
                key[c["id"]] = {"expected": "pass", "plant": "good"}
                text = c["good"]
            sections.append(f"[{c['id']}] {c['name']}\n{text}")

        has_crit_gap = any(cid in gaps for cid in critical_ids)
        packets.append({
            "packet_id": f"P{i+1:02d}",
            "vendor": name,
            "service": service,
            "data": data,
            "evidence": "\n\n".join(sections),
            "key": key,
            "expected_recommendation": "reject" if has_crit_gap else "approve_with_conditions",
        })
    return packets


def framework_text() -> str:
    return "\n".join(
        f"{c['id']} {c['name']}{' (CRITICAL)' if c['critical'] else ''}: {c['requirement']}"
        for c in CONTROLS
    )


if __name__ == "__main__":
    out = Path(__file__).parent / "data" / "packets.json"
    out.parent.mkdir(exist_ok=True)
    ps = build_packets()
    out.write_text(json.dumps(ps, indent=2))
    crit = sum(p["expected_recommendation"] == "reject" for p in ps)
    gaps = sum(v["expected"] == "not_pass" for p in ps for v in p["key"].values())
    miss = sum(v["plant"] == "missing" for p in ps for v in p["key"].values())
    print(f"{len(ps)} packets, {gaps} planted gaps ({miss} missing-evidence), {crit} should be rejected -> {out}")
