#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DDNS fields 凭据展开回归测试（Issue #4）。

验证面板将服务商凭据保存在 cfg['fields'] 下时，_ddns_push 能正确把凭据
传递给 Cloudflare / 阿里云 / DNSPod / No-IP / 自定义 URL 适配器，同时
保持对旧顶层键配置的兼容，且不污染调用方传入的原始 cfg 字典。
"""
import base64
import json
import os
import re
import sys
import urllib.parse
import uuid
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, 'backend', 'drouter-helper.py')

src = open(SRC, encoding='utf-8').read()


def grab_fn(name):
    m = re.search(
        r'^def %s\(.*?(?=\n(?:def |[A-Z_]+ *=|# ===|class ))' % re.escape(name),
        src, re.S | re.M,
    )
    if not m:
        raise SystemExit('NOT FOUND FN: ' + name)
    return m.group(0)


def grab_dict(name):
    m = re.search(r'^%s = \{.*?^\}' % re.escape(name), src, re.S | re.M)
    if not m:
        raise SystemExit('NOT FOUND DICT: ' + name)
    return m.group(0)


http_calls = []


def fake_http_open(url, data=None, headers=None, method=None, timeout=12):
    http_calls.append({'url': url, 'data': data, 'headers': headers or {}, 'method': method})
    if 'api.cloudflare.com' in url:
        if method == 'PUT':
            return 0, json.dumps({'success': True, 'result': {'id': 'rec1'}}), ''
        return 0, json.dumps({'success': True, 'result': [{'id': 'rec1'}]}), ''
    if 'alidns.aliyuncs.com' in url:
        if 'DescribeSubDomainRecords' in url:
            return 0, json.dumps({'RecordIds': {'Record': [{'RecordId': 'r1', 'Type': 'A'}]}}), ''
        return 0, json.dumps({'Code': '200', 'RecordId': 'r1'}), ''
    if 'dnsapi.cn' in url:
        return 0, json.dumps({'status': {'code': '1', 'message': 'ok'}}), ''
    return 0, 'good 1.2.3.4', ''


NS = {
    'base64': base64,
    're': re,
    'json': json,
    'urllib': urllib,
    'uuid': uuid,
    'datetime': datetime,
    '_http_open': fake_http_open,
}

for fn in (
    '_ddns_record_name',
    '_ddns_ok',
    '_ddns_no',
    '_ddns_sub',
    '_ddns_truthy',
    '_ddns_put_custom',
    '_ddns_put_dnspod',
    '_ddns_put_aliyun',
    '_ddns_put_cloudflare',
    '_ddns_put_dyndns_style',
):
    exec(grab_fn(fn), NS)

# Load optional helper if present
if 'def _ddns_effective_cfg(' in src:
    exec(grab_fn('_ddns_effective_cfg'), NS)

exec(grab_dict('DDNS_PUTTERS'), NS)
exec(grab_fn('_ddns_push'), NS)

push = NS['_ddns_push']
fails = []


def check(label, cond, detail=''):
    if cond:
        print('[OK]   ' + label)
    else:
        print('[FAIL] ' + label + (': ' + detail if detail else ''))
        fails.append(label)


# 1. Cloudflare: credentials stored inside cfg['fields'] (how drouter-web saves)
http_calls.clear()
cf_cfg = {
    'provider': 'cloudflare',
    'domain': 'example.com',
    'subdomain': 'home',
    'fields': {'api_token': 'cf-tok-123', 'zone_id': 'zone-456', 'proxied': True},
}
r = push(cf_cfg, 'A', '1.2.3.4')
check('cloudflare fields ok', r.get('ok') is True, repr(r))
check('cloudflare used token & zone', any('zone-456' in c['url'] and c['headers'].get('Authorization') == 'Bearer cf-tok-123' for c in http_calls), repr(http_calls))
check('cloudflare did not mutate original cfg', 'api_token' not in cf_cfg and 'zone_id' not in cf_cfg, repr(cf_cfg))

# 2. Aliyun: credentials stored inside cfg['fields']
http_calls.clear()
ali_cfg = {
    'provider': 'aliyun',
    'domain': 'example.com',
    'subdomain': 'home',
    'fields': {'access_key_id': 'ak-1', 'access_key_secret': 'sk-2'},
}
r = push(ali_cfg, 'A', '1.2.3.4')
check('aliyun fields ok', r.get('ok') is True, repr(r))

# 3. DNSPod: token stored inside cfg['fields']
http_calls.clear()
pod_cfg = {
    'provider': 'dnspod',
    'domain': 'example.com',
    'subdomain': 'home',
    'fields': {'token': '12345,abcdef'},
}
r = push(pod_cfg, 'A', '1.2.3.4')
check('dnspod fields ok', r.get('ok') is True, repr(r))

# 4. No-IP (dyndns_style): user/pass stored inside cfg['fields']
http_calls.clear()
noip_cfg = {
    'provider': 'noip',
    'domain': 'example.com',
    'subdomain': 'home',
    'fields': {'user': 'alice', 'pass': 'secret'},
}
r = push(noip_cfg, 'A', '1.2.3.4')
check('noip fields ok', r.get('ok') is True, repr(r))

# 5. Custom URL: token/user/pass stored inside cfg['fields']
http_calls.clear()
cust_cfg = {
    'provider': 'custom',
    'domain': 'example.com',
    'url4': 'https://ddns.example.com/update?ip={ip}&t={token}',
    'fields': {'token': 'tok999'},
}
r = push(cust_cfg, 'A', '1.2.3.4')
check('custom fields token substituted', r.get('ok') is True and any('t=tok999' in c['url'] for c in http_calls), repr((r, http_calls)))

# 6. Legacy top-level keys remain supported
http_calls.clear()
legacy_cfg = {
    'provider': 'cloudflare',
    'domain': 'example.com',
    'subdomain': 'home',
    'api_token': 'legacy-tok',
    'zone_id': 'legacy-zone',
}
r = push(legacy_cfg, 'A', '1.2.3.4')
check('legacy top-level keys still work', r.get('ok') is True, repr(r))

print('\nTotal failed:', len(fails))
sys.exit(1 if fails else 0)
