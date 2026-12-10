"""Reviewed A/K1/265 site-fact sample, bound to saved originals by content hash."""
import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

SAMPLE=Path(__file__).resolve().parent/'sample_data'/'ak1_265.json'
QuestionId=Literal['identity','use','scale','meaning','planning','history','unknowns']
ClaimNature=Literal['application_proposal','approved','department_comment','existing',
                    'historical_record','lease_record','planning_limit','statutory_limit','derived_estimate']
SourceStage=Literal['application','supplementary_information','department_comment','staff_paper',
                    'meeting_discussion','meeting_decision','gazette_notice','other']
AssertedBy=Literal['applicant','planning_department','town_planning_board','other_department','practitioner','unknown']
ApproximationKind=Literal['exact','approximate','upper_bound','unknown']
ReviewStatus=Literal['pending','user_confirmed_source_value','user_edited','removed']
SourceFormat=Literal['pdf','json']
IssueStatus=Literal['missing_document','not_researched','to_compare','resolved']
QUESTIONS=set(QuestionId.__args__)

class SourceRecord(BaseModel):
    model_config=ConfigDict(extra='allow')
    title:str=Field(min_length=1)
    format:SourceFormat
    document_date:str=Field(min_length=1)
    sha256:str=Field(min_length=64,max_length=64)
    url:str=Field(min_length=1)

class CitationRecord(BaseModel):
    model_config=ConfigDict(extra='allow')
    source:str=Field(min_length=1)
    page:int|None=Field(default=None,ge=1)
    locator:str|None=None
    json_path:str|None=None
    excerpt:str|None=None
    context_before:str=''
    context_after:str=''

class QuestionRecord(BaseModel):
    id:QuestionId
    label:str=Field(min_length=1)

class ClaimRecord(BaseModel):
    model_config=ConfigDict(extra='allow')
    id:str=Field(min_length=1)
    question:QuestionId
    label:str=Field(min_length=1)
    value:str=Field(min_length=1)
    unit:str|None=None
    time:str=Field(min_length=1)
    nature:ClaimNature
    scope:str=Field(min_length=1)
    stage:SourceStage
    asserted_by:AssertedBy
    approximation:ApproximationKind
    review_status:ReviewStatus
    review_note:str|None=None
    issue_ids:list[str]=Field(default_factory=list)
    citations:list[CitationRecord]=Field(min_length=1)

class InterpretationRecord(BaseModel):
    model_config=ConfigDict(extra='allow')
    id:str=Field(min_length=1)
    text:str=Field(min_length=1)
    citations:list[CitationRecord]=Field(default_factory=list)

class IssueRecord(BaseModel):
    model_config=ConfigDict(extra='allow')
    id:str=Field(min_length=1)
    title:str=Field(min_length=1)
    priority:int=Field(ge=1)
    status:IssueStatus
    needed:str=Field(min_length=1)

class SiteFactSample(BaseModel):
    model_config=ConfigDict(extra='allow')
    case_no:str=Field(min_length=1)
    as_of:str=Field(min_length=1)
    acquired:str=Field(min_length=1)
    provenance:str=Field(min_length=1)
    sources:dict[str,SourceRecord]
    questions:list[QuestionRecord]
    claims:list[ClaimRecord]
    interpretations:list[InterpretationRecord]
    issues:list[IssueRecord]

    @model_validator(mode='after')
    def check_references(self):
        ids=[c.id for c in self.claims]
        if len(ids)!=len(set(ids)):raise ValueError('場地資料編號重複')
        issue_ids={i.id for i in self.issues}
        for claim in self.claims:
            if not set(claim.issue_ids)<=issue_ids:raise ValueError('未知待查事項：'+claim.id)
        for row in [*self.claims,*self.interpretations]:
            for c in row.citations:
                if c.source not in self.sources:raise ValueError('未知來源：'+row.id)
                fmt=self.sources[c.source].format
                if fmt=='json' and (not c.json_path or c.page is not None):
                    raise ValueError('JSON 引用必須提供 json_path 且不含 page：'+row.id)
                if fmt=='pdf' and c.page is None:
                    raise ValueError('PDF 引用必須提供 page：'+row.id)
        return self

def validate_sample(data):
    """Validate raw site-fact sample dict against typed domain schema."""
    SiteFactSample.model_validate(data)
    return data

@lru_cache(maxsize=1)
def _sample():
    data=json.loads(SAMPLE.read_text(encoding='utf-8'))
    return validate_sample(data)

def load_sample():
    """The immutable sample with source identity copied into every citation."""
    data=copy.deepcopy(_sample())
    for row in [*data['claims'],*data['interpretations']]:
        for c in row['citations']:
            s=data['sources'][c['source']]
            c.update(source_sha256=s['sha256'],source_url=s['url'],source_title=s['title'],
                     source_format=s['format'],source_date=s['document_date'])
            c.setdefault('page',None);c.setdefault('json_path',None)
            c.setdefault('context_before','');c.setdefault('context_after','')
    return data

def _versions(documents):
    for display in documents:
        yield display
        yield from display.get('versions',[])

def matching_version(documents,citation):
    """Exact bytes decide identity; the URL only orders equal-hash copies and warns."""
    matches=[v for v in _versions(documents) if v.get('sha256')==citation['source_sha256'] and v.get('status')=='ready']
    if not matches:return None
    matches.sort(key=lambda v:(v.get('url')!=citation.get('source_url'),v.get('source_run',''),v.get('id','')))
    chosen=matches[0];observed=chosen.get('url')
    warnings=([] if observed==citation.get('source_url') else
              ['source_url_missing'] if not observed else ['source_url_changed'])
    return {'doc_id':chosen['id'],'source_run':chosen['source_run'],'observed_url':observed,'warnings':warnings}

def _resolve(citation,documents,history):
    citation.update(doc_id=None,source_run=None,observed_url=None,warnings=[])
    if citation['source_format']!='pdf':
        citation['availability']='not_pdf';return
    found=matching_version(documents,citation)
    if found:
        citation.update(found,availability='ready');return
    if history is not None and matching_version(history,citation):
        citation['availability']='outside_scope';return
    same_source=[v for v in _versions(documents) if v.get('url')==citation['source_url'] and v.get('status')=='ready']
    citation['availability']='version_mismatch' if same_source else 'missing_original'

def resolve_sample(folder_view,history_documents=None):
    """Return the sample with each PDF citation bound to a visible saved version, if any.

    `history_documents` is the unscoped folder view, used only to tell a version hidden
    by the selected run/date (outside_scope) apart from one that was never saved."""
    data=load_sample()
    if folder_view.get('case_no')!=data['case_no']:raise KeyError(folder_view.get('case_no'))
    documents=folder_view.get('documents',[])
    for row in [*data['claims'],*data['interpretations']]:
        for c in row['citations']:_resolve(c,documents,history_documents)
    del data['sources']
    return data
