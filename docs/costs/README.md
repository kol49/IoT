# Task #7 — Cloud infrastructure cost calculator

For **1,000 devices and 300 customers**, the proposed Azure deployment costs **$383.57/month** before tax. Adding a 20% reserve gives **$460.28/month**; use **$470/month** as a rounded planning budget. The annual estimate including the reserve is **$5,523.38**, or **$5,640** if budgeting $470 for each month.

This is a reproducible infrastructure estimate, not an Azure quotation or a claim that the current prototype has passed a 1,000-device load test. No cloud resources were created.

See the [itemized calculation](CALCULATION.md).

## Pricing basis

- Pricing checked **2026-11-28** against Microsoft's public [Azure Retail Prices API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices).
- Region: **West Europe**; currency: **USD**; Linux pay-as-you-go, no Windows license, Spot instances, reservations, enterprise discounts, or introductory credits.
- Compute uses **730 hours/month**, the normalized calculator convention. Workload quantities use a **30-day month**; a 31-day month has about 3.3% more telemetry.
- Tax, exchange-rate conversion, staff time, development, devices, internet/SIM subscriptions, and paid support are excluded.
- The saved [price snapshot](azure-price-snapshot.json) contains exact query filters and complete returned records. The [calculated results](calculation.json) identify each selected meter and rate. Windows, Spot, legacy storage, and unrelated price rows are not used in the total.

## Deployment being priced

| Resource | Configuration and purpose |
| --- | --- |
| Application VM | 1 × Linux Standard_D2as_v5, 2 vCPU / 8 GiB: Mosquitto, ingestion worker, FastAPI and an HTTPS reverse proxy. |
| Database VM | 1 × Linux Standard_D4as_v5, 4 vCPU / 16 GiB: PostgreSQL. |
| OS disks | 2 × Standard SSD E4 LRS, 32 GiB; total 20 million OS disk operations/month budgeted. |
| Database disk | 1 × Premium SSD P20 LRS, 512 GiB; no paid bursting or shared-disk mounting. |
| Network | Same region, VNet and availability zone; two Standard static public IPv4 addresses for explicit outbound connectivity. Database traffic uses private addresses; deny public database ingress with NSGs. |
| Backups | StorageV2 Hot LRS, 700 billed GB: seven daily full logical backups budgeted at 100 GB each. 100,000 writes, 10,000 reads and 10,000 list operations/month. |
| Monitoring | 20 GB/month Analytics Logs, using an available 5 GB free allowance; no extra log retention beyond the included period. |
| Egress | 100 GB/month internet egress budget, assuming the 100 GB monthly free allowance is available. |

VM capacities are from the [Dasv5 specifications](https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/dasv5-series). The P20 disk capacity and pricing model follow [Managed Disks pricing](https://azure.microsoft.com/en-us/pricing/details/managed-disks/). Log and internet allowances follow [Azure Monitor pricing](https://azure.microsoft.com/en-us/pricing/details/monitor/) and [Bandwidth pricing](https://azure.microsoft.com/en-us/pricing/details/bandwidth/).

Two public IPs are budgeted so the model does not silently rely on default outbound access or an unpriced NAT Gateway. The database's public IP is not permission to expose PostgreSQL. SSH administration should be restricted, and the app VM terminates HTTPS and MQTT TLS. Domain registration is not included; a free provider hostname/certificate or an existing domain is assumed.

Mosquitto runs on the application VM; **Azure IoT Hub is not also charged**. PostgreSQL runs on its VM; **Azure Database for PostgreSQL is not also charged**. Backups use custom `pg_dump` uploads to Blob Storage, not Azure Backup's separate protected-instance product. Images can be built on the VM, so a private container registry is not required by this estimate.

## Workload assumptions and formulas

| Quantity | Formula | Result |
| --- | --- | ---: |
| Devices per customer, average | 1,000 / 300 | 3.33 |
| Reporting interval | Existing project default | 30 seconds |
| Messages per device per day | 86,400 / 30 | 2,880 |
| Telemetry per day | 1,000 × 2,880 | 2,880,000 messages |
| Telemetry per 30-day month | 2,880,000 × 30 | 86,400,000 messages |
| Mean telemetry rate | 1,000 / 30 | 33.33 messages/second |
| Assumed wire payload | One combined light/temperature/humidity reading | 1,000 bytes |
| Monthly inbound payload | 86,400,000 × 1,000 / 10⁹ | 86.4 GB |
| Raw retention | 30 days | 86.4 million rows |
| Estimated database footprint | Rows × 1,000 bytes × 2 for indexes/WAL/headroom | 172.8 GB |
| Dashboard usage | One active user per customer, 8 h/day, 22 days/month | 300 users |
| Dashboard requests | 300 × 8 × 3,600 × 22 / 15 | 12,672,000/month |
| Dashboard response payload | Requests × 4,000 bytes / 10⁹ | 50.688 GB/month |

Payload and record sizes are **sizing assumptions**, not measured averages. Here GB workload quantities use 10⁹ bytes; disk sizes are Azure's GiB allocations. A 512 GiB disk is approximately 549.8 GB. A factor of two is an initial provision for indexes, WAL and free space; measure actual table/index size and WAL churn before final procurement.

The remaining egress budget covers headers, TLS/MQTT acknowledgements, commands, profile edits and occasional downloads. It does not cover downloading every raw record to every customer repeatedly. Incoming telemetry and intra-region data flows are not charged as internet egress. A geographically redundant or cross-zone deployment requires a new network estimate.

Dashboard requests assume a consolidated or efficiently cached response per poll. Three separate polling endpoints triple the HTTP request count; repeatedly scanning 30 days of history for alerts would be much more expensive computationally. This baseline requires incremental alert evaluation, indexed queries, aggregation and connection pooling for the target scale.

## Capacity and implementation limits

The current Tasks #3–#6 implementation intentionally provisions one workspace/device. To support 300 customers and 1,000 devices, it needs multi-tenant schema/authorization, individual device credentials and topics, background incremental alert evaluation, connection pooling, database partitioning/retention maintenance, and load tests. The proposed VM sizes are an initial budget configuration, not a performance guarantee for the unchanged prototype.

The baseline is **not highly available**: one broker/application VM and one database VM are single points of failure. LRS backups protect against some data-loss scenarios but do not provide automatic failover or regional disaster recovery. Daily backups imply up to approximately 24 hours of lost updates without continuous WAL archiving. Replica VMs, load balancing, managed database HA, off-region backups, WAF, private endpoints, NAT Gateway and additional support are not included.

The existing API calculates alerts from retained telemetry on request. Do not extrapolate that method unchanged to 86.4 million rows. Before production, perform a load test with the intended per-customer workload and tune or increase the resources accordingly.

## Sensitivity

| Change | Effect relative to baseline |
| --- | --- |
| Log free allowance already used elsewhere | +$14.95/month before reserve. |
| Egress free allowance already used elsewhere | +$8.70/month for the budgeted 100 GB before reserve. |
| Egress rises to 500 GB, first 100 GB still free | +$34.80/month before reserve. |
| App VM upgraded from D2as v5 to D4as v5 | +$75.92/month before reserve; planning total becomes about $551.39/month. |
| Reporting interval increases to 60 seconds | 43.2 million messages/month; same provisioned VM/disk bill until explicitly resized. |
| Reporting interval decreases to 5 seconds | 518.4 million messages/month and about 1,036.8 GB estimated DB footprint; exceeds the selected disk, so the base estimate is no longer valid. |

The 20% reserve is not a guarantee that any of these changes is covered. Free allowances may be shared with other resources under the customer's billing arrangement; set their available quantities to zero if already consumed.

## Reproduce or update

```bash
python3 docs/costs/calculate.py
```

This uses only Python's standard library and the saved price snapshot. It regenerates `CALCULATION.md` and `calculation.json` without network access or spending money. Quantities are in [inputs.json](inputs.json). The script checks the requested scale and estimated data-disk capacity.

To reproduce the estimate manually in the [Azure Pricing Calculator](https://azure.microsoft.com/en-us/pricing/calculator/):

1. Select USD and West Europe, pay-as-you-go.
2. Add Linux VM D2as v5 ×1 and D4as v5 ×1, each for 730 hours.
3. Add E4 LRS OS disks ×2 and P20 LRS data disk ×1, with the OS operations above. Check whether the VM calculator already includes disks before adding them separately.
4. Add Standard public IPv4 ×2 for 730 hours.
5. Add a StorageV2 account, Hot LRS, 700 GB capacity and the listed operation counts.
6. Add Analytics Logs with 20 GB monthly ingestion and the available free allowance; no extra paid retention.
7. Add 100 GB internet egress and verify the available free allowance. Keep all resources in one region/AZ for this baseline.
8. Add 20% to the resulting subtotal as a separate planning reserve.

A logged-in calculator can apply agreement-specific rates. This deliverable uses the public Retail Prices API rather than claiming an authenticated calculator export or a saved Azure estimate link.
