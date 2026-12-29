#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''
本地端到端验证：用 mihomo 内核把每个候选节点真的连一遍，只留下能出网的。

和 build.py 的区别：
  build.py 在 GitHub 机房做 TCP 端口探测（只能说明端口开放）；
  本脚本在你自己的网络上做真实代理请求（HTTP 请求经节点访问 gstatic）。
  只有这一步过了，节点在你这里才算能用。

用法：
    python verify.py                    # 默认拉仓库里的 pool.txt
    python verify.py --file pool.txt    # 用本地文件
    python verify.py --url <订阅地址>    # 指定任意订阅
    python verify.py --top 60           # 只保留最快 60 个
    python verify.py --timeout 5000     # 单节点超时毫秒

产物：sub-cn（base64，导入客户端用）、sub-cn.txt（明文）、verify-report.json
前置：把 mihomo.exe 放到 local-verify/tools/ 下。
'''
import argparse
import base64
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from build import clean_name, to_clash, to_uri_text  # noqa: E402

DEFAULT_URL = ('https://gh-proxy.com/https://raw.githubusercontent.com/'
               'colinstoo/free-node-hub/main/pool.txt')
TEST_URL = 'https://www.gstatic.com/generate_204'
API_PORT = 17899
MIXED_PORT = 17890


def load_uris(args):
    if args.file:
        with open(args.file, 'rb') as f:
            raw = f.read()
    else:
        req = urllib.request.Request(args.url, headers={'User-Agent': 'verify.py'})
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
    text = to_uri_text(raw)
    return [l.strip() for l in text.splitlines() if l.strip()]


def build_nodes(uris):
    nodes, seen = [], set()
    for i, uri in enumerate(uris, 1):
        name = clean_name(uri, i)
        item = to_clash({'uri': uri, 'name': name})
        if not item:
            continue
        key = (item.get('type'), item.get('server'), item.get('port'), name)
        if key in seen:
            continue
        seen.add(key)
        nodes.append({'uri': uri, 'name': name, 'clash': item})
    return nodes


def render_config(proxies):
    cfg = {
        'mixed-port': MIXED_PORT,
        'allow-lan': False,
        'mode': 'rule',
        'log-level': 'silent',
        'ipv6': False,
        'external-controller': '127.0.0.1:%d' % API_PORT,
        'secret': '',
        'proxies': proxies,
        'rules': ['MATCH,DIRECT'],
    }
    return json.dumps(cfg, ensure_ascii=False, indent=2)


def cfg_ok(core, workdir, proxies):
    '''用 mihomo -t 验证一份配置能否被内核接受。'''
    path = os.path.join(workdir, 'test.yaml')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(render_config(proxies))
    try:
        out = subprocess.run([core, '-t', '-d', workdir, '-f', path],
                             capture_output=True, timeout=90)
        return out.returncode == 0, (out.stderr or b'').decode('utf-8', 'ignore')[-300:]
    except Exception as e:
        return False, str(e)


def filter_supported(core, workdir, nodes, chunk=120):
    '''批量验证内核是否能解析；整块失败就逐条挑出坏节点。'''
    good = []
    for start in range(0, len(nodes), chunk):
        part = nodes[start:start + chunk]
        ok, err = cfg_ok(core, workdir, [n['clash'] for n in part])
        if ok:
            good.extend(part)
            continue
        for n in part:
            single_ok, _ = cfg_ok(core, workdir, [n['clash']])
            if single_ok:
                good.append(n)
        tail = err.strip().splitlines()
        print('  [warn] 这一块有内核不认的节点，已逐条筛选：%s'
              % (tail[-1] if tail else ''), flush=True)
    return good


def wait_api(deadline=25):
    end = time.time() + deadline
    while time.time() < end:
        try:
            with urllib.request.urlopen('http://127.0.0.1:%d/version' % API_PORT, timeout=1) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.4)
    return False


def probe(name, timeout):
    url = ('http://127.0.0.1:%d/proxies/%s/delay?timeout=%d&url=%s'
           % (API_PORT, urllib.parse.quote(name, safe=''), timeout,
              urllib.parse.quote(TEST_URL, safe='')))
    try:
        with urllib.request.urlopen(url, timeout=timeout / 1000.0 + 5) as r:
            data = json.loads(r.read().decode('utf-8', 'ignore'))
        if isinstance(data.get('delay'), int):
            return data['delay']
    except Exception:
        pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default=DEFAULT_URL)
    ap.add_argument('--file', default='')
    ap.add_argument('--core', default=os.path.join('tools', 'mihomo.exe'))
    ap.add_argument('--timeout', type=int, default=5000, help='单节点超时毫秒')
    ap.add_argument('--workers', type=int, default=24)
    ap.add_argument('--top', type=int, default=0, help='只保留最快 N 个，0 表示全留')
    args = ap.parse_args()

    core = os.path.abspath(args.core)
    if not os.path.exists(core):
        print('找不到内核：%s（把 mihomo.exe 放到 tools/ 下）' % core)
        return 2

    uris = load_uris(args)
    nodes = build_nodes(uris)
    print('输入 %d 条 -> 可映射为 Clash 的 %d 个节点' % (len(uris), len(nodes)), flush=True)

    workdir = tempfile.mkdtemp(prefix='verify-')
    nodes = filter_supported(core, workdir, nodes)
    print('内核可用节点：%d' % len(nodes), flush=True)
    if not nodes:
        print('没有可测试的节点')
        return 1

    cfg_path = os.path.join(workdir, 'config.yaml')
    with open(cfg_path, 'w', encoding='utf-8') as f:
        f.write(render_config([n['clash'] for n in nodes]))

    flags = 0
    if os.name == 'nt':
        flags = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.Popen([core, '-d', workdir, '-f', cfg_path],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=flags)
    try:
        if not wait_api():
            print('内核 API 没起来，检查端口占用（%d）' % API_PORT)
            return 1
        print('内核已就绪，开始真实代理测试（%d 并发）...' % args.workers, flush=True)

        results, done = [], 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(probe, n['name'], args.timeout): n for n in nodes}
            for fut in concurrent.futures.as_completed(futures):
                node = futures[fut]
                delay = fut.result()
                done += 1
                if done % 50 == 0:
                    print('  已测 %d/%d' % (done, len(nodes)), flush=True)
                if delay is not None:
                    node['delay'] = delay
                    results.append(node)

        results.sort(key=lambda x: x['delay'])
        if args.top:
            results = results[:args.top]
        print('真实可用：%d / %d' % (len(results), len(nodes)), flush=True)

        by_proto = {}
        for n in results:
            k = n['clash']['type']
            by_proto[k] = by_proto.get(k, 0) + 1

        plain = chr(10).join(n['uri'] for n in results)
        if plain:
            plain += chr(10)
        with open('sub-cn.txt', 'w', encoding='utf-8', newline=chr(10)) as f:
            f.write(plain)
        with open('sub-cn', 'w', encoding='utf-8', newline=chr(10)) as f:
            f.write(base64.b64encode(plain.encode('utf-8')).decode())

        report = {
            'generated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'input': len(nodes),
            'usable': len(results),
            'by_protocol': by_proto,
            'fastest': [{'name': n['name'], 'type': n['clash']['type'],
                         'delay': n['delay']} for n in results[:15]],
        }
        with open('verify-report.json', 'w', encoding='utf-8', newline=chr(10)) as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

        print('协议分布：%s' % json.dumps(by_proto, ensure_ascii=False))
        print('最快 5 个：')
        for n in results[:5]:
            print('  %4d ms  %-8s %s' % (n['delay'], n['clash']['type'], n['name']))
        print('产物：sub-cn / sub-cn.txt / verify-report.json')
        return 0 if results else 1
    finally:
        proc.terminate()
        time.sleep(1)


if __name__ == '__main__':
    sys.exit(main())
