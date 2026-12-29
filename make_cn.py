#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''
把「本机实测可用」的白名单应用到候选池，生成 sub-cn。

verify-keys.txt 由本地 local-verify/verify.py 生成，每行：
    指纹 协议 服务器 端口
指纹 = md5(去掉 #名字 的节点 URI)[:10]，用来精确指认某一条节点（同一服务器上常有多个凭证不同的节点）。

云端每 6 小时跑一次本脚本：白名单里的节点只要还在池子里，就会重新出现在 sub-cn 里，
所以订阅能自己保鲜；白名单里的节点彻底消失时，sub-cn 会变小，需要重新在本地跑 verify.py。
'''
import base64
import hashlib
import os
import sys


def fingerprint(uri):
    return hashlib.md5(uri.split('#')[0].encode('utf-8')).hexdigest()[:10]


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as f:
        return [l.strip() for l in f if l.strip()]


def main():
    keys = read_lines('verify-keys.txt')
    if not keys:
        print('没有 verify-keys.txt，跳过 sub-cn 生成')
        return 0
    pool = read_lines('pool.txt')

    # 白名单顺序即为本地实测的延迟顺序（最快的在前）
    order = [k.split()[0] for k in keys if k.split()]
    seen = {}
    for uri in pool:
        fp = fingerprint(uri)
        if fp in order and fp not in seen:
            seen[fp] = uri

    picked = [seen[fp] for fp in order if fp in seen]
    missing = [fp for fp in order if fp not in seen]
    plain = chr(10).join(picked)
    if plain:
        plain += chr(10)
    with open('sub-cn.txt', 'w', encoding='utf-8', newline=chr(10)) as f:
        f.write(plain)
    with open('sub-cn', 'w', encoding='utf-8', newline=chr(10)) as f:
        f.write(base64.b64encode(plain.encode('utf-8')).decode() if plain else '')

    print('sub-cn：白名单 %d 条，命中 %d 条，缺失 %d 条'
          % (len(order), len(picked), len(missing)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
