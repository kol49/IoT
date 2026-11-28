"""HTTP integration checks. Creates and removes only a uniquely named test profile."""
import json
import os
from pathlib import Path
import urllib.request
import urllib.error
from uuid import uuid4

BASE=os.environ.get('API_URL','http://api:8000')
TOKEN=Path('/run/secrets/token').read_text().strip()


def request(path,method='GET',body=None,expected=200,auth=True):
    headers={'Content-Type':'application/json'}
    if auth: headers['Authorization']='Bearer '+TOKEN
    req=urllib.request.Request(BASE+path,data=json.dumps(body).encode() if body is not None else None,
        headers=headers,method=method)
    try:
        with urllib.request.urlopen(req,timeout=15) as r:
            code=r.status; raw=r.read()
    except urllib.error.HTTPError as exc:
        code=exc.code;raw=exc.read()
    assert code==expected, (path,code,raw[:300])
    return json.loads(raw) if raw else None

request('/health/ready',auth=False)
request('/api/v1/workspace',expected=401,auth=False)
me=request('/api/v1/workspace')
root='/api/v1/workspaces/'+me['workspace_id']
device=root+'/devices/'+me['device_id']
request('/api/v1/workspaces/other/profiles',expected=404)
request(root+'/devices/other',expected=404)
assert request(device)['status'] in ('online','offline','waiting')
history=request(device+'/readings?limit=1')
assert len(history['items'])<=1
request(device+'/readings?start=2026-01-01T00:00:00',expected=422)
request(device+'/readings?limit=0',expected=422)
print('PASS: health, auth, workspace isolation, device status, bounded history')
body={'name':'API test '+uuid4().hex[:12],'ranges':{
 'illuminance_lux':{'min':300,'max':750},'temperature_c':{'min':20,'max':24},
 'humidity_percent':{'min':40,'max':60}}}
bad={**body,'ranges':{**body['ranges'],'humidity_percent':{'min':40,'max':101}}}
request(root+'/profiles','POST',bad,422)
previous=request(root+'/active-profile')
p=request(root+'/profiles','POST',body,201)
path=root+'/profiles/'+p['id']
try:
    request(root+'/profiles','POST',body,409)
    assert request(path)['name']==body['name']
    request(path,'PUT',{**body,'name':body['name']+' edited'})
    first=request(root+'/active-profile/'+p['id'],'PUT')
    second=request(root+'/active-profile/'+p['id'],'PUT')
    assert first['activated_at']==second['activated_at'], 'Activation PUT must be idempotent'
    assert request(root+'/active-profile')['profile_id']==p['id']
    assert isinstance(request(root+'/alerts')['items'],list)
    print('PASS: profile CRUD, validation, unique names, activation, alerts')
finally:
    request(path,'DELETE',expected=204)
    if previous: request(root+'/active-profile/'+previous['profile_id'],'PUT')
request(path,expected=404)
print('ALL API CHECKS PASSED')
