"""Concurrent authenticated ASGI requests against a disposable PostgreSQL fixture.

Opt in only through run_apr04_form_review_postgres.py. The source observation
is synthetic; actual authorization, candidate checks, transactions and audit
writes execute in the application.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from test_apr05_saas_foundation import _operator, enabled  # noqa: F401
from test_authenticated_application_review import review  # noqa: F401
from test_independent_original_form_review import ack, create, scenario  # noqa: F401

from src.main import app
from src.modules.saas_foundation import router
from src.modules.saas_foundation.models import (
    OriginalFormReviewCandidate,
    OriginalFormReviewReceipt,
    PrivateReviewLinkCorrection,
    PrivateReviewOrderLink,
    PrivateReviewRetentionProposal,
    SaasAuditEvent,
)
from src.shared.api.dependencies import get_db_session
from src.shared.db.base import Base

pytestmark = pytest.mark.skipif(
    os.environ.get('RUN_APR04_FORM_REVIEW_PG') != '1',
    reason='requires disposable APR04 PostgreSQL acceptance runner',
)


@pytest.fixture
def pg_factory():
    url = make_url(os.environ['AI_CORP_DATABASE_URL'])
    socket = Path(url.query.get('host', ''))
    if (url.drivername != 'postgresql+psycopg' or url.username != 'apr04_fixture_owner'
            or url.host is not None or url.database != 'api_fixture'
            or socket.parent.parent != Path('/tmp').resolve() or not socket.parent.name.startswith('ta-apr04-review-pg-')
            or socket.name != 'socket' or not socket.is_dir()):
        raise RuntimeError('Refusing non-disposable PostgreSQL target')
    engine = create_engine(url, pool_pre_ping=True)
    try:
        Base.metadata.create_all(engine)
        yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    finally:
        engine.dispose()


@pytest.fixture
def session(pg_factory):
    with pg_factory() as db:
        yield db


@pytest.fixture
def client(pg_factory):
    def request_session():
        with pg_factory() as db:
            yield db
    app.dependency_overrides[get_db_session] = request_session
    try:
        with TestClient(app) as http:
            yield http
    finally:
        app.dependency_overrides.pop(get_db_session, None)


def test_concurrent_independent_review_receipt(client, pg_factory, scenario, monkeypatch):  # noqa: F811
    p = create(client, scenario)
    barrier = Barrier(2)

    def request(_):
        barrier.wait(timeout=10)
        response = ack(client, scenario, p)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['status'] == 'INDEPENDENT_INTERNAL_REVIEW_RECORDED'
        assert data['application_ready'] is False
        assert data['external_export_allowed'] is False
        return data['receipt_id']

    with ThreadPoolExecutor(max_workers=2) as workers:
        receipts = list(workers.map(request, range(2)))
    assert receipts[0] == receipts[1]
    with pg_factory() as db:
        assert db.scalar(select(func.count(OriginalFormReviewReceipt.id))) == 1
        row = db.get(OriginalFormReviewReceipt, receipts[0])
        assert row.candidate_id == p['candidate_id']
        assert row.document_sha256 == p['document_sha256']
        assert db.scalar(select(func.count(SaasAuditEvent.id)).where(
            SaasAuditEvent.event_type == 'original_form_review_recorded',
            SaasAuditEvent.detail == receipts[0])) == 1

    _assert_retention_concurrency(client, pg_factory, scenario, p, monkeypatch)


def _assert_retention_concurrency(client, pg_factory, scenario, candidate, monkeypatch):  # noqa: F811
    with pg_factory() as db:
        tenant = db.get(OriginalFormReviewCandidate, candidate['candidate_id']).tenant_id
    monkeypatch.setattr(router, 'get_settings', lambda: scenario['settings'].model_copy(
        update={'saas_retention_operator_enabled': True}))
    root = '/api/operator/saas/tenants/' + tenant + '/retention'
    headers = {**_operator(client), 'X-Retention-Intent': 'proposal-only'}

    def compete(endpoint, payloads):
        barrier = Barrier(2)

        def request(payload):
            barrier.wait(timeout=10)
            return client.post(root + endpoint, headers=headers, json=payload)

        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(request, payloads))
        assert sorted(r.status_code for r in responses) == [201, 409], [r.text for r in responses]
        return next(r.json() for r in responses if r.status_code == 201)

    body = {'expected_revision': 0, 'confirm_proposal_only': True,
            'schedule': {'order_ref': 'fixture-concurrent-order', 'policy_ref': 'fixture-policy',
                         'working_days': 30, 'backup_days': 90}}
    original = compete('/proposals', [body, body])['proposal_id']
    link_body = {'proposal_id': original, 'document_kind': 'form',
                 'document_id': candidate['candidate_id'], 'evidence_ref': 'fixture-link',
                 'confirm_proposal_only': True}
    link = compete('/links', [link_body, link_body])['link_id']
    revision = compete('/proposals', [{**body, 'expected_revision': 1}] * 2)['proposal_id']
    correction_body = {'link_id': link, 'expected_revision': 0, 'proposal_id': revision,
                       'evidence_ref': 'fixture-correction', 'confirm_proposal_only': True}
    correction = compete('/link-corrections', [correction_body, correction_body])
    assert correction['revision'] == 1
    assert correction['deletion_authorized'] is False
    assert correction['access_change_authorized'] is False
    with pg_factory() as db:
        rows = list(db.scalars(select(PrivateReviewRetentionProposal).where(
            PrivateReviewRetentionProposal.tenant_id == tenant).order_by(PrivateReviewRetentionProposal.revision)))
        assert [(r.revision, r.id) for r in rows] == [(1, original), (2, revision)]
        links = list(db.scalars(select(PrivateReviewOrderLink).where(PrivateReviewOrderLink.tenant_id == tenant)))
        assert [(r.id, r.proposal_id) for r in links] == [(link, original)]
        corrections = list(db.scalars(select(PrivateReviewLinkCorrection).where(
            PrivateReviewLinkCorrection.tenant_id == tenant)))
        assert [(r.revision, r.proposal_id) for r in corrections] == [(1, revision)]
        events = list(db.scalars(select(SaasAuditEvent).where(
            SaasAuditEvent.tenant_id == tenant,
            SaasAuditEvent.event_type.in_(['retention_proposal_recorded', 'retention_link_proposed',
                                         'retention_link_corrected']))))
        assert sorted((r.event_type, r.detail) for r in events) == sorted([
            ('retention_proposal_recorded', original), ('retention_proposal_recorded', revision),
            ('retention_link_proposed', link), ('retention_link_corrected', correction['correction_id'])])
    history = client.get(root + '/links/' + link + '/history', headers=headers).json()
    assert [(r['revision'], r['proposal_id']) for r in history['history']] == [(0, original), (1, revision)]
    assert history['deletion_authorized'] is False
    overview = client.get(root, headers=headers).json()
    assert overview['accounting']['forms']['corrected_links'] == 1
    assert overview['accounting']['forms']['proposal_superseded'] == 0
    assert overview['deletion_authorized'] is False
