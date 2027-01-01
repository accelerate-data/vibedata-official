# Recipes

Third-party content is collated from upstream sources, provided as is, and used at your own risk. vibedata does not review each upstream change.

| Recipe | Title | Area | Readiness |
| --- | --- | --- | --- |
| `access-drift-reconciliation` | Reconcile live grants, row policies and masks with the declared access, a person deciding to undo or declare each drift | governance-cost | supported |
| `access-regression-gate` | Gate each change on what every test role can see, failing it when what a role reads moves without approval | governance-cost | planned |
| `access-review-pack` | Produce a signable pack of who sees which rows and columns, who gets past row security and what is undeclared | governance-cost | planned |
| `accumulating-snapshot-procedure-to-dbt` | Convert a legacy accumulating snapshot load into dbt and prove milestone parity | transformation | supported |
| `add-contracts-to-uncontracted-published-relations` | Add data contracts to published relations that have none, with open business questions queued for their owners | data-quality | supported |
| `adf-mapping-data-flow-to-dlt-dbt` | Convert an ADF mapping data flow into dlt and dbt and prove parity | transformation | supported |
| `adopt-boundary-data-contracts-on-existing-dbt-repo` | Adopt boundary data contracts on an existing dbt repo with a review queue and a CI diff gate | data-quality | supported |
| `ai-pull-request-review-single-approval` | Add an AI pull-request review to CI that can approve clean changes as the single required approval | data-quality | planned |
| `api-to-bronze-incremental-contract` | Land a SaaS or REST API into bronze with an incremental cursor and a schema contract | ingestion | supported |
| `assess-consumer-impact-before-relation-change` | Classify a change to a published relation or metric as breaking or not, with who it reaches and the safe path | transformation | planned |
| `assess-synapse-ssis-for-fabric` | Assess a Synapse dedicated pool or SSIS estate for a Fabric rebuild and recommend whether to go | re-engineering | supported |
| `audit-semantic-model-against-sql-and-warehouse` | Audit a semantic model against its SQL and warehouse, fix the drift the evidence settles, and report the rest | semantic-layer | supported |
| `banking-aml-features` | Build AML monitoring features at account-day grain | transformation | supported |
| `banking-delinquency-vintages` | Build loan delinquency roll rates and vintage curves from loan, schedule, payment and event records | transformation | supported |
| `batch-cdc-current-state` | Build current-state tables from exported database change events | ingestion | supported |
| `batched-loop-procedure-to-set-based-dbt` | Replace a batched row-loop procedure with one set-based dbt model and prove parity | transformation | supported |
| `bi-calculations-to-governed-metrics` | Rebuild selected BI calculations as governed metrics in the canonical semantic model | semantic-layer | supported |
| `bitemporal-business-history` | Preserve business-effective history and what was known at each reporting cutoff | transformation | supported |
| `bounded-partition-backfill` | Backfill a bounded date range after a logic change without a full refresh | transformation | supported |
| `bulk-update-vibedata-users` | Add, change or remove Vibedata access for many people from one list | governance-cost | planned |
| `business-event-fact` | Build a business-event fact with auditable duplicate handling | transformation | supported |
| `catch-silent-source-meaning-change` | Catch a source column whose unit or meaning changed while tests pass, fix its handling and restate the figures in scope | data-quality | supported |
| `catch-up-missing-or-late-file-drop` | Hold file-drop reports while a delivery is missing or incomplete, then catch up with exactly-once proof | ingestion | supported |
| `change-table-layout-to-cut-scans` | Change how a table is stored so its named queries scan less, results unchanged, or show that no layout earns it | transformation | supported |
| `close-check-coverage-gaps-and-prune-stale-checks` | Close test and monitor coverage gaps across a dbt project, and prune the checks that no longer apply | data-quality | supported |
| `column-and-object-security-by-audience` | Set columns and objects clear, masked or hidden per audience, write the policy and, where applied, show what each reads | governance-cost | planned |
| `compare-llm-cost-save-model-choice` | Compare what the same agent work costs on different LLM models and save which one to use | governance-cost | planned |
| `consolidate-domain-memory` | Clean up a Domain's shared memory by merging duplicate facts and retiring disproved ones | governance-cost | supported |
| `consolidate-duplicate-source-extracts` | Consolidate overlapping extracts of one source table into a shared feed and per-team projections | ingestion | supported |
| `consolidate-legacy-table-writers-to-dbt` | Consolidate a table's legacy writers into one incremental dbt model and prove parity per load mode | transformation | planned |
| `consolidate-user-memory` | Clean up your own agent memory by merging duplicate facts and retiring disproved ones | governance-cost | supported |
| `cost-attribution-by-model-job` | Attribute warehouse spend to the models and job runs behind it, keeping idle and untied cost visible | governance-cost | supported |
| `cpg-distributor-secondary-sales` | Reconcile sell-in, sell-out and channel stock in a distributor ledger and a market view labelled by feed coverage | transformation | supported |
| `cpg-gross-to-net-revenue` | Build manufacturer gross-to-net revenue with trade accruals and settlements | transformation | supported |
| `cpg-promotion-lift` | Measure trade-promotion lift and the post-promotion dip against an explicit baseline | transformation | supported |
| `cpg-shelf-life-fefo-eligibility` | Shelf-life exposure and first-expiry allocation eligibility by lot, location and open order line | transformation | supported |
| `cross-platform-dbt-macro` | Port a dbt macro to each approved warehouse without changing its callers | transformation | supported |
| `cross-platform-live-reconciliation` | Reconcile equivalent data across two live systems before cutover | data-quality | supported |
| `cross-platform-scheduled-job` | Convert a scheduled data job to another platform without changing its required behavior | orchestration | supported |
| `customer-consent-preferences` | Unify consent and communication preferences with auditable latest-wins logic | governance-cost | supported |
| `customer-historical-ltv` | Compute historical customer lifetime value with margin | transformation | supported |
| `customer-retention-churn-features` | Build retention cohorts and a churn feature table | transformation | supported |
| `customer-rfm-segmentation` | Score customers with RFM, maintain segments incrementally and explain every move | transformation | supported |
| `cut-alert-noise-and-give-every-check-an-owner` | Cut alert noise by grouping duplicate alerts, giving each one owner, and fixing or retiring flaky checks | data-quality | supported |
| `cut-compute-cost-of-costliest-models` | Cut the build cost of the costliest and fastest-growing dbt models, output unchanged, with build time before and after | governance-cost | supported |
| `database-tables-to-bronze` | Load a database table set into bronze with a bounded incremental strategy and landed-data proof | ingestion | supported |
| `dbt-full-refresh-to-incremental` | Convert a full-refresh dbt model to incremental and show the runtime delta | transformation | supported |
| `dbt-refactor-output-identical` | Refactor dbt models without changing consumer output | transformation | supported |
| `dbt-snapshot-history` | Add dimension history with verified historical fact classification | transformation | supported |
| `effective-dated-bom-requirements` | Explode an effective-dated bill of materials into component requirements | transformation | supported |
| `effective-dated-business-rules` | Build historical event amounts from effective-dated business rules | transformation | supported |
| `entitlement-table-refresh` | Refresh the entitlement table from HR, list every access change, hold oversized refreshes and fail closed when stale | governance-cost | supported |
| `erase-person-from-every-layer-with-proof` | Erase one person's data from every layer and prove nothing is left beyond the approved exceptions | governance-cost | supported |
| `event-resource-attribution` | Build auditable event-to-resource attribution | transformation | supported |
| `explain-and-fix-changed-past-metric-value` | Explain why a governed metric changed for a past period, and fix the change where it was wrong | semantic-layer | supported |
| `explain-report-number-differences` | Explain why two reports differ on one measure, with each cause measured and closed to the gap | data-quality | supported |
| `extend-dated-objects-before-new-period` | Extend date tables before a new period starts and raise an issue for each rule or target that runs out | transformation | supported |
| `fabric-data-pipeline-as-code` | Author a Fabric Data Pipeline that sequences ingestion, dbt, and downstream refresh as committed code | orchestration | supported |
| `fabric-direct-lake-semantic-model` | Author a Direct Lake semantic model as code over governed gold tables | semantic-layer | supported |
| `file-drop-to-bronze` | Load a recurring file drop into bronze with file-completeness and schema controls | ingestion | supported |
| `fill-missing-owners-and-fix-stale-descriptions` | Fill missing owners and descriptions on published dbt models, and bring stale ones back in line with the SQL | data-quality | supported |
| `finance-ap-aging` | Age payables from open items as of any chosen date and reconcile the total | transformation | supported |
| `finance-ar-aging-dso` | Age receivables and compute DSO from open invoices as of any chosen date | transformation | supported |
| `finance-budget-forecast-actual` | Compare budget and forecast to actuals at cost-center grain | transformation | supported |
| `finance-duplicate-invoice-detection` | Detect duplicate invoice candidates from explicit matching rules before payment | data-quality | supported |
| `finance-fixed-asset-rollforward` | Build a fixed-asset register and reconcile its net-book-value roll-forward | transformation | supported |
| `finance-gl-subledger-tieout` | Tie the general ledger to its subledgers and classify every break | transformation | supported |
| `finance-gross-margin-variance-bridge` | Explain gross-margin change with a reconciled price, volume, mix, and cost bridge | transformation | supported |
| `finance-revenue-recognition` | Generate the revenue-recognition schedule and deferred-revenue roll-forward from contracts | transformation | supported |
| `finance-thirteen-week-cash-plan` | Build a thirteen-week cash plan with traceable scenario assumptions | transformation | supported |
| `finance-trial-balance-close` | Produce the trial balance and close pack as code | transformation | supported |
| `finops-cloud-allocation` | Allocate cloud and platform spend to teams and flag untagged cost and daily spikes | governance-cost | supported |
| `finops-saas-license-utilization` | Measure SaaS licence utilisation and shelfware against contracts and invoices | governance-cost | supported |
| `fix-contract-violation-after-load` | Fix a published table that broke its data contract on a load, warn its consumers and prove the next load holds | data-quality | supported |
| `fix-dbt-project-structure-violations` | Fix the dbt structure violations that matter with outputs unchanged, and give every other finding an owned outcome | transformation | supported |
| `fix-dlt-load-after-source-change` | Fix a dlt API load after a source structure change, prove recovery and consumers off production, flag the next change | ingestion | supported |
| `fix-failed-dbt-run` | Find why a dbt run failed and ship the fix, or escalate the cause with evidence | orchestration | supported |
| `fix-incremental-load-missing-source-deletes` | Fix an incremental load that misses source deletes, and correct the tables and reports it feeds | ingestion | supported |
| `fix-pipeline-failures-from-inbox` | Turn pipeline failures in the Inbox into one Intent for each pipeline that ends in a fix pull request or a report | orchestration | supported |
| `fix-runtime-growth-against-baseline` | Fix a model that slowed without more data, output kept as approved, run time measured against baseline, or escalate it | orchestration | supported |
| `fix-stale-data-at-its-source-stage` | Find the stage where stale data starts, fix what the repository owns, prove it current, or escalate with evidence | orchestration | supported |
| `fix-volume-anomaly-after-successful-load` | Find why a count or total moved after loads that succeeded, reconcile it, then open a fix pull request or escalate | data-quality | supported |
| `fix-wrong-or-missing-rows-for-a-user` | Find why row security gives a user too few, too many or no rows, and open a fix pull request or escalate the cause | governance-cost | supported |
| `forecast-deadline-breach-and-fix-top-contributor` | Forecast when a pipeline will miss its deadline, then fix the step driving the slip and re-project, or escalate it | orchestration | supported |
| `governance-tag-driven-access-policies` | Tag columns, bind access policies to the tags, check tag defects and, where approved, show a new column covered | governance-cost | planned |
| `governed-metrics-in-semantic-model` | Define governed metrics once in the Domain's semantic model over a gold fact and prove their values | semantic-layer | supported |
| `governed-spreadsheet-table` | Promote a spreadsheet or CSV to a governed, tested table | ingestion | supported |
| `healthcare-claims-remittance` | Reconcile billed claims to payer remittances, denials and batch payments by payer | transformation | supported |
| `healthcare-readmission-cohort` | Build a thirty-day readmission cohort with explicit exclusions | transformation | supported |
| `hierarchy-security-bridge` | Flatten a management hierarchy into a person-to-scope security bridge and prove each person sees their approved subtree | governance-cost | supported |
| `hospitality-occupancy-adr-revpar` | Build nightly occupancy, ADR and RevPAR by property with closed-night restatements | transformation | supported |
| `identity-golden-record-crosswalk` | Deduplicate customers into a golden record with a source crosswalk | transformation | supported |
| `identity-standardize-names-addresses` | Standardize names and addresses and mint deterministic match keys | transformation | supported |
| `incident-postmortem-and-recurrence-check` | Close out a fixed incident with a postmortem and a check tested on its bad data where kept and on today's data | data-quality | supported |
| `incremental-dbt-model-with-contract` | Author an incremental dbt model with its contract and prove idempotency | transformation | supported |
| `insurance-loss-triangles` | Build paid and incurred claims loss triangles by accident and development period | transformation | supported |
| `inventory-legacy-database-over-mcp` | Inventory a legacy SQL Server, Oracle or PostgreSQL database over MCP and plan its migration | re-engineering | planned |
| `inventory-lot-traceability` | Trace a recalled input lot to affected shipments and flag unreconciled runs and lineage that cannot be traced | transformation | supported |
| `inventory-valuation-cogs` | Value inventory movements, closing stock and cost of goods sold under an approved costing policy | transformation | supported |
| `keep-semantic-model-in-step-with-mart` | Change a mart with its semantic model, contracts and readers, and prove every metric's figures are unchanged or approved | semantic-layer | supported |
| `keep-workloads-inside-capacity-budget` | Keep workloads inside their capacity or compute budget | data-platform | planned |
| `late-arriving-fact-keys-to-dbt` | Resolve late-arriving facts and unseen dimension members in a dbt fact and list every line it cannot place | transformation | supported |
| `legacy-mart-to-incremental-dbt` | Migrate a legacy data mart to incremental dbt and reconcile each in-scope table after every compared delivery | transformation | supported |
| `legacy-periodic-snapshot-to-dbt` | Convert a legacy periodic snapshot load into dbt and prove parity period by period | transformation | supported |
| `legacy-reference-table-to-dbt-seed` | Move an approved legacy reference table into a dbt seed and prove downstream parity | transformation | supported |
| `legacy-sql-repository-migration-index` | Index a legacy SQL repository's objects and dependencies for migration planning | re-engineering | planned |
| `legacy-sql-to-dbt` | Convert a legacy SQL script, view or full-rebuild procedure into dbt models and prove parity | transformation | supported |
| `life-sciences-enrollment` | Build clinical-trial enrollment and site-performance models with every screened subject accounted for | transformation | supported |
| `list-credentials-near-expiry` | List every credential, certificate and key your pipelines depend on, with its expiry date and owner | cloud-resources | planned |
| `list-platform-roles-and-grants` | List who holds which role and grant on the data platform | data-platform | planned |
| `list-runtimes-near-end-of-support` | List every runtime close to its end of support, with the date and what runs on it | data-platform | planned |
| `logistics-fleet-utilization` | Build fleet utilisation against explicit asset availability | transformation | supported |
| `logistics-lane-on-time-performance` | Build lane-day on-time transport performance with open trips and exceptions shown as approved | transformation | supported |
| `make-control-tables-recoverable` | Make a pipeline's control and config tables recoverable, with a restore proven through the next run | orchestration | supported |
| `make-fabric-loads-visible-to-sql-and-bi` | Make freshly loaded Fabric tables visible to SQL and Power BI after each run, and prove they match | orchestration | supported |
| `managed-connector-to-dlt` | Replace a Fivetran or Airbyte connector with a dlt pipeline and reconcile the result | ingestion | supported |
| `manufacturing-oee-downtime` | Build overall equipment effectiveness and a downtime Pareto | transformation | supported |
| `manufacturing-production-order-flow` | Reconcile production-order movements into work in progress by operation, first-pass and final yield, and exceptions | transformation | supported |
| `manufacturing-standard-actual-cost` | Reconcile production-order standard cost to actual by element, with variance effects, overhead absorption and exceptions | transformation | supported |
| `manufacturing-subcontract-production-reconciliation` | Reconcile components held at a subcontractor and processing charges to delivered work, with exceptions and coverage | transformation | supported |
| `map-keys-to-business-objects-in-ontology` | Map each key to the business object it identifies across a Domain and find datasets keyed by an unmapped object | semantic-layer | supported |
| `marketing-acquisition-cost-payback` | Build fully loaded acquisition cost and contribution payback by customer cohort | transformation | supported |
| `marketing-attribution-models` | Attribute conversions to touchpoints under several models side by side | transformation | supported |
| `marketing-campaign-budget-pacing` | Build a campaign-day budget pacing ledger against versioned flight plans | transformation | supported |
| `marketing-contact-pressure-eligibility` | Build cross-channel contact-pressure and send-eligibility decisions for planned contacts | transformation | supported |
| `master-b2b-account-hierarchy` | Resolve B2B account hierarchies and roll measures to the ultimate parent | transformation | supported |
| `master-product-sku-hierarchy` | Conform product and SKU hierarchies across systems | transformation | supported |
| `materialized-view-to-dbt` | Convert a materialized view into a dbt model and preserve its required refresh semantics | transformation | supported |
| `metric-population-and-rollups` | Build a metric with explicit eligibility and reconcilable rollups | transformation | supported |
| `motherduck-flight-scheduling` | Schedule a dlt load and a dbt build on MotherDuck as a committed MotherDuck Flight | orchestration | supported |
| `move-dbt-project-destination` | Move a dbt project to a new destination and check parity before cutover | transformation | planned |
| `move-dlt-load-to-new-api-version-before-retirement` | Move a dlt load to a new source API version before the old one retires, with each landed difference accounted for | ingestion | supported |
| `notebook-transformation-to-dbt` | Convert a notebook transformation into a dbt model and prove parity | transformation | supported |
| `one-access-rule-across-consumer-channels` | Declare one access rule, render it to each consumer channel and fail any readable channel that departs from it | governance-cost | planned |
| `operational-state-duration` | Build state durations by entity, location and reporting period | transformation | supported |
| `ops-inventory-reconciliation` | Reconcile inventory positions across warehouse, ERP and physical counts and give every difference a reason | transformation | supported |
| `ops-otif` | Measure on-time-in-full delivery by customer, carrier and plant | transformation | supported |
| `ops-procurement-spend` | Build the procurement spend cube and flag invoice lines on or off contract | transformation | supported |
| `order-return-contribution-margin` | Build order-line contribution margin with order and period rollups after refunds and returns | transformation | supported |
| `people-attrition-tenure` | Measure attrition, tenure and hire-cohort retention from the headcount outputs | transformation | supported |
| `people-headcount-rollforward` | Build period-end headcount and FTE by org and a roll-forward that ties every period | transformation | supported |
| `people-pay-band-gaps` | Check pay against salary bands and report pay gaps at an aggregate grain | governance-cost | supported |
| `people-payroll-gl-tieout` | Tie payroll to the general ledger at every cut-off and classify every break | transformation | supported |
| `pii-classification-and-masking` | Tag personal-data columns, mask them by kind for a lower-privilege audience and prove the masked outputs | governance-cost | supported |
| `plan-legacy-procedure-package-intents` | Plan a legacy procedure package and open one requirements-only Intent per object | re-engineering | planned |
| `plan-legacy-warehouse-layers-to-dbt-intents` | Plan a legacy warehouse layer by layer through its reports and open a requirements-only Intent per unit | re-engineering | planned |
| `platform-billing-and-query-history-to-bronze` | Land platform billing and query history as tables, kept for the approved period and checked against the platform | ingestion | supported |
| `point-in-time-training-dataset` | Build a training dataset that uses only information available at prediction time | transformation | supported |
| `power-query-preparation-to-dbt` | Move a Power Query data preparation into tested dbt models and prove parity | transformation | supported |
| `procurement-open-commitment-rollforward` | Build the open purchase commitment balance and a roll-forward that explains every cutoff | transformation | supported |
| `procurement-savings-realization` | Reconcile negotiated procurement savings to realized invoice prices in a traceable savings ledger | transformation | supported |
| `procurement-supplier-rebate-accrual` | Accrue supplier rebates from purchasing contracts and reconcile settlements | transformation | supported |
| `procurement-three-way-match` | Match purchase orders, receipts and invoices line by line with an exception ledger | transformation | supported |
| `product-sessionization-funnels` | Sessionize event streams and build reproducible funnels from batch exports | transformation | supported |
| `profile-api-source-from-docs` | Read a new API's docs, add it as a source and profile a sample before you build on it | ingestion | supported |
| `prove-dbt-change-safe` | Assess an existing dbt change for safe merge without modifying it | data-quality | supported |
| `prune-unused-measures-from-semantic-model` | Prune unread or replaced measures from a semantic model, with evidence for each removal and proof the rest is unchanged | semantic-layer | supported |
| `public-sector-grant-funds` | Track grant funds per award from authorization to drawdown and flag exceptions | transformation | supported |
| `publish-boundary-contracts-on-re-engineered-gold` | Publish boundary data contracts on re-engineered gold tables and queue what the legacy output leaves open | re-engineering | supported |
| `quarantine-and-reprocess-bad-delivery` | Hold a wrong-content file delivery out of reports, prepare its sender report, and reprocess the correction with proof | ingestion | supported |
| `readiness-gated-orchestration` | Gate a consumer pipeline on upstream data readiness instead of a clock | orchestration | supported |
| `recertify-governed-metrics-after-change` | Keep governed-metric sign-offs current; lapse one a counted signalled change reaches; re-check, re-sign, flag or hold it | semantic-layer | planned |
| `reconcile-source-and-landed-counts-to-issues` | Compare source and landed counts and totals on a schedule and raise one GitHub Issue for each drift | data-quality | supported |
| `recover-failed-incremental-batches` | Recover the batches a failed incremental run left missing, partly written or doubled, with proof each holds records once | transformation | supported |
| `refit-outgrown-incremental-window` | Re-fit an incremental model's outgrown load window and name the late data it no longer reaches | transformation | supported |
| `rekey-facts-left-on-unknown-member` | Re-key fact rows left on the unknown member, reconcile totals by member and flag a repeat | transformation | supported |
| `remove-leaver-access-keep-jobs` | Remove a leaver's platform access without stopping the jobs they own | data-platform | planned |
| `remove-unused-platform-access` | Remove platform access that nobody has used, each with its owner's decision | data-platform | planned |
| `restore-direct-lake-after-directquery-fallback` | Restore Direct Lake mode on a semantic model that fell back to DirectQuery or failed to refresh | semantic-layer | planned |
| `restore-source-access-and-backfill-cursor-gap` | Fix a dlt API load that lost source access, backfill the window its cursor skipped, and surface the next failure | ingestion | supported |
| `retail-consignment-stock-liability` | Reconcile consignment stock by owner and the amount owed to each supplier when their stock sells | transformation | supported |
| `retail-marketplace-settlement` | Reconcile marketplace orders to net payouts and held reserves by order line and settlement cutoff | transformation | supported |
| `retail-pos-till-settlement` | Settle store till sessions to counted cash, tender mix and deposit slips with an explicit over or short | transformation | supported |
| `retail-reservation-availability-ledger` | Reconstruct available-to-promise stock by SKU, location and cutoff from reservation and fulfilment events | transformation | supported |
| `retail-sell-through-stockout` | Build sell-through and stockout risk by store, SKU, and day | transformation | supported |
| `retime-colliding-scheduled-jobs` | Re-time scheduled jobs so no run overlaps its next run, a run it needs or a protected window, or report what cannot fit | orchestration | supported |
| `retire-superseded-contract-version` | Retire the old version of a published relation once every named consumer has moved to the new one | transformation | planned |
| `retire-unread-models-sources-exposures` | Retire the dbt models, sources and exposures nothing reads, with evidence for each and compared outputs unchanged | transformation | supported |
| `retro-completed-intents-for-project-skills` | Run a retro on completed Intents and list the project skills to create | governance-cost | supported |
| `reverse-engineer-semantic-model-from-dbt-marts` | Reverse-engineer a semantic model from existing dbt marts and prove it matches the SQL | semantic-layer | supported |
| `revops-bookings-billings-cash` | Tie bookings to billings to cash and classify every break | transformation | supported |
| `revops-pipeline-snapshots` | Build a periodic opportunity pipeline snapshot with stage conversion and slippage | transformation | supported |
| `revops-quota-commission` | Build commission-eligible bookings and quota attainment from explicit plan rules | transformation | supported |
| `row-security-from-entitlement-table` | Build row-level security from an entitlement table, write the policy as code and check each test person's rows | governance-cost | planned |
| `run-production-jobs-as-service-identity` | Move production jobs from people's sign-ins to service identities | data-platform | planned |
| `run-restore-drill-for-unrebuildable-tables` | Run a restore drill for the tables that cannot be rebuilt from source | data-quality | supported |
| `saas-mrr-waterfall-nrr` | Build the MRR waterfall with net and gross revenue retention | transformation | supported |
| `sales-commission-payout-ledger` | Build a sales commission payout ledger with accelerator tiers, caps and clawbacks | transformation | supported |
| `sales-forecast-backtesting` | Score submitted sales forecasts against realized bookings by forecast horizon | transformation | supported |
| `sales-lead-opportunity-lifecycle` | Build an auditable lead-to-account-to-opportunity lifecycle that counts deals and new customers once | transformation | supported |
| `sales-quote-order-price-reconciliation` | Reconcile accepted quote versions to orders and invoices with a price-exception ledger | transformation | supported |
| `sas-data-step-to-dbt` | Rebuild a SAS DATA-step batch job in dbt and prove the rows match | transformation | supported |
| `scalar-sql-function-to-dbt-macro` | Convert a scalar SQL function into a dbt macro and prove equivalence | transformation | supported |
| `scd-procedure-to-dbt-snapshot` | Convert a hand-written history routine into a dbt snapshot and prove history parity | transformation | supported |
| `scheduled-runtime-health-review-to-issues` | Review the Domain's run health on a schedule and raise one GitHub Issue per finding | orchestration | supported |
| `service-ticket-sla` | Track ticket SLA attainment and backlog aging outside the vendor dashboard | transformation | supported |
| `set-landing-lifecycle-rules-safely` | Set storage lifecycle rules on landing data with proof that no live table loses a file | cloud-resources | planned |
| `shared-calendar-fiscal-periods` | Build one shared calendar and fiscal-period date table | transformation | supported |
| `shared-fx-conversion` | Normalize multi-currency amounts to a reporting currency with as-of rates | transformation | supported |
| `shift-unit-economics` | Build shift revenue, cost and margin with reconciled rollups | transformation | supported |
| `source-freshness-sla` | Declare source freshness SLAs and make stale data fail before downstream work | data-quality | supported |
| `spark-ingestion-notebook-to-dlt` | Convert a Spark ingestion notebook into a dlt pipeline and reconcile what it lands | ingestion | supported |
| `split-build-into-criticality-tiers` | Split one monolithic build into criticality tiers, each with its own schedule and response route | orchestration | supported |
| `split-multi-table-procedure-to-dbt` | Split a procedure that writes several tables into one dbt model per table, with parity for each | transformation | planned |
| `spreadsheet-calculation-workbook-to-dbt` | Rebuild a calculation workbook as governed inputs and dbt models compared cell by cell | transformation | supported |
| `ssis-package-to-versioned-pipeline` | Rebuild an SSIS package as dlt, dbt and restartable control-flow code and prove parity and recovery | transformation | supported |
| `stored-procedure-to-dbt` | Convert a stored procedure into a dbt model and check parity after every compared run | transformation | supported |
| `take-over-undocumented-pipeline` | Take over an undocumented pipeline by describing what it does today and holding that behaviour with tests | data-quality | supported |
| `telecom-cdr-usage` | Land call-detail batches and aggregate them into subscriber-day usage with manifest completeness | ingestion | supported |
| `test-vendor-changes-before-switch-on` | Test Snowflake's pending behaviour changes against your models and raise issues for what differs | transformation | supported |
| `trace-governed-metric-to-sql-and-sources` | Trace a governed metric to the SQL and source tables behind it | semantic-layer | supported |
| `translate-engine-specific-sql-to-dbt` | Translate a legacy query's engine-specific constructs into dbt and prove each matches or differs only as approved | transformation | supported |
| `triage-failing-dbt-test` | Decide whether a failing dbt test catches bad data or the test or model is wrong, then fix it or handle the rows | data-quality | supported |
| `upgrade-dbt-and-clear-deprecations` | Upgrade dbt Core or its adapter with deprecations cleared or reported and an output parity report | transformation | supported |
| `upgrade-engine-keep-files-readable` | Upgrade the data engine or runtime with each reader's file access checked and an output parity report | transformation | supported |
| `usage-metering-rated-charges` | Calculate rated usage charges with allowances, tiers, credits and restated corrections | transformation | supported |
| `utilities-meter-to-bill` | Reconcile meter reads to bills and quantify unbilled energy | transformation | supported |
| `validation-procedure-to-dbt-tests` | Convert a validation procedure into dbt tests and source checks that gate the build | data-quality | supported |
| `versioned-data-contract-cutover` | Add a breaking data contract change as a new version beside the old one and revise its named consumers | transformation | supported |
| `visual-etl-mapping-to-dlt-dbt` | Rebuild an exported visual ETL mapping as dlt and dbt and prove parity | transformation | supported |
| `watch-pipeline-failures-to-inbox` | Watch scheduled pipelines and send each failing pipeline's cause and proposed fix to the Inbox | orchestration | supported |

----

Generated by `scripts/build_catalog.py`. Do not edit by hand.
