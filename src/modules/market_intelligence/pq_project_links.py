"""Candidate PQ project links from internally consistent supplied review receipts.

Grouping is conditional on the supplied quotes and labels, not independent
authentication of original documents, legal outcomes, or project identity.
Shared-program edges never merge purchasing lots or attribute equipment prices.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

from .pq_chatgpt_review import validate_review

RELATIONS = frozenset({
    "same_lot_reissued_no_bids",
    "shared_parent_program_distinct_contract_scope",
})


def _normalized(text: str) -> str:
    return " ".join(text.split()).casefold()


# Narrow supported decision wording; other outcomes require review.
NO_BIDS = re.compile(r"(?:признать (?:закупку|процедуру|лот) )?несостоявш(?:ейся|имся) в связи с отсутствием (?:коммерческих предложений|заявок(?: на участие)?)[.]?")
CONTRADICTION = re.compile(r"(?:победитель\s+(?:определ[её]н|выбран)|закупка\s+состоялась|признать\s+состоявш|заключить\s+договор|договор\s+заключ[её]н)")


def _document_leg(leg: dict, *, queue: Path, corpus: dict[str, dict]) -> dict:
    identity = leg.get("canonical_id")
    if not isinstance(identity, str) or identity not in corpus:
        raise ValueError("Unknown canonical source candidate")
    number = str(corpus[identity].get("procedure_id") or "")
    packet_id = leg.get("queue_id")
    sha = leg.get("sha256")
    quote = leg.get("quote")
    if (not re.fullmatch(r"[0-9]{11}", number)
            or not isinstance(packet_id, str)
            or not re.fullmatch(re.escape(number) + r"-[a-f0-9]{24}", packet_id)
            or not isinstance(sha, str)
            or not re.fullmatch(r"[0-9a-f]{64}", sha)
            or not isinstance(quote, str) or len(quote) < 18):
        raise ValueError("Unsafe project-link source identity")
    packet_file = queue / (packet_id + ".json")
    if packet_file.is_symlink():
        raise ValueError("Symlinked source review packet")
    d = json.loads(packet_file.read_text(encoding="utf-8"))
    packet = d.get("packet")
    review = d.get("review")
    if (d.get("schema_version") != "pq-review-queue/1" or d.get("id") != packet_id
            or d.get("state") != "reviewed" or not isinstance(packet, dict)
            or packet.get("schema_version") != "pq-chatgpt-review-packet/1"
            or packet.get("registry_number") != number or not isinstance(review, dict)):
        raise ValueError("Project link requires reviewed original procurement packet")
    docs = packet.get("documents")
    if not isinstance(docs, list) or not 1 <= len(docs) <= 24:
        raise ValueError("Invalid bounded review documents")
    hashes = set()
    filenames = set()
    for item in docs:
        if (not isinstance(item, dict) or not isinstance(item.get("filename"), str)
                or not item["filename"] or Path(item["filename"]).name != item["filename"]
                or item["filename"] in filenames or not isinstance(item.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                or item["sha256"] in hashes or not isinstance(item.get("text"), str)
                or len(item["text"]) > 30000):
            raise ValueError("Ambiguous or invalid review document identity")
        hashes.add(item["sha256"])
        filenames.add(item["filename"])
    digest = hashlib.sha256(json.dumps(
        [(item["filename"], item["sha256"]) for item in docs], sort_keys=True
    ).encode()).hexdigest()[:24]
    if packet_id != number + "-" + digest:
        raise ValueError("Review packet identity digest mismatch")
    if validate_review(packet=packet, review=review) != review or review.get("classification") != "relevant":
        raise ValueError("Review receipt is not accepted and internally consistent")
    doc = next((item for item in docs if item["sha256"] == sha), None)
    if (doc is None or doc.get("method") not in {"docx", "native_pdf_text"}
            or doc.get("text_truncated") is not False
            or _normalized(quote) not in _normalized(doc["text"])):
        raise ValueError("Source SHA or quoted project fact missing or incomplete")
    reviewed_quotes = {_normalized(item["quote"]) for item in review["evidence"] if item["sha256"] == sha}
    if _normalized(quote) not in reviewed_quotes:
        raise ValueError("Project fact was not explicitly reviewed")
    outcome = leg.get("outcome_quote")
    if outcome is not None and (
            not isinstance(outcome, str) or not NO_BIDS.fullmatch(_normalized(outcome))
            or _normalized(outcome) not in reviewed_quotes
            or _normalized(outcome) not in {_normalized(line) for line in doc["text"].splitlines()}
            or any(CONTRADICTION.search(_normalized(item["text"])) for item in docs)):
        raise ValueError("No unambiguous reviewed no-bids outcome")
    return {
        "canonical_id": identity, "procedure_id": number,
        "source_sha256": sha, "source_quote": quote,
        "review_queue_id": packet_id,
        "review_receipt_no_bids_quote_matched": outcome is not None,
        "outcome_quote": outcome,
    }


def resolve(*, leads: Path, links: Path, queue: Path) -> dict:
    candidates = json.loads(leads.read_text(encoding="utf-8"))["records"]
    if not isinstance(candidates, list) or len(candidates) > 20000:
        raise ValueError("Unbounded project candidate corpus")
    cases = {x.get("canonical_id"): x for x in candidates}
    if len(cases) != len(candidates) or any(not isinstance(k, str) or not k.strip() for k in cases):
        raise ValueError("Invalid duplicated candidate identities")
    fixtures = json.loads(links.read_text(encoding="utf-8"))
    if (fixtures.get("schema_version") != "pq-reviewed-project-links/1"
            or not isinstance(fixtures.get("links"), list)
            or len(fixtures["links"]) > 200):
        raise ValueError("Invalid bounded project linkage manifest")
    parent = {identity: identity for identity in cases}

    def root(item: str) -> str:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    verified_edges = []
    seen_edges = set()
    seen_link_ids = set()
    group_lots = {}
    notice_counts = defaultdict(int)
    for case in candidates:
        notice_counts[str(case.get("procedure_id") or "")] += 1
    shared_program = []
    merge_edges = []
    for link in fixtures["links"]:
        relation = link.get("relation")
        if relation not in RELATIONS or link.get("signed_contract_verified") is not False:
            raise ValueError("Project links cannot assert signed contract")
        left = _document_leg(link["left"], queue=queue, corpus=cases)
        right = _document_leg(link["right"], queue=queue, corpus=cases)
        if left["canonical_id"] == right["canonical_id"]:
            raise ValueError("Project link cannot refer to same candidate twice")
        pair = tuple(sorted([left["canonical_id"], right["canonical_id"]]))
        link_id = link.get("link_id")
        if (not isinstance(link_id, str) or not link_id.strip() or len(link_id) > 200
                or link_id in seen_link_ids or pair in seen_edges):
            raise ValueError("Duplicate or conflicting project link")
        seen_link_ids.add(link_id)
        seen_edges.add(pair)
        if relation == "same_lot_reissued_no_bids":
            lot = link.get("same_lot_code")
            if (not isinstance(lot, str) or not re.fullmatch(r"\d{2}-\d{6}", lot)
                    or not all(re.search(r"(?<![0-9])" + re.escape(lot) + r"(?![0-9])", leg["source_quote"]) for leg in (left, right))
                    or _normalized(left["source_quote"]) != _normalized(right["source_quote"])
                    or left["procedure_id"] == right["procedure_id"]
                    or left["source_sha256"] == right["source_sha256"]
                    or any(notice_counts[leg["procedure_id"]] != 1 for leg in (left, right))
                    or not left["review_receipt_no_bids_quote_matched"]
                    or not right["review_receipt_no_bids_quote_matched"]):
                raise ValueError("Reissue merge requires exact common lot and two failed originals")
            for field in ("scope", "family"):
                a_value = cases[left["canonical_id"]].get(field)
                if not isinstance(a_value, str) or not a_value.strip() or a_value != cases[right["canonical_id"]].get(field):
                    raise ValueError("Reissue cannot merge unknown or unlike scope categories")
            a, b = root(left["canonical_id"]), root(right["canonical_id"])
            if any(group_lots.get(g, lot) != lot for g in (a, b)):
                raise ValueError("Contradictory transitive lot identity")
            group_lots[min(a, b)] = lot
            if a != b:
                parent[max(a, b)] = min(a, b)
            merge_edges.append(link["link_id"])
        else:
            anchor = link.get("shared_title_anchor")
            if (not isinstance(anchor, str) or len(anchor) < 18
                    or not all(_normalized(anchor) in _normalized(
                        leg["source_quote"]) for leg in (left, right))):
                raise ValueError("Cross-contract program edge requires exact shared title")
            shared_program.append(link["link_id"])
        verified_edges.append({
            "link_id": link["link_id"], "relation": relation,
            "left": left, "right": right,
            "same_lot_code": link.get("same_lot_code"),
            "association_only_not_contract_identity": relation != "same_lot_reissued_no_bids",
            "signed_contract_verified": False,
            "pq_equipment_price_attributed": False,
        })
    for edge in verified_edges:
        if (edge["association_only_not_contract_identity"]
                and root(edge["left"]["canonical_id"]) == root(edge["right"]["canonical_id"])):
            raise ValueError("Shared program contradicts merged need group")
    groups = defaultdict(list)
    notices = defaultdict(list)
    for identity, value in cases.items():
        groups[root(identity)].append(identity)
        number = str(value.get("procedure_id") or "")
        if re.fullmatch(r"\d{11}", number):
            notices[number].append(identity)
    duplicate_notices = [
        {"registry_number": number, "candidate_lot_ids": sorted(identities),
         "collapse_lots": False}
        for number, identities in sorted(notices.items()) if len(identities) > 1
    ]
    return {
        "schema_version": "pq-reviewed-project-links-audit/2",
        "completeness": "known_reviewed_links_only_not_final_project_census",
        "evidence_boundary": "supplied_review_receipt_consistency_only",
        "original_bytes_independently_verified": False,
        "project_identity_independently_verified": False,
        "candidate_rows": len(cases),
        "candidate_need_groups_after_receipt_consistent_reissue_merges": len(groups),
        "receipt_consistent_relation_edges": len(verified_edges),
        "same_lot_reissue_links": len(merge_edges),
        "shared_parent_program_edges_no_contract_merge": len(shared_program),
        "same_notice_distinct_lot_groups": duplicate_notices,
        "project_need_groups": [
            {"representative_candidate_id": representative,
             "member_candidate_ids": sorted(members),
             "group_relation": ("candidate_same_need_two_unsuccessful_notices_from_receipts" if len(members) == 2
                                else "candidate_same_need_multiple_unsuccessful_notices_from_receipts" if len(members) > 2
                                else "no_receipt_consistent_reissue_merge"),
             "signed_contract_verified": False,
             "equipment_value_rub": None}
            for representative, members in sorted(groups.items())
        ],
        "relation_edges": verified_edges,
        "national_unique_project_count": None,
        "verified_equipment_market_value_rub": None,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--leads", type=Path, required=True)
    p.add_argument("--links", type=Path, required=True)
    p.add_argument("--queue", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    result = resolve(leads=args.leads, links=args.links, queue=args.queue)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items()
                      if key not in ("project_need_groups", "relation_edges",
                                     "same_notice_distinct_lot_groups")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
