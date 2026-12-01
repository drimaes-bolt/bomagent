# -*- coding: utf-8 -*-
"""부품번호 안의 빈자리(Coilcraft `_`, TDK `#`)를 문서 각주가 정한 코드로 채운다(DEC-21).
실행: python derive_placeholder_pn.py <입력 final_rows.json[.gz]> <출력 final_rows.json.gz> --r13 <R13 폴더> [--docs <입력 final_docs.json[.gz]> <출력 final_docs.json>] [--report 보고서.txt]

- Coilcraft Short Form: "replace underscore in part number with the proper tolerance code: J = 5%, K = 10% …" 각주(펼침면마다 하나).
  행의 허용오차 칸(예 `5,3,2`)을 쪽의 글자 좌표로 읽고, 허용오차마다 한 행으로 푼다. 허용오차 칸이 없는 표는 머리글의 `±5%`를 쓴다.
- TDK DeltaCap: "Available either as B3230*A****A*** series (…) or …B*** series (…). Please replace # with the right character" 각주.
  `#`을 A와 B 두 형식으로 푼다.
읽지 못한 행은 그대로 두고 사유를 비고에 적는다. 이미 인쇄된 형명과 같은 것은 만들지 않는다."""
import argparse
import collections
import copy
import gzip
import io
import json
import re

import fitz

CC_DOC = 'Inductor/Coilcraft/Coilcraft_Short_Form_Catalog_NA_2026-11.pdf'
TDK_DOC = 'Capacitor/TDK/TDK_PowerQuality_Solutions_Product_Profile_2025-09.pdf'
TAG = '주문 코드 조합'


def load(p):
    return json.load(gzip.open(p, 'rt', encoding='utf-8')) if p.endswith('.gz') else json.load(io.open(p, encoding='utf-8'))


ap = argparse.ArgumentParser()
ap.add_argument('src')
ap.add_argument('dst')
ap.add_argument('--r13', required=True)
ap.add_argument('--docs', nargs=2)
ap.add_argument('--report')
A = ap.parse_args()
rows = load(A.src)

cc = fitz.open(A.r13.rstrip('/\\') + '/' + CC_DOC)
words_cache, legend_cache = {}, {}


def words(p):
    if p not in words_cache:
        words_cache[p] = cc[p - 1].get_text('words')
    return words_cache[p]


def legend(p):
    """쪽의 각주 → {허용오차(%): 코드}. 각주는 펼침면의 한쪽에만 있어 다음 쪽, 앞 쪽 순으로 찾는다"""
    if p not in legend_cache:
        out = None
        for q in (p, p + 1, p - 1):
            if not 1 <= q <= len(cc):
                continue
            t = re.sub(r'\s+', ' ', cc[q - 1].get_text())
            m = re.search(r'proper tolerance code: (.{0,80}?)\(e\.g\.', t)
            if m:
                pairs = re.findall(r'([A-Z]) = (\d+)%', m.group(1))
                if pairs:
                    out = ({int(v): k for k, v in pairs}, q)
                    break
        legend_cache[p] = out
    return legend_cache[p]


def doc_legend():
    """문서 전체 각주에서 한 코드로만 정해진 허용오차 → (코드, 쪽)"""
    if 'all' not in legend_cache:
        found = collections.defaultdict(dict)
        for q in range(1, len(cc) + 1):
            m = re.search(r'proper tolerance code: (.{0,80}?)\(e\.g\.', re.sub(r'\s+', ' ', cc[q - 1].get_text()))
            if m:
                for k, v in re.findall(r'([A-Z]) = (\d+)%', m.group(1)):
                    found[int(v)].setdefault(k, q)
        legend_cache['all'] = {t: next(iter(c.items())) for t, c in found.items() if len(c) == 1}
    return legend_cache['all']


def tolerances(p, pn):
    """그 부품 줄의 허용오차 목록. → ([5, 3, 2], None) 또는 (None, 사유)
    쉼표로 나열한 칸(5,3,2)은 그 자체가 허용오차 칸이다. 값이 하나뿐이면 바로 위의 `tolerance` 머리글 칸이나 머리글의 `±5%`로 읽는다"""
    W = words(p)
    hits = [w for w in W if w[4] == pn]
    if not hits:
        return None, '쪽에서 부품번호 줄을 찾지 못함'
    h = hits[0]
    yc = (h[1] + h[3]) / 2
    line = sorted((w for w in W if abs((w[1] + w[3]) / 2 - yc) < 2.4 and h[2] - 1 < w[0] < h[2] + 150), key=lambda w: w[0])
    merged = []                                       # `30, 20`처럼 빈칸을 두고 적은 목록은 이어 붙인다
    for w in line:
        if merged and re.match(r'^(\d{1,2},)+$', merged[-1][4]) and re.match(r'^\d{1,2}(,\d{1,2})*,?\*?$', w[4]) and w[0] - merged[-1][2] < 6:
            m = merged[-1]
            merged[-1] = (m[0], m[1], w[2], m[3], m[4] + w[4])
        else:
            merged.append(tuple(w[:5]))
    line = merged
    for w in line:
        if re.match(r'^\d{1,2}(,\d{1,2})+\*?$', w[4]):
            return [int(x) for x in w[4].rstrip('*').split(',')], None
    near = [w for w in W if w[3] < h[1] + 1 and h[0] - 5 < w[0] < h[2] + 150]
    heads = [w for w in near if w[4].lower().startswith('tolerance')]
    if heads:
        hd = max(heads, key=lambda w: w[3])
        for w in line:
            if re.match(r'^\d{1,2}\*?$', w[4]) and abs(w[0] - hd[0]) < 12:
                return [int(w[4].rstrip('*'))], None
    pm = [w for w in near if re.match(r'^±\d{1,2}%$', w[4])]
    if pm:
        hd = max(pm, key=lambda w: w[3])
        return [int(re.findall(r'\d+', hd[4])[0])], None
    return None, '허용오차 칸을 읽지 못함'


printed = {(r['domain'], r['vendor'], r['part_number'].upper()) for r in rows if r.get('part_number')}
seen, out, stat, fails = set(), [], collections.Counter(), collections.defaultdict(list)


def emit(r, pn, feature, note):
    k = (r['domain'], r['vendor'], pn.upper())
    if k in printed:
        stat[r['vendor'] + ' 인쇄된 형명과 같아 뺌'] += 1
        return
    if k in seen:
        stat[r['vendor'] + ' 같은 형명 합침'] += 1
        return
    seen.add(k)
    n = copy.deepcopy(r)
    n['part_number'] = pn
    n['level'] = '부품번호'
    f = n['specs'].get('features')
    n['specs']['features'] = (feature + '; ' + f) if f else feature
    n['note'] = note + ('; ' + r['note'] if r.get('note') else '')
    n['verify'] = TAG
    out.append(n)
    stat[r['vendor'] + ' 조립한 형명 행'] += 1


for r in rows:
    pn = r.get('part_number') or ''
    if r['vendor'] == 'Coilcraft' and r['doc'] == CC_DOC and '_' in pn:
        p = int(re.findall(r'\d+', str(r['page']))[0])
        lg = legend(p)
        tl, why = tolerances(p, pn)
        if not lg:
            why = '허용오차 코드 각주를 찾지 못함'
        elif tl and any(t not in lg[0] and t not in doc_legend() for t in tl):
            why = '각주에 없는 허용오차 %s' % tl
        if why:
            n = copy.deepcopy(r)
            n['note'] = '`_` 자리 미해결: ' + why + ('; ' + r['note'] if r.get('note') else '')
            out.append(n)
            fails['Coilcraft ' + why.split(' [')[0]].append((p, pn))
            continue
        stat['Coilcraft 원본 행'] += 1
        for t in tl:
            if t in lg[0]:
                code, where = lg[0][t], 'p.%d 각주' % lg[1]
            else:   # 그 쪽 각주에 빠진 코드는 같은 문서의 다른 각주가 한 가지로 정한 코드를 쓴다
                code, q = doc_legend()[t]
                where = 'p.%d 각주에 %d%%가 없어 p.%d 각주' % (lg[1], t, q)
                stat['Coilcraft 다른 쪽 각주의 코드 사용'] += 1
            emit(r, pn.replace('_', code), '허용오차 ±%d%%' % t, '주문 코드로 조립(%s: `_`를 허용오차 코드 %s=%d%%로 교체)' % (where, code, t))
        continue
    if r['vendor'] == 'TDK' and r['doc'] == TDK_DOC and re.match(r'^B3230\dA\d{4}#\d{3}$', pn):
        three = pn.startswith('B32304')
        stat['TDK 원본 행'] += 1
        for code, kind in (('A', ('3' if three else '2') + '단자·내장 저항'), ('B', ('6' if three else '4') + '단자·플러그인 세라믹 저항')):
            emit(r, pn.replace('#', code), kind, '주문 코드로 조립(p.%s 각주 1: `#`을 %s로 교체)' % (r['page'], code))
        continue
    out.append(r)

if A.docs:
    docs = load(A.docs[0])
    cnt = collections.Counter((x['domain'], x['doc'], x['level']) for x in out)
    for d in docs:
        if d['doc'] in (CC_DOC, TDK_DOC):
            k = (d['domain'], d['doc'])
            d['rows'] = sum(v for (dm, dc, _), v in cnt.items() if (dm, dc) == k)
            d['individual'] = cnt[k + ('부품번호',)] + cnt[k + ('사양 조합',)]
            d['series_only'] = cnt[k + ('계열',)]
    io.open(A.docs[1], 'w', encoding='utf-8').write(json.dumps(docs, ensure_ascii=False))

rep = ['입력 %d행 → 출력 %d행' % (len(rows), len(out))] + ['%s: %d' % kv for kv in sorted(stat.items())]
for k, v in fails.items():
    rep.append('미해결 %s: %d  예 %s' % (k, len(v), v[:6]))
print('\n'.join(rep))
if A.report:
    io.open(A.report, 'w', encoding='utf-8').write('\n'.join(rep) + '\n')
with gzip.open(A.dst, 'wt', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
