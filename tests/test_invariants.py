"""Mechanical invariant tests replacing prose-only rules from docs/design/."""
import copy
import json
import subprocess
from pathlib import Path
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from app.main import BASE,create_app
from app.site_facts import SAMPLE,validate_sample
from tests.test_site_fact_api import seed

WEB_DIR=BASE/'web'

def _raw_sample():
    return json.loads(SAMPLE.read_text(encoding='utf-8'))

def test_sample_schema_rejects_invalid_enum_values():
    bad=copy.deepcopy(_raw_sample())
    bad['claims'][0]['approximation']='guessed'
    with pytest.raises(ValidationError):
        validate_sample(bad)

def test_sample_schema_rejects_invalid_review_status():
    bad=copy.deepcopy(_raw_sample())
    bad['claims'][0]['review_status']='auto_approved'
    with pytest.raises(ValidationError):
        validate_sample(bad)

def test_sample_schema_rejects_duplicate_claim_id():
    bad=copy.deepcopy(_raw_sample())
    bad['claims'].append(copy.deepcopy(bad['claims'][0]))
    with pytest.raises(ValidationError):
        validate_sample(bad)

def test_sample_schema_rejects_unknown_issue_and_source():
    bad=copy.deepcopy(_raw_sample())
    bad['claims'][0]['issue_ids']=['nonexistent-issue']
    with pytest.raises(ValidationError):
        validate_sample(bad)
    bad2=copy.deepcopy(_raw_sample())
    bad2['claims'][0]['citations'][0]['source']='Z'
    with pytest.raises(ValidationError):
        validate_sample(bad2)

def test_sample_schema_enforces_pdf_vs_json_citation_fields():
    bad=copy.deepcopy(_raw_sample())
    # Claim 'site-area' has a JSON citation ('D') at index 1.
    site_area=next(c for c in bad['claims'] if c['id']=='site-area')
    site_area['citations'][1]['page']=1
    with pytest.raises(ValidationError):
        validate_sample(bad)

def test_test_mode_refuses_daily_data_directories(monkeypatch):
    monkeypatch.setenv('PLANNING_TEST_MODE','1')
    for daily in (BASE/'.data',BASE/'.data-library'):
        with pytest.raises(ValueError,match='日常资料目录'):
            create_app(daily)

def test_no_filesystem_paths_leak_in_analysis_endpoints(tmp_path):
    with TestClient(create_app(tmp_path),base_url='http://localhost') as c:
        fid,_=seed(c)
        for endpoint in (
            f'/api/folders/{fid}/site-facts',
            f'/api/folders/{fid}/precedents',
            f'/api/folders/{fid}/lean',
        ):
            r=c.get(endpoint)
            assert r.status_code==200,endpoint
            assert '"path"' not in r.text,endpoint
            assert str(tmp_path) not in r.text,endpoint
            assert '/home/' not in r.text and '/Users/' not in r.text,endpoint

import re

def test_web_js_files_pass_node_syntax_check():
    for js in sorted(WEB_DIR.glob('*.js')):
        res=subprocess.run(['node','--check',str(js)],capture_output=True,text=True)
        assert res.returncode==0,f'{js.name}: {res.stderr}'

def test_root_markdown_local_links_resolve():
    link_re=re.compile(r'!?\[[^\]]*\]\(([^)\s]+)\)')
    for md in (BASE/'README.md',BASE/'AGENTS.md'):
        text=md.read_text(encoding='utf-8')
        for target in link_re.findall(text):
            if target.startswith(('http://','https://','mailto:','#')):continue
            rel=target.split('#',1)[0]
            assert (md.parent/rel).exists(),f'{md.name} has broken link: {target}'

def test_agents_md_stays_within_context_budget():
    agents=BASE/'AGENTS.md'
    assert agents.exists()
    assert agents.stat().st_size<=2500,'AGENTS.md exceeded 2.5 KB context budget; move enforceable rules into tests/types.'

def test_frontend_api_calls_do_not_pass_fetch_options():
    bad=re.compile(r'\bapi\s*\([^)]*\{\s*method\s*:')
    for js in sorted(WEB_DIR.glob('*.js')):
        assert not bad.search(js.read_text(encoding='utf-8')),f'{js.name} double-wraps fetch options in api()'


