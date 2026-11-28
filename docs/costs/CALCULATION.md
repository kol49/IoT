# Task #7 — calculated monthly costs

Azure West Europe, USD, pay-as-you-go Linux. Prices retrieved 2026-11-28. No VAT, reservations, or introductory credits.

| Resource | Billable quantity | Rate (USD/unit) | Monthly USD |
| --- | ---: | ---: | ---: |
| Application VM: D2as v5 Linux | 730.00 × 1 Hour | 0.1040 | 75.92 |
| Database VM: D4as v5 Linux | 730.00 × 1 Hour | 0.2080 | 151.84 |
| OS disks: E4 LRS, 32 GiB | 2.00 × 1/Month | 2.4000 | 4.80 |
| OS disk operations (10,000-operation units) | 2,000.00 × 10K | 0.0020 | 4.00 |
| Database data disk: P20 LRS, 512 GiB | 1.00 × 1/Month | 80.5400 | 80.54 |
| Standard static IPv4 addresses | 1,460.00 × 1 Hour | 0.0050 | 7.30 |
| Seven daily backups in Hot LRS StorageV2 | 700.00 × 1 GB/Month | 0.0196 | 13.72 |
| Blob writes (10,000-operation units) | 10.00 × 10K | 0.0540 | 0.54 |
| Blob reads (10,000-operation units) | 1.00 × 10K | 0.0043 | 0.00 |
| Blob listing (10,000-operation units) | 1.00 × 10K | 0.0540 | 0.05 |
| Analytics logs: 20 GB minus 5 GB allowance | 15.00 × 1 GB | 2.9900 | 44.85 |
| Internet egress: volume above available free allowance | 0.00 × 1 GB | 0.0870 | 0.00 |

**Monthly base: $383.57.**
20% contingency: **$76.71**.
**Monthly planning total: $460.28; round to $470/month.**

Annual base: **$4,602.82**. Annual planning total: **$5,523.38**.
Planning cost per device: **$0.46/month**; per customer: **$1.53/month**.

The contingency is a budget reserve, not an Azure service charge. Totals use unrounded line calculations.
See [assumptions and sizing](README.md), [inputs](inputs.json), and [saved retail price evidence](azure-price-snapshot.json).
