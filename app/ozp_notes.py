"""Official OZP Notes retrieval and deterministic PDF text-layer zone highlighter.

Invariants:
- Never silently substitute a newer OZP version when a historical plan returns non-PDF JSON.
- Extract zone schedules and PR/GFA/BH restrictions deterministically from PDF text layers with exact 1-indexed page numbers.
- Preserve exact BH units (mPD vs m vs storeys); never conflate them.
"""
import hashlib
import re
from io import BytesIO
from urllib.parse import quote
from pypdf import PdfReader
from app.district_precedents import normalize_plan_no
from app.domain import now

HOST='https://www.ozp.tpb.gov.hk'

ZONE_ALIASES={
    'C':'COMMERCIAL',
    'R(A)':'RESIDENTIAL (GROUP A)',
    'R(B)':'RESIDENTIAL (GROUP B)',
    'R(C)':'RESIDENTIAL (GROUP C)',
    'R(D)':'RESIDENTIAL (GROUP D)',
    'R(E)':'RESIDENTIAL (GROUP E)',
    'CDA':'COMPREHENSIVE DEVELOPMENT AREA',
    'OU':'OTHER SPECIFIED USES',
    'G/IC':'GOVERNMENT, INSTITUTION OR COMMUNITY',
    'GIC':'GOVERNMENT, INSTITUTION OR COMMUNITY',
    'O':'OPEN SPACE',
    'V':'VILLAGE TYPE DEVELOPMENT',
    'GB':'GREEN BELT',
    'I':'INDUSTRIAL',
    'U':'UNDETERMINED',
    'CPA':'COASTAL PROTECTION AREA',
    'CA':'CONSERVATION AREA',
    'AGR':'AGRICULTURE',
}

REVERSE_ALIAS={v:k for k,v in ZONE_ALIASES.items() if k!='GIC'}

ZONE_HEADING_RE=re.compile(
    r'^(COMMERCIAL(?:\s*\(\d+\))?|RESIDENTIAL\s*\(GROUP\s+[A-E]\)(?:\s*\d+)?|COMPREHENSIVE\s+DEVELOPMENT\s+AREA(?:\s*\(\d+\))?|'
    r'OTHER\s+SPECIFIED\s+USES(?:\s*\([^)]+\))?|GOVERNMENT,\s*INSTITUTION\s+OR\s+COMMUNITY(?:\s*\(\d+\))?|'
    r'OPEN\s+SPACE(?:\s*\(\d+\))?|VILLAGE\s+TYPE\s+DEVELOPMENT|GREEN\s+BELT|INDUSTRIAL(?:\s*\(GROUP\s+[A-Z]\))?|'
    r'UNDETERMINED|COASTAL\s+PROTECTION\s+AREA|CONSERVATION\s+AREA|AGRICULTURE|'
    r'商業(?:\s*[\(（]\d+[\)）])?|住宅\s*[\(（][甲乙丙丁戊]類[\)）](?:\s*\d+)?|綜合發展區(?:\s*[\(（]\d+[\)）])?|'
    r'其他指定用途(?:\s*[\(（][^\)）]+[\)）])?|政府、機構或社區(?:\s*[\(（]\d+[\)）])?|'
    r'休憩用地(?:\s*[\(（]\d+[\)）])?|鄉村式發展|綠化地帶|工業(?:\s*[\(（][甲乙丙丁]類[\)）])?|未決定用途)\s*$',
    re.I,
)

RESTRICTION_PATTERNS=[
    ('Plot Ratio / 地積比率',re.compile(r'[^.\n。]{0,120}(?:plot\s+ratio|地積比率)[^.\n。]{0,160}[.。]?',re.I)),
    ('GFA / 總樓面面積',re.compile(r'[^.\n。]{0,120}(?:gross\s+floor\s+area|\bGFA\b|總樓面面積)[^.\n。]{0,160}[.。]?',re.I)),
    ('Building Height (mPD)',re.compile(r'[^.\n。]{0,120}\b\d+(?:\.\d+)?\s*(?:metres?\s+above\s+Principal\s+Datum|mPD|主水平基準上\s*\d+(?:\.\d+)?\s*米)[^.\n。]{0,140}[.。]?',re.I)),
    ('Building Height (storeys / 層數)',re.compile(r'[^.\n。]{0,120}\b\d+\s*(?:storeys?|層)[^.\n。]{0,140}[.。]?',re.I)),
    ('Site Coverage / 上蓋面積',re.compile(r'[^.\n。]{0,120}(?:site\s+coverage|上蓋面積)[^.\n。]{0,140}[.。]?',re.I)),
]

class OzpUnavailableError(Exception):pass

def plan_note_url(plan_no,lang='EN'):
    clean=normalize_plan_no(plan_no)
    l='TC' if str(lang).upper()=='TC' else 'EN'
    return f"{HOST}/api/Plan/PlanNote?planNo={quote(clean,safe='')}&lang={l}&ext=pdf&dType=in"

def _clean_space(text):
    return re.sub(r'[ \t]+',' ',text).strip()

def _extract_restrictions(page_chunks):
    hits=[];seen=set()
    for page_no,text in page_chunks:
        for kind,pat in RESTRICTION_PATTERNS:
            for m in pat.finditer(text):
                excerpt=_clean_space(m.group(0).replace('\n',' '))
                if len(excerpt)<10:continue
                key=(kind,page_no,excerpt[:80].lower())
                if key in seen:continue
                seen.add(key)
                hits.append({'kind':kind,'page':page_no,'excerpt':excerpt})
    return hits

def _parse_zone_body(name,page_chunks):
    full='\n'.join(text for _,text in page_chunks)
    intention=''
    m_int=re.search(r'(?:Planning\s+Intention|規劃意向)\s*(.*?)(?:\n\s*(?:Remarks|備註)\b|\n\s*(?:Column\s*1|第一欄)\b|$)',full,re.I|re.S)
    if m_int:
        intention=_clean_space(m_int.group(1).replace('\n',' '))
    remarks_text=''
    m_rem=re.search(r'(?:\bRemarks\b|備註)\s*(.*)$',full,re.I|re.S)
    if m_rem:
        remarks_text=m_rem.group(1).strip()

    # Extract Column 1 / Column 2 lines deterministically when present in text layer
    col1=[];col2=[]
    in_cols=False
    for _,text in page_chunks:
        for line in text.splitlines():
            s=line.strip()
            if not s:continue
            if (re.search(r'Column\s*1',s,re.I) and re.search(r'Column\s*2',s,re.I)) or ('第一欄' in s and '第二欄' in s):
                in_cols=True;continue
            if re.match(r'^(Planning\s+Intention|Remarks|規劃意向|備註)\b',s,re.I):
                in_cols=False;continue
            if not in_cols:continue
            if re.search(r'\(Always\s+permitted\)|\(Uses\s+that\s+may\s+be\s+permitted|經常准許的用途|須先向城市規劃委員會申請',s,re.I):
                continue
            parts=re.split(r'\s{2,}|\t',s)
            if len(parts)>=2:
                if parts[0].strip():col1.append(parts[0].strip())
                if parts[1].strip():col2.append(parts[1].strip())
            else:
                col1.append(s)

    base_upper=re.sub(r'\s*\([^)]*\)\s*$','',name.upper()).strip() if not name.upper().startswith('RESIDENTIAL') else name.upper().strip()
    code=REVERSE_ALIAS.get(name.upper().strip()) or REVERSE_ALIAS.get(base_upper)
    return {
        'code':code,
        'name':name,
        'start_page':page_chunks[0][0],
        'end_page':page_chunks[-1][0],
        'planning_intention':intention or None,
        'column_1':col1[:60],
        'column_2':col2[:60],
        'remarks':remarks_text[:4000] if remarks_text else None,
        'highlighted_restrictions':_extract_restrictions(page_chunks),
    }

def extract_ozp_zones(pdf_bytes,zone_query=None):
    """Deterministically extract OZP zone schedules and PR/GFA/BH remarks from a Notes PDF."""
    if not pdf_bytes.startswith(b'%PDF-'):
        raise ValueError('輸入檔案不是有效的 PDF 文件')
    reader=PdfReader(BytesIO(pdf_bytes))
    if reader.is_encrypted:
        raise ValueError('OZP Notes PDF 已加密，無法解析')
    pages=[(idx+1,page.extract_text() or '') for idx,page in enumerate(reader.pages)]

    sections=[]
    current_name=None
    current_chunks=[]
    for page_no,text in pages:
        lines=text.splitlines()
        page_heading=None
        for line in lines[:18]:
            cand=_clean_space(line)
            if ZONE_HEADING_RE.fullmatch(cand):
                page_heading=cand
                break
        if page_heading:
            norm_head=page_heading.upper()
            if current_name and norm_head!=current_name.upper():
                sections.append(_parse_zone_body(current_name,current_chunks))
                current_name=page_heading
                current_chunks=[(page_no,text)]
            elif current_name:
                current_chunks.append((page_no,text))
            else:
                current_name=page_heading
                current_chunks=[(page_no,text)]
        elif current_name:
            if re.search(r'^\s*(?:EXPLANATORY\s+STATEMENT\b|說明書)',text,re.I|re.M):
                sections.append(_parse_zone_body(current_name,current_chunks))
                current_name=None;current_chunks=[]
            else:
                current_chunks.append((page_no,text))
    if current_name and current_chunks:
        sections.append(_parse_zone_body(current_name,current_chunks))

    zone_index=[{'code':z['code'],'name':z['name'],'start_page':z['start_page'],'end_page':z['end_page'],
                 'restriction_count':len(z['highlighted_restrictions'])} for z in sections]

    matched=sections
    if zone_query and zone_query.strip():
        q=zone_query.strip().upper()
        expanded=ZONE_ALIASES.get(q,q)
        matched=[z for z in sections if q==(z['code'] or '').upper() or expanded in z['name'].upper() or q in z['name'].upper()]

    fallback=[] if sections else _extract_restrictions(pages)[:40]
    return {
        'pages':len(pages),
        'zones':zone_index,
        'matched_zones':matched,
        'fallback_restrictions':fallback,
        'all_restrictions_count':sum(len(z['highlighted_restrictions']) for z in sections) or len(fallback),
    }

def fetch_ozp_notes(client,store,plan_no,lang='EN',zone_query=None):
    """Fetch official OZP Notes PDF (never substituting newer plans for historical versions)."""
    clean=normalize_plan_no(plan_no)
    l='TC' if str(lang).upper()=='TC' else 'EN'
    url=plan_note_url(clean,l)
    body=client.request(url)
    if not body.startswith(b'%PDF-'):
        raise OzpUnavailableError(
            f'官方 PlanNote 接口未返回 {clean} 的 PDF（歷史或已被取代的圖則版本不會自動以現行版本替代，請核對最新現行圖則編號或手動查閱歷史政府憲報／立法會參考資料摘要）。'
        )
    store.content(body)
    digest=hashlib.sha256(body).hexdigest()
    parsed=extract_ozp_zones(body,zone_query=zone_query)
    return {
        'plan_no':clean,
        'lang':l,
        'sha256':digest,
        'bytes':len(body),
        'source_url':url,
        'retrieved_at':now(),
        'notice':'此解析結果直接抽取自官方 OZP Notes PDF 文字層，每項限制均保留原頁碼；法定詮釋與註腳仍以官方 PDF 原件為準。',
        **parsed,
    }
