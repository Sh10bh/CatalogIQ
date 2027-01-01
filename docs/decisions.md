# Architecture and progress

## Responsibility boundaries

The platform is a modular Python application. A store adapter converts an external record into the common schema. Validation is shared. Preparation produces searchable documents. Each catalogue has a separate in-memory index and metadata lookup. The HTTP API and local CLI use the same search engine. The store remains responsible for authoritative current price, inventory and checkout.

The common key is (catalog_id, product_id). Check it across each batch now and enforce it again when adding persistence. A composite key alone does not enforce access control. Future queries must resolve an authorised catalogue and use its own metadata and indexes.

## Data policy for the first offline study

- Keep every original row in a private snapshot. Track source, reason and review status separately from search documents. A proposed hold is reversible.
- Treat ambiguous or possibly non-product labels as pending review. Do not drop them or automatically merge similarly named items. Service eligibility remains a per-store decision.
- Exclude confirmed test descriptions, prices and stock from the offline search representation. Never infer a verified selling price from a name. Preserve raw values for audit. No database changes are required.
- With no approved commercial feed, evaluate text relevance privately. Use synthetic inputs for price and availability tests. Never publish inactive inventory as live merchandise.
- Test unknown or misleading taxonomy separately. Retain source category labels for review and keep fallback labels out of search text.

## Read-only API

The [HTTP contract](api.md) exposes two synthetic catalogues on an explicit allowlist. Load each validated snapshot once per worker. Keep administrative ingestion and reindexing offline for the first release. A private catalogue will need authenticated access and authorisation before it can be served.

A strict “under ₹500” condition excludes ₹500. “Up to ₹500” includes it. Unknown prices do not qualify. If price data is unavailable for the currency, the error is HTTP 422 with code `price_filter_unavailable`. A supported search with no matches returns an empty result list.

## Milestones

- [x] Initialise the local repository and Python package.
- [x] Test product identity, missing data and CLI validation on synthetic data.
- [x] Document the proposed search request, response and error.
- [ ] Confirm final service eligibility before a customer-facing release. Interview review is deferred until the build is complete.
- [x] Build the export adapter and a second adapter for an independent shop format. Reconcile raw, held and eligible totals.
- [x] Generate keyword and semantic search documents. Test source identity, measurements and repeated runs.
- [x] Draft 30 pilot queries, split into 10 development and 20 held-out cases.
- [ ] Obtain human relevance judgements before reporting retrieval metrics.
- [x] Implement local BM25 and compare two field sets on development queries.
- [x] Add and test strict metadata filters with both sample catalogues and offline capability checks.
- [x] Implement the standalone HTTP API, a live client and Docker configuration.
- [x] Add a browser playground, a Render Blueprint and a hosted check that verifies the expected Git commit.
- [x] Verify the container build and restart on a Docker host. [First passing run](https://github.com/Sh10bh/CatalogIQ/actions/runs/53189907103)
- [x] Deploy the sample service and [verify the hosted revision](https://github.com/Sh10bh/CatalogIQ/actions/runs/53190374194).
- [ ] Compare semantic and hybrid retrieval against BM25 with measured results.
- [ ] Integrate a store backend after standalone testing and verified commercial data.
