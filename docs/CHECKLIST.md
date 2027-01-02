# BridgeLink ERP — Master Checklist

Ye file batati hai ki kya ban gaya aur kya baaki hai. Jo poora hota hai use ~~kaat~~ kar ✅ lagaya jaata hai.
🟡 = shuru ho gaya / aadha bana hai · ⬜ = abhi baaki hai · ⭐ = SRS ke upar extra (sarkari bridge contractor ke liye).

**Done ka matlab:** web screen + backend API + permissions + automated test pass. Detail ke liye `docs/feature-coverage.md`.

---

## Progress summary

| Phase | Kya hai | Status |
|---|---|---|
| A | Foundation — login, roles, settings, masters, workflow, QR, shell | 🟡 Web lagbhag poora · Android baad mein |
| B | Procurement, Vendors, Stores | ✅ Web/backend complete |
| C | Projects/Planning, Contracts, QC/Snags, Sales/Billing + sarkari contract | ✅ Web/backend complete |
| D | HR, Labour, Assets, Plant & Machinery | ✅ Web/backend complete (HR-01..18, LB, AS, MC) |
| E | Accounts & Tally | ✅ Web/backend complete (AC-01..13, TL-01, ⭐ TDS / project P&L / policy & period lock) |
| F | AI assistant (poora), performance, backup, ⭐ IT Helpdesk, Android | 🟡 ⭐ IT Helpdesk ✅ · Ask Span tool contracts ✅ · baaki performance, backup drill, E2E |

---

## Phase A — Foundation

- ~~Login: email pehle, phir password ya email code (OTP)~~ ✅
- ~~Forgot / reset password OTP se~~ ✅
- ~~Session 9 ghante (shift), "Keep me signed in" 7 din~~ ✅
- ~~Super Admin + 38 SRS roles, role-wise modules~~ ✅
- ~~Company (legal entity) → Project → Site switcher~~ ✅
- ~~Organisation setup: company profile, legal entities, projects, sites, documents~~ ✅
- ~~Users, role assignments (dated, scoped), delegation, permission matrix~~ ✅
- ~~Login only for people added in the ERP (no sign-up): admin adds users, HR "Create login" for an employee (welcome mail, sets own password); change password from My profile~~ ✅
- ~~HR admin edits details of an active employee directly (audited corrections; Transfer / effective-dated change stay for moves and future pay)~~ ✅
- ~~Role templates: Structure design engineer and Assistant structure designer (drawings / estimates drafting); roles synced on every deploy~~ ✅
- ~~Change a user's role from the role assignment edit screen (old assignment revoked with history, same scope carried over)~~ ✅
- ~~Project work types: Suspension bridge, Truss girder bridge, Foot over bridge (FOB)~~ ✅
- ~~Project form: chainage from/to removed, Location map link added~~ ✅
- ~~Project register: filter by work type~~ ✅
- ~~Role access audit across all 42 role templates (menus follow grants; registers open only with a view grant)~~ ✅
- ~~Designers' site access: weekly/monthly report & material planning, site handling, QAP, RA-bill purchase bills (client note, Omkareshwar)~~ ✅
- ~~Masters: items, categories, UOM, conversions, warehouses, bins, WBS, accounts skeleton~~ ✅
- ~~Document numbering (PREFIX/ENTITY/FY/#####)~~ ✅
- ~~Approval workflow engine (templates, stages, SLA, self-approval block)~~ ✅
- ~~Audit trail, outbox, idempotency, stale-version protection~~ ✅
- ~~Reports module: Report Center (all module reports in one searchable place), Exports log (every CSV / Excel / PDF download and print, mine / everyone), Audit trail viewer (NFR-03: filters, detail, CSV) for auditor / company admin~~ ✅
- ~~System-wide UI consistency pass: launcher hover, Live labels, mobile overflow on grids (bank reco, helpdesk health), deprecated props, React key warnings; all 191 pages crawled with no API errors~~ ✅
- ~~File attachments (private, scope-checked, PDF/images)~~ ✅
- ~~Formal A4 print / PDF (PO-style letterhead, amount in words, signatures, DRAFT watermark, page x of y) — PO, MR, indent, RFQ, comparative statement, GRN, issue slip, supplier bill, DPR, BBS, EOT, PVC, work order, contractor bills, QC/snag reports, RA abstract, sales order, JMR, client certificate, money receipt, journal voucher, payment voucher, bank reconciliation statement, offer letter, relieving & experience letter~~ ✅
- ~~Branded top-right flash messages (success / error / warning / info, auto-hide 3 s)~~ ✅
- ~~Company QR (/q/APICON-MAIN), site picker, role-wise actions~~ ✅
- ~~ERP shell: dark sidebar + flyout menus, header switcher, ⌘K search, launcher, dashboard, footer~~ ✅
- ~~Approvals inbox + notification bell~~ ✅
- ~~Document lifecycle stepper + summary stats on detail pages~~ ✅
- ~~Bridge-oriented demo data (projects, sites, WBS, items)~~ ✅ ⭐
- 🟡 Android shell (login, QR scan) — prototype bana hai; client ne web pehle bola hai
- ⬜ Android encrypted offline queue + sync screen

## Phase B — Procurement, Vendors, Stores

### Vendors — complete ✅
- ~~VN-01 Vendor Database — onboarding, duplicate PAN/GSTIN check, compliance review, block/unblock, bank change via checker, masked bank, documents, external vendor login binding, blocked vendor ko invite/award nahi~~ ✅
- ~~VN-02 Vendor History — scoped lifecycle sourcing, receipts, QC, returns, invoices, work and approved cash events; source links, project/period/event filters, matching CSV and print/PDF~~ ✅
- ~~VN-03 Vendor Assessment — versioned QA-approved weighted templates, source-backed samples / explicit manual basis, frozen scores and evidence, reassessment dates; independent QA sign-off~~ ✅
- ~~VN-04 Vendor portal — vendor ko sirf apne invites, apna quote/revision, decline, live landed total~~ ✅
- ~~VN-05 Vendor documents — verified immutable certificate revisions, configurable mandatory qualification policy, expiry alerts, missing/expired certificate award holds and retained evidence~~ ✅
- ~~VN-06 Vendor Analysis — delivery lead time, on-time/fulfilment, QC rejection and rate variance with explicit denominators, source drill-down, exceptions, scope-safe CSV and print/PDF~~ ✅
- ~~⭐ Vendor blacklisting / debarment — authority/date/reference/evidence-based independent approval, current restriction blocks new awards; independently approved revocation preserves history~~ ✅

### Procurement & Stores
- ~~PR-01 Material Request — create/submit/PM approval, attachments; accepted stock reserve/recipient-confirmed issue, reserved/issued/to-procure balances~~ ✅
- ~~PR-02 Indent — buyer queue, requests jodna, har request ka balance alag, double-indent rok, cancel/reject par wapas, approve par lock~~ ✅
- ~~PR-02r MR / indent pages review: MR form par ek click "Submit for approval"; seedhe shabd (Awaiting approval / Sent back); MR detail par khaali qty columns aur version chhupaaye, duplicate edit button hataaya, history saaf; indent list par Quotation status (RFQ pending / part quoted / sent) + "To quote" filter; indent detail par next step + Make RFQ~~ ✅
- ~~PL-01h HR admin project add / edit kar sake (HR menu → Projects (add / edit)); close sirf PMO / org admin~~ ✅
- ~~PR-08s Super admin GRN approve kar sake (khud banaya ho ya pehla stage khud clear kiya ho tab bhi; audit mein self-approval)~~ ✅
- ~~PR-03 Request for Quotation — indent balance se RFQ, specs, active vendors ko invite, sealed bids, deadline amendment (sirf badhana), offline quote, late bid queue, bids opening + landed-cost comparison L1/L2/L3~~ ✅
- ~~PR-03g RFQ me request ki saari items rehti hain (jinko vendor nahi mila wo "No vendor yet"); Lines me "Sent to"; bid open rehte naye vendor ko chuni hui items bhejo; invited vendor ke items "Change items" se badlo (link pe wahi items dikhte hain)~~ ✅
- ~~PR-03h Vendor alternative de toh asli item ka rate zaroori nahi — alternative usi item ki jagah quote hota hai; purchase ko comparison mein "Offered instead": maanga kya tha vs vendor kya de raha hai, dono saath dikhte hain~~ ✅
- ~~PR-05i PO vendor acceptance mein jisne accept kiya uska naam dikhta hai (PO detail, print, list, vendor PO page); purane accepted PO mein bhi naam bhar diya~~ ✅
- ~~PR-06c GRN Approve & post pe challan / material photo zaroori nahi; returned GRN pe "Create GRN again" (GRN page, GRN list aur PO row pe) — store keeper, store checker aur admin / management kar sakte hain (purchase nahi); wahi GRN band hoke usi PO ka naya GRN form khulta hai; gate entry pe click karne par poori detail (kab/kisne, vehicle, driver, challan, PO, GRN, material)~~ ✅
- ~~PR-06d GRN detail approver ke liye: gaadi / driver / challan, vendor / PO, kisne banaya, saare documents-photo, PO qty vs pehle aaya vs is GRN — sab ek page pe, phir Approve & post~~ ✅
- ~~Work Tasks — admin/manager kisi ko kaam assign kare (3 fields: kya, kisko, kab tak), notification + email, Start → Done → check & Close / Reopen, comments, reassign, overdue reminders, level rule (upar wale ko assign nahi), web + Android~~ ✅
- ~~Work Tasks upgrade — My To-Do (apni private to-do list: Enter se jodo, ⭐ important, Aaj/Kal/Next week date, tick, Overdue/Today/Upcoming groups, kisi ko task bana ke assign), task me checklist (steps + progress), 5 counter cards, Overdue/Today group wali list, Board view (Open → In progress → To check → Closed), 4-step progress~~ ✅ (web; Android me baad me)
- ~~Web Search (ERP ke andar Google jaisa) — Google jaisa start page + type karte hi suggestions, site icons, All / Images / Videos / News, Tools time filter, page numbers, Images aur Videos row, Wikipedia side panel, image preview, quick answers (currency), related searches + saath me BridgeLink records; bina API key (apna SearXNG search server: Bing, Brave, DuckDuckGo); ⌘K me "Search the web"; search save nahi hota; vendor portal ko nahi~~ ✅
- ~~Team Chat (WhatsApp jaisa) — 1:1 aur group chat, photo / PDF / Excel / Word bhejna (25 MB), reply, emoji reaction, edit (24 ghante) / sabke liye delete, ✓ / ✓✓ blue read ticks, "typing…", online dot, @mention, pin / mute, group admin (naam, add / remove, admin banana), naye member ko purani baatein nahi dikhti, chat search, sidebar me unread count, bell notification (DM / mention, ghante me ek); sirf Apicon staff~~ ✅
- ~~CH-2 Team Chat advanced: message forward (10 chats tak, "Forwarded"), message se work task, chat me message pin (group admin), star / saved messages, message info (kisne padha / nahi padha), chat ki media & files list, project team group (project access wale sab automatically), announcement group (sirf admin post), chat settings: apna wallpaper (6 + apni photo), profile photo, privacy~~ ✅
- ~~Android app home par Workspace: Team Chat, Mail, Calendar, To-Do, Web Search (unread badge), app ke andar khulte hain; voice ke liye mic permission; files Downloads me save~~ 🟡 (build + unit test pass; device par check baaki)
- ~~Chat me voice message — 🎤 dabao, bolo, Send (5 minute tak); sunne wale ▶ se play / beech me jump; phone browser par bhi~~ ✅
- ~~Chat se meeting — chat ke upar 📹 button: video / audio meeting turant, andar screen sharing; sab members ko bell + calendar invite; ek chat me ek hi chalu meeting (dobara dabao to wahi join); Join / End (jisne shuru ki)~~ ✅
- ~~Mail (ERP ke andar email) — Apicon webmail / Gmail / koi bhi IMAP mailbox jodo (password encrypted, save se pehle check), folders + unread count, 30 mail ka page, search, All / Unread, mail padhna (safe HTML, internet pictures chhupi rehti hain jab tak "Show pictures" na dabao), attachment download, Reply / Reply all / Forward (purane attachments ke saath), naya mail + 25 MB attachments, signature, Archive / Delete / Spam / Star / Read-Unread / Move, kai mail ek saath, sidebar me unread count, ek se zyada mailbox; mail server par hi rehti hai; sirf Apicon staff, har koi sirf apna mailbox~~ ✅
- ~~Calendar + online meeting (Jitsi, free) — Day / Week / Month / List view, meeting banana (title, date-time, 15 min–2 h, all day, log jodna, jagah), Jitsi video link apne aap, Meet now (turant meeting), invite par bell, Yes / Maybe / No jawab, busy hone ki warning, repeat (roz / weekdays / hafta / mahina), reminder (5 min–1 din pehle), ek din ya poori series cancel, time badalne par sabko khabar, phone calendar (.ics), apne work tasks aur to-dos bhi calendar par; sirf Apicon staff, har koi sirf apni meetings dekhe~~ ✅
- ~~Mobile app admin control (server se) — Settings → Mobile App: maintenance, announcement, force update / update available, features on/off (Ask Span, QR, tasks, modules, phone approvals, search), home quick actions order, modules hidden in app, roles blocked from app, support contact; server bhi enforce karta hai (sirf app ke liye, web pe asar nahi)~~ ✅
- ~~Vendor quote links — RFQ publish par vendor ko email me personal link, bina login quotation submit, sealed bid RFQ me aata hai, buyer ko notification, resend / copy link / decline, link rotate~~ ✅
- ~~PR-04 Quotation Comparison & Award — ₹ + RFQ-unit normalisation (currency/FX, quoted-unit factor), GST & freight alag, L1/L2/L3 landed ranking, missing/substitute/expired flags, split award with justification, non-L1/substitute reason, indent balance se zyada award nahi, award approver approval, unawarded qty indent ko wapas~~ ✅
- ~~PR-05 Purchase Order — approved award se vendor-wise PO, lot-wise delivery schedule, CGST+SGST / IGST place of supply se, retention, LD clause, inspection (RITES/third-party), test certificate, warranty; signatory sign & release (award qty atomic lock — overcommit nahi), commitment ledger, revision snapshots + amendment (award se zyada nahi), cancel reversal, dispatch record, A4 print/PDF (amount in words), vendor portal par PO + acknowledge~~ ✅
- ~~System spacing refinement — compact shared numeric summaries, consistent headers/cards/tables/forms, duplicate margins/category/helper lines removed, filter gaps and unnecessary single-page pagination fixed; original module layout and A4 print preserved~~ ✅
- ~~Dashboard & module update — live scoped register totals, project approval work, authorised actions, recent documents and per-UOM stock; original module tile layout retained with delivered-feature status~~ ✅
- ~~Role dashboards for every role — focus modules first, scoped KPIs + charts (trend, monthly, donut, ranked bars) per module, approvals by due date / register, My workspace (own attendance, leave, claims), mobile-safe~~ ✅
- ~~Notification centre + email reminders — approvals, repeat reminders (user interval), alerts, daily summary at user time/days, quiet hours, test email; real-inbox guard~~ ✅
- ~~Global record search (⌘K) across every viewable register, role-scoped~~ ✅
- ~~Approvals inbox — waiting / submitted by me / decided by me, overdue & due-today, filters~~ ✅
- ~~Header polish — report-issue dialog, help menu, Ask Span redesign + guided button menus, Report Center compact layout~~ ✅
- ~~Pagination audit — no register silently capped; Load more on DPR / receipts / attendance; exports & totals over full data~~ ✅
- ~~Document UI consistency — shared summary cards, register search/status filters, professional record sections, responsive tables, record/project header alignment and inline PO print preview~~ ✅
- ~~PR-05 print refinement — A4 columns, one-page standard PO, long-order pagination; browser date/title/URL/page-number removed~~ ✅
- ~~PR-06 MIN / GRN / DC — vehicle/challan/photos, schedule/batch/heat receipts, reasoned partials, duplicate/invoice/unexpected/excess flags, reviewed local OCR proposals, store-checker posting, quarantine/QA tasks, PO balances and reasoned close/short-close commitment reversal; vendor receipt status~~ ✅
- ~~PR-07 Raw Material QC — frozen specs, sample results/photos/certificates/lab references, exact accepted/rejected/held split, independent QA approval, held review and residual quarantine tasks~~ ✅ ⭐ steel heat / cement certificates; activity concrete cube-test register remains Phase C
- ~~PR-08 Purchase Return — posted GRN batches, accepted/rejected stock reservations, purchase approval, single-use printable outward pass, gate identity/validity/proof verification, duplicate-safe stock exit and separate vendor-credit maker/checker reconciliation; reasoned credit variance/correction~~ ✅
- ~~PR-09 Material Transfers — source accepted-stock reservations, checker release, evidence-backed dispatch, separate append-only transit, actual/partial destination receipt and checker posting, quarantine QA, two-party loss/return investigation and reconciled closure; printable shipment preview~~ ✅
- ~~PR-10 Material Billing — supplier invoice upload + OCR proposal, allocation to QC-accepted GRN lines, 3-way match PO ↔ accepted GRN ↔ invoice with tolerance policy, hold on qty/rate/freight/GST/charge breaches, normalised duplicate vendor-invoice block, TDS/retention, AP clerk → finance approval posting balanced AP entries, approved reversals~~ ✅
- ~~PR-11 Warehousing — bin/batch/condition stock ledger, approved openings, dated count snapshots, stale-count protection, reorder/FIFO rules, live-bin/store closure guard, append-only stock events~~ ✅
- ~~PR-12 Material Issue / Return — base-UOM reservations, named-recipient confirmation, FIFO/weighted-average valuation, WBS consumption, inspected net-issue-capped returns and original-cost reversals~~ ✅
- ~~PR-13 Gate Pass — authorised PO/transfer/supplier-return sources, checker activation, identity/direction/window/proof verification, pre-use amendment with fresh approval, cancellation and immutable single-use entry/exit; A4 preview~~ ✅
- ~~PR-14 Stock Statement — saved as-of/period warehouse/material/lot/batch/heat/condition balances; exact opening/inward/outward/closing quantity and posted value, per-UOM totals, separate holds/transit, immutable drill-down and matching formula-safe CSV exports, scope/revocation checks~~ ✅
- ~~PR-15 Document Management — classified uploads on every procurement record, structural upload scan (active-content PDF / EICAR rejected), revision chain with superseded copies kept readable, owning-record revision tag (signed PO rev 0 survives amendment), exact evidence revisions + checksums frozen on approvals (locked from withdrawal), PO signed-copy tab, scoped central register; access only via owning record~~ ✅
- ~~PR-16 Pending Transactions — project-wise open items across 8 stages (demand → sourcing → PO → receipt → QC hold → invoice → unapplied returns → transit) with current owner, explicit due/stage-entry ageing basis, cutoff and ageing bands matrix, identical-filter CSV export, immutable fingerprinted dated snapshots (closed items stay in history), per-row scope re-check; Ask Span tool~~ ✅
- ~~PR-17 Vendor-wise Reporting — entity vendor list and per-vendor detail: awarded value, PO / open PO value, posted GRNs, QC accepted/rejected/held per item & UOM with acceptance %, posted invoices / net payable, returns with credit awaited/reconciled, balance before payments; project, period and PO-status filters; every total drills to its contributing scoped records; PO quotation currency + stored FX beside INR base; formula-safe CSV export; Ask Span tool~~ ✅
- ~~PR-18 Material-wise Reports — per material and site in base UOM: opening, purchases (GRN), returns to supplier, transfers in/out (kept distinct), issues, returns from site, adjustments, closing with accepted/quarantine/hold/rejected split, reserved/available and in-transit; posted movements only; GRN conversion snapshot frozen at posting (base factor + base qty) so UOM master edits never re-rate history; exceptions (QC reject/hold, transit loss, adjustments, conversion changed); movement ledger drill with document links; item group/material/project/site/period filters; CSV; Ask Span tool~~ ✅
- ~~PR-19 Material Rate History — append-only rate ledger: quoted (recorded only at bid opening / late-bid acceptance), ordered (one row per line per released PO revision) and invoiced (at AP posting, matched to its PO line rate with variance %); INR per base UOM with frozen conversion factor, currency, FX rate and FX-fixed timestamp, GST/freight and commercial basis; trend chart, vendor comparison, scoped by source document; CSV; Ask Span tool~~ ✅
- ~~PR-20 Material Consumption & Costing — WBS × material estimate baseline (planner drafts, PM approves via workflow, frozen; new revision supersedes), actual = posted issues − returns at posted valuation (transfers / in-transit never consumption), consumption vs price variance, usage %, not-started / over / unplanned status, committed vs received vs consumed vs on-hand stock, CSV export, Ask Span tool~~ ✅
- ~~PR-21 Procurement MIS — project dashboard: spend, PO released, open commitment, invoices in process, QC rejections, deliveries overdue, receipts awaiting GRN, shortages, invoice ageing, consumption variance; each with definition, period basis, drill-down to its source report (values reconcile), last refresh, CSV export with same basis, immutable published dated snapshots, Ask Span tool~~ ✅
- ~~⭐ Free-issue material from client department (govt supplied steel/cement) register — PM-approved agreement schedule (agreed qty, issue rate, wastage %, penal rate) with frozen revisions; department vouchers received into QC quarantine as client-owned zero-value stock (separate FIFO/valuation, project-bound, no supplier return/AP); short/beyond-agreed flags, duplicate-voucher block; returns to department; position with unaccounted qty; cumulative reconciliation statements (theoretical × (1+wastage), excess + unaccounted × penal rate, incremental recovery) frozen at submit, stale-checked on approval; CSV; Ask Span tool~~ ✅

## Phase C — Projects, Contracts, QC, Sales (sarkari contract ke saath)

### ⭐ Govt contract foundation
- ~~Tender register (NIT, bid submission, result) & LOA / agreement — independent PM bid authority, actual evidenced portal submission / result, signed contract approval, frozen terms, scoped documents and dynamic detail titles~~ ✅
- ~~EMD, performance BG, security deposit — independent finance confirmation, evidence-backed renewals / capped partial releases / invocations, immutable exposure history and expiry / claim / expected-return alerts~~ ✅
- ~~BOQ / SOR items with agreement rates — PM-approved published SOR editions (reference only) and signed client BOQ revisions with agreement rates, evidence, contract-amount reconciliation and frozen baselines that later SOR revisions never rewrite~~ ✅
- ~~Mobilisation & machinery advance + recovery — contract-term limits, finance-confirmed advances, RA-bill recoveries against the 10–80 % work window, expected vs actual shortfall, no over-recovery~~ ✅
- ~~Price variation / escalation clause (index-based) — clause components with weights / base indices, published index values, per-month claim Σ R × w × (Ic − Io)/Io with frozen indices, missing-index block, PM approval~~ ✅
- ~~Extension of time (EOT) & LD tracking — EOT claims with frozen DPR hindrance register, PM approval, client submission / decision (with / without LD), revised completion, projected LD with cap, LD levied / withheld / released~~ ✅
- ~~Independent Engineer / Authority Engineer inspection log — visits (stage, hold point, test witness, joint measurement), severity-graded observations with due dates, response and independent closure with IE reference~~ ✅

### Projects & Planning
- ~~PL-01 Project Master~~ ✅ (govt contract particulars, setup-gated activation, open-item closure, closed-project freeze + approved correction windows, team, sites/stores, calendar versions)
- ~~PL-02 Work / Subwork Master — company work categories and versioned work / subwork library (PM review, frozen revisions, archive), copied into project WBS as immutable snapshots under project WBS authority~~ ✅
- ~~PL-03 Material, Labour & Manpower Estimate — BOQ/WBS/manual items with resource build-up (norm/productivity, wastage, snapshotted dated rates), staged rounding, overhead, validated all-or-nothing CSV import, missing-rate block, variance explanation, PM-approved frozen baseline~~ ✅
- ~~PL-04 Resource Requirement & Rate Analysis — dated append-only rate master, explicit bases (qty source, rate date, wastage/overhead base), requirement by resource / WBS / site, build-up CSV export~~ ✅
- ~~PL-05 Drawing Management — register, revisions with file, PM technical review, GFC issue with IE/client approval, single current issue with superseding, frozen file checksum, distribution & acknowledgement, DPR keeps the revision used~~ ✅
- ~~PL-06 Activity Breakdown & DPR — plan-prefilled DPR (site/date/shift), quantities vs work limits, manpower/equipment/idle, delay categories, drawing revision used, photos; PM review feeds append-only progress once; offline retry = one record~~ ✅
- ~~PL-07 Budgeting & Forecasting — WBS × category × month budget revisions (finance approval, original baseline never rewritten), actual / committed / open commitment / ETC / EAC with explicit rules and overrun flags, cumulative curve, frozen named forecast versions~~ ✅
- ~~PL-08 Work Breakdown Structure — owner / cost code / deliverable, acyclic same-project tree, publish → frozen structure versions, locked published/referenced nodes, PM-approved revisions (reparent / recode / quantity / deactivate) with before/after paths kept for old reports~~ ✅
- ~~PL-09 Planning & Scheduling — activities on WBS, FS/SS/FF/SF + lag, calendar-aware CPM with non-working adjustments, cycle rejection, float / critical path, PM-approved original baseline~~ ✅
- ~~PL-10 Rescheduling — cloned revisions with reason and data date, milestone/crew impact preview, late flags, original baseline and actuals never altered~~ ✅
- ~~PL-11 Gantt Chart — baseline / current / actual bars, critical & late flags, milestones, dependencies, WBS subtree filter with outside-link indicators, list view and print~~ ✅
- ~~PL-12 Projects MIS — role-scoped portfolio: slip, % complete, milestones, budget exposure, DPR freshness, approvals, risk flags; closed projects excluded from totals; drill-down and CSV~~ ✅
- ~~⭐ Bridge structure register — element hierarchy with chainage / span / WBS / drawing, ordered stages, QA verification~~ ✅
- ~~⭐ Piling register — bore log, founding level vs design (IE approval), cage, concreting theoretical vs actual, integrity test~~ ✅
- ~~⭐ Bar Bending Schedule — IS 2502 shapes, d²/162 weights, PM-approved revisions, steel by diameter~~ ✅
- ~~⭐ Prestressing & grouting records — jack calibration, cable elongation ±5 % with IE approval, grouting tests~~ ✅
- ~~⭐ Girder casting & launching tracker — cast → stressed → grouted → launched with the 28-day strength gate~~ ✅

### Work & Contractors — complete ✅
- ~~WK-01 Work Order — published WBS / approved BOQ scope, milestones and commercial terms; PM → finance approval, signed-copy release, append-only commitments; effective-dated quantity/rate/new-item variations, immutable line revisions, verified/remaining work, scoped CSV and PO-standard A4 preview/PDF~~ ✅
- ~~WK-02 Daily Labour Report — contractor worker cards, workflow-reviewed shift attendance, roster/aggregate reconciliation with separate exceptions, PM-approved frozen deployment snapshot, approved source alongside DPR, private evidence, A4 PDF/preview and scoped CSV~~ ✅
- ~~WK-03 Daily Progress / Measurement Book (MB) — explicit dimension formulas, released WO/effective-rate authority, evidence-backed independent checker sign-off, cumulative scope recheck, immutable verified/billed records and reasoned original-rate adjustments, unique active allocation, A4 PDF/preview and scoped CSV~~ ✅
- ~~WK-04 Work Completion Certificate — verified partial/final scope, inspection checklist, independently approved snag waiver, stale-source revalidation, frozen evidence/signature, A4 preview/PDF and CSV~~ ✅
- ~~WK-05 Document Management — published file revisions, stage/transaction association, explicit own-contractor release, private drafts and immutable published/sign-off evidence~~ ✅
- ~~WK-06 Contractor Invoice — verified MB reservations, claimed/certified reconciliation, engineer→finance AP, independent settlements, retention/advance ledgers, signed adjustment credits, finance masking and A4/CSV~~ ✅
- ~~WK-07 Project Cash Flow — cleared cash separate from projections, reasoned/versioned expected dates, finance-scoped source links, immutable published forecasts and PDF/CSV~~ ✅
- ~~WK-08 Cost to Complete — accrued actuals and residual commitments without payment double count, versioned uncommitted/contingency inputs, explicit source visibility and EAC snapshots~~ ✅
- ~~WK-09 Schedule vs Actual — original/current/actual comparison, calendar-day variance, clearly marked incomplete-work projection and source progress drilldown~~ ✅
- ~~WK-10 Contracts MIS — scoped contractor/project/period/WBS progress, productivity, ageing, retention and variations; financial masking, reconciliation basis, snapshots and PDF/CSV~~ ✅

### QC & Snags
- ✅ ~~QC-01 Activity Checklist with Remark~~
- ✅ ~~QC-02 Photo Attachment~~
- ✅ ~~QC-03 Escalation~~
- ✅ ~~QC-04 Version Report~~
- ✅ ~~SN-01 Issue Creation with Image~~
- ✅ ~~SN-02 Issue Tracking & Assignment~~
- ✅ ~~SN-03 Issue Status Update~~
- ✅ ~~⭐ Concrete pour cards, cube test register~~
- ✅ ~~⭐ Pile integrity / load test register~~
- ✅ ~~⭐ Bearing & expansion joint inspection, NCR register~~

### Sales & Client Billing (govt department billing)
- ✅ ~~SL-01 Sales Order Punching — from signed agreement + approved BOQ / milestones, PM approval, revisions never rewrite issued bill rates, A4 order PDF~~
- ✅ ~~SL-02 Running (RA) Bills ⭐ from client-verified joint measurements (JMR) at order rates; each JMR consumed once; statutory deductions; JMR A4 PDF~~
- ✅ ~~SL-03 Abstract Sheet — up-to-previous / this-bill / cumulative, frozen with SHA-256 at approval, landscape A4 PDF~~
- ✅ ~~SL-04 Submitted Bills — forwarding letter, hashed submission packet, acknowledgement and client returns~~
- ✅ ~~SL-05 Client Certified Bills ⭐ deductions: retention, SD, TDS, GST-TDS, labour cess, LD, advance recovery; partial certification with withheld follow-ups; certificate A4 PDF~~
- ✅ ~~SL-06 Sales MIS — order / billed / certified / collected / outstanding per agreement (posted receipts only), CSV~~
- ✅ ~~SL-07 Client Payment Collection — duplicate UTR guard, allocation to certificates, on-account credit, finance posting, bank reconciliation, reversal, money receipt PDF~~

## Phase D — HR, Labour, Assets, Plant

### HR, Tenant & Parking
- ~~HR-01 Employee Database~~ ✅ · ~~HR-02 Recruitment~~ ✅ (~~website careers link~~ ✅ · ~~resume ka job se match % + auto shortlist / reject mail~~ ✅ · ~~rounds plan (Screening / Technical / HR / Management) + calendar + Jitsi~~ ✅ · ~~role-wise offer letter, 7 din me accept / auto lapse~~ ✅ · ~~joining letter + BGV document upload link + HR verify + joining confirmation (leave, holidays)~~ ✅) · ~~HR-03 Travel Reimbursement~~ ✅ · ~~HR-04 Transfers~~ ✅
- ~~HR-05 Loans & Advances~~ ✅ · ~~HR-06 Claims~~ ✅ · ~~HR-07 Insurance~~ ✅ · ~~HR-08 PF~~ ✅
- ~~HR-09 Evaluation~~ ✅ · ~~HR-10 Attendance~~ ✅ · ~~HR-11 Leaves~~ ✅ · ~~HR-12 Payroll & accounts update~~ ✅
- ~~HR-13 Comp Off & OT~~ ✅ · ~~HR-14 Documents~~ ✅ · ~~HR-15 MIS~~ ✅ · ~~HR-16 Reports & Dashboard~~ ✅
- ~~HR-17 Tenant Management~~ ✅ · ~~HR-18 Parking Management~~ ✅
- ✅ ⭐ Employee master field sections (roster / personal / pay / self), Aadhaar masked (last 4 + keyed hash), effective-dated changes, exit blocked by unreturned assets and access closing at the last working day
- ✅ ⭐ Site licences & fitness (crane operator, rigger, welder, height-work medical, HMV) with validity and 30-day expiry tab

### Labour
- ~~LB-01 Labour Master~~ ✅ · ~~LB-02 Labour Type~~ ✅ · ~~LB-03 Labour Rate~~ ✅ · ~~LB-04 Attendance~~ ✅ (QR scan + manual muster)
- ~~LB-05 Wage Processing~~ ✅ · ~~LB-06 Payment~~ ✅ · ~~LB-07 Site-wise Contractor Labour Count~~ ✅ (DPR / DLR reconciliation)
- ~~⭐ BOCW registration & safety induction compliance~~ ✅ (worker flags, induction required before activation / attendance) · ~~⭐ CLRA: labour licence (Form VI) required at 20+ workmen, Form XII register of contractors~~ ✅
- ~~⭐ Wage register / muster roll / payment advice / worker ID card PDFs~~ ✅

### Assets
- ~~AS-01 Asset Master~~ ✅ · ~~AS-02 Issue~~ ✅ · ~~AS-03 Return~~ ✅ · ~~AS-04 Sale / Scrap~~ ✅ · ~~AS-05 Depreciation~~ ✅ · ~~AS-06 Maintenance~~ ✅
- ~~⭐ Survey / QC instrument NABL calibration (commission + issue blocked when expired), insurance & service due list~~ ✅
- ~~⭐ Companies Act Schedule II default life, SLM / WDV, posting once per period with reversal~~ ✅
- ~~⭐ Asset card / issue slip / sale-scrap note / depreciation schedule / job card PDFs~~ ✅
- ~~⭐ Existing asset register CSV import (check first, all-or-nothing, opening depreciation as-of) + bulk submit / verify / commission~~ ✅
- ~~⭐ QR asset labels (A4 sheet, scan opens the asset)~~ ✅
- ~~⭐ Physical verification / annual stock-take (QR scan, missing / extra / relocated, finance acceptance, report PDF)~~ ✅

### Plant & Machinery
- ~~MC-01 Machine Master~~ ✅ · ~~MC-02 Specification~~ ✅ · ~~MC-03 Rent / Owned~~ ✅ · ~~MC-04 Scheduling~~ ✅
- ~~MC-05 Fuel Consumption~~ ✅ · ~~MC-06 Downtime~~ ✅ · ~~MC-07 Fuel Issue~~ ✅ · ~~MC-08 Repair & Maintenance~~ ✅
- ~~MC-09 Servicing~~ ✅ · ~~MC-10 Machine Work Order~~ ✅
- ~~⭐ Cranes, launching gantries, piling rigs — load-test / fitness / insurance expiry blocks booking~~ ✅
- ~~⭐ 14-day machine schedule board, meter reset with open service-due recompute, fuel issued vs consumed reconciliation~~ ✅
- ~~⭐ Machine history card / logbook / fuel slip / repair job card / service report / work order PDFs~~ ✅

## Phase E — Accounts & Tally
- ~~AC-01 Chart of Accounts~~ ✅ · ~~AC-02 Ledgers & Groups~~ ✅ · ~~AC-03 Customer Payment~~ ✅ · ~~AC-04 Vendor Payment~~ ✅ (+ ~~one-step record paid~~ ✅ · ~~vendor paid mail / PO paid state~~ ✅)
- ~~AC-05 Bank Reconciliation~~ ✅ · ~~AC-06 GSTR-1 / 2 / 3B~~ ✅ · ~~AC-07 Profit & Loss~~ ✅ · ~~AC-08 Trial Balance~~ ✅
- ~~AC-09 Balance Sheet~~ ✅ · ~~AC-10 Cash Flow~~ ✅ · ~~AC-11 Forecasting~~ ✅ · ~~AC-12 Expense Tracking~~ ✅ · ~~AC-13 JV Entry~~ ✅
- ~~TL-01 Tally Excel Export~~ ✅
- ~~TL-02 Import from Tally: masters XML (groups → Schedule III, ledgers, opening voucher) and Day Book XML (all accounting vouchers, GUID de-dup, preview before posting)~~ ✅
- ~~⭐ Finance-signed posting policy, module postings into the ledger once with exception queue, monthly period lock~~ ✅
- ~~⭐ TDS (194C etc.) & GST-TDS working schedules~~ ✅ · ~~⭐ Project-wise P&L~~ ✅
- ~~⭐ Cross-module links: stores / fuel / assets / labour into the ledger, budget actuals incl. sub-contract-labour-equipment, QC hold on contractor bills, no double contractor payment~~ ✅
- ~~⭐ Module overview pages for every module (live screens, SRS features, my approvals, searchable screen tiles)~~ ✅

## Phase F — AI, quality, mobile
- 🟡 Ask Span assistant — ~~web chat, role-scoped tools (approvals, requests, vendors, projects), offline guide, Hinglish~~ ✅ · ~~AI-03 tool contracts (list_contexts, search_records, get_record, get_kpi, find_sop, prepare_draft, create_review_link) with field-level redaction~~ ✅ · ~~AI-05 tool allowlist + masked tool-call log~~ ✅ · ~~AI-06 safety prompts automated (draft handoff, permission failures, injected text, LLM down)~~ ✅ · baaki: AI-06 client UAT sign-off, Android
- 🟡 NFR-01 Performance — ~~100 users on production server (gunicorn): p95 55 ms with 3 s think time, 0 errors; single reads 5–47 ms~~ ✅ · baaki: client ke representative data + agreed network par acceptance run · ~~Backup / restore drill (encrypted backup, staging restore, reconciliation)~~ ✅ · ~~Security hardening (production settings, deploy check)~~ ✅ · ~~Responsive check 360–1440 px~~ ✅
- 🟡 AWS go-live taiyari — ~~deploy kit (`deploy/aws`: prod compose, Caddy HTTPS, gunicorn, Celery worker + beat, RDS SSL, S3 via IAM role, health check `/api/v1/health`, deploy.sh, runbook)~~ ✅ · ~~`bootstrap_live` (live DB bina demo data)~~ ✅ · baaki: AWS account me resources banana, DNS erp.apicon.in, repo private, Android release signing
- 🟡 Android app — modern UI shell (curved brand theme, bottom nav), role dashboard with charts, ~~MB-02 Approvals on phone (native approve / return / reject, version-conflict refresh)~~ ✅, notifications, record search, email settings, QR scan (centre menu button + header + manual code), Ask Span chat (AI + guided menus), premium floating nav and profile, ERP forms/records open inside the app (in-app viewer, signed in, app mode), native Modules tab — har module ke registers, list (search/status/scroll) aur record detail (fields, lines, timeline, decide). Pending: MB-01 / 03 / 04 / 05 / 06 / 07 / 08 native capture forms and offline queue
- ~~AUTO-01..05 data entry kam: field ka source tag (default / pichhli report / template / voice / OCR / Ask Span), recent items, templates, Excel/CSV import dry run ke saath, copy previous DPR, OCR review (challan / invoice / receipt / e-way bill / weighbridge), Hindi/English voice se form, form-time metrics~~ ✅
- ~~AUTO-06 Go-live data import — ek Excel workbook, har department ki alag sheet (Company, Projects, Sites, Employees, Leave opening, Holidays, Vendors, Items, Labour workers + Lists dropdowns); Company aur Employees pehle se bhare (sirf khaali bharo, "Still missing" column); ek file upload → Check (kuch save nahi) → Import; dobara upload par pehle wale rows skip~~ ✅
- ~~AUTO-06b Go-live data overview (readiness % har department) + har module ke sidebar me apna "Data import (Excel)" (Projects, HR, Vendors, Procurement → Stores, Labour); naye masters: Units, Item categories, Stores / warehouses~~ ✅
- ~~AUTO-06c Go-live sheets: Opening stock (draft entries for store checker), Assets register, Plant & machinery (owned / hired); Assets & Plant sidebar me Data import~~ ✅
- ~~AUTO-06d Go-live sheets: Ledgers, Ledger opening (ek draft opening voucher per company), Work items, Client BOQ (approved agreement par draft BOQ); Accounts sidebar me Data import~~ ✅
- ~~AUTO-06e Go-live sheets: Contracts (LOA / agreement), EMD & BG, Insurance policies + members & family, Employee documents & licences, Loans & advances outstanding, Machine specs, Labour trades + wage rates; Employees me emergency contact / blood group~~ ✅
- ~~AUTO-06f Documents & photos bulk upload: file name se record match (employee code + document type / photo, machine code, asset tag, agreement no., BG no., document no.)~~ ✅
- ~~UX-01 Easy navigation: pinned screens in sidebar, Ctrl K me Pinned / Recently visited screens, "new po" jaisa type karke seedha create form, short forms (po, mr)~~ ✅
- ~~HR-10a Attendance punch location: In / Out location pe click → Google Maps pe exact jagah~~ ✅
- ~~LB-04a Labour attendance GPS: QR scan + roster save pe location, site se doori, click → Google Maps~~ ✅
- ~~PR-01a Site location set karna aasaan: "Use my current location" button ya Google Maps link paste; Sites list me map link~~ ✅
- ~~PR-01c MR edit: MR jiske paas approval ke liye aayi (approver) aur purchase wale poori MR edit kar sakte hain — item, qty, size, consumable/non-consumable, need-by, site, notes; approved MR purchase edit kar sakta hai jab tak RFQ/PO/stock issue start nahi hua (indent apne aap naya banta hai)~~ ✅
- ~~AC-06b Compliance & payment calendar: GST / TDS / PF / ESI / PT / 26Q / 24Q / 16A / advance tax / annual filings + vendor bill payments (MSME 45 din), Mark done with ARN / challan, Accounts ko reminder~~ ✅
- ~~PR-15a Har record pe supporting documents: ek saath kai files, Excel / Word / PPT / AutoCAD / video / CSV bhi, 30 document types~~ ✅
- ~~HR-08a Salary TDS automatic: new / old regime, investment declaration, HRA, previous employer, monthly TDS payroll me khud, regime comparison~~ ✅
- ~~HR-01a Full & final settlement: gratuity (5 saal / 240 din rule), leave encashment, notice recovery, loans, claims — net payable / recoverable~~ ✅
- ~~LB-03a Minimum wages master (category-wise, company / project) — usse kam rate card submit / approve nahi hoga~~ ✅
- ~~HR-08b Labour Welfare Fund: employee + employer contribution, state ke months me payroll se auto~~ ✅
- ~~AC-06c GSTR-2B reconciliation: portal JSON / Excel upload → matched, ITC at risk, 2B me hai par book nahi, amount difference~~ ✅
- ~~PR-26a Completion certificate + Defect Liability Period: DLP end, retention due, BG validity check, reminders~~ ✅
- ~~SL-03a GST e-invoice (IRN) for client RA bills — IRP JSON export + IRN/ack/signed QR~~ ✅
- ~~AC-07a GST reverse charge (RCM) register — self-invoice, 3.1(d) liability, 4A(3) ITC, challan~~ ✅
- ~~AUTH-TP Temporary password for new users (admin + HR), forced change at first sign-in, 7-day expiry~~ ✅
- ~~HR-01d HR admin deletes employee records (single + bulk, reason, payroll-paid blocked)~~ ✅
- ~~ORG-00 Settings home page with counts, quick actions and grouped tiles~~ ✅
- ~~HR-CRUD Delete for draft / returned / rejected / cancelled HR records (maker or HR admin)~~ ✅
- ~~HR-01e 5-digit org-wide employee ID (auto when blank)~~ ✅
- ~~HR-07a One-step document upload from the employee page (type + file → verification); missing-scan flag~~ ✅
- ~~HR-01f Pay & statutory auto-split from CTC or monthly gross (Basic/HRA/conveyance/special, PF ceiling, ESI limit)~~ ✅
- ~~HR-01g Qualification + year of passing, emergency contact relation~~ ✅
- ~~HR-07b Joining-document checklist with per-type upload~~ ✅
- ~~HR-07c Document form fields by document type + PDF/photo upload in the same form~~ ✅
- ~~AUTH-UD User delete: hard delete when no history, else deactivate; deactivated hidden; system account hidden~~ ✅
- ~~ORG-05 Job profiles (role bundles by designation), who-does-what chart, company setup roadmap with owners & live progress, login with job profile~~ ✅
- ~~AUTH-HR HR admin adds users and issues temporary passwords (not admin accounts); other settings read-only~~ ✅
- ~~ORG-06 Module home pages by job profile ("Your work" first, other screens collapsed)~~ ✅
- ~~ORG-07 Roles by designation: admin sets the job profile per designation, new logins follow it, one click gives every existing login its roles~~ ✅
- ~~ORG-08 First-login reminders: new logins that never signed in get a daily reminder mail until the first sign-in (then every 3rd day, up to 45 days)~~ ✅
- ~~ORG-09 One person, many companies / projects / sites: give the chosen roles in several companies at once, each with all projects or picked projects and sites~~ ✅
- ~~WT-03 Work Tasks for Indian office working: many people at once, kind of work, daily % update, "need more time" with approval (first target kept), sub-tasks, proof before Done, watchers, My team / Watching, repeating duties (DPR, RA bill, GST/TDS/PF) with Sunday/holiday shift, 2/5-day escalation up the reporting line, 9 am digest, templates, dashboard (people, ageing, kind of work, department), appraisal record~~ ✅
- ~~HR-07d HR documents: many PDFs/photos per document, View opens each in a new tab; attach while under verification~~ ✅
- ~~HR-19 Birthdays & work anniversaries on everyone's calendar + automatic greeting mail from HR at 9 am~~ ✅
- ~~CAL-02 Meetings start without sign-in (8x8 JaaS moderator token for staff, guest link for outsiders; public-Jitsi start hint)~~ 🟡 (JaaS keys to be set on the server)
- ~~SEC-01..08 ⭐ Security & Guards module: dashboard, visitor register, vehicle register (gate-pass + load check), duty roster with handover, QR patrol rounds, incident book, posts & checkpoints, guards; security officer / guard roles + job profile~~ ✅
- ~~SEC-09/10 ⭐ Reception & courier: expected guests invited by staff, reception desk with walk-in / check-in / visitor pass print / no-show, host reply (coming, send up, wait, not available), courier & dak inward / outward register with hand-over and proof of delivery, My Visitors & Courier for every staff member; Receptionist role + job profile~~ ✅
- ~~ITM-01 ⭐ Item master: dedicated page with add / edit / deactivate / reactivate / delete-unused, filters (status, category, unit, HSN) with chips, import / export, usage and change history; role-wise rights (store keeper & buyer add/edit, store checker & procurement approver deactivate, org admin delete); Civil / Mechanical categories~~ ✅
- ~~VPL-01 ⭐ Vendor price list: vendor × item rates with validity, GST, brand, min qty, delivery days; cheapest running rate marked; compare all vendors for an item with last ordered rate; later rate auto-closes the running one, overlaps refused; Excel import (rate like 1029/- accepted) / export; role-wise (buyer & vendor admin add/edit, procurement approver deactivate/delete, stores/PM/finance/management view); change history~~ ✅
- ~~TBL-02 Row selection on every register: tick rows, select page / select all rows / invert / clear, Export selected; role-wise bulk actions — item master (set category, unit, HSN, deactivate, reactivate, delete), vendor price list (valid till, GST %, deactivate, reactivate, delete), vendor database (add category, submit, approve, block, unblock)~~ ✅
- ~~SEC-14 Privacy audit across all modules (43 roles × 389 APIs): employees see only their own data; external vendor / contractor / client logins kept out of internal pick-lists (staff and employee names) and go-live data; job-profile people list for admin / HR only; HR bulk Create login with one-time temporary password list~~ ✅
- ~~HR-19 Employee logins ready: self-service menu for employee-only logins (own screens only), ERP login column / filter / tile on Employees (has login, no login, no email), login falls back to personal email, bulk Create login~~ ✅
- ~~POL-01 ⭐ Insurance & policies register (company policies — EC/WC, group mediclaim, group accident, gratuity, fire & burglary, marine, CAR, public liability, vehicle / motor): policy no., insurer, agent, what is covered, period, premium, sum insured; running / due in 30 days / expired tiles, premium this FY; policy copy, endorsements & RC attached; Renew keeps the earlier period chain; Cancel with reason; CSV export; role-wise (asset custodian & accountant add/edit/renew, finance checker cancel, org admin delete, HR / PM / plant / management view)~~ ✅
- ~~POL-02 ⭐ Policy renewal reminders & calendar: every running policy shows on the BridgeLink calendar on its expiry date (for people who see the register); in-app + mail reminders at 60/30/15/7/3/1/0 days and weekly after expiry (8 weeks) to the people responsible — asset custodian, accountant, finance checker, company admin; HR & benefits admin for WC/EC, mediclaim, group accident, gratuity; plant dispatcher for vehicles; project PM for project policies~~ ✅
- ~~HR-20 ⭐ Daily work report (EOD): every employee with a login writes today's work (hours, problems, plan optional; up to 7 days back, late marked); reporting manager (HR supervisor chain) rates 1–5 with remark, bulk rate; employee can edit until rated; 6 pm reminder (skips holidays / approved leave); appraisal summary per employee (reports vs working days, on time, average rating, month-wise, remarks, CSV) shown inside review-cycle evaluations; HR rates and sees all; management / auditor see all read-only; sidebar Workspace → Daily Work Report and HR → Work reports (EOD)~~ ✅
- ~~HR-20b Daily work report advanced: line-wise work (activity, project, site, hours, qty + unit), "Fill from my tasks", site photos / files, attendance / leave flags, manager Send back with note → resubmit, bulk rate, "Not sent" list (team / all with leave & holiday), manager reminder for reports waiting > 24 h~~ ✅
- ~~CAL-02 ⭐ Everything due on the calendar, by role scope: BG/EMD expiry and return, contract completion, work order end and milestones, PO deliveries, vendor document expiry, asset calibration / insurance / service, maintenance and machine service due, machine load test / fitness / insurance / hire end, employee licences, probation / contract end, labour BOCW / induction, client payment due, statutory filings (GST, TDS, PF …), vendor payments; overdue in red; "Due dates" toggle~~ ✅
- ~~E2E-01..08 end-to-end journeys (demand→AP→Tally, WO→settlement, bill→collection, attendance→payroll, asset/machine, tenant/parking, posting policy, Tally)~~ ✅

### ⭐ IT Helpdesk & System Health (client ki request — SRS ke bahar)
- ~~IT-01 Kisi bhi page se "Report issue" (page, device, screenshot, trace id apne-aap)~~ ✅
- ~~IT-02 Ticket desk — category, priority, SLA, assign, watchers, comments, reopen~~ ✅
- ~~IT-03 Access requests (approval IAM flow se)~~ ✅
- ~~IT-04 System health dashboard — errors, slow APIs, job failures, login/permission denials, backup~~ ✅
- ~~IT-05 IT assets (laptop/printer) Asset module se link~~ ✅
- ~~IT-06 IT_SUPPORT role + Ask Span ticket status~~ ✅

---
*Last updated: 2026-12-11 — HR Payroll batch (HR-05, HR-08, HR-12) complete: payroll-checker signed statutory rules (PF 12/12, EPS 8.33 % on ₹15,000, EDLI, ESI 0.75/3.25 up to ₹21,000, PT slabs, OT basis, 50 % deduction cap); loans & advances (HR → finance → UTR disbursement, recovery capped at balance and deduction limit, pause / reschedule / early settlement only by approved revision); payroll run from the frozen attendance month and approved OT — exceptions block or hold, lock → checker → finance posts one balanced project-wise journal (never twice), slips published, reversal or supplementary run for corrections; PF ECR, ESI, bank advice and salary register files; A4 payslip. Earlier: HR Time batch (HR-10, HR-11, HR-13) complete: site-QR / web check-in with geofence (flag or block) and one open punch (repeated check-in returns the same punch), old-site punches refused after transfer, supervisor fallback marked as an exception, missing out-punches auto-flagged and regularised by the site supervisor, monthly register + freeze (blocked by unresolved exceptions, locked once submitted, project split kept for payroll); leave with live calendar preview, ledger balances (reserve / release / consume / withdraw), overlap block and short-balance routing (block · LOP · HR advance stage), default Indian leave types; OT checked against attendance with daily / monthly caps at 2×, comp-off credited once with 90-day expiry and no hour both paid and credited; ⭐ night-pour shift. Earlier: HR People batch (HR-01/02/04/14), Plant & Machinery, Assets. Next: HR payroll (HR-05 / 08 / 12).*
- ~~Project team: ek saath kai log select karke add, apni maujooda access ke saath; Project Manager / Super admin saare employees me se team chun sakte hain (bina login walon ka login save par ban jaata hai, access designation ke hisaab se sirf us project ki), list me on/off switch + ek Save; har jagah role ki jagah designation~~ ✅
- ~~CAL-03 Calendar: holidays, team leave, minutes of meeting + action items, phone calendar sync link (backend)~~ 🟡 (naya calendar UI chal raha hai)
- ~~Designation ke hisaab se modules: har banda sirf apne kaam ke modules dekhe (menu + server dono), management / admin sab dekhe; contract mode / value sirf management, admin, PMO, finance~~ ✅
- ~~Material request: sirf site chunna (project apne aap); quantity ke saath unit dropdown (naya unit ho to size ek baar poochta hai)~~ ✅
- ~~Material request line: size L × W × T, grade, har item ke saath attachment~~ ✅
- ~~Material request: item ke hisaab se hi size/grade fields; steel weight auto-calculate + weight calculator; list me item na mile to wahi se naya item add~~ ✅
- ~~Material request: naya item seedha master me nahi — stores approval ke baad hi; WBS optional; har line par Consumable / Non-consumable; naya design~~ ✅
- ~~Returnable (non-consumable) material at site register — Material issues par "Returnable out" (kiske paas, kitne din se, >30 din overdue); GRN par PO size / spec dikhe~~ ✅
- ~~HR data leak fix — employee master sirf HR / payroll ko poora; baaki ko sirf apna, apni team aur apne project ke log (bina joining / grade / salary)~~ ✅
- ~~MR approval purchase, admin, super admin ke paas bhi; submit hote hi turant notification; MR list par ⋯ menu + bulk approve / submit / return / reject / cancel; Copy as new~~ ✅
- ~~Naya item request Approvals me alag se; review me poori detail (kisne, kis MR, qty, size, grade) + edit karke item master me approve / reject; Item master par Edit button~~ ✅
- ~~MR line-wise approval: kuch lines approve (qty kam bhi), baaki Later (waiting) ya Reject remark ke saath; waiting lines Approvals me rehti hain~~ ✅
- ~~MR: approver approve karte waqt qty + specification edit; purchase ko spec / qty na mile to "Not available — ask change" se wapas approver; approve → wapas purchase, reject → "Rejected by …" remark ke saath~~ ✅
- ~~MR me machine maange to machine ki technical specification (capacity, power, fuel, make/model, hire/buy + din, operator, kaam) — size/weight nahi; TMT bar bending / cutting machine bhi (capacity = max bar dia, 1/3 phase)~~ ✅
- ~~MR approve: har line + poori MR par remark; kam qty approve kare to reason zaroori; requester ko notification me har line ka faisla + remark; Edit qty / spec button~~ ✅
- ~~Flow: MR approve → seedha quotation (indent apne-aap) → comparison → management / superadmin vendor chune → PO → GRN → stock; approve par purchase, store, PM, admin ko notification~~ ✅
- ~~Designation se zyada access alag se: Settings › User › Extra modules (sirf admin)~~ ✅
- ~~Admin + HR + Tendering head ka alag profile (management nahi)~~ ✅
- ~~FAC-01..06 Facility O&M: lift logbook, breakdowns, ticket counter + cash verify, ticket checking, mess & kitchen, facilities & lifts setup; lift operator / ticket staff / chef / maintenance ke apne modules~~ ✅
- ~~Speed-up: pages alag-alag load (code splitting), browser cache, server safai~~ ✅
- ~~Leave: employee sirf apne liye apply kare; dusre ke liye sirf HR (leave manage)~~ ✅
- ~~Indent → RFQ → PO: request ka size / grade saath jaata hai; ek item ke alag size alag line~~ ✅
- ~~Vendor quote link: vendor ko grade alag dikhe, apna spec / grade de sake, delivery din + payment terms; submit pe purchase / management / superadmin ko notice~~ ✅
- ~~Direct PO: purchase manager seedha vendor ka PO bana sake (request / quotation / comparison skip, reason zaroori)~~ ✅
- ~~Direct PO ka power purchase buyer ko bhi~~ ✅
- ~~Vendor ka alternative offer bhi award ho sake (reason ke saath), PO me "Alternative: …" likha aaye~~ ✅
- ~~RFQ me vendor search + "Add vendor" (naya vendor turant invite, KYC baad me)~~ ✅
- ~~Indent page pe direct "Make RFQ" button~~ ✅
- ~~RFQ MR se: sirf us MR ke items, item select → matching vendors, vendor-wise item set (overlap allowed), "Who quotes what", Send RFQ; vendor link me sirf uske items~~ ✅
- ~~Comparison: vendor summary (quoted x/asked, L1 items, landed total, terms), vs L1 %, "Not quoted by" sirf asked vendors~~ ✅
- ~~Close bidding — deadline se pehle bidding band (reason), bids open, baaki vendors ka link band~~ ✅
- ~~Award approval me item size/spec + qty (Approvals list aur award page); Create PO award approval se sirf us vendor ke items ke saath khulta hai~~ ✅
- ~~Vendor ko apne items 1..n numbering (RFQ line no. nahi)~~ ✅
- ~~PO advance — request (amount/%), approval (maker-checker, Approvals me), Payments Due me "Advance", paid advance final payment me auto minus~~ ✅
- ~~Send for vendor payment — vendor master bank "on file" + Change (sirf is payment ke liye); Make payment me Pay to bank~~ ✅
- ~~Notifications — Clear all / ek-ek clear~~ ✅
- ~~PO form — Select all / items choose~~ ✅
- ~~Create PO vendor card se — chune hue items ka us vendor ka award + PO, baaki items dusre vendor ke liye open~~ ✅
- ~~Poora purchase interlink: har page pe document chain (MR → Indent → RFQ → Comparison → PO → Arrival → GRN → Bill → Issue) + agla step button~~ ✅
- ~~Hand-off notification: comparison approve → buyer (PO banao), PO release → stores + requester, GRN → requester~~ ✅
- ~~Vendor quote: make, model, phase, capacity, warranty + "ye nahi to ye lo" alternative offer~~ ✅
- ~~Vendor quote link chhota~~ ✅
- ~~Saare vendors ka jawab aa jaye to RFQ deadline se pehle khul jaye (buyer ko notification)~~ ✅
- ~~PO release hote hi vendor ko email me PO link (dekhe, print kare, Accept kare); "Email PO to vendor" / "Copy vendor link"~~ ✅
- ~~Chain me Quality check + "Issue to site" step; issue form MR se pehle se bhara~~ ✅
- ~~MR approve karte waqt: stock kahan kitna, same machines kis site pe, last purchase kab / kisse / kitne me~~ ✅
- ~~Indent register me auto indent ka buyer "Auto · from approved request" (approver ka naam nahi)~~ ✅
- ~~Indent register: status ke neeche "Approved / Rejected by naam", aur "Raised by" (MR kisne banayi)~~ ✅
- ~~Signature: My profile par upload (white background transparent); PO sign & release par PO PDF par print~~ ✅
- ~~PO: "QC mandatory on receipt" option (off → GRN post par seedha stock); "Third-party lab test mandatory" option (PO, PDF, QC page par dikhe)~~ ✅
- ~~PO: "Record dispatch" → "PO sent manually"~~ ✅
- ~~Vendor PO accept kare → purchase, management, superadmin, MR requester aur store ko notice (expected delivery ke saath); MR page par Purchase status~~ ✅
- ~~GRN page: summary (POs raised, GRN banana baaki, delivery overdue, 7 din me due) + POs awaiting material list~~ ✅
- ~~PO se seedha Create GRN: driver naam / mobile, vehicle no. format (MP 09 AB 1234 / BH), bill / challan / test certificate / material photo / vehicle photo / kata parchi attach; heat / batch QC par~~ ✅
- ~~Ek PO ka ek GRN (dusra sirf short balance ke liye, pre-filled)~~ ✅
- ~~GRN approval me 2nd stage "Purchase verification"; flagged GRN par reason box~~ ✅
- ~~Superadmin har approval stage approve kar sake (maker-checker ke saath)~~ ✅
- ~~GRN delete: management / superadmin, sirf unposted, reason ke saath (audit)~~ ✅
- ~~GRN page ka gate register: sirf In review / Accepted arrivals~~ ✅
- ~~QC: ordered (PO) vs received side by side — size / spec, grade, heat, cast, plate, batch, MTC received / not received~~ ✅
- ~~QC result one tap Accept / Reject / Hold (qty fields hate); certificate / lab ref text fields hate; remark optional; QC page redesign (steps + sticky bar)~~ ✅
- ~~Third-party inspection: QC se materials + predefined tests → editable letter → print → agency ko sent → report upload → result QC me~~ ✅
- ~~Vendor dispatch form PO link pe — vehicle, driver, challan, qty, photos; PO auto-accept; store/buyer ko notice; GRN prefill~~ ✅
- ~~Closed PO pe "Send for vendor payment" — GRN bill view/upload, advance (received − advance = balance), bank details + cheque/passbook optional; bhejne ke baad sirf "Make payment"; management / super admin ko payment rights~~ ✅
- ~~Accounts & Tally → Payments Due (PO) — pending / in process / paid, Make payment PO se link~~ ✅
