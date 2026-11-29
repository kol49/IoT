import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from fastapi import FastAPI, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, model_validator
from logic import fresh, status, alerts as evaluate_alerts
from auth import AuthError, account_for_api_key, issue_token, load_signing_key, verify_token

app=FastAPI(title='DesignSpace REST API', version='1.0.0',
 description='Task #6: authenticated workspace readings, history, status, profiles, and in-app alerts. Task #10: JWT bearer authentication.')
bearer=HTTPBearer(auto_error=False)
accounts=json.loads(Path('/run/secrets/accounts.json').read_text())
# Task #10: business routes accept only short-lived JWTs issued by /api/v1/auth/token.
JWT_KEY=load_signing_key(Path('/run/secrets/jwt_key').read_text())
JWT_TTL=timedelta(minutes=int(os.environ.get('JWT_TTL_MINUTES','15')))


def db():
    return psycopg.connect(password=Path('/run/secrets/api_password').read_text().strip(),
        row_factory=dict_row, connect_timeout=5, options='-c statement_timeout=10000')


def account(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if credentials and credentials.scheme.lower() == 'bearer':
        try:
            return verify_token(credentials.credentials, JWT_KEY, accounts)
        except AuthError as exc:
            raise HTTPException(401,str(exc),headers={'WWW-Authenticate':'Bearer error="invalid_token"'})
    raise HTTPException(401,'Valid bearer token required',headers={'WWW-Authenticate':'Bearer'})


def workspace(workspace_id: str, user=Depends(account)):
    if workspace_id != user['workspace_id']:
        raise HTTPException(404,'Workspace not found')
    return user


def device(device_id: str, user=Depends(workspace)):
    if device_id != user['device_id']:
        raise HTTPException(404,'Device not found')
    return user


@app.exception_handler(psycopg.OperationalError)
def database_unavailable(request, exc):
    return JSONResponse(status_code=503, content={'detail':'Database temporarily unavailable'})


class Bounds(BaseModel):
    model_config=ConfigDict(extra='forbid', allow_inf_nan=False)
    min: float
    max: float
    @model_validator(mode='after')
    def ordered(self):
        if self.min >= self.max:
            raise ValueError('min must be lower than max')
        return self


class Ranges(BaseModel):
    model_config=ConfigDict(extra='forbid')
    illuminance_lux: Bounds
    temperature_c: Bounds
    humidity_percent: Bounds
    @model_validator(mode='after')
    def valid(self):
        for name, low, high in [('illuminance_lux',0,65535),('temperature_c',-40,125),('humidity_percent',0,100)]:
            r=getattr(self,name)
            if not low <= r.min < r.max <= high:
                raise ValueError(f'{name} must be within {low}..{high}')
        return self


class Profile(BaseModel):
    model_config=ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str=Field(min_length=1,max_length=40)
    ranges: Ranges


@app.get('/health/live', tags=['Health'])
def live():
    return {'status':'ok'}


@app.get('/health/ready', tags=['Health'])
def ready():
    with db() as conn:
        conn.execute('SELECT id FROM api_profiles LIMIT 1')
        conn.execute('SELECT reading_id FROM telemetry LIMIT 1')
    return {'status':'ready'}


class TokenRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    api_key: str=Field(min_length=1,max_length=200)


@app.post('/api/v1/auth/token', tags=['Authentication'])
def create_token(body:TokenRequest):
    """Exchange the account API key for a short-lived JWT (Task #10)."""
    user=account_for_api_key(accounts, body.api_key)
    if not user:
        raise HTTPException(401,'Invalid API key')
    token,expires_in=issue_token(user, JWT_KEY, JWT_TTL)
    return {'access_token':token,'token_type':'bearer','expires_in':expires_in}


@app.get('/api/v1/workspace', tags=['Workspace'])
def my_workspace(user=Depends(account)):
    return {k:user[k] for k in ('account_id','workspace_id','device_id','workspace_name','timezone')}


@app.get('/api/v1/workspaces/{workspace_id}/devices/{device_id}', tags=['Devices'])
def device_status(user=Depends(device)):
    with db() as conn:
        latest=conn.execute('SELECT * FROM telemetry WHERE workspace_id=%s AND device_id=%s ORDER BY measured_at DESC LIMIT 1',
            (user['workspace_id'],user['device_id'])).fetchone()
        last=conn.execute('''SELECT max(received_at) AS at FROM telemetry WHERE workspace_id=%s AND device_id=%s
            AND abs(extract(epoch FROM received_at-measured_at)) <= 60''',
            (user['workspace_id'],user['device_id'])).fetchone()['at']
    current=status(latest,last,datetime.now(timezone.utc))
    return {'device_id':user['device_id'],'status':current,'stale':current!='online',
            'last_fresh_received_at':last,'latest_reading':latest}


@app.get('/api/v1/workspaces/{workspace_id}/devices/{device_id}/readings', tags=['Readings'])
def history(user=Depends(device), start:datetime|None=None, end:datetime|None=None,
            limit:int=Query(100,ge=1,le=1000), offset:int=Query(0,ge=0,le=1000000)):
    end=end or datetime.now(timezone.utc)
    start=start or end-timedelta(hours=24)
    if not start.tzinfo or not end.tzinfo or start>=end or end-start>timedelta(days=30):
        raise HTTPException(422,'Use timezone-aware start < end and a range of at most 30 days')
    with db() as conn:
        items=conn.execute('''SELECT * FROM telemetry WHERE workspace_id=%s AND device_id=%s
            AND measured_at >= %s AND measured_at < %s ORDER BY measured_at,reading_id LIMIT %s OFFSET %s''',
            (user['workspace_id'],user['device_id'],start,end,limit+1,offset)).fetchall()
    more=len(items)>limit
    return {'items':items[:limit], 'start':start,'end':end,'limit':limit,'offset':offset,
            'next_offset':offset+limit if more else None,
            'missing_data_policy':'Gaps remain absent readings, never zero-filled; paginate to inspect the full period.'}


@app.get('/api/v1/workspaces/{workspace_id}/profiles', tags=['Profiles'])
def list_profiles(user=Depends(workspace)):
    with db() as conn:
        return conn.execute('SELECT * FROM api_profiles WHERE workspace_id=%s ORDER BY created_at,id',(user['workspace_id'],)).fetchall()


def find_profile(conn, wid, pid):
    row=conn.execute('SELECT * FROM api_profiles WHERE id=%s AND workspace_id=%s',(pid,wid)).fetchone()
    if not row:
        raise HTTPException(404,'Profile not found')
    return row


@app.post('/api/v1/workspaces/{workspace_id}/profiles', status_code=201, tags=['Profiles'])
def create_profile(body:Profile, response:Response, user=Depends(workspace)):
    pid=uuid4()
    try:
        with db() as conn:
            row=conn.execute('INSERT INTO api_profiles(id,workspace_id,name,ranges) VALUES(%s,%s,%s,%s) RETURNING *',
                (pid,user['workspace_id'],body.name,Jsonb(body.ranges.model_dump()))).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409,'Profile name already exists')
    response.headers['Location']=f"/api/v1/workspaces/{user['workspace_id']}/profiles/{pid}"
    return row


@app.get('/api/v1/workspaces/{workspace_id}/profiles/{profile_id}', tags=['Profiles'])
def get_profile(profile_id:UUID,user=Depends(workspace)):
    with db() as conn:
        return find_profile(conn,user['workspace_id'],profile_id)


@app.put('/api/v1/workspaces/{workspace_id}/profiles/{profile_id}', tags=['Profiles'])
def update_profile(profile_id:UUID,body:Profile,user=Depends(workspace)):
    try:
        with db() as conn:
            find_profile(conn,user['workspace_id'],profile_id)
            row=conn.execute('UPDATE api_profiles SET name=%s,ranges=%s,updated_at=now() WHERE id=%s AND workspace_id=%s RETURNING *',
                (body.name,Jsonb(body.ranges.model_dump()),profile_id,user['workspace_id'])).fetchone()
            conn.execute('UPDATE api_active_profile SET activated_at=now() WHERE workspace_id=%s AND profile_id=%s',
                (user['workspace_id'],profile_id))
            return row
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409,'Profile name already exists')


@app.delete('/api/v1/workspaces/{workspace_id}/profiles/{profile_id}', status_code=204, tags=['Profiles'])
def delete_profile(profile_id:UUID,user=Depends(workspace)):
    with db() as conn:
        find_profile(conn,user['workspace_id'],profile_id)
        conn.execute('DELETE FROM api_profiles WHERE id=%s AND workspace_id=%s',(profile_id,user['workspace_id']))
    return Response(status_code=204)


@app.put('/api/v1/workspaces/{workspace_id}/active-profile/{profile_id}', tags=['Profiles'])
def activate(profile_id:UUID,user=Depends(workspace)):
    with db() as conn:
        find_profile(conn,user['workspace_id'],profile_id)
        return conn.execute('''INSERT INTO api_active_profile(workspace_id,profile_id) VALUES(%s,%s)
            ON CONFLICT(workspace_id) DO UPDATE SET profile_id=EXCLUDED.profile_id,activated_at=now()
            WHERE api_active_profile.profile_id <> EXCLUDED.profile_id
            RETURNING *''',(user['workspace_id'],profile_id)).fetchone() or conn.execute(
                'SELECT * FROM api_active_profile WHERE workspace_id=%s',(user['workspace_id'],)).fetchone()


@app.get('/api/v1/workspaces/{workspace_id}/active-profile', tags=['Profiles'])
def active(user=Depends(workspace)):
    with db() as conn:
        return conn.execute('SELECT * FROM api_active_profile WHERE workspace_id=%s',(user['workspace_id'],)).fetchone()


@app.delete('/api/v1/workspaces/{workspace_id}/active-profile', status_code=204, tags=['Profiles'])
def clear_active(user=Depends(workspace)):
    with db() as conn:
        conn.execute('DELETE FROM api_active_profile WHERE workspace_id=%s',(user['workspace_id'],))
    return Response(status_code=204)


@app.get('/api/v1/workspaces/{workspace_id}/alerts', tags=['Alerts'])
def get_alerts(user=Depends(workspace)):
    with db() as conn:
        # One consistent database snapshot for profile, activation and readings.
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        current=conn.execute('SELECT * FROM api_active_profile WHERE workspace_id=%s',(user['workspace_id'],)).fetchone()
        if not current:
            return {'items':[],'scope':'current profile activation'}
        profile=find_profile(conn,user['workspace_id'],current['profile_id'])
        rows=conn.execute('''SELECT * FROM telemetry WHERE workspace_id=%s AND device_id=%s
            AND received_at >= %s AND measured_at >= now()-interval '30 days'
            ORDER BY received_at,reading_id''',(user['workspace_id'],user['device_id'],current['activated_at'])).fetchall()
    return {'items':evaluate_alerts(rows,profile,current['activated_at']),
            'scope':'current profile activation within retained telemetry; evaluated on request'}
