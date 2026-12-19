#!/usr/bin/env python3
"""rid_audit.py - offline audit of Ancestry record ids (_APID) in a GEDCOM.

Tests the "record-id sheet sequence" method: Ancestry assigns record ids
sequentially down a census sheet (one id per line of ink), so ids cited on one
sheet should form a tight run, one id should belong to one person, and one
person should not sit on two sheets of the same census in different places.

Usage:
    python3 rid_audit.py [GEDCOM] [OUTDIR]
OUTDIR defaults to ./out next to the script.
Reads the GEDCOM only; never writes to it; no network access. Stdlib only.
"""
import csv, os, re, sys, statistics
from collections import defaultdict, Counter

BAND_GAP = 1_000_000          # split a sheet's ids into bands when gap exceeds this
FAMILY_GAP = 60               # same-family ids on one sheet further apart than this -> F3
FIT_SPREAD = 50               # "sheet fits within 50"
DB_INDEX_COLLS = {'62476': 'Geneanet (database)', '2499': 'Naturalizations (index)',
                  '61843': 'Obituary index (database)'}
KNOWN_COLLS = {'62308': '1950 US census', '2442': '1940 US census', '6224': '1930 US census',
               '6061': '1920 US census', '7884': '1910 US census', '7602': '1900 US census',
               '6742': '1880 US census', '7163': '1870 US census', '7488': 'NY passenger lists',
               '60525': 'Find a Grave', '2703': '1915 NY state census', '2704': '1925 NY state census'}
CURRENT_YEAR = 2026

LINE_RE = re.compile(r'^(\d+) (?:(@[^@]+@) )?(\S+)(?: (.*))?$')
APID_RE = re.compile(r'^1,(\d+)::(\d+)$')
FIELD_RE = re.compile(r'^\s*([A-Za-z][A-Za-z /]*?)\s*:\s*(.*?)\s*$')
YEAR_RE = re.compile(r'(\d{4})')


# ---------------------------------------------------------------- parsing
def parse_gedcom(path):
    indis, fams, problems = {}, {}, []
    rec = None; rtype = None
    stack = []          # list of (level, tag, value) for open lines
    cur_fact = None     # dict for current level-1 fact under INDI
    cur_cit = None      # dict for current citation (SOUR under INDI)
    last_obj = None     # (obj, key) for CONT/CONC

    def close_fact():
        nonlocal cur_fact
        if cur_fact is not None and rec is not None:
            for c in cur_fact['cits']:
                c['fact_date'] = cur_fact.get('DATE', '')
                c['fact_plac'] = cur_fact.get('PLAC', '')
                c['note'] = ' | '.join(cur_fact['notes'])
            rec['cits'].extend(cur_fact['cits'])
        cur_fact = None

    with open(path, encoding='utf-8-sig', errors='replace') as fh:
        for lineno, raw in enumerate(fh, 1):
            raw = raw.rstrip('\r\n')
            if not raw.strip():
                continue
            m = LINE_RE.match(raw)
            if not m:
                problems.append(f'line {lineno}: unparseable: {raw[:80]}')
                continue
            lvl = int(m.group(1)); xref = m.group(2); tag = m.group(3); val = m.group(4) or ''
            if tag in ('CONT', 'CONC') and last_obj is not None:
                o, k = last_obj
                o[k] = o.get(k, '') + ('\n' if tag == 'CONT' else '') + val
                continue
            last_obj = None
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            if cur_cit is not None and lvl <= cur_cit['_lvl']:
                cur_cit = None
            if lvl == 0:
                close_fact()
                rec = None; rtype = None
                if tag == 'INDI':
                    rec = indis[xref] = dict(id=xref, name='', surname='', birt_date='', birt_plac='',
                                             deat_date='', has_deat=False, fams=[], famc=[], cits=[])
                    rtype = 'INDI'
                elif tag == 'FAM':
                    rec = fams[xref] = dict(id=xref, husb=None, wife=None, chil=[])
                    rtype = 'FAM'
                stack.append((lvl, tag, val)); continue
            if rtype == 'FAM':
                if lvl == 1 and tag in ('HUSB', 'WIFE'):
                    rec[tag.lower()] = val
                elif lvl == 1 and tag == 'CHIL':
                    rec['chil'].append(val)
                stack.append((lvl, tag, val)); continue
            if rtype != 'INDI':
                stack.append((lvl, tag, val)); continue
            # ---- INDI content
            if lvl == 1:
                close_fact()
                if tag == 'SOUR':   # person-level citation
                    cur_fact = dict(tag='INDI', cits=[], notes=[])
                else:
                    cur_fact = dict(tag=tag, cits=[], notes=[])
                if tag == 'NAME' and not rec['name']:
                    rec['name'] = val.replace('/', '').strip()
                    sm = re.search(r'/([^/]*)/', val)
                    rec['surname'] = sm.group(1).strip() if sm else ''
                elif tag == 'FAMS': rec['fams'].append(val)
                elif tag == 'FAMC': rec['famc'].append(val)
                elif tag == 'DEAT': rec['has_deat'] = True
            if tag == 'SOUR':
                cur_cit = dict(_lvl=lvl, sour=val, page='', apids=[], fact=cur_fact['tag'] if cur_fact else '?')
                cur_fact['cits'].append(cur_cit)
            elif cur_cit is not None and lvl == cur_cit['_lvl'] + 1 and tag == 'PAGE':
                cur_cit['page'] = val; last_obj = (cur_cit, 'page')
            elif tag == '_APID' and cur_cit is not None and lvl > cur_cit['_lvl']:
                cur_cit['apids'].append(val)
            elif tag == '_APID':
                problems.append(f'line {lineno}: _APID outside a SOUR citation in {rec["id"]}')
            elif lvl == 2 and cur_fact is not None:
                if tag in ('DATE', 'PLAC') and tag not in cur_fact:
                    cur_fact[tag] = val
                    if cur_fact['tag'] == 'BIRT': rec['birt_' + tag.lower()] = val
                    if cur_fact['tag'] == 'DEAT' and tag == 'DATE': rec['deat_date'] = val
                elif tag == 'NOTE':
                    cur_fact['notes'].append(val); last_obj = None
            stack.append((lvl, tag, val))
    close_fact()
    return indis, fams, problems


# ---------------------------------------------------------------- sheet keys
def page_fields(page):
    out = {}
    for part in page.split(';'):
        m = FIELD_RE.match(part)
        if m:
            out[m.group(1).strip()] = m.group(2).strip()
    return out


def sheet_key(page):
    """Return (key, quality, place, ed). quality: census | text | none."""
    page = re.sub(r'\s+', ' ', page or '').strip()
    if not page:
        return None, 'none', '', ''
    f = page_fields(page)
    for k in ('Enumeration District', 'Page', 'Roll', 'FHL microfilm'):   # drop user notes like "12 (Frances Gay, wife)"
        if k in f:
            f[k] = re.split(r'\s*\(', f[k])[0].strip()
    if 'Census Place' in f:
        parts = [f.get('Year', ''), f['Census Place'], f.get('Roll', ''), f.get('Page', ''),
                 f.get('Enumeration District', '').lstrip('0'), f.get('FHL microfilm', '')]
        return ' | '.join(parts), 'census', f['Census Place'], f.get('Enumeration District', '').lstrip('0')
    if 'Election District' in f or ('County' in f and 'Page' in f):   # NY state census style
        place = ', '.join(x for x in (f.get('City', ''), f.get('County', ''), f.get('Borough', '')) if x)
        ed = 'AD%s ED%s' % (f.get('Assembly District', ''), f.get('Election District', ''))
        return page, 'census', place, ed
    if ';' not in page:
        return None, 'none', '', ''     # "Collection: Person name" - not a sheet reference
    return page, 'text', '', ''


def place_parts(place):
    p = [x.strip().lower() for x in place.split(',') if x.strip()]
    if p and p[-1] in ('usa', 'united states', 'united states of america'):
        p = p[:-1]
    state = p[-1] if p else ''
    county = p[-2] if len(p) >= 2 else ''
    return state, county, (p[0] if p else '')


def bands(ids):
    out = [[ids[0]]]
    for a, b in zip(ids, ids[1:]):
        if b - a > BAND_GAP: out.append([b])
        else: out[-1].append(b)
    return out


def birth_year(s):
    m = YEAR_RE.search(s or '')
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- main
def main():
    if len(sys.argv) < 2 or sys.argv[1] in ('-h', '--help'):
        print(__doc__); sys.exit(0)
    ged = sys.argv[1]
    outdir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'out')
    os.makedirs(outdir, exist_ok=True)
    indis, fams, problems = parse_gedcom(ged)

    # flatten citations -> one row per (indi, coll, rid, fact)
    rows = []
    bad_apid = Counter()
    for iid, p in indis.items():
        for c in p['cits']:
            for a in c['apids']:
                m = APID_RE.match(a.strip())
                if not m:
                    bad_apid[a[:30]] += 1; continue
                coll, rid = m.group(1), int(m.group(2))
                if rid == 0: continue
                rows.append(dict(indi=iid, coll=coll, rid=rid, fact=c['fact'], page=c['page'],
                                 multi_apid=len(c['apids']) > 1, note=c.get('note', ''),
                                 fact_date=c.get('fact_date', ''), fact_plac=c.get('fact_plac', '')))
    tree_refs = sum(n for a, n in bad_apid.items() if re.match(r'^-?\d+:\d+:\d+', a))
    if tree_refs:
        problems.append(f'{tree_refs} _APID values in the form <person>:1030:<tree> (links to other member '
                        'trees, not records) were skipped')
    for a, n in bad_apid.items():
        if not re.match(r'^-?\d+:\d+:\d+', a):
            problems.append(f'unparsed _APID value "{a}" x{n}')
    multi_with_page = sum(1 for r in rows if r['multi_apid'] and r['page'])
    if multi_with_page:
        problems.append(f'{multi_with_page} citation rows have several _APIDs under one SOUR with a PAGE; '
                        'the PAGE was applied to each of them')

    # sheet key per citation; then per (coll,rid) borrow a key from any citation that has one
    rid_key = {}
    key_conflicts = defaultdict(set)
    for r in rows:
        k, q, pl, ed = sheet_key(r['page'])
        r.update(key=k, kq=q, place=pl, ed=ed, key_src='page' if k else '')
        if k and q == 'census':
            kk = (r['coll'], r['rid'])
            if kk in rid_key and rid_key[kk][0] != k:
                key_conflicts[kk].update([rid_key[kk][0], k])
            rid_key.setdefault(kk, (k, q, pl, ed))
    borrowed = 0
    for r in rows:
        if not r['key'] and (r['coll'], r['rid']) in rid_key:
            r['key'], r['kq'], r['place'], r['ed'] = rid_key[(r['coll'], r['rid'])]
            r['key_src'] = 'borrowed'; borrowed += 1
    for kk, ks in key_conflicts.items():
        problems.append(f'record {kk[0]}::{kk[1]} cited with {len(ks)} different census PAGEs: ' + ' || '.join(sorted(ks))[:300])

    # census collections = those where most keyed citations are census-structured
    coll_q = defaultdict(Counter)
    for r in rows: coll_q[r['coll']][r['kq']] += 1
    census_colls = {c for c, q in coll_q.items() if q['census'] >= 5 and q['census'] >= q['text']}

    def cname(c): return KNOWN_COLLS.get(c, DB_INDEX_COLLS.get(c, ''))
    def nm(i): return indis[i]['name'] if i in indis else '?'

    # unique (indi, coll, rid) with merged facts/notes
    uniq = {}
    for r in rows:
        k = (r['indi'], r['coll'], r['rid'])
        u = uniq.get(k)
        if u is None:
            u = uniq[k] = dict(r, facts={r['fact']}, notes=set([r['note']]) - {''})
        else:
            u['facts'].add(r['fact'])
            if r['note']: u['notes'].add(r['note'])
            if not u['key'] and r['key']:
                u.update(key=r['key'], kq=r['kq'], place=r['place'], ed=r['ed'], key_src=r['key_src'])
            if not u['fact_plac'] and r['fact_plac']: u['fact_plac'] = r['fact_plac']
    U = list(uniq.values())

    def write_csv(name, fields, data):
        with open(os.path.join(outdir, name), 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction='ignore'); w.writeheader()
            for d in data: w.writerow(d)

    # ---------------- F1 shared id
    by_rid = defaultdict(list)
    for u in U: by_rid[(u['coll'], u['rid'])].append(u)
    f1 = []
    for (coll, rid), us in by_rid.items():
        ids = sorted({u['indi'] for u in us})
        if len(ids) < 2: continue
        page = next((u['page'] for u in us if u['page']), '')
        f1.append(dict(collection=coll, collection_name=cname(coll), record_id=rid, n_people=len(ids),
                       person_ids=' ; '.join(ids), names=' ; '.join(nm(i) for i in ids),
                       facts=' ; '.join(sorted({f for u in us for f in u['facts']})),
                       relations=' ; '.join(sorted({n for u in us for n in u['notes'] if 'Relation' in n})),
                       db_index=coll in DB_INDEX_COLLS, page=page))
    f1.sort(key=lambda d: (d['db_index'], -d['n_people'], d['collection'], d['record_id']))
    write_csv('flags_F1_shared_id.csv', list(f1[0].keys()) if f1 else ['collection'], f1)

    # ---------------- F2 one person two places
    by_pc = defaultdict(list)
    for u in U:
        if u['coll'] in census_colls: by_pc[(u['indi'], u['coll'])].append(u)
    f2 = []
    TIER = {'state': 4, 'county': 3, 'place': 2, 'ed': 1, 'same_sheet_two_ids': 0, 'place_unknown': -1}
    for (iid, coll), us in by_pc.items():
        us = sorted(us, key=lambda u: u['rid'])
        for i in range(len(us)):
            for j in range(i + 1, len(us)):
                a, b = us[i], us[j]
                pa = a['place'] or a['fact_plac']; pb = b['place'] or b['fact_plac']
                srcs = ('sheet' if a['place'] else ('fact_PLAC' if a['fact_plac'] else 'none'),
                        'sheet' if b['place'] else ('fact_PLAC' if b['fact_plac'] else 'none'))
                if a['key'] and a['key'] == b['key']:
                    lvl = 'same_sheet_two_ids'
                elif pa and pb:
                    sa, ca, ta = place_parts(pa); sb, cb, tb = place_parts(pb)
                    if sa != sb: lvl = 'state'
                    elif ca != cb: lvl = 'county'
                    elif ta != tb: lvl = 'place'
                    elif a['ed'] and b['ed'] and a['ed'] != b['ed']: lvl = 'ed'
                    elif a['key'] and b['key']: lvl = 'ed'   # same place, different sheet
                    else: continue   # same place by fact PLAC, cannot tell apart
                else:
                    lvl = 'place_unknown'
                f2.append(dict(person_id=iid, name=nm(iid), birth=indis[iid]['birt_date'],
                               collection=coll, collection_name=cname(coll), apart=lvl, tier=TIER[lvl],
                               id_a=a['rid'], id_b=b['rid'], id_distance=b['rid'] - a['rid'],
                               place_a=pa, ed_a=a['ed'], place_b=pb, ed_b=b['ed'],
                               place_source=f'{srcs[0]}/{srcs[1]}', page_a=a['page'], page_b=b['page']))
    f2.sort(key=lambda d: (-d['tier'], -d['id_distance']))
    write_csv('flags_F2_one_person_two_places.csv', list(f2[0].keys()) if f2 else ['person_id'], f2)

    # ---------------- F3 household split
    by_ick = defaultdict(list)   # (indi, coll, key) -> rids
    for u in U:
        if u['key'] and u['kq'] == 'census': by_ick[(u['indi'], u['coll'], u['key'])].append(u)
    by_indi_keys = defaultdict(list)
    for (iid, coll, key), us in by_ick.items(): by_indi_keys[iid].append((coll, key, us))
    f3 = []; seen3 = set()
    for fid, f in fams.items():
        members = [(x, 'HUSB') for x in [f['husb']] if x] + [(x, 'WIFE') for x in [f['wife']] if x] + \
                  [(x, 'CHIL') for x in f['chil']]
        members = [(x, r) for x, r in members if x in indis]
        sk = defaultdict(list)
        for x, role in members:
            for coll, key, us in by_indi_keys.get(x, []):
                for u in us: sk[(coll, key)].append((x, role, u['rid']))
        for (coll, key), lst in sk.items():
            for i in range(len(lst)):
                for j in range(i + 1, len(lst)):
                    (x1, r1, d1), (x2, r2, d2) = lst[i], lst[j]
                    if x1 == x2: continue
                    diff = abs(d1 - d2)
                    if diff > FAMILY_GAP:
                        sig = (fid, coll, key, min(d1, d2), max(d1, d2))
                        if sig in seen3: continue
                        seen3.add(sig)
                        f3.append(dict(family_id=fid, collection=coll, collection_name=cname(coll), sheet_key=key,
                                       person_a=x1, role_a=r1, name_a=nm(x1), id_a=d1,
                                       person_b=x2, role_b=r2, name_b=nm(x2), id_b=d2, id_distance=diff,
                                       kind='different_band' if diff > BAND_GAP else 'same_band_gap_gt_60'))
    f3.sort(key=lambda d: (d['kind'] != 'different_band', -d['id_distance']))
    write_csv('flags_F3_household_split.csv', list(f3[0].keys()) if f3 else ['family_id'], f3)

    # ---------------- sheets: F4 gaps + F5 stride profile
    sheets = defaultdict(set)
    for u in U:
        if u['key']: sheets[(u['coll'], u['key'], u['kq'])].add(u['rid'])
    f4 = []; prof = defaultdict(lambda: dict(steps=Counter(), spreads=[], band_spreads=[], fit=0, multi=0,
                                             nsheets=0, nmulti_id=0, kq=Counter()))
    def step_bin(s):
        if s <= 4: return str(s)
        if s <= 10: return '5-10'
        if s <= 60: return '11-60'
        if s <= BAND_GAP: return '61-1M'
        return '>1M'
    for (coll, key, kq), ids in sheets.items():
        ids = sorted(ids); P = prof[coll]; P['nsheets'] += 1; P['kq'][kq] += 1
        if len(ids) < 2: continue
        P['nmulti_id'] += 1
        spread = ids[-1] - ids[0]; P['spreads'].append(spread)
        if spread <= FIT_SPREAD: P['fit'] += 1
        bs = bands(ids)
        if len(bs) > 1: P['multi'] += 1
        P['band_spreads'].append(max(b[-1] - b[0] for b in bs))
        for a, b in zip(ids, ids[1:]): P['steps'][step_bin(b - a)] += 1
        if kq != 'census': continue
        for bi, band in enumerate(bs):
            for a, b in zip(band, band[1:]):
                if b - a > 1:
                    f4.append(dict(collection=coll, collection_name=cname(coll), sheet_key=key, band=bi + 1,
                                   n_bands=len(bs), after_id=a, before_id=b, missing_count=b - a - 1,
                                   missing_range=f'{a+1}-{b-1}' if b - a > 2 else str(a + 1),
                                   on_sheet_candidate=(b - a) <= FAMILY_GAP))
    write_csv('flags_F4_gaps.csv', list(f4[0].keys()) if f4 else ['collection'], f4)
    bins = ['1', '2', '3', '4', '5-10', '11-60', '61-1M', '>1M']
    f5 = []
    for coll, P in prof.items():
        nst = sum(P['steps'].values())
        nm_ = P['nmulti_id']
        f5.append(dict(collection=coll, collection_name=cname(coll), census=coll in census_colls,
                       key_quality='/'.join(f'{k}:{v}' for k, v in P['kq'].items()),
                       sheets=P['nsheets'], sheets_2plus_ids=nm_,
                       pct_fit_50=round(100 * P['fit'] / nm_, 1) if nm_ else '',
                       median_spread=statistics.median(P['spreads']) if nm_ else '',
                       median_spread_largest_band=statistics.median(P['band_spreads']) if nm_ else '',
                       pct_multi_band=round(100 * P['multi'] / nm_, 1) if nm_ else '',
                       steps=nst,
                       **{f'step_{b}': P['steps'][b] for b in bins},
                       pct_step1=round(100 * P['steps']['1'] / nst, 1) if nst else '',
                       pct_step2=round(100 * P['steps']['2'] / nst, 1) if nst else ''))
    f5.sort(key=lambda d: (not d['census'], -d['sheets_2plus_ids']))
    write_csv('flags_F5_stride_profile.csv', list(f5[0].keys()), f5)

    # ---------------- summary.md
    def is_private(iid):
        p = indis.get(iid)
        if not p: return False
        by = birth_year(p['birt_date'])
        return (by is not None and by > 1925 and not p['has_deat'] and not p['deat_date'])
    def show(iid):
        p = indis.get(iid)
        if not p: return iid
        if is_private(iid):
            return f'{iid} ({(p["surname"] or "?")[:1]}.)'
        return f'{iid} {p["name"]}'
    coll_counts = defaultdict(Counter)
    for d in f1: coll_counts[d['collection']]['F1'] += 1
    for d in f2: coll_counts[d['collection']]['F2'] += 1
    for d in f3: coll_counts[d['collection']]['F3'] += 1
    for d in f4: coll_counts[d['collection']]['F4'] += 1
    L = []
    L.append('# Record-id (_APID) audit summary\n')
    L.append(f'Input: `{ged}` (read only). People: {len(indis)}; families: {len(fams)}; '
             f'citation rows with a record id: {len(rows)}; distinct person+record pairs: {len(U)}; '
             f'citations that borrowed a sheet key from another citation of the same record: {borrowed}.\n')
    L.append(f'Census-structured collections detected: {", ".join(sorted(census_colls, key=int))}.\n')
    L.append('Privacy: anyone born after 1925 with no death recorded is shown as id + surname initial.\n')
    L.append('## Counts per flag\n')
    L.append('| Flag | Rows | Note |\n|---|---|---|')
    L.append(f'| F1 shared_id | {len(f1)} | of which in database-built indexes (62476/2499/61843): {sum(d["db_index"] for d in f1)} |')
    f2c = Counter(d['apart'] for d in f2)
    L.append(f'| F2 one_person_two_places | {len(f2)} | ' + ', '.join(f'{k} {v}' for k, v in f2c.most_common()) + ' |')
    f3c = Counter(d['kind'] for d in f3)
    L.append(f'| F3 household_split | {len(f3)} | ' + ', '.join(f'{k} {v}' for k, v in f3c.items()) + ' |')
    L.append(f'| F4 gaps | {len(f4)} | missing ids in total {sum(d["missing_count"] for d in f4)}; '
             f'on-sheet candidates (gap <= {FAMILY_GAP}) {sum(d["on_sheet_candidate"] for d in f4)} |')
    L.append(f'| F5 stride_profile | {len(f5)} collections | |\n')
    L.append('## Counts per collection\n')
    L.append('| Collection | Name | F1 | F2 | F3 | F4 |\n|---|---|---|---|---|---|')
    for c in sorted(coll_counts, key=lambda c: -sum(coll_counts[c].values()))[:40]:
        cc = coll_counts[c]
        L.append(f'| {c} | {cname(c)} | {cc["F1"]} | {cc["F2"]} | {cc["F3"]} | {cc["F4"]} |')
    L.append('\n## F5 stride profile (census collections)\n')
    L.append('| Coll | Name | Sheets 2+ ids | % fit 50 | Median spread | Median largest-band spread | % multi-band | % step 1 | % step 2 |')
    L.append('|---|---|---|---|---|---|---|---|---|')
    for d in f5:
        if d['census']:
            L.append(f"| {d['collection']} | {d['collection_name']} | {d['sheets_2plus_ids']} | {d['pct_fit_50']} | "
                     f"{d['median_spread']} | {d['median_spread_largest_band']} | {d['pct_multi_band']} | {d['pct_step1']} | {d['pct_step2']} |")
    L.append('\n## Top 25 F2 cases (ranked: different state > county > place > ED > same sheet; then id distance)\n')
    L.append('| Person | Coll | Apart | Id A | Place A | Id B | Place B |\n|---|---|---|---|---|---|---|')
    for d in f2[:25]:
        L.append(f"| {show(d['person_id'])} | {d['collection']} | {d['apart']} | {d['id_a']} | {d['place_a']} ED {d['ed_a']} | "
                 f"{d['id_b']} | {d['place_b']} ED {d['ed_b']} |")
    L.append('\n## Top 15 F1 cases outside database indexes\n')
    L.append('| Coll | Record id | People |\n|---|---|---|')
    for d in [d for d in f1 if not d['db_index']][:15]:
        L.append(f"| {d['collection']} | {d['record_id']} | " + '; '.join(show(i) for i in d['person_ids'].split(' ; ')) + ' |')
    L.append('\n## Parsing problems\n')
    L.extend(f'- {p}' for p in problems[:50]) if problems else L.append('- none')
    if len(problems) > 50: L.append(f'- ... {len(problems) - 50} more')
    with open(os.path.join(outdir, 'summary.md'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(L) + '\n')
    print(f'people {len(indis)} fams {len(fams)} rows {len(rows)} uniq {len(U)} borrowed {borrowed}')
    print(f'F1 {len(f1)}  F2 {len(f2)}  F3 {len(f3)}  F4 {len(f4)}  F5 {len(f5)}  problems {len(problems)}')
    return dict(f1=f1, f2=f2, f3=f3, f4=f4, f5=f5, problems=problems)


if __name__ == '__main__':
    main()
