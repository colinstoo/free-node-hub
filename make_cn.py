#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''
把「本机实测可用」的白名单套到全量聚合结果上，生成真正能用的订阅。

verify-keys.txt 由本地 local-verify/verify.py 生成，每行：
    指纹 协议 服务器 端口
指纹 = md5(去掉 #名字 的节点 URI)[:10]，用来精确指认某一条节点（同一服务器上常有多个凭证不同的节点）。

为什么不用 pool.txt：pool.txt 是均衡取样的子集，节点会随源变化进出，
白名单里的节点经常“这一轮没被抽到”，生成的订阅就会莫名其妙变少。
所以这里重新把 sources.txt 全部抓一遍，在全量去重结果里匹配白名单。

产物：
  sub-cn / sub-cn.txt  —— 只含白名单命中节点（按本地实测延迟排序）
  sub / sub.txt / clash.yaml —— 命中数 >= 10 时，直接用白名单结果覆盖，让客户端订阅就是“能用的那批”
'''
import base64
import hashlib
import os
import sys

from build import build_clash, collect, fetch, load_sources, to_uri_text, with_name


def fingerprint(uri):
    return hashlib.md5(uri.split('#')[0].encode('utf-8')).hexdigest()[:10]


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as f:
        return [l.strip() for l in f if l.strip()]


def write(path, text):
    with open(path, 'w', encoding='utf-8', newline=chr(10)) as f:
        f.write(text)


def write_sub(prefix, nodes):
    uris = [with_name(n['uri'], n['name']) for n in nodes]
    plain = chr(10).join(uris)
    if plain:
        plain += chr(10)
    write(prefix + '.txt', plain)
    write(prefix, base64.b64encode(plain.encode('utf-8')).decode() if plain else '')


def main():
    keys = read_lines('verify-keys.txt')
    if not keys:
        print('没有 verify-keys.txt，跳过')
        return 0
    order = [k.split()[0] for k in keys if k.split()]

    all_lines = []
    for url in load_sources():
        try:
            text = to_uri_text(fetch(url))
            all_lines += [l for l in text.splitlines() if l.strip()]
        except Exception as e:
            print('[skip] %s (%s)' % (url, str(e)[:60]))
    nodes = collect(all_lines)

    by_fp = {fingerprint(n['uri']): n for n in nodes}
    picked = [by_fp[fp] for fp in order if fp in by_fp]
    missing = len(order) - len(picked)
    print('全量 %d 个节点；白名单 %d 条，命中 %d 条，缺失 %d 条'
          % (len(nodes), len(order), len(picked), missing))

    if not picked:
        print('白名单一条都没命中，保持上一轮订阅不动')
        return 0

    write_sub('sub-cn', picked)
    if len(picked) >= 10:
        write_sub('sub', picked)
        write('clash.yaml', build_clash(picked))
        print('主订阅 sub / sub.txt / clash.yaml 已替换为白名单结果')
    else:
        print('命中太少，只更新 sub-cn')
    return 0


if __name__ == '__main__':
    sys.exit(main())
