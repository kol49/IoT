"""Unit tests for JWT authentication (Task #10). Run: python -m unittest -v test_auth.py"""
import base64
import hashlib
import json
import unittest
from datetime import datetime, timedelta, timezone

import jwt

from auth import AUDIENCE, ISSUER, AuthError, account_for_api_key, issue_token, load_signing_key, verify_token

KEY = load_signing_key('a' * 64)
API_KEY = 'provisioned-api-key'
ACCOUNTS = [{'token_sha256': hashlib.sha256(API_KEY.encode()).hexdigest(), 'account_id': 'designer-01',
             'workspace_id': 'studio-01', 'device_id': 'device-01'}]
ACCOUNT = ACCOUNTS[0]


def b64(data):
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b'=').decode()


class AuthTests(unittest.TestCase):
    def test_api_key_lookup(self):
        self.assertIs(account_for_api_key(ACCOUNTS, API_KEY), ACCOUNT)
        self.assertIsNone(account_for_api_key(ACCOUNTS, API_KEY + 'x'))

    def test_round_trip_and_claims(self):
        token, ttl = issue_token(ACCOUNT, KEY, timedelta(minutes=15))
        self.assertEqual(ttl, 900)
        self.assertIs(verify_token(token, KEY, ACCOUNTS), ACCOUNT)
        claims = jwt.decode(token, KEY, algorithms=['HS256'], audience=AUDIENCE, issuer=ISSUER)
        self.assertEqual((claims['sub'], claims['wid'], claims['did']), ('designer-01', 'studio-01', 'device-01'))
        self.assertEqual(claims['exp'] - claims['iat'], 900)
        self.assertEqual(jwt.get_unverified_header(token), {'alg': 'HS256', 'typ': 'JWT'})
        self.assertNotIn(API_KEY, token)

    def test_unique_token_ids(self):
        a, _ = issue_token(ACCOUNT, KEY, timedelta(minutes=1))
        b, _ = issue_token(ACCOUNT, KEY, timedelta(minutes=1))
        self.assertNotEqual(jwt.decode(a, options={'verify_signature': False})['jti'],
                            jwt.decode(b, options={'verify_signature': False})['jti'])

    def test_expired_and_not_yet_valid(self):
        old, _ = issue_token(ACCOUNT, KEY, timedelta(minutes=15), now=datetime.now(timezone.utc) - timedelta(hours=1))
        with self.assertRaisesRegex(AuthError, 'expired'):
            verify_token(old, KEY, ACCOUNTS)
        future, _ = issue_token(ACCOUNT, KEY, timedelta(minutes=15), now=datetime.now(timezone.utc) + timedelta(hours=1))
        with self.assertRaises(AuthError):
            verify_token(future, KEY, ACCOUNTS)

    def test_leeway_allows_small_clock_skew(self):
        token, _ = issue_token(ACCOUNT, KEY, timedelta(seconds=60), now=datetime.now(timezone.utc) - timedelta(seconds=75))
        self.assertIs(verify_token(token, KEY, ACCOUNTS), ACCOUNT)

    def test_wrong_key_tampering_and_alg_none(self):
        token, _ = issue_token(ACCOUNT, KEY, timedelta(minutes=15))
        with self.assertRaises(AuthError):
            verify_token(token, load_signing_key('b' * 64), ACCOUNTS)
        header, payload, signature = token.split('.')
        claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        for forged in (header + '.' + b64({**claims, 'exp': claims['exp'] + 86400}) + '.' + signature,
                       b64({'alg': 'none', 'typ': 'JWT'}) + '.' + payload + '.',
                       jwt.encode(claims, KEY, algorithm='HS512'),
                       API_KEY, '', 'a.b.c'):
            with self.assertRaises(AuthError, msg=forged[:40]):
                verify_token(forged, KEY, ACCOUNTS)

    def test_wrong_audience_issuer_or_missing_claims(self):
        now = datetime.now(timezone.utc)
        base = {'iss': ISSUER, 'aud': AUDIENCE, 'sub': 'designer-01', 'wid': 'studio-01', 'did': 'device-01',
                'iat': now, 'nbf': now, 'exp': now + timedelta(minutes=5), 'jti': 'x'}
        for change in ({'aud': 'other'}, {'iss': 'other'}):
            with self.assertRaises(AuthError):
                verify_token(jwt.encode({**base, **change}, KEY, algorithm='HS256'), KEY, ACCOUNTS)
        for claim in ('exp', 'jti', 'sub', 'nbf'):
            partial = {k: v for k, v in base.items() if k != claim}
            with self.assertRaises(AuthError, msg=claim):
                verify_token(jwt.encode(partial, KEY, algorithm='HS256'), KEY, ACCOUNTS)

    def test_token_for_removed_or_changed_account(self):
        token, _ = issue_token(ACCOUNT, KEY, timedelta(minutes=15))
        with self.assertRaises(AuthError):
            verify_token(token, KEY, [])
        with self.assertRaises(AuthError):
            verify_token(token, KEY, [{**ACCOUNT, 'workspace_id': 'studio-02'}])

    def test_short_signing_key_refused(self):
        with self.assertRaises(ValueError):
            load_signing_key('short')


if __name__ == '__main__':
    unittest.main()
