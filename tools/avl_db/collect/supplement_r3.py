# -*- coding: utf-8 -*-
"""3차 보완(2026-12-02): 부분 형명 정리와 새로 받은 공식 자료의 제품 행 추가.
실행: python supplement_r3.py <입력 final_rows.json.gz> <출력 final_rows.json.gz>
        [--parts parts.json ...] [--drop drop.json] [--docs <입력 final_docs> <출력 final_docs.json>]
        [--extras-docs <입력 extras_docs> <출력 extras_docs.json>] [--report 보고서.txt]

1. 삼성전기 카탈로그의 `…#` 형명: `#`은 11번째 자리(포장 코드, MLCC_2512.pdf 8쪽 코드표)다. 삼성전기 제품 검색 목록도 포장 코드 없이
   14자리로 싣는다. 같은 14자리 형명이 목록에 있으면 카탈로그 행의 특징(용도·신뢰성 등급)을 목록 행에 옮기고 카탈로그 행은 뺀다.
   없으면 `#`만 떼고 비고에 적는다.
2. MPS `…-xxxx`: 카탈로그에 인쇄된 꼬리(`-AEC1`)를 되살리고 `형명 미특정`으로 표시한다(xxxx 옵션 코드표가 문서에 없음).
3. STM32 공개 데이터의 RefName(`…x`, `(4-6)`)은 코드표가 데이터에 없어 펼치지 않고 `형명 미특정`으로 표시한다.
4. `--parts`: 제조사 공식 PDF·웹 목록에서 새로 뽑은 행(별도 대조를 통과한 것만). PDF 문서는 `R14/` 아래 경로로 적는다
   (references/R14_Vendor_Guides_Supplement). 같은 형명이 이미 있으면 새 행은 넣지 않고, 기존 행의 빈 핵심 칸만 새 값으로 채운다.
   Coilcraft AEC-Q200 브로슈어의 값 없는 계열 행은 같은 계열의 형명 행이 생기면 그 행들에 AEC-Q200 표기를 옮기고 지운다.
5. 핵심 칸이 비면 `— 문서에 없음`을 적는다(1차 규칙과 같음).
"""
import argparse
import collections
import copy
import gzip
import io
import json
import re

CORE = {'Resistor': ['resistance'], 'Capacitor': ['capacitance', 'voltage'], 'Inductor': ['inductance', 'i_rated', 'dcr', 'size'],
        'MCU': ['core', 'flash', 'freq_max', 'packages'], 'MOSFET': ['vds', 'rds_on', 'id', 'package'], 'Diode': ['v_rrm', 'i_f', 'package'],
        'Power_IC': ['topology', 'vin', 'iout', 'package'], 'Driver_IC': ['channels', 'package'], 'Sensor': ['range', 'interface'],
        'Wireless_IC': ['standard'], 'Connector': ['positions', 'pitch', 'mounting']}
NODOC = '— 문서에 없음'
OPEN = '형명 미특정'
AEC_DOC = 'Inductor/Coilcraft/Coilcraft_AEC-Q200_Qualified_Components_2026-03.pdf'
TODAY = '2026-12-02'


def load(p):
    return json.load(gzip.open(p, 'rt', encoding='utf-8')) if p.endswith('.gz') else json.load(io.open(p, encoding='utf-8'))


def blank(v):
    return v is None or str(v).strip() == '' or str(v).startswith('—')


def add_note(r, s, front=False):
    n = r.get('note') or ''
    r['note'] = (s + ('; ' + n if n else '')) if front else ((n + '; ' if n else '') + s)


ap = argparse.ArgumentParser()
ap.add_argument('src')
ap.add_argument('dst')
ap.add_argument('--parts', nargs='*', default=[])
ap.add_argument('--drop')
ap.add_argument('--r14', help='references/R14_Vendor_Guides_Supplement (Coilcraft `_` 각주를 읽는다)')
ap.add_argument('--docs', nargs=2)
ap.add_argument('--extras-docs', nargs=2)
ap.add_argument('--report')
A = ap.parse_args()
rows = load(A.src)
stat = collections.Counter()
rep = []

# ---- 1. 삼성전기 `#` ----
sam = {r['part_number']: r for r in rows if r['vendor'] == 'Samsung_EM' and r.get('part_number') and '#' not in r['part_number']}
keep = []
for r in rows:
    pn = r.get('part_number') or ''
    if r['vendor'] == 'Samsung_EM' and '#' in pn:
        base = pn.replace('​', '').rstrip('#')
        t = sam.get(base)
        page = '%s p.%s' % (r['doc'].split('/')[-1], r['page'])
        if t:
            f = (r['specs'].get('features') or '').strip()
            if f:
                tf = t['specs'].get('features')
                t['specs']['features'] = (tf + '; ' if tf else '') + f
            for k, v in r['specs'].items():
                if blank(t['specs'].get(k)) and not blank(v):
                    t['specs'][k] = v
            add_note(t, '카탈로그(%s)에 %s로 실림(#=포장 코드 자리, 8쪽 코드표)' % (page, pn.replace('​', '')))
            stat['삼성 # 행을 제품 검색 목록 행에 합침'] += 1
            continue
        r = copy.deepcopy(r)
        r['part_number'] = base
        add_note(r, '카탈로그 표기 %s: #은 11번째 자리 포장 코드(8쪽 코드표). 삼성전기 제품 검색 목록과 같은 14자리로 적음' % pn.replace('​', ''), True)
        stat['삼성 # 떼고 14자리로 둠'] += 1
    keep.append(r)
rows = keep

# ---- 2·3. MPS xxxx, STM32 RefName ----
for r in rows:
    pn = r.get('part_number') or ''
    if r['vendor'] == 'MPS' and re.search(r'-xxxx$', pn, re.I):
        m = re.search(r'카탈로그 표기 (\S+?-xxxx-\S+?)(;|$)', r.get('note') or '')
        if m:
            r['part_number'] = m.group(1)
        add_note(r, OPEN + '(xxxx: 옵션 코드. 카탈로그에 코드표가 없음)', True)
        stat['MPS 형명 미특정 표시'] += 1
    elif r['vendor'] == 'STMicroelectronics' and r['domain'] == 'MCU' and (pn.endswith('x') or 'x' in pn[-3:] or '(' in pn):
        why = 'x=온도·포장 코드' + (', (a-b)=플래시 코드 묶음' if '(' in pn else '') + '. 공개 데이터에 코드표가 없음'
        add_note(r, OPEN + '(' + why + ')', True)
        stat['STM32 형명 미특정 표시'] += 1

# ---- 4. 새 행 ----
drop = set()
if A.drop:
    drop = {tuple(x) for x in load(A.drop)}           # [[vendor, part_number or series, doc], ...]
index = {}
for i, r in enumerate(rows):
    if r.get('part_number'):
        index[(r['domain'], r['vendor'], r['part_number'].upper())] = i
new_docs, new_rows = [], []
for p in A.parts:
    d = load(p)
    for doc in d.get('docs', []):
        new_docs.append(doc)
    for x in d.get('rows', []):
        key = (x['vendor'], x.get('part_number') or x['series'], x['doc'])
        if key in drop:
            stat['대조 실패로 뺀 새 행'] += 1
            continue
        x = copy.deepcopy(x)
        if x['doc'].lower().endswith('.pdf') and not x['doc'].startswith('R14/'):
            x['doc'] = 'R14/' + x['doc']
        x.setdefault('agent', 'r3:' + p.replace('\\', '/').split('/')[-1])
        x['specs'] = {k: v for k, v in (x.get('specs') or {}).items() if v not in (None, '')}
        x['level'] = '부품번호' if x.get('part_number') else '계열'
        x.setdefault('verify', '쪽 일치')
        new_rows.append(x)


# ---- 4a. Coilcraft 데이터시트의 `_` 자리: 각주 "When ordering, specify … codes"가 정한 코드로 푼다 ----
#   마지막 `_` = 포장 코드. 각주의 기계 장착 릴 코드(C=7″, D=13″, 트레이는 빈칸)마다 한 행. B(완전 릴 미만)는 수량 옵션이라 펼치지 않는다.
#   그 앞의 `_` = 허용오차 코드. 행의 허용오차 칸(예 `10,5`)과 각주 코드표(J=5%, K=10% …)가 모두 있을 때만 허용오차마다 한 행.
_doc_cache = {}


def cc_doc(path):
    if path not in _doc_cache:
        import fitz
        D = fitz.open(path)
        _doc_cache[path] = ([p.get_text() for p in D], re.sub(r'\s+', ' ', ' '.join(p.get_text() for p in D)))
    return _doc_cache[path]


def cc_expand(x):
    pages, full = cc_doc(A.r14.rstrip('/\\') + '/' + x['doc'][4:])
    pn = x['part_number']
    pk = {}
    for m in re.finditer(r'\b([A-Z]) = ([^=]{0,70}?)((?:7|13)″) ?machine[- ]*\s*ready reel', full):
        pk.setdefault(m.group(1), m.group(3) + ' 릴')
    if re.search(r'Packaging: Blank In trays', full):
        pk[''] = '트레이'
    slots = [i for i, ch in enumerate(pn) if ch == '_']
    if not pk or slots[-1] != len(pn) - 1:
        return None, '포장 코드 각주를 읽지 못함'
    tolv = [None]
    if len(slots) == 2:
        mt = re.search(r'Tolerance: (.{0,60}?)\(', full)
        codes = {int(v): k for k, v in re.findall(r'([A-Z]) = (\d+)%', mt.group(1))} if mt else {}
        pg = pages[int(str(x['page']).split('-')[0]) - 1]
        mm = re.search(re.escape(pn) + r'\s+[\d.]+\s+(\d{1,2}(?:,\d{1,2})+)\b', pg)
        if not codes or not mm:
            return None, '허용오차 칸이나 코드표를 읽지 못함'
        tl = [int(t) for t in mm.group(1).split(',')]
        if any(t not in codes for t in tl):
            return None, '각주에 없는 허용오차 %s' % tl
        tolv = [(codes[t], t) for t in tl]
    elif len(slots) > 2:
        return None, '빈자리가 셋 이상'
    out = []
    for tv in tolv:
        for code, what in sorted(pk.items()):
            s = list(pn)
            s[slots[-1]] = code
            if tv:
                s[slots[0]] = tv[0]
            n = copy.deepcopy(x)
            n['part_number'] = ''.join(s)
            feat = ('허용오차 ±%d%%; ' % tv[1] if tv else '') + '포장 %s' % what
            f0 = n['specs'].get('features')
            n['specs']['features'] = feat + ('; ' + f0 if f0 else '')
            add_note(n, '주문 코드로 조립(p.%s 표 각주: 인쇄 형명 %s의 `_`를 %s 코드로 교체)' % (x['page'], pn, '허용오차·포장' if tv else '포장'), True)
            n['verify'] = '주문 코드 조합'
            out.append(n)
    return out, None


if A.r14:
    nr = []
    for x in new_rows:
        if x['vendor'] == 'Coilcraft' and '_' in (x.get('part_number') or '') and x['doc'].startswith('R14/'):
            got, why = cc_expand(x)
            if got:
                nr += got
                stat['Coilcraft `_` 형명 → 주문 코드 조합 행'] += len(got)
                stat['Coilcraft `_` 원본 행'] += 1
                continue
            add_note(x, OPEN + '(`_` 자리: ' + why + ')', True)
            stat['Coilcraft `_` 미해결'] += 1
        nr.append(x)
    new_rows = nr

added, filled, seen_new = [], collections.Counter(), set()
for x in new_rows:
    k = (x['domain'], x['vendor'], (x.get('part_number') or '').upper())
    if x.get('part_number') and k in seen_new:
        stat['새 자료 안에서 같은 형명이 겹쳐 하나만 둠 %s' % x['vendor']] += 1
        rep.append('겹친 형명: %s %s (%s p.%s)' % (x['vendor'], x['part_number'], x['doc'].split('/')[-1], x.get('page')))
        continue
    if x.get('part_number') and k in index:
        t = rows[index[k]]
        got = []
        for c in CORE.get(x['domain'], []):
            if blank(t['specs'].get(c)) and not blank(x['specs'].get(c)):
                t['specs'][c] = x['specs'][c]
                got.append(c)
        if got:
            add_note(t, '채운 값 근거(%s): %s p.%s' % (', '.join(got), x['doc'].split('/')[-1], x.get('page')))
            filled[x['vendor']] += len(got)
        stat['이미 있는 형명이라 새 행은 넣지 않음'] += 1
        rep.append('이미 있는 형명: %s %s (기존 %s, 새 %s p.%s, 채운 칸 %s)' % (x['vendor'], x['part_number'], t['doc'].split('/')[-1], x['doc'].split('/')[-1], x.get('page'), ','.join(got) or '없음'))
        continue
    if x.get('part_number'):
        seen_new.add(k)
    added.append(x)
    stat['새 행 %s' % x['vendor']] += 1
for v, n in filled.items():
    stat['기존 행의 빈 핵심 칸을 새 자료로 채움 %s' % v] += n

# Coilcraft AEC 계열 행 → 같은 계열 형명 행에 AEC 표기를 옮기고 지움
aec_rows = [i for i, r in enumerate(rows) if r['vendor'] == 'Coilcraft' and r['doc'] == AEC_DOC and not r.get('part_number')]
remove = set()
for i in aec_rows:
    s = rows[i]['series']
    pat = re.compile('^' + re.escape(s).replace('x', '[0-9A-Z]') + r'(?=[-_ /]|$)', re.I)
    hit = [x for x in added if x['vendor'] == 'Coilcraft' and x.get('part_number') and (x['series'].upper() == s.upper() or pat.match(x['part_number']))]
    if not hit:
        continue
    for x in hit:
        if not x['specs'].get('aec'):
            x['specs']['aec'] = 'AEC-Q200'
            add_note(x, 'AEC-Q200: Coilcraft AEC-Q200 브로슈어 p.%s의 계열 표기' % rows[i]['page'])
    remove.add(i)
    stat['Coilcraft AEC 계열 행을 형명 행으로 대체'] += 1
rows = [r for i, r in enumerate(rows) if i not in remove] + added

# ---- 5. 빈 핵심 칸 표지 ----
for r in added:
    for c in CORE.get(r['domain'], []):
        if r['specs'].get(c) in (None, ''):          # '— 해당 없음'처럼 이유를 적은 칸은 그대로 둔다
            r['specs'][c] = NODOC
            stat['새 행의 빈 핵심 칸(문서에 없음)'] += 1

# ---- 문서 정보 ----
if A.extras_docs:
    ex = load(A.extras_docs[0])
    have = {e['file'] for e in ex}
    for d in new_docs:
        f = d['file'] if not d['file'].lower().endswith('.pdf') or d['file'].startswith('R14/') else 'R14/' + d['file']
        if f in have:
            continue
        dom, ven = (f[4:] if f.startswith('R14/') else f).split('/')[:2]
        ex.append({'domain': dom, 'vendor': ven, 'file': f, 'title': d.get('title') or f.split('/')[-1], 'doc_type': 'Official PDF' if f.lower().endswith('.pdf') else 'Official web list',
                   'doc_date': d.get('doc_date') or '', 'pages': d.get('pages') or 0, 'source_url': d.get('source_url', ''),
                   'policy': '제조사 공식 자료(%s 받음, 3차 보완)' % TODAY, 'agent_note': d.get('note', '')})
        have.add(f)
    io.open(A.extras_docs[1], 'w', encoding='utf-8').write(json.dumps(ex, ensure_ascii=False))
if A.docs:
    docs = load(A.docs[0])
    cnt = collections.Counter((r['domain'], r['doc'], r['level']) for r in rows)
    known = {(d['domain'], d['doc']) for d in docs}
    for d in docs:
        k = (d['domain'], d['doc'])
        d['rows'] = sum(v for (dm, dc, _), v in cnt.items() if (dm, dc) == k)
        d['individual'] = cnt[k + ('부품번호',)] + cnt[k + ('사양 조합',)]
        d['series_only'] = cnt[k + ('계열',)]
    for (dm, dc) in sorted({(r['domain'], r['doc']) for r in added} - known):
        nd = next((x for x in new_docs if dc.endswith(x['file'])), {})
        docs.append({'domain': dm, 'doc': dc, 'vendor': dc.split('/')[-2], 'note': nd.get('note', ''), 'agent': 'r3',
                     'rows': sum(v for (a, b, _), v in cnt.items() if (a, b) == (dm, dc)), 'individual': cnt[(dm, dc, '부품번호')], 'series_only': cnt[(dm, dc, '계열')]})
    io.open(A.docs[1], 'w', encoding='utf-8').write(json.dumps(docs, ensure_ascii=False))

rep.append('입력 → 출력 %d행' % len(rows))
rep += ['%s: %d' % kv for kv in sorted(stat.items())]
print('\n'.join(rep))
if A.report:
    io.open(A.report, 'w', encoding='utf-8').write('\n'.join(rep) + '\n')
with gzip.open(A.dst, 'wt', encoding='utf-8') as f:
    json.dump(rows, f, ensure_ascii=False, separators=(',', ':'))
