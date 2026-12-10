import base64
import hashlib
import json
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

import httpx
import pytest

from scripts.research.import_sibur_public_snapshot import build_rows
from scripts.research.read_sibur_dp_projection import read_archive, read_current
from src.modules.tender_connectors.sibur.archive_parser import project_archive
from src.modules.tender_connectors.sibur.parser import parse_page
from src.shared.data_platform import DataPlatformClient


@pytest.fixture
def source():
    return json.loads((Path(__file__).resolve().parent / 'fixtures' / 'sibur_dp_structured_fixture.json').read_bytes())


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def client(source, mode='ok'):
    resources = deepcopy(source['resources'])
    if mode == 'missing':
        resources = [r for r in resources if r['source_type'] != 'sibur_public_snapshot' or r['metadata']['page'] != 1]
    for r in resources:
        if r['source_type'] == 'sibur_public_snapshot' and mode == 'proof':
            r['provenance'][0]['source_ref'] = 'wrong'
        if r['resource_id'] == source['capture_ids'][0] and mode == 'membership':
            r['records'][0]['data']['pages'].reverse()
            r['content_hash'] = digest(r['records'][0]['data'])
        if r['source_type'] == 'sibur_public_snapshot' and mode == 'link':
            r['records'][0]['data']['documentation_urls'] = ['https://other.invalid/a.pdf']
    def handler(req):
        assert req.headers['X-Arvectum-Consumer'] == 'ta'
        assert req.headers['X-Arvectum-Consumer-Key'] == 'fixture-key'
        assert 'X-Arvectum-Key' not in req.headers
        if req.method == 'GET':
            m = {'schema':'structured_collection_generation_v1','collection_id':source['cid'],
                'resources':[{'resource_id':r['resource_id'],'sha256':digest(r)} for r in resources]}
            return httpx.Response(200,json={**m,'generation':digest(m)})
        ids={p['resource_id'] for p in json.loads(req.content)['resources']}
        return httpx.Response(200,json={'collection_id':source['cid'],'resources':[r for r in resources if r['resource_id'] in ids]})
    http=httpx.Client(base_url='http://fixture.invalid',transport=httpx.MockTransport(handler))
    return http,DataPlatformClient(base_url='http://fixture.invalid',consumer='ta',consumer_key='fixture-key',client=http)


def stable(rows):
    omit={'id','first_seen_at','last_seen_at','created_at','updated_at'}
    return [{k:v for k,v in r.items() if k not in omit} for r in rows]


@pytest.mark.parametrize('index',[0,1])
def test_current_parity(source,index):
    http,sdk=client(source)
    with http:
        result=read_current(sdk,source['cid'],source['capture_ids'][index])
    groups=defaultdict(list)
    for n,b in enumerate(source['current_originals'][index],1):
        for row in parse_page(base64.b64decode(b),n).records:
            groups[row['external_id']].append(row)
    expected=build_rows([{'external_id':k,'observations':v} for k,v in groups.items()])
    assert stable(result['rows'])==stable(expected)
    assert len(result['evidence'])==2


@pytest.mark.parametrize('count',[1,2,3])
def test_archive_parity(source,count):
    http,sdk=client(source)
    with http:
        result=read_archive(sdk,source['cid'],source['category'],source['archive_ids'][:count])
    originals=source['archive_originals'][:count]
    projection=project_archive(originals)
    expected=build_rows(projection['groups'],archive=True,archive_payload=projection,originals=originals)
    assert stable(result['rows'])==stable(expected)
    assert result['review']==projection['review'] and result['older_rows']==projection['older_rows']
    assert len(result['evidence'])==count


@pytest.mark.parametrize('mode',['missing','proof','membership','link'])
def test_bad_evidence(source,mode):
    http,sdk=client(source,mode)
    with http,pytest.raises(ValueError):
        read_current(sdk,source['cid'],source['capture_ids'][0])


def test_archive_wrong_order_and_category(source):
    http,sdk=client(source)
    with http:
        for cat,ids in [('108',source['archive_ids']), (source['category'],source['archive_ids'][::-1]), (source['category'],source['archive_ids'][:1]*2)]:
            with pytest.raises(ValueError):
                read_archive(sdk,source['cid'],cat,ids)


@pytest.mark.parametrize('damage', ['uri', 'capture_revision', 'capture_document', 'capture_chunk', 'page_proof_id', 'page_record_id', 'archive_uri'])
def test_rehashed_semantic_identity_rejected(source, damage):
    page = next(r for r in source['resources'] if r['source_type'] == 'sibur_public_snapshot')
    cap = next(r for r in source['resources'] if r['resource_id'] == source['capture_ids'][0])
    # Choose the page actually named in capture A, not an arbitrary historical page.
    page = next(r for r in source['resources'] if r['resource_id'] == cap['records'][0]['data']['pages'][0]['resource_id'])
    if damage == 'uri':
        page['canonical_uri'] = 'urn:wrong'
    elif damage == 'capture_revision':
        cap['records'][0]['revision'] = 99
    elif damage == 'capture_document':
        cap['provenance'][0]['document_id'] = 'other'
    elif damage == 'capture_chunk':
        cap['provenance'][0]['chunk_id'] = 'other'
    elif damage == 'page_proof_id':
        page['provenance'][0]['provenance_id'] = 'wrong'
    elif damage == 'page_record_id':
        page['records'][0]['record_id'] = page['provenance'][0]['record_id'] = 'wrong'
    elif damage == 'archive_uri':
        next(r for r in source['resources'] if r['resource_id'] == source['archive_ids'][0])['canonical_uri'] = 'urn:wrong'
    http, sdk = client(source)
    with http, pytest.raises(ValueError):
        if damage == 'archive_uri':
            read_archive(sdk, source['cid'], source['category'], source['archive_ids'][:1])
        else:
            read_current(sdk, source['cid'], source['capture_ids'][0])
