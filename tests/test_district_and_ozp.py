"""Unit and API tests for district-wide application screening, background integration, and OZP Notes highlighting."""
import json
from io import BytesIO
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from app.district_precedents import (
    build_comparison_brief,
    filter_applications,
    normalize_case_background,
    normalize_case_prefix,
    normalize_plan_no,
)
from app.main import create_app
from app.ozp_notes import extract_ozp_zones, plan_note_url

FIXTURES=Path(__file__).resolve().parent.parent/'docs/research/2026-09-05-api-feasibility'

def _make_pdf(pages_text):
    """Build a minimal valid text-layer PDF in memory for deterministic OZP parser tests."""
    writer=PdfWriter()
    for text in pages_text:
        page=writer.add_blank_page(width=595,height=842)
        font=DictionaryObject({
            NameObject('/Type'):NameObject('/Font'),
            NameObject('/Subtype'):NameObject('/Type1'),
            NameObject('/BaseFont'):NameObject('/Helvetica'),
        })
        font_ref=writer._add_object(font)
        page[NameObject('/Resources')]=DictionaryObject({
            NameObject('/Font'):DictionaryObject({NameObject('/F1'):font_ref})
        })
        y=780
        cmds=['BT','/F1 10 Tf']
        for line in text.splitlines():
            escaped=line.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')
            cmds.append(f'1 0 0 1 50 {y} Tm ({escaped}) Tj')
            y-=14
        cmds.append('ET')
        stream=DecodedStreamObject()
        stream.set_data('\n'.join(cmds).encode('latin-1'))
        page[NameObject('/Contents')]=writer._add_object(stream)
    buf=BytesIO()
    writer.write(buf)
    return buf.getvalue()

SAMPLE_OZP_PDF=_make_pdf([
    'COMMERCIAL\nColumn 1  Column 2\nEating Place  Hotel\nShop and Services  Flat\nPlanning Intention\nThis zone is intended primarily for commercial developments.\nRemarks\n(1) No new development shall exceed a maximum plot ratio of 12.0.\n(2) Maximum building height of 100 metres above Principal Datum (mPD) and 25 storeys.',
    'RESIDENTIAL (GROUP A)\nColumn 1  Column 2\nFlat  Eating Place\nPlanning Intention\nIntended primarily for high-density residential developments.\nRemarks\n(1) Maximum domestic plot ratio of 7.5 and non-domestic GFA of 2,500 sq.m.\n(2) Maximum site coverage of 60 per cent.',
    'EXPLANATORY STATEMENT\nGeneral background only.',
])

def test_prefix_and_plan_normalization():
    assert normalize_plan_no(' s/k1/30 ')=='S/K1/30'
    assert normalize_case_prefix('K1')=='A/K1/'
    assert normalize_case_prefix('S/K1/28')=='A/K1/'
    assert normalize_case_prefix('A/YL-PS')=='A/YL-PS/'
    with pytest.raises(ValueError):normalize_plan_no('not-a-plan')
    with pytest.raises(ValueError):normalize_case_prefix('123!!')

def test_filter_applications_preserves_eot_identity_and_unknown_decisions():
    raw=json.loads((FIXTURES/'perm-search.json').read_text(encoding='utf-8'))['Data']
    res=filter_applications(raw,keyword='Eating Place')
    # A/K1/265 and A/K1/265-1 MUST remain distinct rows; null decision stays unknown.
    assert [i['case_no'] for i in res['items']]==['A/K1/265-1','A/K1/265']
    by_id={i['case_no']:i for i in res['items']}
    assert by_id['A/K1/265']['decision_group']=='approved_with_conditions'
    assert by_id['A/K1/265-1']['decision_group']=='unknown'
    assert res['summary']=={'total':2,'approved':1,'rejected':0,'deferred':0,'other_or_unknown':1}

    approved_only=filter_applications(raw,decision='approved_any')
    assert [i['case_no'] for i in approved_only['items']]==['A/K1/265']

def test_normalize_case_background_and_brief_keeps_meetings_and_approximate_area():
    detail=json.loads((FIXTURES/'perm-detail.json').read_text(encoding='utf-8'))['Data'][0]
    bg=normalize_case_background(detail)
    assert bg['case_no']=='A/K1/265' and bg['plan_no']=='S/K1/28'
    assert bg['site_area_m2']==5410.0 and '近似' in bg['site_area_note']
    assert len(bg['meetings'])==2
    assert [m['meet_no'] for m in bg['meetings']]==[699,705]
    brief=build_comparison_brief([bg])
    assert 'A/K1/265' in brief and 'S/K1/28' in brief and '不具約束力' in brief

def test_extract_ozp_zones_highlights_restrictions_with_exact_pages_and_units():
    parsed=extract_ozp_zones(SAMPLE_OZP_PDF,zone_query='C')
    assert parsed['pages']==3
    assert [z['code'] for z in parsed['zones']]==['C','R(A)']
    assert len(parsed['matched_zones'])==1
    z=parsed['matched_zones'][0]
    assert z['name']=='COMMERCIAL' and z['start_page']==1 and z['end_page']==1
    kinds={r['kind'] for r in z['highlighted_restrictions']}
    assert 'Plot Ratio / 地積比率' in kinds
    assert 'Building Height (mPD)' in kinds
    assert 'Building Height (storeys / 層數)' in kinds
    assert all(r['page']==1 for r in z['highlighted_restrictions'])
    assert plan_note_url('S/K1/30','EN').endswith('planNo=S%2FK1%2F30&lang=EN&ext=pdf&dType=in')

def test_district_and_ozp_api_endpoints_and_no_path_leaks(tmp_path):
    search_bytes=(FIXTURES/'perm-search.json').read_bytes()
    detail_bytes=(FIXTURES/'perm-detail.json').read_bytes()

    class FakeClient:
        def __init__(self,root):self.root=root
        def close(self):pass
        def request(self,url,data=None):
            if url.endswith('/api/Perm'):return search_bytes
            if url.endswith('/api/Perm/Detail/'):return detail_bytes
            if 'S%2FK1%2F30' in url:return SAMPLE_OZP_PDF
            if 'S%2FK1%2F28' in url:return b'{"IsSuccess":false,"Message":"Not found"}'
            raise AssertionError('Unexpected URL: '+url)

    app=create_app(tmp_path)
    app.state.service.client_factory=FakeClient
    with TestClient(app,base_url='http://localhost') as c:
        r_search=c.post('/api/district/search',json={'query':'K1','keyword':'Eating'})
        assert r_search.status_code==200
        assert len(r_search.json()['items'])==2
        assert '"path"' not in r_search.text and str(tmp_path) not in r_search.text

        r_ozp=c.post('/api/ozp/notes',json={'plan_no':'S/K1/30','lang':'EN','zone':'R(A)'})
        assert r_ozp.status_code==200
        ozp_data=r_ozp.json()
        assert ozp_data['plan_no']=='S/K1/30' and len(ozp_data['matched_zones'])==1
        assert ozp_data['matched_zones'][0]['start_page']==2
        assert '"path"' not in r_ozp.text and str(tmp_path) not in r_ozp.text

        # Historical plan returning JSON IsSuccess=false must fail honestly (404), never substitute newer plan.
        r_hist=c.post('/api/ozp/notes',json={'plan_no':'S/K1/28','lang':'EN'})
        assert r_hist.status_code==404
        assert '不會自動以現行版本替代' in r_hist.json()['detail']

        r_cmp=c.post('/api/district/compare',json={
            'case_nos':['A/K1/265'],
            'ozp_zone':{'plan_no':'S/K1/30',**ozp_data['matched_zones'][0]},
        })
        assert r_cmp.status_code==200
        cmp_data=r_cmp.json()
        assert len(cmp_data['cases'])==1
        assert 'S/K1/30' in cmp_data['brief_markdown'] and 'A/K1/265' in cmp_data['brief_markdown']
        assert '"path"' not in r_cmp.text and str(tmp_path) not in r_cmp.text
