"""District-wide planning application screening, background integration, and brief generation.

All records remain source-attributed to official TPB / OZP Portal endpoints:
- Never merge distinct case numbers (e.g. A/K1/265 vs A/K1/265-1 EOT).
- Never convert missing/unknown decisions into approved or rejected.
- Never present approximate Perm/Detail planArea as a statutory limit.
"""
import json
import re
from urllib.parse import quote
from app.domain import exact_candidates, hk_date, normalize_case, now
from app.network import FetchError

HOST='https://www.ozp.tpb.gov.hk'

DECISION_LABELS={
    'A':('approved','批准'),
    'AC':('approved_with_conditions','附帶條件批准'),
    'AP':('approved_with_conditions','部分批准'),
    'R':('rejected','拒絕'),
    'D':('deferred','延期決定'),
    'W':('withdrawn','撤回'),
    'P':('pending','待決定'),
}

PLAN_NO_RE=re.compile(r'^[SA]/[A-Z0-9-]{1,20}/[0-9A-Z-]{1,10}$')
CASE_PREFIX_RE=re.compile(r'^[AY]/[A-Z0-9][A-Z0-9-]{0,20}/?$')
SCHEME_RE=re.compile(r'^[A-Z][A-Z0-9-]{0,15}$')

def normalize_plan_no(value):
    s=str(value or '').strip().upper()
    if not PLAN_NO_RE.fullmatch(s):
        raise ValueError('請輸入完整法定圖則編號，例如 S/K1/28 或 S/K1/30')
    return s

def normalize_case_prefix(value):
    s=str(value or '').strip().upper()
    if SCHEME_RE.fullmatch(s):
        return f'A/{s}/'
    if PLAN_NO_RE.fullmatch(s):
        parts=s.split('/')
        return f'A/{parts[1]}/'
    if CASE_PREFIX_RE.fullmatch(s):
        return s if s.endswith('/') else s+'/'
    raise ValueError('請輸入地區或編號前綴，例如 K1、A/K1/ 或 S/K1/28')

def classify_decision(code):
    raw=str(code or '').strip().upper()
    if not raw:
        return 'unknown','未決定／未載明'
    if raw in DECISION_LABELS:
        return DECISION_LABELS[raw]
    return 'other',f'其他（{raw}）'

def normalize_search_row(row):
    case_no=str(row.get('caseNo') or '').strip().upper()
    decision_group,decision_label=classify_decision(row.get('appDeciCode'))
    received=hk_date(row.get('receDate'))
    decided=hk_date(row.get('deciDate')) or hk_date(row.get('meetingDate'))
    year_src=decided or received
    year=int(year_src[:4]) if year_src and len(year_src)>=4 and year_src[:4].isdigit() else None
    return {
        'case_no':case_no,
        'plan_no':str(row.get('planNo') or '').strip().upper() or None,
        'dpo':row.get('dpo') or None,
        'schm_code':row.get('schmCode') or None,
        'app_type':row.get('appType') or None,
        'received_date':received,
        'decision_date':decided,
        'year':year,
        'decision_code':str(row.get('appDeciCode') or '').strip().upper() or None,
        'decision_group':decision_group,
        'decision_label':decision_label,
        'applied_use_tc':row.get('aplyUseTC') or '',
        'applied_use_en':row.get('aplyUseEN') or '',
        'remark_tc':row.get('remarkTC') or '',
        'remark_en':row.get('remarkEN') or '',
        'gist_en':row.get('gistEN') or None,
        'gist_tc':row.get('gistTC') or None,
        'source_url':HOST+'/api/Perm',
    }

def filter_applications(rows,*,plan_no=None,keyword=None,decision=None,year_from=None,year_to=None,app_type=None):
    """Deterministically normalize and filter official application search rows."""
    seen=set();items=[]
    for raw in rows:
        item=normalize_search_row(raw)
        if not item['case_no']:continue
        dedup_key=(item['case_no'],item['plan_no'],item['app_type'],item['received_date'])
        if dedup_key in seen:continue
        seen.add(dedup_key)
        items.append(item)

    if plan_no:
        target=normalize_plan_no(plan_no)
        items=[i for i in items if i['plan_no']==target]
    if keyword:
        terms=[t.lower() for t in re.split(r'\s+',keyword.strip()) if t]
        def matches(i):
            blob=' '.join([i['case_no'],i['plan_no'] or '',i['applied_use_tc'],i['applied_use_en'],i['remark_tc'],i['remark_en']]).lower()
            return all(t in blob for t in terms)
        items=[i for i in items if matches(i)]
    if decision and decision!='all':
        if decision=='approved_any':
            items=[i for i in items if i['decision_group'] in ('approved','approved_with_conditions')]
        else:
            items=[i for i in items if i['decision_group']==decision]
    if app_type:
        want=app_type.strip().upper()
        items=[i for i in items if (i['app_type'] or '').upper()==want]
    if year_from is not None:
        items=[i for i in items if i['year'] is not None and i['year']>=year_from]
    if year_to is not None:
        items=[i for i in items if i['year'] is not None and i['year']<=year_to]

    items.sort(key=lambda i:(i['decision_date'] or i['received_date'] or '',i['case_no']),reverse=True)
    summary={
        'total':len(items),
        'approved':sum(1 for i in items if i['decision_group'] in ('approved','approved_with_conditions')),
        'rejected':sum(1 for i in items if i['decision_group']=='rejected'),
        'deferred':sum(1 for i in items if i['decision_group']=='deferred'),
        'other_or_unknown':sum(1 for i in items if i['decision_group'] not in ('approved','approved_with_conditions','rejected','deferred')),
    }
    return {'items':items,'summary':summary}

def _post_json(client,url,data):
    payload=json.loads(client.request(url,data))
    if not isinstance(payload,dict) or payload.get('IsSuccess') is not True or not isinstance(payload.get('Data'),list):
        raise FetchError('官方接口返回未成功或未知格式')
    return payload['Data']

def fetch_district_applications(client,*,query,plan_no=None,keyword=None,decision=None,year_from=None,year_to=None,app_type=None):
    """Query official TPB Perm/Amend search API by district/OZP prefix and filter results."""
    prefix=normalize_case_prefix(query)
    endpoint=HOST+('/api/Amend' if prefix.startswith('Y/') else '/api/Perm')
    rows=_post_json(client,endpoint,{'caseNo':prefix})
    filtered=filter_applications(rows,plan_no=plan_no,keyword=keyword,decision=decision,
                                 year_from=year_from,year_to=year_to,app_type=app_type)
    return {
        'query':query,
        'prefix':prefix,
        'plan_no':normalize_plan_no(plan_no) if plan_no else None,
        'source_url':endpoint,
        'retrieved_at':now(),
        'notice':'此列表來自城規會公開檢索接口，僅供快速篩選參考；個案背景與條款仍須核對官方主文件與會議記錄，過往決定不構成具約束力先例。',
        **filtered,
    }

def normalize_case_background(detail):
    """Convert one official Perm/Detail record into a source-attributed comparison row."""
    case_no=str(detail.get('caseNo') or '').strip().upper()
    decision_group,decision_label=classify_decision(detail.get('appDeciCode'))
    subjects=detail.get('subj') or []
    addr_tc='；'.join(s.get('locatAddrTC') for s in subjects if s.get('locatAddrTC'))
    addr_en='; '.join(s.get('locatAddrEN') for s in subjects if s.get('locatAddrEN'))
    areas=[s.get('planArea') for s in subjects if s.get('planArea') is not None]
    site_area=areas[0] if areas else None

    meetings=[]
    for m in detail.get('meetDetail') or []:
        mg,ml=classify_decision(m.get('appDeciCode'))
        meetings.append({
            'meet_no':m.get('meetNo'),
            'authority':m.get('authTypeCode') or None,
            'decision_date':hk_date(m.get('deciDate')),
            'minute_date':hk_date(m.get('minuteDate')),
            'decision_code':str(m.get('appDeciCode') or '').strip().upper() or None,
            'decision_group':mg,
            'decision_label':ml,
            'decision_tc':(m.get('deciTC') or '').strip(),
            'decision_en':(m.get('deciEN') or '').strip(),
            'minutes_en':m.get('MinsLinkEN') or None,
            'minutes_tc':m.get('MinsLinkTC') or None,
        })
    meetings.sort(key=lambda x:x['decision_date'] or '')
    latest_date=meetings[-1]['decision_date'] if meetings else hk_date(detail.get('deciDate'))
    return {
        'case_no':case_no,
        'plan_no':str(detail.get('planNo') or '').strip().upper() or None,
        'dpo':detail.get('dpo') or None,
        'app_type':detail.get('appType') or None,
        'received_date':hk_date(detail.get('receDate')),
        'latest_decision_date':latest_date,
        'decision_code':str(detail.get('appDeciCode') or '').strip().upper() or None,
        'decision_group':decision_group,
        'decision_label':decision_label,
        'location_tc':addr_tc or None,
        'location_en':addr_en or None,
        'site_area_m2':site_area,
        'site_area_note':'來自官方 Perm/Detail planArea（近似／申請申報數值，非地契實測或法定上限）' if site_area is not None else '官方詳情未載明面積',
        'applied_use_tc':detail.get('aplyUseTC') or '',
        'applied_use_en':detail.get('aplyUseEN') or '',
        'prev_case_no':detail.get('prevCaseNo') or None,
        'next_case_no':detail.get('nextCaseNo') or None,
        'gist_en':detail.get('gistEN') or None,
        'gist_tc':detail.get('gistTC') or None,
        'meetings':meetings,
        'source_url':HOST+('/api/Amend/Detail/' if case_no.startswith('Y/') else '/api/Perm/Detail/'),
    }

def fetch_case_backgrounds(client,case_nos):
    """Fetch official Perm/Detail backgrounds for 1..10 selected cases."""
    cleaned=[]
    for raw in case_nos:
        c=normalize_case(raw)
        if c not in cleaned:cleaned.append(c)
    if not cleaned:raise ValueError('請至少選擇 1 宗申請編號')
    if len(cleaned)>10:raise ValueError('單次最多整合 10 宗案例')
    cases=[];errors=[]
    for case_no in cleaned:
        is_amend=case_no.startswith('Y/')
        url=HOST+('/api/Amend/Detail/' if is_amend else '/api/Perm/Detail/')
        try:
            rows=_post_json(client,url,{'caseNo':case_no,'appType':'amendment' if is_amend else 'permission'})
            matches=exact_candidates(rows,case_no)
            if not matches:
                errors.append({'case_no':case_no,'error':'官方詳情未找到相符編號'})
                continue
            cases.append(normalize_case_background(matches[0]))
        except Exception as exc:
            errors.append({'case_no':case_no,'error':str(exc)})
    return {
        'cases':cases,
        'errors':errors,
        'retrieved_at':now(),
        'brief_markdown':build_comparison_brief(cases),
    }

def build_comparison_brief(cases,ozp_zone=None):
    """Build a source-attributed Markdown background brief from integrated cases and optional OZP zone."""
    lines=['# 同區規劃申請背景整合簡報（研究草稿）','']
    lines.append('> 注意：本簡報由城規會公開資料自動整理，僅供背景研究參考，不構成專業規劃或法律意見；過往決定不具約束力，所有參數仍須核對原件。')
    lines.append('')
    if ozp_zone:
        lines.append(f"## 適用法定圖則分區註釋：{ozp_zone.get('plan_no','')} · {ozp_zone.get('name','')}")
        if ozp_zone.get('planning_intention'):
            lines.append(f"- **規劃意向**（p.{ozp_zone.get('start_page')}）：{ozp_zone['planning_intention']}")
        if ozp_zone.get('highlighted_restrictions'):
            lines.append('- **已標亮發展限制摘錄（Remarks）**：')
            for r in ozp_zone['highlighted_restrictions']:
                lines.append(f"  - [{r['kind']}] p.{r['page']}：{r['excerpt']}")
        lines.append('')
    lines.append('## 同區申請對比表')
    lines.append('')
    lines.append('| 申請編號 | 圖則版本 | 位置 | 申報面積 (m²) | 申請用途 | 最新決定 | 決定日期 |')
    lines.append('| --- | --- | --- | ---: | --- | --- | --- |')
    for c in cases:
        loc=(c.get('location_tc') or c.get('location_en') or '—').replace('|','／')
        use=(c.get('applied_use_tc') or c.get('applied_use_en') or '—').replace('|','／')
        area=f"約 {c['site_area_m2']:,.0f}" if isinstance(c.get('site_area_m2'),(int,float)) else '未載明'
        lines.append(f"| {c['case_no']} | {c.get('plan_no') or '—'} | {loc} | {area} | {use} | {c['decision_label']} | {c.get('latest_decision_date') or '—'} |")
    lines.append('')
    for c in cases:
        lines.append(f"### {c['case_no']}（{c.get('plan_no') or '未載明圖則'} · {c['decision_label']}）")
        if c.get('location_tc') or c.get('location_en'):
            lines.append(f"- **地址**：{c.get('location_tc') or c.get('location_en')}")
        lines.append(f"- **面積備註**：{c.get('site_area_note')}")
        if c.get('prev_case_no') or c.get('next_case_no'):
            lines.append(f"- **關聯編號**：前案 `{c.get('prev_case_no') or '—'}` ／ 後續 `{c.get('next_case_no') or '—'}`")
        if c.get('gist_en'):
            lines.append(f"- **官方 Gist (EN)**：{c['gist_en']}")
        if c.get('meetings'):
            lines.append('- **會議決定紀錄**：')
            for m in c['meetings']:
                summary=(m.get('decision_tc') or m.get('decision_en') or '').replace('\r',' ').replace('\n',' ').strip()
                if len(summary)>220:summary=summary[:220]+'…'
                mins=f"（[會議記錄]({m['minutes_en']})）" if m.get('minutes_en') else ''
                lines.append(f"  - {m.get('decision_date') or '—'} · 第 {m.get('meet_no') or '—'} 次 {m.get('authority') or ''}：{m['decision_label']} — {summary}{mins}")
        lines.append('')
    return '\n'.join(lines).strip()+'\n'
