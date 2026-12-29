#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''
聚合公开免费节点订阅 -> 生成自己的订阅文件。

输入：sources.txt（每行一个订阅地址，支持 base64 订阅 / 明文 URI 列表）
输出：sub（base64，Karing/v2rayN/Shadowrocket 通用）、sub.txt（明文）、
      clash.yaml（Mihomo/Clash 内核用）、pool.txt（候选池，供本地 verify.py 真连测试）、
      meta.json（统计信息）

用法：
    python build.py            # 只抓取聚合
    python build.py --check    # 抓取后做 TCP 连通性探测，可用节点排前面
'''
import argparse
import base64
import concurrent.futures
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse, parse_qs, unquote

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0 Safari/537.36 Karing/1.2')
SCHEMES = ('vless://', 'vmess://', 'trojan://', 'ss://', 'hysteria2://', 'hy2://', 'tuic://')
BAD_HOST = re.compile('^(127[.]|10[.]|192[.]168[.]|0[.]0[.]0[.]0|localhost$|::1$)')
# 名字里出现的 URL 编码字符（斜杠等）直接用 urllib 解码，这里只做清洗
BAD_CHARS = (chr(34), chr(39), chr(10), chr(13), chr(9))


# ---------------------------------------------------------------- 抓取与解码
def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def looks_like_uris(text):
    return any(s in text for s in SCHEMES)


def b64decode_loose(text):
    s = ''.join(text.split())
    s += '=' * (-len(s) % 4)
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            return decoder(s).decode('utf-8', 'ignore')
        except Exception:
            continue
    return ''


def to_uri_text(raw_bytes):
    '''订阅内容可能是 base64 也可能是明文；Clash YAML 本脚本不解析。'''
    text = raw_bytes.decode('utf-8', 'ignore').strip()
    if not text:
        return ''
    if text.lstrip().startswith('proxies:') or 'proxy-groups:' in text:
        return ''
    if looks_like_uris(text):
        return text
    decoded = b64decode_loose(text)
    return decoded if looks_like_uris(decoded) else ''


def load_sources(path='sources.txt'):
    urls = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                urls.append(line)
    return urls


# ---------------------------------------------------------------- 节点解析
def node_identity(uri):
    '''返回 (去重键, host, port)；无法解析时返回 None。'''
    try:
        if uri.startswith('vmess://'):
            info = json.loads(b64decode_loose(uri[8:].split('#')[0]))
            host, port = info.get('add', ''), int(info.get('port') or 0)
            key = ('vmess', host, port, str(info.get('id', '')))
        else:
            u = urlparse(uri.split('#')[0])
            host, port = u.hostname or '', int(u.port or 0)
            key = (u.scheme, host, port, u.username or '')
        if not host or port <= 0 or BAD_HOST.match(host):
            return None
        return key, host, port
    except Exception:
        return None


def clean_name(uri, index):
    frag = uri.split('#', 1)[1] if '#' in uri else ''
    name = unquote(frag).strip()
    for ch in BAD_CHARS:
        name = name.replace(ch, ' ')
    name = ' '.join(name.split())
    if not name:
        name = 'node-%03d' % index
    return name[:48]


def collect(uri_lines):
    seen, nodes = set(), []
    for line in uri_lines:
        uri = line.strip()
        if not uri.startswith(SCHEMES):
            continue
        ident = node_identity(uri)
        if not ident:
            continue
        key, host, port = ident
        if key in seen:
            continue
        seen.add(key)
        nodes.append({'uri': uri, 'key': key, 'host': host, 'port': port})
    for i, n in enumerate(nodes, 1):
        n['name'] = clean_name(n['uri'], i)
    used = {}
    for n in nodes:
        base = n['name']
        if base in used:
            used[base] += 1
            n['name'] = '%s-%d' % (base, used[base])
        else:
            used[base] = 1
    return nodes


def with_name(uri, name):
    '''把 URI 的 #fragment 换成统一后的名字。'''
    base = uri.split('#')[0]
    return base + '#' + urllib.request.quote(name, safe='')


# ---------------------------------------------------------------- 连通性探测
def tcp_alive(host, port, timeout=2.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def check_alive(nodes, workers=64, timeout=2.5):
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(tcp_alive, n['host'], n['port'], timeout): n for n in nodes}
        for fut in concurrent.futures.as_completed(futures):
            futures[fut]['alive'] = bool(fut.result())
    return nodes


def select_balanced(nodes, limit):
    '''按协议轮流取样，避免某一种协议（例如 ss）把名额吃光。'''
    buckets = {}
    for n in nodes:
        buckets.setdefault(n['uri'].split('://')[0], []).append(n)
    keys = sorted(buckets.keys())
    picked, idx = [], 0
    while len(picked) < limit:
        added = False
        for k in keys:
            if idx < len(buckets[k]) and len(picked) < limit:
                picked.append(buckets[k][idx])
                added = True
        if not added:
            break
        idx += 1
    return picked


# ---------------------------------------------------------------- Clash 输出
def parse_query(uri):
    return {k: v[0] for k, v in parse_qs(urlparse(uri.split('#')[0]).query).items()}


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


def to_clash(node):
    '''URI -> Clash/Mihomo proxies 条目；不支持的协议返回 None。'''
    uri, name = node['uri'], node['name']
    if uri.startswith('vless://'):
        u = urlparse(uri.split('#')[0])
        p = parse_query(uri)
        item = {
            'name': name, 'type': 'vless', 'server': u.hostname, 'port': u.port,
            'uuid': u.username, 'udp': True,
            'tls': p.get('security') in ('tls', 'reality', 'xtls'),
            'skip-cert-verify': p.get('allowInsecure') in ('1', 'true'),
            'servername': p.get('sni') or p.get('peer') or u.hostname,
        }
        if p.get('flow'):
            item['flow'] = p['flow']
        if p.get('fp'):
            item['client-fingerprint'] = p['fp']
        if p.get('security') == 'reality' and p.get('pbk'):
            item['reality-opts'] = {'public-key': p['pbk']}
            if p.get('sid'):
                item['reality-opts']['short-id'] = p['sid']
        net = p.get('type', 'tcp')
        if net in ('ws', 'httpupgrade'):
            item['network'] = 'ws'
            opts = {'path': p.get('path', '/')}
            if p.get('host'):
                opts['headers'] = {'Host': p['host']}
            item['ws-opts'] = opts
        elif net == 'grpc':
            item['network'] = 'grpc'
            item['grpc-opts'] = {'grpc-service-name': p.get('serviceName', '')}
        else:
            item['network'] = 'tcp'
        return item
    if uri.startswith('vmess://'):
        info = json.loads(b64decode_loose(uri[8:].split('#')[0]))
        item = {
            'name': name, 'type': 'vmess', 'server': info.get('add'),
            'port': int(info.get('port') or 0), 'uuid': info.get('id'),
            'alterId': int(info.get('aid') or 0), 'cipher': info.get('scy') or 'auto',
            'udp': True,
            'tls': str(info.get('tls', '')).lower() in ('tls', 'true'),
        }
        if item['tls']:
            item['servername'] = info.get('sni') or info.get('host') or info.get('add')
        net = (info.get('net') or 'tcp').lower()
        if net == 'ws':
            item['network'] = 'ws'
            opts = {'path': info.get('path') or '/'}
            if info.get('host'):
                opts['headers'] = {'Host': info['host']}
            item['ws-opts'] = opts
        elif net == 'grpc':
            item['network'] = 'grpc'
            item['grpc-opts'] = {'grpc-service-name': info.get('path', '')}
        else:
            item['network'] = 'tcp'
        return item
    if uri.startswith('trojan://'):
        u = urlparse(uri.split('#')[0])
        p = parse_query(uri)
        item = {
            'name': name, 'type': 'trojan', 'server': u.hostname, 'port': u.port,
            'password': unquote(u.username or ''), 'udp': True,
            'sni': p.get('sni') or u.hostname,
            'skip-cert-verify': p.get('allowInsecure') in ('1', 'true'),
        }
        if p.get('type') == 'ws':
            item['network'] = 'ws'
            opts = {'path': p.get('path', '/')}
            if p.get('host'):
                opts['headers'] = {'Host': p['host']}
            item['ws-opts'] = opts
        return item
    if uri.startswith('ss://'):
        body = uri[5:].split('#')[0]
        m = re.match('^([^@]+)@([^:/]+):([0-9]+)', body)
        if m:
            cred, host, port = m.group(1), m.group(2), int(m.group(3))
            plain = unquote(cred)
            if ':' in plain:
                method, password = plain.split(':', 1)
            else:
                method, password = b64decode_loose(cred).split(':', 1)
        else:
            decoded = b64decode_loose(body)
            m2 = re.match('^(.+?):(.+)@([^:]+):([0-9]+)$', decoded)
            if not m2:
                return None
            method, password = m2.group(1), m2.group(2)
            host, port = m2.group(3), int(m2.group(4))
        return {'name': name, 'type': 'ss', 'server': host, 'port': port,
                'cipher': method, 'password': password, 'udp': True}
    return None


def build_clash(nodes):
    proxies = [p for p in (to_clash(n) for n in nodes) if p]
    if not proxies:
        return ''
    names = [p['name'] for p in proxies]
    lines = ['# 由 build.py 自动生成，请勿手改', 'mixed-port: 7890',
             'allow-lan: false', 'mode: rule', 'log-level: warning', 'proxies:']
    for p in proxies:
        lines.append('  - ' + dumps(p))
    lines += [
        'proxy-groups:',
        '  - name: 节点选择',
        '    type: select',
        '    proxies: ' + dumps(['自动选择'] + names),
        '  - name: 自动选择',
        '    type: url-test',
        '    url: https://www.gstatic.com/generate_204',
        '    interval: 300',
        '    tolerance: 50',
        '    proxies: ' + dumps(names),
        'rules:',
        '  - GEOIP,CN,DIRECT',
        '  - MATCH,节点选择',
    ]
    return chr(10).join(lines) + chr(10)


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='做 TCP 连通性探测')
    ap.add_argument('--timeout', type=int, default=2, help='探测超时秒数')
    ap.add_argument('--limit', type=int, default=400, help='订阅里最多保留节点数')
    ap.add_argument('--pool-limit', type=int, default=1500, help='候选池节点数上限')
    args = ap.parse_args()

    sources = load_sources()
    all_lines, stats = [], []
    for url in sources:
        t0 = time.time()
        try:
            text = to_uri_text(fetch(url))
            lines = [l for l in text.splitlines() if l.strip()]
            all_lines += lines
            stats.append({'source': url, 'ok': True, 'uris': len(lines),
                          'seconds': round(time.time() - t0, 1)})
            print('[ok]   %4d 条  %s' % (len(lines), url), flush=True)
        except (urllib.error.URLError, socket.timeout, OSError) as e:
            stats.append({'source': url, 'ok': False, 'error': str(e)[:120],
                          'seconds': round(time.time() - t0, 1)})
            print('[fail]         %s  (%s)' % (url, str(e)[:80]), flush=True)

    nodes = collect(all_lines)
    print('聚合完成：原始 %d 条 -> 去重后 %d 个节点' % (len(all_lines), len(nodes)), flush=True)

    if args.check and nodes:
        nodes = check_alive(nodes, timeout=args.timeout)
        alive = [n for n in nodes if n.get('alive')]
        dead = [n for n in nodes if not n.get('alive')]
        print('连通性探测：可用 %d / 不可用 %d' % (len(alive), len(dead)), flush=True)
        nodes = alive + dead

    # 候选池：给本地 verify.py 做端到端真连测试用（轮询取样，协议均衡）
    pool = select_balanced(nodes, args.pool_limit)
    uris_pool = [with_name(n['uri'], n['name']) for n in pool]
    if uris_pool:
        with open('pool.txt', 'w', encoding='utf-8', newline=chr(10)) as f:
            f.write(chr(10).join(uris_pool) + chr(10))

    nodes = select_balanced(nodes, args.limit)

    uris = [with_name(n['uri'], n['name']) for n in nodes]
    plain = chr(10).join(uris) + chr(10) if uris else ''
    with open('sub.txt', 'w', encoding='utf-8', newline=chr(10)) as f:
        f.write(plain)
    with open('sub', 'w', encoding='utf-8', newline=chr(10)) as f:
        f.write(base64.b64encode(plain.encode('utf-8')).decode() if uris else '')

    yaml = build_clash(nodes)
    if yaml:
        with open('clash.yaml', 'w', encoding='utf-8', newline=chr(10)) as f:
            f.write(yaml)

    scheme_count = {}
    for u in uris:
        key = u.split('://')[0]
        scheme_count[key] = scheme_count.get(key, 0) + 1
    meta = {
        'generated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'total': len(uris),
        'pool_total': len(uris_pool),
        'alive': sum(1 for n in nodes if n.get('alive')),
        'by_protocol': scheme_count,
        'sources': stats,
    }
    with open('meta.json', 'w', encoding='utf-8', newline=chr(10)) as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print('输出完成：%d 个节点（候选池 %d）-> sub / sub.txt / clash.yaml / pool.txt / meta.json'
          % (len(uris), len(uris_pool)))
    return 0 if uris else 1


if __name__ == '__main__':
    sys.exit(main())
