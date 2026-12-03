# -*- coding: utf-8 -*-
"""match_mbom.py가 찾은 거래처 카탈로그(AVL) 후보를 SS_SKPRT_MBOM.xlsx와 시연 목업 DATA에 넣는다.

무엇을 하나
- M-BOM 시트 비고(V열): 후보가 있는 행과 재구매 경로 행에 `[S0-카탈로그] …`를 붙인다. 다시 돌려도 한 번만 붙는다.
- 시트 '카탈로그 추천': 대상 행마다 후보 1~5와 선택 칸(드롭다운: 미선택 · 후보N · 해당 없음), 선택한 제품(수식).
- 시트 '카탈로그 후보': 후보마다 사양 대조·확인 필요·출처 문서.
- 목업(선택): DATA.mbom.rows의 비고를 엑셀과 같게 고치고 DATA.mbom.cat에 후보 데이터를 넣는다.

실행: python -I apply_mbom_catalog.py <cat.json> <SS_SKPRT_MBOM.xlsx> [<목업 html>] [--backup <폴더>]
원본 엑셀은 --backup 폴더에 먼저 복사한다(git에도 원본이 있다).
"""
import io
import json
import os
import re
import shutil
import sys
from copy import copy
from datetime import date

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

TAG = '[S0-카탈로그]'
STRIP = re.compile(r'(?:\s*/\s*)?\[S0-카탈로그\][^\[]*$')
KIND_TXT = {'new': '신규 발번 제안', 'hold': '발번 보류', 'reuse0': '재사용 · 재고 0(사용 이력)'}


def safe(s):
    return str(s or '').replace('[', '(').replace(']', ')')


def cand_name(c):
    return safe(f"{c['v']} {c['pn']}" if c['pn'] else f"{c['v']} {c['series']} 계열")


def buy_txt(b):
    return f"{safe(b['v'])} {safe(b['pn'])}" if b['pn'] else f"{safe(b['v'])} {safe(b['series'])} 계열"


def note_of(rec):
    c, b = rec['c'], rec.get('buy')
    r0 = rec['kind'] == 'reuse0'
    if not c:
        return f"{TAG} 재구매 경로 · 같은 형명이 거래처 카탈로그(AVL)에 있다: {buy_txt(b)}" if b else None
    head = '다봄 추천' if rec.get('rec') == 0 else '우선 검토'
    if r0:
        return (f"{TAG} 재고 0 사용 이력 · 기존 코드 재구매가 우선 · 단종·납기에 대비한 대체 후보 {len(c)}건({head}: {cand_name(c[0])} · {c[0]['lvt']})"
                + (f" · 재구매 경로: 같은 형명이 거래처 카탈로그에 있다({buy_txt(b)})" if b else '') + " · 선택 대기('해당 없음' = 기존 코드로 재구매)")
    return f"{TAG} 사내 재고 없음 · 거래처 카탈로그(AVL) 후보 {len(c)}건({head}: {cand_name(c[0])} · {c[0]['lvt']}) · 최종 선택 대기('해당 없음' 포함)"


def with_note(old, add):
    base = STRIP.sub('', str(old or '')).strip()
    if not add:
        return base or None
    return f'{base} / {add}' if base else add


def chk_txt(chk):
    return ' / '.join(f'{x[0]}: {x[1]} → {x[2]} {x[3]}' for x in chk)


# ------------------------------------------------------------------ 엑셀
def apply_xlsx(cat, path):
    wb = openpyxl.load_workbook(path)
    ws = wb['M-BOM']
    rows = cat['rows']
    hd, dc = ws.cell(1, 1), ws.cell(3, 22)
    notes = {}
    for i in range(0, ws.max_row - 1):
        r = i + 2
        if ws.cell(r, 1).value is None:
            continue
        rec = rows.get(str(i))
        add = note_of(rec) if rec else None
        old = ws.cell(r, 22).value
        new = with_note(old, add)
        if (old or None) != new:
            ws.cell(r, 22).value = new
        notes[i] = new

    for name in ('카탈로그 추천', '카탈로그 후보'):
        if name in wb.sheetnames:
            del wb[name]

    def head_style(cell):
        cell.font, cell.fill, cell.border, cell.alignment = copy(hd.font), copy(hd.fill), copy(hd.border), Alignment(horizontal='center', vertical='center', wrap_text=True)

    def body_style(cell, wrap=False):
        cell.font, cell.border = copy(dc.font), copy(hd.border)
        cell.alignment = Alignment(vertical='top', wrap_text=wrap)

    # --- 카탈로그 추천
    s1 = wb.create_sheet('카탈로그 추천')
    s1['A1'] = '거래처 카탈로그(AVL) 추천 · KK16 SS_SKPRT M-BOM(1차) S0'
    s1['A1'].font = Font(name=dc.font.name, size=11, bold=True)
    s1['A2'] = (f"규칙: 사내 재고가 없는 신규 발번·발번 보류 행과, 재고가 0인 사용 이력 행(단종·납기 악화 대비)에서 거래처 카탈로그를 찾는다(맞추기 순위 4, DEC-13). 재고 0 사용 이력 행은 기존 코드 재구매가 우선이고, 같은 형명은 재구매 경로로 적고 대체 후보에서는 뺀다. "
                f"단가·재고·납기는 판정에 쓰지 않는다(DEC-03). 형명은 만들지 않는다(DEC-19·21). AVL 기준 {cat.get('asOf', '')} · tools/avl_db/match_mbom.py")
    s1['A3'] = "쓰는 법: '선택' 열에서 후보 번호 또는 '해당 없음'을 고른다. 모든 후보가 대체 조건을 채우는 것은 아니다. 피치처럼 기판 패턴을 바꾸는 값이 원 부품과 다르면 '해당 없음'이다. 재고 0 사용 이력 행의 '해당 없음'은 기존 코드로 재구매한다는 뜻이고, 후보를 고르면 신규 품목 등록 또는 승인 대체로 처리한다(기존 코드·자품명은 바꾸지 않는다). 제조사 확정은 자재/구매가 견적 때 한다(R01 2.2). M-BOM 행·ERP 코드는 [가상], 후보 제품과 사양은 제조사 공개 자료다."
    for a in ('A2', 'A3'):
        s1[a].font = Font(name=dc.font.name, size=9)
        s1[a].alignment = Alignment(wrap_text=True, vertical='top')
    s1.merge_cells('A2:Q2'); s1.merge_cells('A3:Q3')
    s1.row_dimensions[2].height = 36; s1.row_dimensions[3].height = 42
    H = ['행(No)', '순번', '자품번', '자품명(현재)', '규격', '맞추기 결과', '구분', '찾은 조건', '후보 수',
         '후보1', '후보2', '후보3', '후보4', '후보5', '선택', '선택한 제품', '메모 · 후보 없음 사유']
    W = [7, 6, 15, 22, 40, 18, 12, 40, 7, 34, 34, 34, 34, 34, 12, 34, 50]
    HR = 5
    for j, (h, w) in enumerate(zip(H, W), 1):
        c = s1.cell(HR, j, h); head_style(c)
        s1.column_dimensions[openpyxl.utils.get_column_letter(j)].width = w
    dvs = {}
    r = HR
    for key, rec in rows.items():
        i = int(key)
        r += 1
        no = i + 1
        cs = rec.get('c', [])
        r0 = rec['kind'] == 'reuse0'
        kind = KIND_TXT.get(rec['kind'], rec['kind'])
        part = '대체 후보' if cs else ('분류 없음' if not rec.get('want') else '후보 없음')
        cnt = len(cs)
        cand = []
        for n, c in enumerate(cs):
            t = f"{cand_name(c)} · {c['lvt']}"
            if n == 0:
                t += ' · 다봄 추천' if rec.get('rec') == 0 else ' · 우선 검토'
            cand.append(t)
        memo = [rec.get('none', '')] if not cs else []
        if rec.get('buy'):
            memo.append(f"재구매 경로: 같은 형명이 카탈로그에 있다({buy_txt(rec['buy'])})")
        if r0:
            memo.append('기존 ERP 코드·자품명은 바꾸지 않는다. 해당 없음 = 기존 코드로 재구매')
        memo = ' / '.join(x for x in memo if x)
        vals = [no, rec.get('seq', ''), ws.cell(i + 2, 10).value, rec['mpn'], ws.cell(i + 2, 12).value, kind, part, rec.get('want', ''), cnt]
        vals += (cand + [''] * 5)[:5]
        for j, v in enumerate(vals, 1):
            c = s1.cell(r, j, v); body_style(c, wrap=j in (5, 8) or 10 <= j <= 14)
        sel = s1.cell(r, 15); body_style(sel)
        res = s1.cell(r, 16); body_style(res, wrap=True)
        mc = s1.cell(r, 17, memo); body_style(mc, wrap=True)
        if cs:
            sel.value = '미선택'
            sel.fill = PatternFill('solid', fgColor='FFFFF2CC')
            n = len(cs)
            if n not in dvs:
                opts = ['미선택'] + [f'후보{k}' for k in range(1, n + 1)] + ['해당 없음']
                dv = DataValidation(type='list', formula1='"' + ','.join(opts) + '"', allow_blank=False, showDropDown=False)
                dv.error, dv.errorTitle = '목록에서 고른다: 미선택 · 후보 번호 · 해당 없음', '선택 값'
                dv.prompt, dv.promptTitle = '후보 번호 또는 해당 없음을 고른다', '카탈로그 선택'
                s1.add_data_validation(dv)
                dvs[n] = dv
            dvs[n].add(sel.coordinate)
            res.value = f'=IF(O{r}="해당 없음","해당 없음",IF(LEFT(O{r},2)="후보",INDEX(J{r}:N{r},1,VALUE(MID(O{r},3,1))),""))'
        else:
            sel.value = '—'
    s1.freeze_panes = s1.cell(HR + 1, 5)
    s1.auto_filter.ref = f'A{HR}:Q{r}'

    # --- 카탈로그 후보
    s2 = wb.create_sheet('카탈로그 후보')
    H2 = ['행(No)', '순번', '자품명(현재)', '후보', '수준', '다봄 추천', '제조사', '부품번호', '계열', '제품 유형', '행 구분', '사양 대조(BOM → 후보, = 같음 · ↑ 나음 · ≈ 근사 · ? 문서에 없음)', '확인 필요', '요약 사양', '출처 문서', '원문 대조']
    W2 = [7, 6, 22, 7, 10, 10, 20, 24, 24, 20, 9, 70, 60, 50, 50, 14]
    for j, (h, w) in enumerate(zip(H2, W2), 1):
        c = s2.cell(1, j, h); head_style(c)
        s2.column_dimensions[openpyxl.utils.get_column_letter(j)].width = w
    r2 = 1
    for key, rec in rows.items():
        for n, c in enumerate(rec['c']):
            r2 += 1
            vals = [int(key) + 1, rec.get('seq', ''), rec['mpn'], f'후보{n + 1}', c['lvt'],
                    ('다봄 추천' if rec.get('rec') == 0 else '우선 검토') if n == 0 else '', c['vn'] or c['v'], c['pn'] or '— 계열 행(형명 없음)',
                    c['series'], c['type'], c['row'], chk_txt(c['chk']), ' / '.join(c['need']), c['sum'], c['doc'], c['ver']]
            for j, v in enumerate(vals, 1):
                cc = s2.cell(r2, j, v); body_style(cc, wrap=j in (12, 13, 14, 15))
    s2.freeze_panes = 'D2'
    s2.auto_filter.ref = f'A1:P{r2}'
    wb.save(path)
    return notes


# ------------------------------------------------------------------ 목업
def apply_html(cat, notes, path):
    with io.open(path, encoding='utf-8', newline='') as f:
        lines = f.read().split('\n')
    k = next(n for n, l in enumerate(lines) if l.startswith('const DATA = '))
    raw = lines[k][len('const DATA = '):]
    cr = chr(13) if raw.endswith(chr(13)) else ''
    tail = (';' if raw.rstrip().endswith(';') else '') + cr
    body = raw.rstrip()[:-1] if tail else raw.rstrip()
    D = json.loads(body)
    assert json.dumps(D, ensure_ascii=False, separators=(',', ':')) == body, '다시 쓴 DATA가 원본과 다르다(직렬화 방식 확인)'
    mb = D['mbom']
    for i, row in enumerate(mb['rows']):
        if i in notes:
            row[15] = notes[i] or ''
    slim = {'asOf': cat.get('asOf', ''), 'rule': 'tools/avl_db/match_mbom.py', 'stats': cat['stats'], 'rows': {}}
    for key, rec in cat['rows'].items():
        rec = dict(rec)
        rec['c'] = [{x: c[x] for x in c if x not in ('vk',)} for c in rec['c']]
        slim['rows'][key] = rec
    mb['cat'] = slim
    lines[k] = 'const DATA = ' + json.dumps(D, ensure_ascii=False, separators=(',', ':')) + tail
    with io.open(path, 'w', encoding='utf-8', newline='') as f:
        f.write('\n'.join(lines))


def main(argv):
    bk = None
    if '--backup' in argv:
        n = argv.index('--backup'); bk = argv[n + 1]; argv = argv[:n] + argv[n + 2:]
    catp, xlsx = argv[0], argv[1]
    html = argv[2] if len(argv) > 2 else None
    cat = json.load(io.open(catp, encoding='utf-8'))
    if bk:
        os.makedirs(bk, exist_ok=True)
        dst = os.path.join(bk, os.path.basename(xlsx).replace('.xlsx', f'_before_catalog_{date.today():%Y%m%d}.xlsx'))
        if not os.path.exists(dst):
            shutil.copy2(xlsx, dst)
        print('backup', dst)
    notes = apply_xlsx(cat, xlsx)
    print('xlsx notes', sum(1 for v in notes.values() if v and TAG in v))
    if html:
        apply_html(cat, notes, html)
        print('html', html)


if __name__ == '__main__':
    main(sys.argv[1:])
