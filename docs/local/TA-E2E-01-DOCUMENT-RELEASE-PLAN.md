# TA-AMC-END-TO-END-01 document candidates — integration and post-merge check

## Phase R2 (independently accepted range 469ccb53; no schema change)

1. Coordinator binds integrated main HEAD, exact reviewed delta
   from dfa65110 to 469ccb53 and verifies branch ancestry. The subsequent
   134 schema candidate and disabled acquisition receiver are **not**
   part of this first deployment. If main contains later changes, prepare
   an independently reviewed composed patch; do not reset any occupied
   checkout or replace a newer service.
2. On the local production device, read the active Tender Agent/AMC release
   and route binding, version, schema head, process/scheduler state, and
   hash of relevant deployed modules. Existing active release may be
   different from the reviewed base; compare it, never assume equivalence.
3. Use the existing exact source/install and backup workflow. Save
   recoverable preimages for changed runtime code, paths/scheduler binding
   and configuration. Apply only after the source integration and owner/
   established deployment gate, without migration or DB data changes.
4. Run the combined targeted Python3.15.3 offline suite before cutover:
   original integrity, public detail/44 replay, archived deadline, 223
   archive compatibility, document coverage and RAG projection, daily
   document recovery, discovery ingest, source parser, and attachment
   downloader. Re-run exact independent previously accepted counterexamples.
5. Verify normal owner AMC and existing preparation status API, known
   readonly route behavior, no unexpected process retries or schema changes.
   Confirm that the old raw page files are not overwritten. 223 source
   admission remains unchanged. For the retained historical real case,
   reuse exact admitted source pins: archived 5/5 originals and notice XML,
   historical edition only, no fresh download/analysis. Read-back does not
   prove current source freshness.
6. Do not force a live EIS request merely to check installation. Observe
   next already-authorized due DTR acquisition; compare producer receipt,
   registered original SHA/size, archive path, and explicit projection gaps.
   Verify no additional request when exact previously verified cached
   bytes are already present. If source is blocked or not due, report
   HOLD with receipt; never mark source or AC05/11 complete. No duplicate
   manual download, no testing a real tender with invented data.

## Phase R3 (134 association + disabled producer adapter)

Do not run the migration under R2. The source-only receiver
`prepare_capture(..., enabled=False)` returns null by default without
reading anything. The existing prepared `fetch_docx` transport receives
an optional internal one-shot capture only after a reviewed configuration
of a qualified scope; its default signature/bytes/redirect behavior is
unchanged. Activated candidate mode accepts only the already-authorized
direct route, rejects redirects and different final URL, validates the
ordinary DOCX format and returns the receipt from that **single** existing
download. It does not itself write a DB row, save the attachment again,
or create a source fetch.

When native producer/consumer integration is authorized, the existing
prepared recovery scope must route mixed-edition cases to an exact
edition manifest instead of treating historical rows as current or
rewriting their UID. Persist the source page using the admitted immutable
archive. Retain the actual download receipt independently, admit its pin,
then call `record_reuse` inside the existing authorized transaction if
the exact original already exists. If bytes differ, use the approved
canonical original writer for the new original first; do not overwrite the
former document. If no admission or compatible route exists, HOLD. The
legacy prepared recovery endpoint remains fail-closed on mixed revisions.

Before live 134: independently review migration, adapter, full actual
schema compatibility and edition-specific downstream selector; use exact
existing PostgreSQL backup/receipt and approved application migration
workflow. See migration plan and isolated PG19 reproduction in
TA-E2E-01-DOCUMENT-EDITION-LINKS.md. No external route, migration live run,
current-edition analysis or automatic release gate added by this adapter.
