# -*- coding: utf-8 -*-
"""M-BOM 행마다 거래처 카탈로그(AVL 공급 제품) 후보를 찾는다. 맞추기 순위 4(DEC-13, MAT-11·MAT-14).

무엇을 하나
- 목업 데이터 줄(DATA)에서 M-BOM(`mbom`), 재고·사용 이력(`inventory`), KK16 발번 내역(`kk16codes`), AVL 공급 제품(`avl`)을 읽는다.
- 목업의 변환 판정(buildM)과 같은 규칙으로 행을 나눈다: 구조 · 재사용 · 신규 발번 · 발번 보류, 흡수 제안, 미실장, 사내 재고.
- 사내 품목으로 해결되지 않는 행(신규 발번 중 흡수 제안·재고가 없는 것, 발번 보류)만 카탈로그 후보를 찾는다.
  재고 0 사용 이력 행은 기존 코드 재구매가 먼저라(순위 2) 후보를 고르게 하지 않고, 같은 형명이 카탈로그에 있는지만 적는다(재구매 경로).
- 후보는 규칙으로만 고른다. 분류·크기·값·패키지처럼 바꾸면 회로·기판이 달라지는 칸은 같아야 하고(필수 조건),
  정격전압·허용오차·유전체·정격전력처럼 높거나 좁아도 되는 칸은 같거나 나은 것만 남긴다. BOM 규격이나 문서에 없는 칸은
  비교에서 빼고 '확인 필요'로 적는다. 모델 판정·단가·재고·납기는 쓰지 않는다(DEC-03·15).
- 형명은 만들지 않는다. 계열 행(형명 없음)은 계열로만 제시한다(DEC-19·21).

실행: python -I match_mbom.py <목업 html> <출력 json>
"""
import io
import json
import re
import sys
from collections import OrderedDict

AVL_OFF = 9
MAX_CAND = 5

# ------------------------------------------------------------------ 읽기
def load_data(path):
    with io.open(path, encoding='utf-8') as f:
        for line in f:
            if line.startswith('const DATA = '):
                body = line[len('const DATA = '):].rstrip().rstrip(';')
                return json.loads(body)
    raise SystemExit('DATA 줄이 없다')


def avl_items(avl):
    out = []
    for c in avl['cats']:
        S = c['S']
        keys = [k[0] for k in c['cols']]
        for ri, r in enumerate(c['rows']):
            rr = [x if (i < 2 or i == 5) else S[x] for i, x in enumerate(r)]
            v = c['vendors'][rr[0]]
            d = c['docs'][rr[5]]
            out.append({
                'cat': c['id'], 'ko': c['ko'], 'vk': v['k'], 'vs': v.get('short') or v['k'], 'vn': v['name'],
                'lv': rr[1], 'series': rr[2] or '', 'pn': rr[3] or '', 'type': rr[4] or '', 'page': rr[6] or '',
                'note': rr[7] or '', 'ver': rr[8] or '', 'doc': d,
                'sp': {k: (rr[AVL_OFF + i] or '') for i, k in enumerate(keys)},
            })
    return out


# ------------------------------------------------------------------ 값 해석
SI = {'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'µ': 1e-6, 'μ': 1e-6, 'm': 1e-3, 'k': 1e3, 'K': 1e3, 'M': 1e6, 'G': 1e9, '': 1}
NONE = lambda s: str(s or '').startswith('—')
def clean(s):
    return '' if NONE(s) else str(s or '').strip()


def f_num(s):
    m = re.search(r'-?\d+(?:\.\d+)?', str(s or ''))
    return float(m.group()) if m else None


def cap_val(s):
    """'10UF' '100NF' '5.1PF' '0.015µF' '10μF' '2.2nF' → F"""
    m = re.search(r'(\d+(?:\.\d+)?)\s*([pnuµμ])\s*F', str(s or ''), re.I)
    if not m:
        return None
    return float(m.group(1)) * SI[m.group(2).lower() if m.group(2) in 'PNU' else m.group(2)]


def ind_val(s):
    m = re.search(r'(\d+(?:\.\d+)?)\s*([pnuµμm]?)\s*H(?![A-Za-z])', str(s or ''), re.I)
    if not m:
        return None
    p = m.group(2)
    p = p.lower() if p in 'PNU' else p
    return float(m.group(1)) * SI[p]


def res_val(s):
    s = str(s or '')
    m = re.search(r'(\d+(?:\.\d+)?)\s*([mkKMG]?)\s*Ω', s)
    return float(m.group(1)) * SI[m.group(2)] if m else None


def res_ranges(s):
    """'1Ω~10MΩ, Jumper(0Ω)' → ([(1, 1e7)], jumper=True)"""
    s = str(s or '')
    rg = []
    for m in re.finditer(r'(\d+(?:\.\d+)?)\s*([mkKMG]?)\s*Ω\s*(?:~|to|-)\s*(\d+(?:\.\d+)?)\s*([mkKMG]?)\s*Ω', s):
        a = float(m.group(1)) * SI[m.group(2)]
        b = float(m.group(3)) * SI[m.group(4)]
        rg.append((min(a, b), max(a, b)))
    if not rg:
        v = res_val(s)
        if v:
            rg.append((v, v))
    jumper = bool(re.search(r'jumper|\b0\s*Ω|zero', s, re.I))
    return rg, jumper


def cap_ranges(s):
    s = str(s or '')
    rg = []
    for m in re.finditer(r'(\d+(?:\.\d+)?)\s*([pnuµμ])F\s*(?:~|to|-)\s*(\d+(?:\.\d+)?)\s*([pnuµμ])F', s):
        k1 = m.group(2); k2 = m.group(4)
        rg.append((float(m.group(1)) * SI[k1], float(m.group(3)) * SI[k2]))
    if not rg:
        v = cap_val(s)
        if v:
            rg.append((v, v))
    return rg


def pct_set(s):
    return sorted({float(x) for x in re.findall(r'±\s*(\d+(?:\.\d+)?)\s*%', str(s or ''))})


def pf_tol(s):
    m = re.search(r'±\s*(\d+(?:\.\d+)?)\s*pF', str(s or ''), re.I)
    return float(m.group(1)) if m else None


def watt(s):
    s = str(s or '')
    m = re.search(r'(\d+)\s*/\s*(\d+)\s*W', s)
    if m:
        return float(m.group(1)) / float(m.group(2))
    m = re.search(r'(\d+(?:\.\d+)?)\s*(m?)W', s)
    if m:
        return float(m.group(1)) * (1e-3 if m.group(2) else 1)
    return None


def volts(s):
    return [abs(float(x)) for x in re.findall(r'-?\d+(?:\.\d+)?(?=\s*V)', str(s or ''))]


def amps(s):
    s = str(s or '')
    m = re.search(r'(\d+(?:\.\d+)?)\s*(m?)A', s)
    return float(m.group(1)) * (1e-3 if m.group(2) else 1) if m else None


def fmt_si(v, unit):
    if v is None:
        return ''
    if v == 0:
        return '0' + unit
    for p, k in (('G', 1e9), ('M', 1e6), ('k', 1e3), ('', 1), ('m', 1e-3), ('µ', 1e-6), ('n', 1e-9), ('p', 1e-12)):
        if abs(v) >= k * 0.9999:
            x = v / k
            t = ('%.3f' % x).rstrip('0').rstrip('.')
            return t + p + unit
    return str(v) + unit


METRIC2INCH = {'0402': '01005', '0603': '0201', '1005': '0402', '1608': '0603', '2012': '0805', '3216': '1206', '3225': '1210',
               '4532': '1812', '5025': '2010', '6432': '2512', '3528': '1411', '7343': '2917', '6032': '2312'}
STD_SIZES = {
    'Resistor': ['01005', '0201', '0402', '0603', '0805', '1206', '1210', '1218', '2010', '2512'],
    'Capacitor': ['01005', '0201', '0402', '0603', '0805', '1206', '1210', '1808', '1812', '1825', '2220', '2225'],
}


def size_tokens(v, cat):
    std = STD_SIZES.get(cat, [])
    out = []
    for t in re.split(r'\s*[;,/]\s*', clean(v)):
        t = t.strip()
        m = re.match(r'^(\d{4,5})\s*~\s*(\d{4,5})$', t)
        if m and m.group(1) in std and m.group(2) in std:
            a, b = std.index(m.group(1)), std.index(m.group(2))
            out += std[a:b + 1]
        elif t:
            out.append(t)
    return out


def dims(s):
    """'3.1x3.1x1.5mm(max)' → (3.1, 3.1, 1.5). '12.5X12.5' → (12.5, 12.5, None)"""
    m = re.search(r'(\d+(?:\.\d+)?)\s*[xX×]\s*(\d+(?:\.\d+)?)(?:\s*[xX×]\s*(\d+(?:\.\d+)?))?', str(s or ''))
    if not m:
        return None
    return (float(m.group(1)), float(m.group(2)), float(m.group(3)) if m.group(3) else None)


DIEL = {'C0G': ('I', 5), 'NP0': ('I', 5), 'X8G': ('I', 5.5), 'X8R': ('II', 4.5), 'X7R': ('II', 4), 'X5R': ('II', 2), 'X6S': ('II', 1.5), 'X7S': ('II', 1.5), 'Y5V': ('II', 0)}


def diel_norm(s):
    s = clean(s).upper()
    return 'C0G' if s in ('NP0', 'COG', 'NPO') else s


PKG_FAM = [
    ('SOT23-5', r'^(T?SOT-?23-?5L?|SOT-?25|TSOP-?5|SC-?74A|SOT23-5L)$'),
    ('SOT23-6', r'^(T?SOT-?23-?6L?|SOT-?26|TSOP-?6)$'),
    ('SO-8', r'^(SO-?8|SOIC-?8N?|SO8|SOP-?8)$'),
    ('SC-70', r'^(SC-?70(-3)?|SOT-?323)$'),
    ('SOT-23', r'^(SOT-?23(-3)?|TO-236AB)$'),
    ('HTSSOP-16', r'^(HTSSOP-?16|TSSOP-?16EP)$'),
    ('DFN-8', r'^(DFN-?8)$'),
    ('PowerDI5', r'^(POWERDI-?5)$'),
]


def pkg_family(s):
    s = re.sub(r'\s*\(.*?\)', '', str(s or '')).strip().upper().replace(' ', '')
    for fam, rx in PKG_FAM:
        if re.match(rx, s, re.I):
            return fam
    return s


def pkg_list(s):
    return [pkg_family(t) for t in re.split(r'\s*[,;/]\s*', clean(s)) if t.strip()]


# ------------------------------------------------------------------ BOM 규격 해석
def want_of(spec, mpn):
    """M-BOM 규격(Amaranth 표기)을 비교용 사양으로 푼다. 풀지 못하면 None과 사유"""
    s = str(spec or '')
    S = s.upper()
    if S.startswith('RES/'):
        p = s.split('/')
        if 'ARRAY' in S:
            return None, '저항 어레이: AVL 저항 네트워크 행과 사양 칸이 맞지 않는다'
        size = re.match(r'R(\d{4})', p[2] or '')
        size = METRIC2INCH.get(size.group(1)) if size else None
        val = 0.0 if re.search(r'\b0Ω|Jumper', s) else res_val(p[3])
        tol = pct_set(s)
        pw = watt(s)
        return {'cat': 'Resistor', 'k': 'res', 'size': size, 'val': val, 'tol': tol[0] if tol else None, 'pw': pw,
                'jumper': val == 0.0, 'kind': '후막 칩 저항' if 'THICK' in S else ''}, None
    if S.startswith('CAP/MLCC'):
        p = s.split('/')
        size = re.match(r'C(\d{4})', p[2] or '')
        return {'cat': 'Capacitor', 'k': 'mlcc', 'size': METRIC2INCH.get(size.group(1)) if size else None, 'val': cap_val(p[3]),
                'volt': f_num(p[4]), 'diel': diel_norm(p[5]), 'tol': pct_set(s)[0] if pct_set(s) else None, 'tolpf': pf_tol(s)}, None
    if S.startswith('CAP/TANTALUM'):
        m = re.search(r'CASE_([A-Z])', S)
        case = re.search(r'\((\d{4})\)', s)
        return {'cat': 'Capacitor', 'k': 'tant', 'val': cap_val(s), 'volt': (volts(s) or [None])[0], 'tol': (pct_set(s) or [None])[0],
                'case': case.group(1) if case else None, 'casel': m.group(1) if m else ''}, None
    if S.startswith('IND/FERRITE_BEAD') or S.startswith('IC/CHIP_BEAD'):
        z = re.search(r'(\d+(?:\.\d+)?)\s*Ω', s)
        size = re.search(r'_(\d{4})', s)
        return {'cat': 'Inductor', 'k': 'bead', 'z': float(z.group(1)) if z else None, 'size': size.group(1) if size else None,
                'power': '(POWER)' in S}, None
    if S.startswith('IND/POWER_INDUCTOR'):
        L = ind_val(s.replace('UH', 'uH').replace('NH', 'nH'))
        m = re.search(r'_(\d+(?:\.\d+)?X\d+(?:\.\d+)?)', S) or re.search(r'_(\d{4})(?:_|/|$)', S)
        d = None
        if m:
            t = m.group(1)
            d = dims(t) if 'X' in t else (int(t[:2]) / 10.0, int(t[2:]) / 10.0, None)
        return {'cat': 'Inductor', 'k': 'pind', 'val': L, 'dims': d, 'tok': m.group(1) if m else ''}, None
    if S.startswith('IND/COMMON_MODE'):
        return None, '커먼모드 초크: BOM 규격의 임피던스(@100MHz)와 AVL 칸(인덕턴스·정격전류)이 맞지 않아 비교하지 않는다'
    if 'MOSFET' in S:
        pol = 'N' if 'N-CH' in S else 'P' if 'P-CH' in S else None
        v = re.search(r'_(-?\d+(?:\.\d+)?)V', S)
        pkg = s.split('/')[-1]
        return {'cat': 'MOSFET', 'k': 'fet', 'pol': pol, 'vds': abs(float(v.group(1))) if v else None, 'pkg': pkg_family(pkg), 'pkgraw': pkg}, None
    if 'SCHOTTKY' in S:
        v = re.search(r'_(\d+)V', S); a = re.search(r'_(\d+(?:\.\d+)?)A_', S)
        return {'cat': 'Diode', 'k': 'sch', 'vr': float(v.group(1)) if v else None, 'if': float(a.group(1)) if a else None,
                'pkg': pkg_family(s.split('/')[-1]), 'pkgraw': s.split('/')[-1]}, None
    if S.startswith('IC/LDO'):
        v = re.search(r'_(\d+(?:\.\d+)?)V', S); a = re.search(r'_(\d+)MA', S)
        return {'cat': 'Power_IC', 'k': 'pic', 'topo': 'LDO', 'vout': float(v.group(1)) if v else None, 'iout': float(a.group(1)) / 1000 if a else None,
                'pkg': pkg_family(s.split('/')[-1]), 'pkgraw': s.split('/')[-1]}, None
    m = re.match(r'IC/(BUCK-BOOST|BUCK|BOOST)_(CONVERTER|CONTROLLER)', S)
    if m:
        a = re.search(r'_(\d+(?:\.\d+)?)A\b', S); v = re.search(r'_(\d+(?:\.\d+)?)V_', S)
        topo = {'BUCK-BOOST': 'Buck-Boost', 'BUCK': 'Buck', 'BOOST': 'Boost'}[m.group(1)]
        return {'cat': 'Power_IC', 'k': 'pic', 'topo': topo, 'ctrl': m.group(2) == 'CONTROLLER', 'iout': float(a.group(1)) if a else None,
                'vout': float(v.group(1)) if v else None, 'pkg': pkg_family(s.split('/')[-1]), 'pkgraw': s.split('/')[-1]}, None
    if S.startswith('CONN/WAFER'):
        pt = re.search(r'_(\d+(?:\.\d+)?)MM', S); n = re.search(r'_(\d+)P_', S)
        return {'cat': 'Connector', 'k': 'wafer', 'pitch': float(pt.group(1)) if pt else None, 'pos': int(n.group(1)) if n else None,
                'ra': 'RIGHT_ANGLE' in S, 'smd': '/SMD' in S}, None
    if S.startswith('CONN/BOARD-TO-BOARD'):
        n = re.search(r'_(\d+)P', S)
        return {'cat': 'Connector', 'k': 'b2b', 'pos': int(n.group(1)) if n else None, 'socket': 'SOCKET' in S}, None
    # AVL에 분류가 없는 것
    for key, why in (('BATT/', '배터리'), ('ANT/', '안테나'), ('RF/BLUETOOTH', '무선 모듈(AVL 무선·연결 IC는 칩 단위)'), ('CLOCK/', '수정·발진기'),
                     ('SW/', '스위치'), ('MEM/', '메모리'), ('LED', 'LED'), ('BJT', '바이폴라 트랜지스터'), ('DIGITAL_TRANSISTOR', '디지털 트랜지스터'),
                     ('FPGA', 'FPGA'), ('USB_2.0_HUB', 'USB 허브 IC'), ('TRANSCEIVER', '버스 트랜시버'), ('FUEL_GAUGE', '연료 게이지 IC'),
                     ('USB_POWER_SWITCH', 'USB 전원 스위치'), ('CONN/CONNECTOR_', '커넥터 계열 미상(피치 미기재)'), ('OSCILLATOR', '수정·발진기'),
                     ('CRYSTAL', '수정·발진기'), ('PCB', 'PCB')):
        if key in S:
            return None, f'AVL에 해당 분류가 없다({why})'
    return None, 'BOM 규격을 비교용 사양으로 풀지 못했다'


# ------------------------------------------------------------------ 후보 판정
def mark(ok_eq, ok_up=False):
    return '=' if ok_eq else ('↑' if ok_up else 'x')


def judge(w, it):
    """한 AVL 행이 BOM 행의 대체 후보인가. None이면 탈락. 아니면 {'chk': [[칸, BOM, 후보, 표시]], 'need': [...], 'score': n}"""
    sp, t = it['sp'], it['type']
    chk, need = [], []
    score = 0.0

    def add(label, a, b, m):
        chk.append([label, a, b, m])

    k = w['k']
    if k == 'res':
        if it['cat'] != 'Resistor' or t != '후막 칩 저항':
            return None
        if re.search(r'high ohm|high voltage|precision|attenuator', sp['features'], re.I) and not (w['tol'] and w['tol'] <= 1):
            pass
        sizes = size_tokens(sp['size_inch'], 'Resistor')
        if not sizes:
            return None
        if w['size'] not in sizes:
            return None
        multi = len(sizes) > 1
        add('크기', w['size'], w['size'] + (' (계열 범위 안)' if multi else ''), '=')
        rg, jp = res_ranges(sp['resistance'])
        if w['jumper']:
            if not jp:
                return None
            add('저항값', '0Ω(점퍼)', '점퍼(0Ω) 있음', '=')
        else:
            if not rg or not any(a * 0.9999 <= w['val'] <= b * 1.0001 for a, b in rg):
                return None
            add('저항값', fmt_si(w['val'], 'Ω'), clean(sp['resistance']), '=')
        tols = pct_set(sp['tolerance'])
        if w['tol'] and not w['jumper']:
            if not tols:
                add('허용오차', f"±{w['tol']:g}%", '문서에 없음', '?'); need.append('허용오차: 문서에 없음')
            elif w['tol'] in tols:
                add('허용오차', f"±{w['tol']:g}%", clean(sp['tolerance']), '='); score += 2
            elif min(tols) < w['tol']:
                add('허용오차', f"±{w['tol']:g}%", clean(sp['tolerance']), '↑'); score += 1
            else:
                return None
        pw = watt(sp['power'])
        if w['pw']:
            if pw is None or multi or '~' in sp['power']:
                add('정격전력', fmt_si(w['pw'], 'W'), clean(sp['power']) or '문서에 없음', '?'); need.append('정격전력: 크기별 값이 문서에 따로 있다')
            elif pw + 1e-9 >= w['pw']:
                add('정격전력', f"{fmt_si(w['pw'], 'W')}", clean(sp['power']), '=' if abs(pw - w['pw']) < 1e-6 else '↑'); score += 1
            else:
                return None
        j_range = bool(not w['jumper'] and rg and not (len(rg) == 1 and rg[0][0] == rg[0][1]))
        if it['lv'] == 0 or not it['pn'] or j_range:
            need.append('계열 행(저항값이 범위): 형명은 이 계열의 주문 코드 규칙으로 견적 때 정한다(다봄은 형명을 만들지 않는다)')
        if re.search(r'surge|pulse|high temperature|high power|precision|high voltage|high ohm', sp['features'] + it['series'], re.I):
            score -= 0.7
        if re.search(r'standard|general|commodity', sp['features'] + it['series'], re.I):
            score += 0.5
        if multi:
            score -= 1
        return {'chk': chk, 'need': need, 'score': score, 'series': it['lv'] == 0 or not it['pn'] or j_range}

    if k == 'mlcc':
        if it['cat'] != 'Capacitor' or t != 'MLCC':
            return None
        if w['size'] not in size_tokens(sp['size_inch'], 'Capacitor'):
            return None
        rg = cap_ranges(sp['capacitance'])
        if len(rg) != 1 or rg[0][0] != rg[0][1]:
            return None   # 범위 행(계열)은 MLCC에서 빼고 개별 행만 본다(개별 행이 충분하다)
        if abs(rg[0][0] - w['val']) > w['val'] * 1e-3:
            return None
        add('크기', w['size'], w['size'], '=')
        add('정전용량', fmt_si(w['val'], 'F'), clean(sp['capacitance']), '=')
        vv = volts(sp['voltage'])
        if not vv:
            return None
        v = max(vv)
        if v + 1e-9 < w['volt']:
            return None
        add('정격전압', f"{w['volt']:g}V", clean(sp['voltage']), '=' if abs(v - w['volt']) < 1e-6 else '↑')
        score += 3 if abs(v - w['volt']) < 1e-6 else max(0.5, 2.5 - (v / w['volt']) * 0.3)
        d = diel_norm(sp['dielectric'])
        a, b = DIEL.get(w['diel']), DIEL.get(d)
        if not a or not b or a[0] != b[0] or b[1] < a[1]:
            return None
        add('유전체', w['diel'], clean(sp['dielectric']), '=' if b[1] == a[1] else '↑')
        score += 2 if b[1] == a[1] else 0.5
        if w['tolpf'] is not None:
            tp = pf_tol(sp['tolerance'])
            if tp is None or tp > w['tolpf'] + 1e-9:
                return None
            add('허용오차', f"±{w['tolpf']:g}pF", clean(sp['tolerance']), '=' if abs(tp - w['tolpf']) < 1e-9 else '↑')
        elif w['tol']:
            ts = pct_set(sp['tolerance'])
            if not ts or len(ts) != 1:
                return None
            if ts[0] > w['tol']:
                return None
            add('허용오차', f"±{w['tol']:g}%", clean(sp['tolerance']), '=' if ts[0] == w['tol'] else '↑')
            score += 1 if ts[0] == w['tol'] else 0.3
        if sp['aec']:
            need.append('차량용(AEC-Q200) 계열: 일반 계열보다 단가·리드타임이 다를 수 있다(견적에서 확인)')
            score -= 0.4
        if re.search(r'soft termination|high voltage|middle', sp['features'], re.I):
            score -= 0.6
        if re.search(r'thickness symbol', sp['features'], re.I):
            need.append('두께 코드: ' + re.search(r'thickness symbol \S+', sp['features'], re.I).group(0) + ' — 실장 높이 제한이 있으면 확인')
        return {'chk': chk, 'need': need, 'score': score}

    if k == 'tant':
        if it['cat'] != 'Capacitor' or '탄탈' not in t:
            return None
        sizes = [x.strip() for x in re.split(r'[;,]', clean(sp['size_metric'])) if x.strip()]
        if not sizes or w['case'] not in sizes:
            return None
        rg = cap_ranges(sp['capacitance'])
        if not rg or not any(a * 0.999 <= w['val'] <= b * 1.001 for a, b in rg):
            return None
        vv = volts(sp['voltage'])
        if not vv:
            return None
        if w['volt'] in vv:
            vm = '='
        elif max(vv) >= w['volt']:
            vm = '↑'
        else:
            return None
        add('케이스', f"{w['casel']} ({w['case']})", w['case'] + ' (계열 크기 목록 안)', '=')
        add('정전용량', fmt_si(w['val'], 'F'), clean(sp['capacitance']), '=')
        add('정격전압', f"{w['volt']:g}V", clean(sp['voltage']), vm)
        ts = pct_set(sp['tolerance'])
        if w['tol']:
            if not ts:
                add('허용오차', f"±{w['tol']:g}%", '문서에 없음', '?')
            elif w['tol'] in ts:
                add('허용오차', f"±{w['tol']:g}%", clean(sp['tolerance']), '='); score += 1
            elif min(ts) < w['tol']:
                add('허용오차', f"±{w['tol']:g}%", clean(sp['tolerance']), '↑')
            else:
                return None
        if '폴리머' in t:
            need.append('폴리머 탄탈: 원 부품(이산화망간 탄탈)과 ESR·전압 디레이팅 기준이 다르다')
            score -= 1
        if re.search(r'fuse', sp['features'], re.I):
            score -= 0.5
        if it['lv'] == 0 or not it['pn']:
            need.append('계열 행: 형명은 이 계열의 주문 코드 규칙으로 견적 때 정한다')
        need.append('제조사(Matsuo Electric)·높이·ESR은 원 부품 데이터시트와 대조' if 'Matsuo' in it['note'] else '높이·ESR은 원 부품 데이터시트와 대조')
        return {'chk': chk, 'need': need, 'score': score, 'series': it['lv'] == 0 or not it['pn'] or len(rg) > 1 or rg[0][0] != rg[0][1]}

    if k == 'bead':
        if it['cat'] != 'Inductor' or t != '페라이트 비드':
            return None
        f = sp['features']
        m = re.search(r'Z@100MHz\s*(\d+(?:\.\d+)?)\s*~\s*(\d+(?:\.\d+)?)\s*Ω', f)
        if not m or not w['z']:
            return None
        a, b = float(m.group(1)), float(m.group(2))
        if not (a <= w['z'] <= b):
            return None
        lo = re.match(r'\s*(\d+(?:\.\d+)?)\s*(m?)A?', clean(sp['i_rated']))
        if lo and w['size'] in ('0402', '0603') and float(lo.group(1)) * (1e-3 if (lo.group(2) or 'mA' in sp['i_rated']) else 1) > 6:
            return None   # 0402·0603 칩 비드 자리에 정격 수 A 이상인 대형 파워 페라이트는 넣지 않는다
        add('임피던스(100MHz)', f"{w['z']:g}Ω", f'{a:g}~{b:g}Ω (계열 범위)', '=')
        if clean(sp['size']):
            if w['size'] not in clean(sp['size']):
                return None
            add('크기', w['size'], clean(sp['size']), '=')
        else:
            add('크기', w['size'], '문서에 없음', '?'); need.append('크기: 문서에 없음 — 계열 안에서 ' + w['size'] + ' 형명을 골라야 한다')
        if w['power']:
            score += 1 if re.search(r'MPSB|power', it['series'] + f, re.I) else -0.5
            add('정격전류', '파워 비드(원 부품 표기)', clean(sp['i_rated']) or '문서에 없음', '?')
        need.append('계열 행: 형명·정격전류·DCR은 계열 데이터시트에서 정한다')
        return {'chk': chk, 'need': need, 'score': score, 'series': True}

    if k == 'pind':
        if it['cat'] != 'Inductor' or t != '파워 인덕터':
            return None
        L = ind_val(sp['inductance'])
        if not L or not w['val'] or abs(L - w['val']) > w['val'] * 0.02:
            return None
        if re.search(r'스루홀|Ø|through', sp['size'] + sp['features'], re.I):
            return None
        d = dims(sp['size'])
        if not d or not w['dims']:
            return None
        a = sorted(w['dims'][:2]); b = sorted(d[:2])
        dl, dw = abs(a[0] - b[0]), abs(a[1] - b[1])
        if dl > 0.35 or dw > 0.35:
            return None
        add('인덕턴스', fmt_si(w['val'], 'H'), clean(sp['inductance']), '=')
        add('크기(가로×세로)', w['tok'], clean(sp['size']), '≈' if (dl > 0.05 or dw > 0.05) else '=')
        add('정격전류', 'BOM 규격에 없음', clean(sp['i_rated']) or '문서에 없음', '?')
        need.append('정격·포화전류와 DCR은 BOM 규격에 없다 — 원 부품 데이터시트와 비교')
        need.append('실장 치수·랜드 패턴은 원 부품과 대조(크기는 BOM 규격 표기 기준)')
        score += 2 - (dl + dw) * 2
        if clean(sp['i_rated']) and clean(sp['dcr']):
            score += 0.5
        if '커플드' in sp['features']:
            return None
        return {'chk': chk, 'need': need, 'score': score}

    if k == 'fet':
        if it['cat'] != 'MOSFET':
            return None
        pol = clean(sp['polarity']).upper()
        if not pol or pol[0] != w['pol'] or '+' in pol or 'COMPLEMENT' in pol:
            return None
        if re.search(r'dual|듀얼', sp['features'] + it['series'], re.I) or 'Q1' in sp['rds_on'] or '/' in sp['vds']:
            return None
        if w['pkg'] not in pkg_list(sp['package']):
            return None
        vv = volts(sp['vds'])
        if not vv:
            return None
        v = vv[0]
        if v + 1e-9 < w['vds'] or v > w['vds'] * 1.5:
            return None
        add('극성', w['pol'] + '채널', clean(sp['polarity']), '=')
        add('Vds', f"{w['vds']:g}V", clean(sp['vds']), '=' if abs(v - w['vds']) < 1e-6 else '↑')
        add('패키지', w['pkgraw'], clean(sp['package']), '=')
        add('Rds(on)', 'BOM 규격에 없음', clean(sp['rds_on']) or '문서에 없음', '?')
        add('Id', 'BOM 규격에 없음', clean(sp['id']) or '문서에 없음', '?')
        need.append('Rds(on)·Id·게이트 구동 전압은 BOM 규격에 없다 — 원 부품 데이터시트와 비교')
        score += 2 if abs(v - w['vds']) < 1e-6 else 1
        if clean(sp['rds_on']) and clean(sp['id']):
            score += 1
        return {'chk': chk, 'need': need, 'score': score}

    if k == 'sch':
        if it['cat'] != 'Diode' or '쇼트키' not in t:
            return None
        if w['pkg'] not in pkg_list(sp['package']):
            return None
        vr, i_f = f_num(sp['v_rrm']), amps(sp['i_f'])
        if vr is None or i_f is None or vr < w['vr'] or i_f < w['if']:
            return None
        add('Vr', f"{w['vr']:g}V", clean(sp['v_rrm']), '=' if vr == w['vr'] else '↑')
        add('If', f"{w['if']:g}A", clean(sp['i_f']), '=' if i_f == w['if'] else '↑')
        add('패키지', w['pkgraw'], clean(sp['package']), '=')
        return {'chk': chk, 'need': need, 'score': 2}

    if k == 'pic':
        if it['cat'] != 'Power_IC':
            return None
        topo = clean(sp['topology'])
        if w['topo'] == 'LDO':
            if not re.match(r'^LDO$', topo):
                return None
        elif w['topo'] == 'Buck':
            if not re.match(r'^(Buck|Step-down)', topo, re.I) or re.search(r'boost', topo, re.I):
                return None
        elif w['topo'] == 'Boost':
            if not re.match(r'^Boost', topo, re.I):
                return None
        elif w['topo'] == 'Buck-Boost':
            if not re.match(r'^Buck-Boost', topo, re.I):
                return None
        if w.get('ctrl') != ('컨트롤러' in t or 'Controller' in t):
            return None
        if w['pkg'] not in pkg_list(sp['package']):
            return None
        io_ = amps(sp['iout'])
        add('토폴로지', w['topo'] + (' 컨트롤러' if w.get('ctrl') else ''), topo, '=')
        add('패키지', w['pkgraw'], clean(sp['package']), '=')
        if w.get('iout'):
            if io_ is None:
                add('출력 전류', fmt_si(w['iout'], 'A'), '문서에 없음', '?'); need.append('출력 전류: 문서에 없음')
            elif io_ + 1e-9 < w['iout']:
                return None
            else:
                add('출력 전류', fmt_si(w['iout'], 'A'), clean(sp['iout']), '=' if abs(io_ - w['iout']) < 1e-6 else '↑'); score += 1
        if w.get('vout'):
            add('출력 전압', f"{w['vout']:g}V", clean(sp.get('vout', '')) or '문서에 없음', '?')
            need.append(f"출력 전압 {w['vout']:g}V: 고정·가변 여부와 형명 접미를 데이터시트에서 정한다")
        need.append('입력 전압 범위·핀 배치는 원 부품과 대조(같은 패키지라도 핀이 다를 수 있다)')
        if sp['aec']:
            need.append('차량용(AEC-Q100) 형명')
        return {'chk': chk, 'need': need, 'score': score}

    if k == 'wafer':
        if it['cat'] != 'Connector':
            return None
        if f_num(sp['pitch']) != w['pitch'] or f_num(sp['positions']) != w['pos']:
            return None
        if '열' in sp['positions'] and '1열' not in sp['positions']:
            return None
        txt = (sp['mounting'] + ' ' + sp['features'] + ' ' + it['type']).upper()
        if not re.search(r'SMT|SURFACE|SMD', txt):
            return None
        if re.search(r'하우징|HOUSING|PLUG|CABLE|FPC|FFC', txt):
            return None
        ra = bool(re.search(r'측면|RIGHT ANGLE|R/A|\bRA\b', txt))
        vt = bool(re.search(r'상단|VERT|VERTICAL|\bVT\b|높이', txt))
        same = norm_pn(it['pn']) == norm_pn(w.get('mpn'))
        if not same and (ra != w['ra'] or (not w['ra'] and not vt)):
            return None   # 방향(직립·측면)을 문서로 확인할 수 있는 것만 후보로 둔다
        add('피치', f"{w['pitch']:g}mm", clean(sp['pitch']) + 'mm', '=')
        add('극수', f"{w['pos']}P", clean(sp['positions']), '=')
        add('방향', '측면(R/A)' if w['ra'] else '직립(상단 진입)', '측면' if ra else ('직립' if vt else '문서 표기 없음'), '=' if ((w['ra'] and ra) or (not w['ra'] and vt and not ra)) else '?')
        add('실장', 'SMD', 'SMT', '=')
        if not same:
            need.append('상대 하우징·단자가 제조사마다 다르다 — 하네스(케이블) 쪽 품목도 함께 바뀐다')
            need.append('높이·고정 방식(래치·보스)은 원 부품과 대조')
        return {'chk': chk, 'need': need, 'score': 2 if it['vk'] in ('JST', 'Yeonho') else 1}

    if k == 'b2b':
        if it['cat'] != 'Connector':
            return None
        if f_num(sp['positions']) != w['pos']:
            return None
        txt = (it['type'] + ' ' + sp['features'] + ' ' + it['series']).upper()
        if not re.search(r'보드 투 보드|BOARD-TO-BOARD', txt) or re.search(r'BACKPLANE|EUROCARD|CARD EDGE|DOCKING|Z-PACK|IMPACT', txt):
            return None
        p = f_num(sp['pitch'])
        if p is None or p > 0.6:
            return None
        if w['socket'] and re.search(r'\bPLUG\b|HEADER', sp['features'].upper()) and not re.search(r'RECEPTACLE|SOCKET', sp['features'].upper()):
            return None
        add('극수', f"{w['pos']}P", clean(sp['positions']), '=')
        add('피치', '협피치(BOM 규격에 값 없음)', clean(sp['pitch']) + 'mm', '?')
        need.append('피치가 원 부품과 다르면 기판 패턴이 달라지므로 해당 없음을 고른다 — BOM 규격에는 피치 값이 없어 원 부품 데이터시트로 확인한다')
        need.append('결합 높이·상대(헤더) 커넥터도 원 부품과 대조 — 상대 보드 쪽 품목도 함께 바뀐다')
        return {'chk': chk, 'need': need, 'score': 1, 'series': it['lv'] == 0 or not it['pn']}
    return None


# ------------------------------------------------------------------ 정리·순위
LV_ORDER = {'same': 0, 'eq': 1, 'up': 2, 'part': 3, 'series': 4}
LV_TXT = {'same': '동일 형명', 'eq': '사양 일치', 'up': '상위 호환', 'part': '확인 필요', 'series': '계열 일치'}


def norm_pn(s):
    return re.sub(r'[^A-Z0-9]', '', str(s or '').upper())


def same_pn(mpn, pn):
    """같은 형명: 기호를 뺀 값이 같거나, 카탈로그 형명이 BOM 형명에서 끝의 포장 코드 1자만 뺀 것(삼성전기 14자리 표기, DEC-23 ③)"""
    a, b = norm_pn(mpn), norm_pn(pn)
    if not a or not b:
        return False
    return a == b or (len(a) == len(b) + 1 and a.startswith(b) and len(b) >= 10)


def level_of(j, it, mpn):
    if it['pn'] and same_pn(mpn, it['pn']):
        return 'same'
    if j.get('series') or it['lv'] == 0 or not it['pn']:
        return 'series'
    if any(c[3] == '?' for c in j['chk']):
        return 'part'
    if any(c[3] in ('↑', '≈') for c in j['chk']):
        return 'up'
    return 'eq'


def own_series(mpn, series):
    """원 형명이 이 계열의 이름으로 시작한다(예: WR04X475JTL과 Walsin WR04X 계열)"""
    s = norm_pn(series)
    return len(s) >= 3 and norm_pn(mpn).startswith(s)


def summary(it):
    sp = it['sp']
    keys = [k for k in sp if k not in ('features', 'temp') and clean(sp[k])]
    return ' · '.join(clean(sp[k]) for k in keys[:6])


def doc_txt(it):
    d = it['doc']
    pg = f" p.{it['page']}" if it['page'] else ''
    return f"{d['t']} ({d['d']}){pg}"


def pick(cands, mpn):
    """같은 형명 → 사양 일치 → 상위 호환 → 부분 일치. 같은 수준 안에서는 점수, 제조사를 고르게 섞는다(제조사당 최대 2, 같은 계열 1)"""
    # 같은 형명·같은 사양의 중복(문서가 다른 같은 형명, 포장만 다른 삼성 변형)을 하나로
    seen, uniq = set(), []
    for c in sorted(cands, key=lambda c: (LV_ORDER[c['lv']], -int(c['own']), -c['score'], -len(os_prefix(mpn, c['pn'])))):
        key = (c['vk'], norm_pn(c['pn']) or c['series'])
        sig = (c['vk'], c['series'], tuple((x[0], x[2]) for x in c['chk']))
        if key in seen or sig in seen:
            continue
        seen.add(key); seen.add(sig)
        uniq.append(c)
    out, per_v, per_s = [], {}, set()
    for rnd in (1, 2):
        for c in uniq:
            if len(out) >= MAX_CAND:
                break
            if c in out:
                continue
            if per_v.get(c['vk'], 0) >= rnd:
                continue
            if (c['vk'], c['series']) in per_s and c['lv'] != 'same':
                continue
            out.append(c); per_v[c['vk']] = per_v.get(c['vk'], 0) + 1; per_s.add((c['vk'], c['series']))
    return sorted(out, key=lambda c: (LV_ORDER[c['lv']], -c['score']))


def os_prefix(a, b):
    a, b = norm_pn(a), norm_pn(b)
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return a[:n]


# ------------------------------------------------------------------ 변환 판정(목업 buildM과 같은 규칙)
def classify(D):
    mb = D['mbom']
    INV = {r[0]: r for r in D['inventory']}
    KK = {r[1]: r for r in D['kk16codes']['rows']}
    rows = []
    for i, r in enumerate(mb['rows']):
        c = [r[0]] + mb['parents'][r[1]] + r[2:]
        struct = c[5] == '제품'
        code = str(c[9])
        hold = '보류' in code
        kk = KK.get(code)
        kind = 'struct' if struct else 'hold' if hold else ('reuse' if kk and '재사용' in kk[4] else 'new')
        fol = None if struct else mb['followS1'].get(str(c[8]))
        absorb = bool(fol and 'S1-표준품' in fol['note'] and fol['code'] != code)
        nc = c[20] == '미사용'
        it = INV.get(code)
        avail = max(0, it[7] - it[8]) if it else 0
        rows.append({'i': i, 'c': c, 'kind': kind, 'absorb': absorb, 'nc': nc, 'stock': avail, 'inv': bool(it), 'qty': it[7] if it else 0})
    return rows


def main(html, outp):
    D = load_data(html)
    items = avl_items(D['avl'])
    by_cat = {}
    for it in items:
        by_cat.setdefault(it['cat'], []).append(it)
    pn_idx = {}
    for it in items:
        if it['pn']:
            pn_idx.setdefault(norm_pn(it['pn']), []).append(it)
    out = OrderedDict()
    stats = {'target': 0, 'with': 0, 'cands': 0, 'buy': 0}
    for x in classify(D):
        c, k = x['c'], x['kind']
        if k == 'struct' or x['nc']:
            continue
        mpn, spec = str(c[10]), str(c[11])
        r0 = k == 'reuse' and x['inv'] and x['qty'] == 0   # 재고 0 사용 이력(목업 reuse0와 같다)
        buy = None
        if r0:
            # 기존 코드를 재구매하는 것이 우선(순위 1)이다. 같은 형명이 카탈로그에 있으면 재구매 경로로 적고,
            # 단종·납기 악화에 대비한 대체 후보는 아래에서 같은 규칙으로 찾는다(사용자 지시 2026-12-03)
            hits = []
            n = norm_pn(mpn)
            for key in ([n] + ([n[:-1]] if len(n) >= 11 else [])):
                hits += pn_idx.get(key, [])
            if hits:
                h = hits[0]
                buy = {'v': h['vs'], 'pn': h['pn'], 'series': h['series'], 'doc': doc_txt(h), 'cat': h['ko']}
                stats['buy'] += 1
        elif not ((k == 'new' and not x['absorb'] and x['stock'] == 0) or k == 'hold'):
            continue
        stats['target'] += 1
        w, why = want_of(spec, mpn)
        rec = {'mode': 'pick', 'kind': 'reuse0' if r0 else k, 'mpn': mpn, 'spec': spec, 'seq': c[8]}
        if buy:
            rec['buy'] = buy
        if not w:
            rec.update({'want': '', 'none': why, 'c': []})
            out[str(x['i'])] = rec
            continue
        w['mpn'] = mpn
        cands = []
        for it in by_cat.get(w['cat'], []):
            j = judge(w, it)
            if not j:
                continue
            lv = level_of(j, it, mpn)
            if r0 and lv == 'same':
                continue   # 원 부품 그대로 재구매하는 경로이지 대체 후보가 아니다(buy에 적었다)
            cands.append({'vk': it['vk'], 'v': it['vs'], 'vn': it['vn'], 'pn': it['pn'], 'series': it['series'], 'type': it['type'],
                          'row': '계열' if lv == 'series' else '부품번호', 'lv': lv, 'score': j['score'], 'chk': j['chk'], 'own': own_series(mpn, it['series']),
                          'need': list(OrderedDict.fromkeys(j['need'])), 'sum': summary(it), 'doc': doc_txt(it), 'ver': it['ver'], 'cat': it['ko']})
        top = pick(cands, mpn)
        rec.update({'want': want_label(w), 'c': [strip(c_) for c_ in top], 'pool': len(cands)})
        # 다봄 추천: 1순위가 동일 형명·사양 일치·상위 호환이거나, 원 형명이 속한 계열일 때만. 아니면 1순위는 '우선 검토'다
        rec['rec'] = 0 if top and (top[0]['lv'] in ('same', 'eq', 'up') or (top[0]['lv'] == 'series' and top[0]['own'])) else -1
        if not top:
            rec['none'] = none_reason(w)
        else:
            stats['with'] += 1; stats['cands'] += len(top)
        out[str(x['i'])] = rec
    res = {'asOf': D['avl'].get('asOf', ''), 'rule': 'match_mbom.py', 'rows': out, 'stats': stats}
    io.open(outp, 'w', encoding='utf-8').write(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps(stats, ensure_ascii=False))


def strip(c):
    c = dict(c)
    c['lvt'] = LV_TXT[c['lv']]
    c.pop('score', None)
    return c


def size_lbl(inch):
    """칩 크기는 인치 코드로 비교한다. M-BOM 규격은 메트릭(C1005·R1005)이라 둘 다 적는다"""
    m = {v: k for k, v in METRIC2INCH.items()}.get(inch)
    return f"{inch}(인치 · 메트릭 {m})" if m else str(inch)


def want_label(w):
    k = w['k']
    if k == 'res':
        return f"저항(후막 칩) · {size_lbl(w['size'])} · {'0Ω 점퍼' if w['jumper'] else fmt_si(w['val'], 'Ω')}" + (f" · ±{w['tol']:g}%" if w['tol'] and not w['jumper'] else '') + (f" · {fmt_si(w['pw'], 'W')} 이상" if w['pw'] else '')
    if k == 'mlcc':
        t = f"±{w['tolpf']:g}pF" if w['tolpf'] is not None else (f"±{w['tol']:g}%" if w['tol'] else '')
        return f"MLCC · {size_lbl(w['size'])} · {fmt_si(w['val'], 'F')} · {w['volt']:g}V 이상 · {w['diel']} 이상 · {t} 이하"
    if k == 'tant':
        return f"탄탈 · 케이스 {w['casel']}({w['case']}) · {fmt_si(w['val'], 'F')} · {w['volt']:g}V 이상 · ±{w['tol']:g}%"
    if k == 'bead':
        return f"페라이트 비드 · {size_lbl(w['size'])} · {w['z']:g}Ω@100MHz" + (' · 파워' if w['power'] else '')
    if k == 'pind':
        return f"파워 인덕터 · {fmt_si(w['val'], 'H')} · 크기 {w['tok']}(가로·세로 ±0.35mm)"
    if k == 'fet':
        return f"MOSFET · {w['pol']}채널 · Vds {w['vds']:g}V(1.5배까지) · {w['pkgraw']} · 단일 소자"
    if k == 'sch':
        return f"쇼트키 다이오드 · {w['vr']:g}V 이상 · {w['if']:g}A 이상 · {w['pkgraw']}"
    if k == 'pic':
        return f"전원 IC · {w['topo']}{' 컨트롤러' if w.get('ctrl') else ''} · {w['pkgraw']}" + (f" · {fmt_si(w['iout'], 'A')} 이상" if w.get('iout') else '')
    if k == 'wafer':
        return f"웨이퍼 커넥터 · {w['pitch']:g}mm · {w['pos']}P · {'측면' if w['ra'] else '직립'} · SMD"
    if k == 'b2b':
        return f"보드 투 보드 · {w['pos']}P · 협피치"
    return ''


def none_reason(w):
    k = w['k']
    if k in ('fet', 'sch', 'pic'):
        return f"같은 패키지({w['pkgraw']})·같은 정격의 카탈로그 제품이 없다"
    if k == 'b2b':
        return '협피치 보드 투 보드 60P 제품이 카탈로그에 없다(AVL 커넥터는 배선·후면판 위주)'
    if k == 'pind':
        return '같은 인덕턴스·비슷한 크기(±0.35mm)의 카탈로그 제품이 없다'
    return '사양이 맞는 카탈로그 제품이 없다'


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
