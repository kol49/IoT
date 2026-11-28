"""Reproduce Task #7 from saved Azure retail rates. No network or paid actions."""
import json
import math
from decimal import Decimal
from pathlib import Path

ROOT=Path(__file__).resolve().parent
inputs=json.loads((ROOT/'inputs.json').read_text())
snapshot=json.loads((ROOT/'azure-price-snapshot.json').read_text())


def rate(group, **match):
    rows=[r for r in snapshot['queries'][group]['items'] if all(r.get(k)==v for k,v in match.items())]
    assert len(rows)==1, (group,match,len(rows))
    return rows[0]


lines=[]

def add(name,quantity,r):
    q=Decimal(str(quantity)); unit=Decimal(str(r['retailPrice']))
    lines.append({'item':name,'quantity':float(q),'unit':r['unitOfMeasure'],
        'rate_usd':float(unit),'cost_usd':float(q*unit),'meter_id':r['meterId'],
        'product':r['productName'],'meter':r['meterName']})


vm_product='Virtual Machines Dasv5 Series'
add('Application VM: D2as v5 Linux',inputs['app_vm_count']*inputs['compute_hours'],rate('vms',productName=vm_product,skuName='Standard_D2as_v5'))
add('Database VM: D4as v5 Linux',inputs['db_vm_count']*inputs['compute_hours'],rate('vms',productName=vm_product,skuName='Standard_D4as_v5'))
add('OS disks: E4 LRS, 32 GiB',inputs['os_disk_count'],rate('disks',productName='Standard SSD Managed Disks',meterName='E4 LRS Disk'))
add('OS disk operations (10,000-operation units)',inputs['os_disk_operations']/10000,rate('disks',skuName='E4 LRS',meterName='E4 LRS Disk Operations'))
add('Database data disk: P20 LRS, 512 GiB',inputs['data_disk_count'],rate('disks',productName='Premium SSD Managed Disks',meterName='P20 LRS Disk'))
add('Standard static IPv4 addresses',inputs['public_ip_count']*inputs['compute_hours'],rate('ip',skuName='Standard',meterName='Standard IPv4 Static Public IP'))
add('Seven daily backups in Hot LRS StorageV2',inputs['backup_gb'],rate('blob_v2',productName='General Block Blob v2',meterName='Hot LRS Data Stored',tierMinimumUnits=0.0))
add('Blob writes (10,000-operation units)',inputs['blob_write_operations']/10000,rate('blob_v2',productName='General Block Blob v2',meterName='Hot LRS Write Operations'))
add('Blob reads (10,000-operation units)',inputs['blob_read_operations']/10000,rate('blob_v2',productName='General Block Blob v2',meterName='Hot Read Operations'))
add('Blob listing (10,000-operation units)',inputs['blob_list_operations']/10000,rate('blob_v2',productName='General Block Blob v2',meterName='LRS List and Create Container Operations'))
add('Analytics logs: 20 GB minus 5 GB allowance',max(0,inputs['logs_gb']-inputs['available_free_logs_gb']),rate('logs',meterName='Analytics Logs Data Ingestion',tierMinimumUnits=5.0))
add('Internet egress: volume above available free allowance',max(0,inputs['internet_egress_gb']-inputs['available_free_egress_gb']),rate('bandwidth',productName='Rtn Preference: MGN',meterName='Standard Data Transfer Out',tierMinimumUnits=100.0))

subtotal=sum(Decimal(str(r['cost_usd'])) for r in lines)
contingency=subtotal*Decimal(str(inputs['contingency_fraction']))
total=subtotal+contingency
messages_day=inputs['devices']*86400/inputs['report_interval_seconds']
monthly=messages_day*inputs['telemetry_days']
retained=messages_day*inputs['raw_retention_days']
requests=inputs['customers']*inputs['dashboard_hours_per_workday']*3600*inputs['dashboard_workdays']/inputs['dashboard_poll_seconds']
result={'currency':'USD','region':snapshot['region'],'pricing_date':snapshot['retrieved_on'],
    'inputs':inputs,'lines':lines,'monthly_base':float(subtotal),'monthly_contingency':float(contingency),
    'monthly_with_contingency':float(total),'recommended_monthly_budget':math.ceil(total/10)*10,
    'annual_base':float(subtotal*12),'annual_with_contingency':float(total*12),
    'per_device_month':float(total/inputs['devices']),'per_customer_month':float(total/inputs['customers']),
    'telemetry_messages_per_day':messages_day,'telemetry_messages_per_month':monthly,
    'telemetry_messages_per_second':inputs['devices']/inputs['report_interval_seconds'],
    'telemetry_ingress_gb':monthly*inputs['wire_bytes_per_message']/1e9,
    'estimated_db_gb':retained*inputs['stored_bytes_per_reading']*inputs['database_overhead_factor']/1e9,
    'dashboard_requests_month':requests,'dashboard_egress_gb':requests*inputs['response_bytes']/1e9}
assert inputs['devices']==1000 and inputs['customers']==300, 'Update report assumptions when changing the requested scale'
assert result['estimated_db_gb'] < 512*2**30/1e9*inputs['data_disk_count'], 'Database capacity requires resizing'
(ROOT/'calculation.json').write_text(json.dumps(result,indent=2)+'\n')
text=['# Task #7 — calculated monthly costs','',
 f"Azure West Europe, USD, pay-as-you-go Linux. Prices retrieved {snapshot['retrieved_on']}. No VAT, reservations, or introductory credits.",'',
 '| Resource | Billable quantity | Rate (USD/unit) | Monthly USD |','| --- | ---: | ---: | ---: |']
for row in lines:
    text.append(f"| {row['item']} | {row['quantity']:,.2f} × {row['unit']} | {row['rate_usd']:,.4f} | {row['cost_usd']:,.2f} |")
text += ['',f'**Monthly base: ${subtotal:,.2f}.**',f'20% contingency: **${contingency:,.2f}**.',
 f'**Monthly planning total: ${total:,.2f}; round to ${result["recommended_monthly_budget"]:,.0f}/month.**','',
 f'Annual base: **${subtotal*12:,.2f}**. Annual planning total: **${total*12:,.2f}**.',
 f'Planning cost per device: **${total/inputs["devices"]:.2f}/month**; per customer: **${total/inputs["customers"]:.2f}/month**.','',
 'The contingency is a budget reserve, not an Azure service charge. Totals use unrounded line calculations.',
 'See [assumptions and sizing](README.md), [inputs](inputs.json), and [saved retail price evidence](azure-price-snapshot.json).','']
(ROOT/'CALCULATION.md').write_text('\n'.join(text))
print(json.dumps({k:v for k,v in result.items() if k not in ('inputs','lines')},indent=2))
