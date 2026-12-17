"""Routes for district-wide application screening, background comparison, and OZP Notes highlighting."""
from fastapi import HTTPException
from pydantic import BaseModel,Field
from app.district_precedents import (
    build_comparison_brief,
    fetch_case_backgrounds,
    fetch_district_applications,
)
from app.network import FetchError
from app.ozp_notes import OzpUnavailableError,fetch_ozp_notes

class DistrictSearchInput(BaseModel):
    query:str=Field(min_length=1,max_length=64)
    plan_no:str|None=Field(default=None,max_length=32)
    keyword:str|None=Field(default=None,max_length=200)
    decision:str|None=Field(default=None,max_length=32)
    year_from:int|None=Field(default=None,ge=1990,le=2100)
    year_to:int|None=Field(default=None,ge=1990,le=2100)
    app_type:str|None=Field(default=None,max_length=32)

class DistrictCompareInput(BaseModel):
    case_nos:list[str]=Field(min_length=1,max_length=10)
    ozp_zone:dict|None=None

class OzpNotesInput(BaseModel):
    plan_no:str=Field(min_length=3,max_length=32)
    lang:str=Field(default='EN',max_length=4)
    zone:str|None=Field(default=None,max_length=80)

def attach_district_routes(app,store,client_factory):
    @app.post('/api/district/search')
    def district_search(body:DistrictSearchInput):
        client=client_factory(store.root)
        try:
            return fetch_district_applications(
                client,
                query=body.query,
                plan_no=body.plan_no,
                keyword=body.keyword,
                decision=body.decision,
                year_from=body.year_from,
                year_to=body.year_to,
                app_type=body.app_type,
            )
        except ValueError as exc:
            raise HTTPException(422,str(exc))
        except FetchError as exc:
            raise HTTPException(502,str(exc))
        finally:
            client.close()

    @app.post('/api/district/compare')
    def district_compare(body:DistrictCompareInput):
        client=client_factory(store.root)
        try:
            result=fetch_case_backgrounds(client,body.case_nos)
            if body.ozp_zone:
                result['brief_markdown']=build_comparison_brief(result['cases'],ozp_zone=body.ozp_zone)
            return result
        except ValueError as exc:
            raise HTTPException(422,str(exc))
        except FetchError as exc:
            raise HTTPException(502,str(exc))
        finally:
            client.close()

    @app.post('/api/ozp/notes')
    def ozp_notes(body:OzpNotesInput):
        client=client_factory(store.root)
        try:
            return fetch_ozp_notes(client,store,body.plan_no,lang=body.lang,zone_query=body.zone)
        except ValueError as exc:
            raise HTTPException(422,str(exc))
        except OzpUnavailableError as exc:
            raise HTTPException(404,str(exc))
        except FetchError as exc:
            raise HTTPException(502,str(exc))
        finally:
            client.close()
