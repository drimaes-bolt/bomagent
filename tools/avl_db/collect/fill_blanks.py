# -*- coding: utf-8 -*-
"""부품번호·핵심값이 빈 행을 확보한 자료로 채우고, 채울 수 없는 핵심값에는 이유 표지를 적는다.
실행: python fill_blanks.py <입력 final_rows.json.gz> <출력 final_rows.json.gz> --te <Connectors_excel.zip> --onsemi <extract_onsemi.py 결과.json>
        --patch <patch.json> [--patch ...] [--docs <입력 final_docs.json.gz> <출력 final_docs.json>] [--report 보고서.txt]

입력은 derive_walsin_pn.py·derive_rohm_panasonic_pn.py까지 끝난 병합 행이다. patch.json의 idx는 이 입력의 행 번호라서 같은 입력에만 적용한다.
1) 패치: PDF 문서를 다시 읽어 만든 값(fill)·새 부품번호 행(new_rows)·대체되는 계열 행(remove)·채울 수 없는 칸(na). 비공개 AVL_DB/_private/patches/에 둔다.
2) Coilcraft: AEC-Q200 목록(시리즈 이름만 있음)의 시리즈가 Short Form 카탈로그에 부품번호·값으로 있으면 그 부품번호 행에 AEC-Q200을 표시하고 시리즈 행을 합친다.
3) onsemi: 현재 변환기로 다시 읽은 내보내기에서 새로 나온 값을 채운다.  4) STM32: 같은 계열(Line)의 XML이 모두 같은 최대 클럭이면 빈 부품에 적는다.
5) TE: 핀 수·피치·실장 방식 열이 빈 부품은 같은 데이터 피드의 다른 열(신호·전원 핀 수, 포트 수, PCB 실장 방법 등)에서 채운다.
마지막에도 빈 핵심 칸에는 `— 해당 없음`(그 품목에 없는 항목) 또는 `— 문서에 없음`(확보한 자료에 값이 없음)을 적는다. 값을 추정하거나 만들지 않는다."""
import argparse
import collections
import gzip
import io
import json
import re
import warnings
import zipfile

NA, NODOC = '— 해당 없음', '— 문서에 없음'
CORE = {'Resistor': ['resistance'], 'Capacitor': ['capacitance', 'voltage'], 'Inductor': ['inductance', 'i_rated', 'dcr', 'size'],
        'MCU': ['core', 'flash', 'freq_max', 'packages'], 'MOSFET': ['vds', 'rds_on', 'id', 'package'], 'Diode': ['v_rrm', 'i_f', 'package'],
        'Power_IC': ['topology', 'vin', 'iout', 'package'], 'Driver_IC': ['channels', 'package'], 'Sensor': ['range', 'interface'],
        'Wireless_IC': ['standard'], 'Connector': ['positions', 'pitch', 'mounting']}
CC_AEC = 'Inductor/Coilcraft/Coilcraft_AEC-Q200_Qualified_Components_2026-03.pdf'
CC_SF = 'Inductor/Coilcraft/Coilcraft_Short_Form_Catalog_NA_2026-11.pdf'
TE_DOC = 'Connector/TE_Connectivity/TE_Product_Information_Files_Connectors'
ST_DOC = 'MCU/STMicroelectronics/STM32_open_pin_data'


def load(p):
    return json.load(gzip.open(p, 'rt', encoding='utf-8')) if p.endswith('.gz') else json.load(io.open(p, encoding='utf-8'))


def has(r, k):
    return bool(str((r.get('specs') or {}).get(k) or '').strip())


def add_note(r, text):
    r['note'] = (text + '; ' + r['note']) if r.get('note') else text


ap = argparse.ArgumentParser()
ap.add_argument('src')
ap.add_argument('dst')
ap.add_argument('--te')
ap.add_argument('--onsemi')
ap.add_argument('--patch', action='append', default=[])
ap.add_argument('--docs', nargs=2)
ap.add_argument('--report')
A = ap.parse_args()

rows = load(A.src)
N = len(rows)
stat = collections.Counter()
removed, new_rows, na_why = {}, [], {}

# 1) 패치
fixed, refs = set(), collections.defaultdict(set)
for p in A.patch:
    d = load(p)
    tag = p.replace('\\', '/').split('/')[-1]
    for f in d.get('fill', []):
        r = rows[f['idx']]
        changed = filled = False
        for k, v in f['set'].items():
            v = str(v).strip()
            if k == 'part_number':
                if v:
                    r['part_number'], r['level'] = v, '부품번호'
                    filled = True
                    stat['패치: 부품번호'] += 1
                continue
            sp = r.setdefault('specs', {})
            if not v:                       # 빈 문자열은 잘못 들어간 값을 지운다는 뜻
                if sp.pop(k, None) is not None:
                    changed = True
                    stat['패치: 잘못된 값 지움'] += 1
                continue
            if has(r, k):
                if str(sp[k]) == v:
                    continue
                changed = True
                stat['패치: 값 정정(' + ('핵심' if k in CORE.get(r['domain'], []) else '그 밖') + ')'] += 1
            else:
                filled = True
                stat['패치: 빈 값 채움(' + ('핵심' if k in CORE.get(r['domain'], []) else '그 밖') + ')'] += 1
            sp[k] = v
        if changed:
            fixed.add(f['idx'])
        if (filled or changed) and r.get('verify') == '이름·쪽 일치':
            r['verify'] = '쪽 일치'
        if filled or changed:               # 행의 쪽·문서와 다른 곳에서 가져온 값은 비고에 근거를 남긴다
            other = f.get('doc') if str(f.get('doc') or '').endswith('.pdf') and f.get('doc') != r['doc'] else None
            pg = str(f.get('page') or '')
            if other or (pg and not set(re.findall(r'\d+', pg)) <= set(re.findall(r'\d+', str(r.get('page') or '')))):
                refs[f['idx']].add((other.split('/')[-1][:-4] + ' ' if other else '') + ('p.' + pg if pg else ''))
            if '접미' in str(f.get('evidence')):
                refs[f['idx']].add('접미(PBF·TRPBF 등)를 뺀 같은 기본 품번의 값')
    for x in d.get('new_rows', []):
        x = dict(x)
        rep = x.pop('replaces_idx', None)
        if rep is not None:
            removed.setdefault(rep, '부품번호 행으로 대체')
        x.setdefault('agent', 'fill-2026-11-30')
        new_rows.append(x)
        stat['패치: 새 부품번호 행'] += 1
    for x in d.get('remove', []):
        removed.setdefault(x['idx'], x.get('reason') or tag)
    for x in d.get('na', []):
        na_why[(x['idx'], x['key'])] = NA if x.get('why') == 'na' else NODOC

for i, rs in refs.items():
    add_note(rows[i], '채운 값 근거: ' + ', '.join(sorted(rs))[:70])
for i in fixed:
    add_note(rows[i], '원문 재대조로 값 정정(2026-11-30)')
stat['패치: 값을 정정한 행'] = len(fixed)

# 2) Coilcraft AEC-Q200 시리즈 행 → Short Form 부품번호 행
sf = collections.defaultdict(list)
for i, r in enumerate(rows):
    if r['vendor'] == 'Coilcraft' and r['doc'] == CC_SF and r.get('part_number'):
        sf[r['series']].append(i)


def cc_match(name):
    """AEC 목록의 시리즈 표기 → Short Form 부품번호 행 번호. 표기에 있는 와일드카드(x)와 묶음(/)만 푼다"""
    n = name.strip().rstrip('*').strip()
    if n == 'MSS5131/H':
        parts = ['MSS5131', 'MSS5131H']
    else:
        parts = [x.strip() for x in n.split('/')]
    hit = []
    for q in parts:
        if q in sf:
            hit += sf[q]
            continue
        m = re.match(r'^(.*?\d)x+(V?)$', q)          # XEL401x, MLC12xx, SER20xx, RA68xx, XEL401xV
        if m:
            pre, suf = m.group(1), m.group(2)
            for s, ids in sf.items():
                if s.startswith(pre) and (s.endswith(suf) if suf else True) and re.match(re.escape(pre) + r'\d', s):
                    hit += ids
            continue
        if q == 'CMA':                                # 목록은 계열 이름만, Short Form은 크기별 계열(CMA1305 …)
            for s, ids in sf.items():
                if re.match(r'^CMA\d', s):
                    hit += ids
        elif q in ('SLC7530', 'SLC7649'):             # Short Form은 S(단일)·D(듀얼) 접미 계열
            for s, ids in sf.items():
                if re.match(q + r'[SD]', s):
                    hit += ids
        elif q in ('UA8013', 'UA8014'):               # Short Form 계열은 UA801x, 부품번호가 UA8013…
            hit += [i for ids in sf.values() for i in ids if rows[i]['part_number'].startswith(q)]
    return sorted(set(hit))


for i, r in enumerate(rows):
    if r['vendor'] != 'Coilcraft' or r['doc'] != CC_AEC or r.get('part_number'):
        continue
    ids = cc_match(r['series'])
    if not ids:
        stat['Coilcraft AEC 시리즈: Short Form에 없음'] += 1
        continue
    for j in ids:
        t = rows[j]
        sp = t.setdefault('specs', {})
        if not sp.get('aec'):
            sp['aec'] = 'AEC-Q200'
        if not sp.get('temp') and r['specs'].get('temp'):
            sp['temp'] = r['specs']['temp']
        if 'AEC 목록' not in (t.get('note') or ''):
            add_note(t, 'AEC-Q200·온도는 Coilcraft AEC 목록(2026-03)의 시리즈 표기')
            stat['Coilcraft 부품번호 행에 AEC 목록 표시'] += 1
    removed[i] = 'Coilcraft AEC 시리즈 행: 같은 시리즈 부품번호 행에 합침'
    stat['Coilcraft AEC 시리즈 행 합침'] += 1

# 3) onsemi 다시 읽기
if A.onsemi:
    fresh = {(x['doc'], x['part_number']): x['specs'] for x in load(A.onsemi)['rows']}
    for r in rows:
        if r['vendor'] != 'onsemi':
            continue
        for k, v in fresh.get((r['doc'], r.get('part_number')), {}).items():
            if not has(r, k):
                r['specs'][k] = v
                stat['onsemi 다시 읽어 채움'] += 1

# 4) STM32 같은 계열의 최대 클럭
line = collections.defaultdict(set)
for r in rows:
    if r['doc'] == ST_DOC and has(r, 'freq_max'):
        line[r['series']].add(r['specs']['freq_max'])
for r in rows:
    if r['doc'] == ST_DOC and not has(r, 'freq_max') and len(line.get(r['series'], ())) == 1:
        r['specs']['freq_max'] = next(iter(line[r['series']]))
        add_note(r, '최대 클럭은 같은 계열(Line)의 다른 부품 XML 값')
        stat['STM32 계열 값으로 클럭 채움'] += 1

# 5) TE 다른 열
if A.te:
    import openpyxl
    warnings.filterwarnings('ignore')
    want = {r['part_number']: r for r in rows if r['doc'] == TE_DOC and not all(has(r, k) for k in CORE['Connector'])}
    z = zipfile.ZipFile(A.te)
    for name in sorted(n for n in z.namelist() if n.endswith('_Attributes.xlsx')):
        wb = openpyxl.load_workbook(io.BytesIO(z.read(name)), read_only=True)
        ws = wb.active
        ws.reset_dimensions()
        it = ws.iter_rows(values_only=True)
        hdr = list(next(it))
        for line_ in it:
            if not line_ or line_[0] is None:
                continue
            d = {h: str(v).strip() for h, v in zip(hdr, line_) if h and v is not None and str(v).strip() not in ('', '-', '—', 'N/A')}
            r = want.get(d.get('TE Part Number'))
            if r is None:
                continue
            got = []
            if not has(r, 'positions'):
                parts = [d[c] + ' (' + u + ')' for c, u in (('Number of Signal Positions', '신호'), ('Number of Power Positions', '전원'), ('Number of Circuits', '회로'),
                                                            ('Number of Poles', '극'), ('Number of Coaxial Contacts', '동축'), ('Number of Ports', '포트'))
                         if d.get(c) and d[c] != '0']
                if parts:
                    r['specs']['positions'] = ' + '.join(parts[:3])
                    got.append('핀 수')
            if not has(r, 'pitch'):
                for c in ('Power Contact Centerline', 'RF Contact Spacing', 'Product Spacing'):
                    if c == 'Product Spacing' and r['type'] != 'Modular Terminal Blocks':
                        continue
                    try:
                        mm = float(d.get(c, '')) * 25.4
                    except ValueError:
                        continue
                    if mm >= 0.25:
                        v = ('%.2f' % mm).rstrip('0').rstrip('.')
                        r['specs']['pitch'] = v + (' (단자대 간격)' if c == 'Product Spacing' else '')
                        got.append('피치')
                        break
            if not has(r, 'mounting'):
                v = d.get('Termination Method to PCB') or d.get('PCB Mounting Style') or d.get('Product Mount Type') or (('DIN Rail ' + d['DIN Rail Mounting Type']) if d.get('DIN Rail Mounting Type') else None)
                if v:
                    r['specs']['mounting'] = v
                    got.append('실장')
            if got:
                add_note(r, 'TE 다른 열에서 채움: ' + '·'.join(got))
                for g in got:
                    stat['TE 다른 열로 ' + g + ' 채움'] += 1

# 마지막: 남은 빈 핵심 칸의 이유
te_cov = collections.defaultdict(lambda: [0, 0])
for r in rows:
    if r['doc'] == TE_DOC:
        for k in CORE['Connector']:
            c = te_cov[(r['type'], k)]
            c[0] += 1
            c[1] += has(r, k)


def why(i, r, k):
    if i is not None and (i, k) in na_why:
        return na_why[(i, k)]
    d = r['doc']
    if d == TE_DOC:   # 그 소분류 부품 가운데 값이 있는 비율이 2% 미만이면 그 품목에 없는 항목으로 본다
        n, f = te_cov[(r['type'], k)]
        return NA if f < n * 0.02 else NODOC
    if r['vendor'] == 'onsemi':
        t = d.rsplit('_', 1)[-1]
        if k == 'i_f' and t in ('diode-zener', 'diode-esd'):
            return NA
        if k == 'iout' and t in ('pic-offline-controllers', 'pic-dcdc-controllers', 'pic-pfc', 'pic-secondary-side'):
            return NA
    return NODOC


out = []
marks = collections.Counter()
for i, r in enumerate(rows + new_rows):
    idx = i if i < N else None
    if idx is not None and idx in removed:
        stat['삭제(대체·합침)'] += 1
        continue
    sp = r.setdefault('specs', {})
    for k in CORE.get(r['domain'], []):
        if not has(r, k):
            sp[k] = why(idx, r, k)
            marks[(r['domain'], k, sp[k])] += 1
    out.append(r)

rep = ['입력 %d행 → 출력 %d행 (삭제 %d, 새 행 %d)' % (N, len(out), len(removed), len(new_rows))]
rep += ['%s: %d' % kv for kv in sorted(stat.items())]
rep.append('--- 남은 빈 핵심 칸(분류 · 항목 · 이유) ---')
rep += ['%7d  %s %s %s' % (n, d, k, v) for (d, k, v), n in sorted(marks.items())]
rep.append('표지 합계: ' + ', '.join('%s %d' % (v, sum(n for (_, _, x), n in marks.items() if x == v)) for v in (NA, NODOC)))
print('\n'.join(rep))
if A.report:
    io.open(A.report, 'w', encoding='utf-8').write('\n'.join(rep) + '\n')

if A.docs:   # 문서별 행 수 갱신
    docs = load(A.docs[0])
    cnt = collections.Counter((r['domain'], r['doc'], r['level']) for r in out)
    known = {(x['domain'], x['doc']) for x in docs}
    for x in docs:
        k = (x['domain'], x['doc'])
        x['rows'] = sum(v for (dm, dc, _), v in cnt.items() if (dm, dc) == k)
        x['individual'] = cnt[k + ('부품번호',)] + cnt[k + ('사양 조합',)]
        x['series_only'] = cnt[k + ('계열',)]
    for dm, dc, _ in cnt:
        if (dm, dc) not in known:
            print('문서 메모 없음:', dm, dc)
    io.open(A.docs[1], 'w', encoding='utf-8').write(json.dumps(docs, ensure_ascii=False))
with gzip.open(A.dst, 'wt', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
