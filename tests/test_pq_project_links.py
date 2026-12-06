import hashlib
import json

import pytest

from src.modules.market_intelligence.pq_project_links import resolve

LOT = '26-000001'
QUOTE = 'Лот № 26-000001. Проектирование оборудования'
FAILED = 'несостоявшейся в связи с отсутствием коммерческих предложений'


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def fixture(root, *, count=2):
    queue = root / 'queue'
    queue.mkdir()
    cases, legs, packets = [], [], []
    for i in range(count):
        num = str(32000000001+i)
        cid = f'223fz:{num}:lot1'
        cases.append({'canonical_id': cid, 'procedure_id': num, 'scope': 'design', 'family': 'ukrm'})
        sha = hashlib.sha256(f'synthetic-{i}'.encode()).hexdigest()
        docs = [{'filename': 'protocol.docx', 'sha256': sha, 'text': QUOTE+'\n'+FAILED,
                 'method': 'docx', 'text_truncated': False}]
        digest = hashlib.sha256(json.dumps([(d['filename'],d['sha256']) for d in docs], sort_keys=True).encode()).hexdigest()[:24]
        qid = num+'-'+digest
        packet = {'schema_version': 'pq-chatgpt-review-packet/1', 'registry_number': num, 'documents': docs}
        review = {'schema_version': 'pq-chatgpt-source-review/1', 'registry_number': num,
                  'classification': 'relevant', 'evidence': [{'sha256': sha, 'quote': q} for q in (QUOTE,FAILED)],
                  'reasoning': '', 'signed_contract_verified': False, 'winner_verified': False,
                  'market_total_rub': None, 'ocr_requires_visual_verification': False}
        path = queue/(qid+'.json')
        dump(path, {'schema_version': 'pq-review-queue/1', 'id': qid, 'state': 'reviewed', 'packet': packet, 'review': review})
        packets.append(path)
        legs.append({'canonical_id': cid,'queue_id': qid,'sha256': sha,'quote': QUOTE,'outcome_quote': FAILED})
    leads, links = root/'leads.json', root/'links.json'
    dump(leads, {'records': cases})
    edge = {'link_id':'synthetic-link-1','relation':'same_lot_reissued_no_bids','same_lot_code':LOT,
            'left':legs[0],'right':legs[1],'signed_contract_verified':False}
    dump(links, {'schema_version':'pq-reviewed-project-links/1','links':[edge]})
    return leads, links, queue, packets, legs


def test_valid_bounded_receipts(tmp_path):
    leads, links, queue, _, _ = fixture(tmp_path)
    result=resolve(leads=leads, links=links, queue=queue)
    assert result['candidate_need_groups_after_receipt_consistent_reissue_merges']==1
    assert result['national_unique_project_count'] is None
    assert result['verified_equipment_market_value_rub'] is None


@pytest.mark.parametrize('variant', ['packet-id','digest','missing-review','unreviewed-quote','duplicate-sha','ocr','truncated','positive-outcome','empty-outcome','contradictory-outcome','wrong-lot','same-notice','missing-scope','conflicting-edge','duplicate-link-id'])
def test_false_merge_refused(tmp_path, variant):
    leads, links, queue, packets, legs = fixture(tmp_path, count=3)
    manifest=load(links); edge=manifest['links'][0]; record=load(packets[0]); doc=record['packet']['documents'][0]
    if variant=='packet-id': record['id']='forged'
    elif variant=='digest':
        new_id=record['packet']['registry_number']+'-'+'0'*24
        record['id']=new_id; edge['left']['queue_id']=new_id
        packets[0]=queue/(new_id+'.json')
    elif variant=='missing-review': record['review']=None
    elif variant=='unreviewed-quote': record['review']['evidence'].pop()
    elif variant=='duplicate-sha': record['packet']['documents'].append(doc.copy())
    elif variant=='ocr': doc['method']='ocr_unverified'
    elif variant=='truncated': doc['text_truncated']=True
    elif variant in ('positive-outcome','empty-outcome','contradictory-outcome'):
        outcome={'positive-outcome':'Закупка состоялась, победитель определен','empty-outcome':'','contradictory-outcome':FAILED+'. Победитель определен'}[variant]
        doc['text']=QUOTE+'\n'+outcome; edge['left']['outcome_quote']=outcome; record['review']['evidence'][1]['quote']=outcome
    elif variant=='wrong-lot':
        quote=QUOTE.replace(LOT,'126-0000019'); doc['text']=quote+'\n'+FAILED; edge['left']['quote']=quote; record['review']['evidence'][0]['quote']=quote
    elif variant=='same-notice':
        data=load(leads); data['records'][1]['procedure_id']=data['records'][0]['procedure_id']; data['records'][1]['canonical_id']=legs[0]['canonical_id'].replace('lot1','lot2'); dump(leads,data)
        edge['right']=edge['left']|{'canonical_id':data['records'][1]['canonical_id']}
    elif variant=='missing-scope':
        data=load(leads); [r.pop('scope') for r in data['records']];dump(leads,data)
    elif variant=='conflicting-edge':
        manifest['links'].append(edge|{'link_id':'synthetic-link-2','relation':'shared_parent_program_distinct_contract_scope','shared_title_anchor':QUOTE})
    elif variant=='duplicate-link-id':
        manifest['links'].append(edge|{'right':legs[2]})
    dump(packets[0],record);dump(links,manifest)
    with pytest.raises(ValueError): resolve(leads=leads,links=links,queue=queue)


def test_reviewed_shared_program_remains_distinct(tmp_path):
    leads, links, queue, _, _ = fixture(tmp_path)
    manifest = load(links)
    edge = manifest['links'][0]
    edge['relation'] = 'shared_parent_program_distinct_contract_scope'
    edge['shared_title_anchor'] = QUOTE
    edge.pop('same_lot_code')
    for side in ('left', 'right'):
        edge[side].pop('outcome_quote')
    dump(links, manifest)
    result = resolve(leads=leads, links=links, queue=queue)
    assert result['candidate_need_groups_after_receipt_consistent_reissue_merges'] == 2
    assert result['shared_parent_program_edges_no_contract_merge'] == 1
    assert result['original_bytes_independently_verified'] is False


def test_transitive_same_lot_and_contradictory_shared_program(tmp_path):
    leads, links, queue, _, legs = fixture(tmp_path, count=3)
    manifest = load(links)
    edge = manifest['links'][0]
    manifest['links'].append(edge | {'link_id':'synthetic-link-2','left':legs[1],'right':legs[2]})
    dump(links, manifest)
    result = resolve(leads=leads, links=links, queue=queue)
    assert result['candidate_need_groups_after_receipt_consistent_reissue_merges'] == 1
    assert result['project_need_groups'][0]['group_relation'] == 'candidate_same_need_multiple_unsuccessful_notices_from_receipts'
    assert result['same_lot_reissue_links'] == 2
    manifest['links'].append(edge | {'link_id':'synthetic-link-3','left':legs[0],'right':legs[2],
        'relation':'shared_parent_program_distinct_contract_scope','shared_title_anchor':QUOTE})
    dump(links, manifest)
    with pytest.raises(ValueError, match='contradicts'):
        resolve(leads=leads, links=links, queue=queue)


@pytest.mark.parametrize('prefix', ['Не признать процедуру ', 'Проект решения: признать процедуру '])
def test_embedded_no_bids_quote_is_not_final_decision(tmp_path, prefix):
    leads, links, queue, packets, _ = fixture(tmp_path)
    record = load(packets[0])
    record['packet']['documents'][0]['text'] = QUOTE+'\n'+prefix+FAILED
    dump(packets[0], record)
    with pytest.raises(ValueError, match='outcome'):
        resolve(leads=leads, links=links, queue=queue)


def test_no_links_preserves_all_candidates(tmp_path):
    leads, links, queue, _, _ = fixture(tmp_path)
    manifest = load(links)
    manifest['links'] = []
    dump(links, manifest)
    result = resolve(leads=leads, links=links, queue=queue)
    assert result['candidate_rows'] == result['candidate_need_groups_after_receipt_consistent_reissue_merges'] == 2
    assert result['receipt_consistent_relation_edges'] == 0


def test_actual_queue_roundtrip_synthetic_docx(tmp_path):
    from docx import Document

    from src.modules.market_intelligence.pq_review_queue import accept, enqueue

    queue = tmp_path / 'queue'
    ontology = tmp_path / 'ontology.yaml'
    ontology.write_text("families:\n  - id: ukrm\n    positive: ['УКРМ']\n")
    cases, legs = [], []
    for i in range(2):
        number = str(32000000011 + i)
        cid = f'223fz:{number}:lot1'
        folder = tmp_path / number
        folder.mkdir()
        document = Document()
        for paragraph in (number, QUOTE, FAILED):
            document.add_paragraph(paragraph)
        original = folder / 'protocol.docx'
        document.save(original)
        item = enqueue(source_dir=folder, ontology=ontology, registry_number=number, queue_dir=queue)
        sha = hashlib.sha256(original.read_bytes()).hexdigest()
        assert item['packet']['documents'][0]['sha256'] == sha
        review = {'registry_number': number, 'classification': 'relevant',
                  'evidence': [{'sha256': sha, 'quote': q} for q in (QUOTE, FAILED)]}
        assert accept(queue_dir=queue, identity=item['id'], review=review)['state'] == 'reviewed'
        cases.append({'canonical_id': cid, 'procedure_id': number, 'scope': 'design', 'family': 'ukrm'})
        legs.append({'canonical_id': cid, 'queue_id': item['id'], 'sha256': sha,
                     'quote': QUOTE, 'outcome_quote': FAILED})
    leads, links = tmp_path/'leads.json', tmp_path/'links.json'
    dump(leads, {'records': cases})
    dump(links, {'schema_version': 'pq-reviewed-project-links/1', 'links': [{
        'link_id': 'synthetic-roundtrip', 'relation': 'same_lot_reissued_no_bids',
        'same_lot_code': LOT, 'left': legs[0], 'right': legs[1], 'signed_contract_verified': False}]})
    result = resolve(leads=leads, links=links, queue=queue)
    assert result['candidate_need_groups_after_receipt_consistent_reissue_merges'] == 1
    assert result['original_bytes_independently_verified'] is False
    assert result['verified_equipment_market_value_rub'] is None


def test_receipt_only_boundary_is_explicit(tmp_path):
    leads, links, queue, _, _ = fixture(tmp_path)
    result = resolve(leads=leads, links=links, queue=queue)
    assert result["schema_version"] == "pq-reviewed-project-links-audit/2"
    assert result["evidence_boundary"] == "supplied_review_receipt_consistency_only"
    assert result["original_bytes_independently_verified"] is False
    assert result["project_identity_independently_verified"] is False
    assert result["receipt_consistent_relation_edges"] == 1
    assert result["candidate_need_groups_after_receipt_consistent_reissue_merges"] == 1
    assert "source_verified_relation_edges" not in result
    assert "candidate_need_groups_after_only_proven_reissue_merges" not in result
    for side in ("left", "right"):
        leg = result["relation_edges"][0][side]
        assert leg["review_receipt_no_bids_quote_matched"] is True
        assert "original_commission_outcome_quote_verified" not in leg
    assert result["project_need_groups"][0]["group_relation"] == "candidate_same_need_two_unsuccessful_notices_from_receipts"
