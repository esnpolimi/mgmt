# Graph Report - Nuovo Gestionale ESN  (2026-11-30)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 2808 nodes · 7312 edges · 139 communities (72 shown, 67 thin omitted)
- Extraction: 94% EXTRACTED · 6% INFERRED · 0% AMBIGUOUS · INFERRED: 448 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `4b42d133`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Community 0
- Community 1
- Community 2
- Community 3
- Community 4
- Community 5
- Community 6
- Community 7
- Community 8
- Community 9
- Community 10
- Community 11
- Community 12
- Community 13
- Community 14
- Community 15
- Community 16
- Community 17
- Community 18
- Community 19
- Community 20
- Community 21
- Community 22
- Community 23
- Community 24
- Community 25
- Community 26
- Community 27
- Community 28
- Community 29
- Community 30
- Community 31
- Community 32
- Community 33
- Community 34
- Community 35
- Community 36
- Community 37
- Community 38
- Community 39
- Community 40
- Community 41
- Community 42
- Community 43
- Community 44
- Community 45
- Community 46
- Community 47
- Community 48
- Community 49
- Community 50
- Community 51
- Community 52
- Community 53
- Community 54
- Community 55
- Community 56
- Community 57
- Community 58
- Community 59
- Community 60
- Community 61
- Community 62
- Community 63
- Community 64
- Community 65
- Community 66
- Community 67
- Community 68
- Community 69
- Community 70
- Community 71
- Community 72
- Community 73
- Community 74
- Community 75
- Community 76
- Community 77
- Community 78
- Community 79
- Community 80
- Community 81
- Community 82
- Community 83
- Community 84
- Community 85
- Community 86
- Community 87
- Community 88
- Community 89
- Community 90
- Community 91
- Community 92
- Community 93
- Community 94
- Community 95
- Community 96
- Community 97
- Community 98
- Community 99
- Community 100
- Community 101
- Community 102
- Community 103
- Community 104
- Community 105
- Community 106
- Community 107
- Community 108
- Community 109
- Community 110
- Community 111
- Community 112
- Community 113
- Community 115
- Community 116
- Community 117
- Community 118
- Community 121
- Community 122
- Community 123
- Community 124
- Community 125

## God Nodes (most connected - your core abstractions)
1. `_create_profile()` - 138 edges
2. `_create_event()` - 123 edges
3. `_create_user()` - 114 edges
4. `_create_event_list()` - 106 edges
5. `_create_profile()` - 100 edges
6. `_create_user()` - 99 edges
7. `fetchCustom()` - 93 edges
8. `Subscription` - 92 edges
9. `Transaction` - 87 edges
10. `Profile` - 82 edges

## Surprising Connections (you probably didn't know these)
- `EventListInline` --uses--> `EventList`  [INFERRED]
  backend/events/admin.py → backend/events/models.py
- `EventOrganizerInline` --uses--> `EventOrganizer`  [INFERRED]
  backend/events/admin.py → backend/events/models.py
- `EventCreationSerializer` --uses--> `Event`  [INFERRED]
  backend/events/serializers.py → backend/events/models.py
- `EventDetailSerializer` --uses--> `Event`  [INFERRED]
  backend/events/serializers.py → backend/events/models.py
- `EventListSerializer` --uses--> `Event`  [INFERRED]
  backend/events/serializers.py → backend/events/models.py

## Import Cycles
- None detected.

## Communities (139 total, 67 thin omitted)

### Community 0 - "Community 0"
Cohesion: 0.05
Nodes (124): defaultErrorHandler(), fetchCustom(), App(), AppShell(), getRouteMeta(), ROUTE_META, RouteAccessibility(), ReceiptFileUpload() (+116 more)

### Community 1 - "Community 1"
Cohesion: 0.05
Nodes (22): EventListInline, EventOrganizerInline, Event, EventList, Meta, EventOrganizer, Meta, _normalize_services() (+14 more)

### Community 2 - "Community 2"
Cohesion: 0.05
Nodes (5): ContentLinkTests, ContentSectionTests, _create_profile(), _create_user(), WishlistTests

### Community 3 - "Community 3"
Cohesion: 0.07
Nodes (41): Account, Status, ReimbursementRequest, SumUpRefund, Transaction, TransactionType, AccountCreateSerializer, Meta (+33 more)

### Community 4 - "Community 4"
Cohesion: 0.05
Nodes (31): ContentLinkInline, Command, ContentLink, Meta, ContentSection, Meta, WhatsAppConfig, Meta (+23 more)

### Community 5 - "Community 5"
Cohesion: 0.05
Nodes (12): _create_account(), _create_event(), _create_event_list(), _create_profile(), _create_user(), ErasmusEventSubscriptionFlowTests, ESNerRegistrationFlowTests, FinancePermissionsFlowTests (+4 more)

### Community 6 - "Community 6"
Cohesion: 0.05
Nodes (12): Subscription, Meta, EventCreationEdgeCaseTests, EventsBaseTestCase, MoveSubscriptionsEdgeCaseTests, PaymentStatusTests, ServiceBaseTestCase, SubscriptionCreateEdgeCaseTests (+4 more)

### Community 7 - "Community 7"
Cohesion: 0.07
Nodes (30): validate_field_data(), _apply_form_link_uploads(), _check_duplicate_form_subscription(), _check_whatsapp_token(), _coerce_dynamic_field_value(), _create_form_payment_checkout(), event_form_submit(), _flatten_validation_errors() (+22 more)

### Community 8 - "Community 8"
Cohesion: 0.08
Nodes (23): ProjectIdentityMiddleware, apply_workbook_identity(), ProjectIdentityTests, Command, _autosize_columns(), build_accounts_workbook(), build_transactions_workbook(), ensure_report_folders() (+15 more)

### Community 9 - "Community 9"
Cohesion: 0.06
Nodes (48): needs, permissions, runs-on, steps, outputs, permissions, runs-on, steps (+40 more)

### Community 10 - "Community 10"
Cohesion: 0.07
Nodes (3): _create_event_list(), EventFormTests, PaymentStatusEdgeCaseTests

### Community 11 - "Community 11"
Cohesion: 0.07
Nodes (5): _create_event(), _create_event_list(), DepositReimbursementEdgeCaseTests, QuotaReimbursementTests, ReimbursementsTests

### Community 12 - "Community 12"
Cohesion: 0.06
Nodes (13): _email_from_json_body(), NotificationStorageTests, _clear_notification(), maintenance_admin_view(), maintenance_status(), maintenance_stream(), _read_notification(), _sse_event_generator() (+5 more)

### Community 13 - "Community 13"
Cohesion: 0.06
Nodes (4): _create_user(), EventDetailTests, PrintableLiberatorieTests, ServiceCostCalculationTests

### Community 14 - "Community 14"
Cohesion: 0.07
Nodes (27): build_pdf_metadata(), EventsListSerializer, Meta, _add_auto_move_info(), available_events_for_sharing(), _build_selected_services(), _combine_prefix_numbers(), event_creation() (+19 more)

### Community 15 - "Community 15"
Cohesion: 0.10
Nodes (3): _checkout_side_effect(), GenerateLiberatoriePdfTests, ResendPaymentLinkTests

### Community 16 - "Community 16"
Cohesion: 0.08
Nodes (3): _create_user(), ManualErasmusVerificationTests, ProfileDetailTests

### Community 17 - "Community 17"
Cohesion: 0.11
Nodes (3): CoordinationEventTests, _create_account(), _create_coordination_event()

### Community 18 - "Community 18"
Cohesion: 0.07
Nodes (4): _create_profile(), EventCreationTests, EventFormEdgeCaseTests, EventsListTests

### Community 19 - "Community 19"
Cohesion: 0.08
Nodes (3): _create_user(), ESNcardComplexEdgeCaseTests, ESNcardTests

### Community 20 - "Community 20"
Cohesion: 0.07
Nodes (9): Profile, Course, UserAdmin, UserProfileNameFilter, UserProfileSurnameFilter, UserForm, Meta, Command (+1 more)

### Community 21 - "Community 21"
Cohesion: 0.10
Nodes (3): _create_event(), ServiceValidationTests, WhatsAppGroupLinkTests

### Community 22 - "Community 22"
Cohesion: 0.12
Nodes (21): OrganizedEventSerializer, Document, Type, DocumentCreateSerializer, Meta, DocumentEditSerializer, Meta, check_erasmus_email() (+13 more)

### Community 23 - "Community 23"
Cohesion: 0.10
Nodes (21): FinancePermissionSerializer, Meta, GroupListSerializer, Meta, LoginSerializer, UserSerializer, Meta, forgot_password() (+13 more)

### Community 24 - "Community 24"
Cohesion: 0.06
Nodes (33): name, permissions, runs-on, steps, strategy, build-mode, language, jobs (+25 more)

### Community 25 - "Community 25"
Cohesion: 0.06
Nodes (26): main(), reset_migrations.sh script, runs-on, steps, timeout-minutes, DJANGO_ENV, DJANGO_SETTINGS_MODULE, jobs (+18 more)

### Community 26 - "Community 26"
Cohesion: 0.08
Nodes (15): AccountDetailedViewSerializer, Meta, AccountListViewSerializer, Meta, _is_board(), _primary_group(), TransactionCreateSerializer, Meta (+7 more)

### Community 27 - "Community 27"
Cohesion: 0.12
Nodes (8): CompleteEventSubscriptionFlowTests, _create_account(), _create_event(), _create_event_list(), _create_profile(), _create_user(), DepositReimbursementFlowTests, IntegrationE2EBaseTestCase

### Community 28 - "Community 28"
Cohesion: 0.09
Nodes (7): Migration, Migration, Command, Migration, Migration, find_or_create_folder(), archive_logs_to_drive()

### Community 29 - "Community 29"
Cohesion: 0.10
Nodes (18): _assign_form_capacity_label(), attempt_move_from_form_list(), _backfill_online_checkouts_for_event(), _ensure_sumup_transactions(), _get_esncard_status(), _get_main_waiting_lists(), _is_payment_blocked_by_full_lists(), _list_has_space() (+10 more)

### Community 30 - "Community 30"
Cohesion: 0.09
Nodes (13): DocumentViewSerializer, Meta, ProfileCreateSerializer, Meta, ProfileDetailViewSerializer, Meta, ProfileFullEditSerializer, Meta (+5 more)

### Community 31 - "Community 31"
Cohesion: 0.09
Nodes (4): AccountBalanceEdgeCaseTests, AccountModelTests, AccountVisibilityEdgeCaseTests, _create_account()

### Community 32 - "Community 32"
Cohesion: 0.10
Nodes (7): Section, EventCreationSerializer, Meta, FormSubscriptionCreateSerializer, Meta, ModelCleanSerializerMixin, section_list_name()

### Community 33 - "Community 33"
Cohesion: 0.10
Nodes (3): _create_profile(), DocumentTests, ProfileModelTests

### Community 35 - "Community 35"
Cohesion: 0.11
Nodes (12): create_sumup_checkout(), _sumup_headers(), _deactivate_sumup_checkout(), _ensure_active_checkout_for_resend(), get_sumup_access_token(), get_sumup_api_base_url(), _inspect_sumup_checkout(), _process_sumup_checkout() (+4 more)

### Community 36 - "Community 36"
Cohesion: 0.08
Nodes (7): EventDetailSerializer, Meta, EventWithSubscriptionsSerializer, Meta, order_profile_fields(), SubscriptionSerializer, Meta

### Community 37 - "Community 37"
Cohesion: 0.08
Nodes (26): dependencies, date-fns@^4.1.0, dayjs@^1.11.13, dotenv@^17.2.1, @emotion/react@^11.14.0, @emotion/styled@^11.14.1, js-cookie@^3.0.5, jwt-decode@^4.0.0 (+18 more)

### Community 39 - "Community 39"
Cohesion: 0.11
Nodes (3): _create_profile(), TransactionsExportTests, TreasuryReportEndpointsTests

### Community 40 - "Community 40"
Cohesion: 0.08
Nodes (6): AccountAdmin, ESNcardAdmin, ReimbursementRequestAdmin, SettingsAdmin, SumUpRefundAdmin, TransactionAdmin

### Community 41 - "Community 41"
Cohesion: 0.10
Nodes (4): ESNcardEdgeCaseTests, SumUpRefundTests, TransactionModelTests, TreasuryBaseTestCase

### Community 42 - "Community 42"
Cohesion: 0.10
Nodes (4): ContentBaseTestCase, ContentEdgeCasesTests, ContentModelTests, ContentOrderingTests

### Community 45 - "Community 45"
Cohesion: 0.15
Nodes (8): _anonymize_json_payload(), _build_email(), _chunked_case_update(), _deterministic_int(), _fake_identity(), _fake_phone_digits(), _get_user_fk_targets(), _slugify_ascii()

### Community 46 - "Community 46"
Cohesion: 0.12
Nodes (20): author, description, devDependencies, @babel/eslint-parser@^7.28.0, @babel/plugin-transform-private-property-in-object@^7.27.1, @babel/preset-react@^7.27.1, eslint@^9.33.0, eslint-plugin-react@^7.37.5 (+12 more)

### Community 47 - "Community 47"
Cohesion: 0.22
Nodes (12): _cache_key(), _get_audit_logger(), _get_cache(), _on_m2m_changed(), _on_post_delete(), _on_post_save(), _on_pre_save(), _serialize_instance() (+4 more)

### Community 48 - "Community 48"
Cohesion: 0.14
Nodes (3): _create_event(), _create_event_list(), ProfileSubscriptionsTests

### Community 49 - "Community 49"
Cohesion: 0.14
Nodes (5): DevelopmentEmailBackend, AuthAttemptThrottleTests, DevelopmentEmailBackendTests, LogArchiveTests, AuthAttemptThrottle

### Community 50 - "Community 50"
Cohesion: 0.15
Nodes (3): SentryRequestContextMiddleware, _user_from_bearer(), SentryUserContextTests

### Community 51 - "Community 51"
Cohesion: 0.13
Nodes (4): LiberatoriaProfileSerializer, Meta, SubscriptionProfileInlineSerializer, Meta

### Community 52 - "Community 52"
Cohesion: 0.12
Nodes (3): DocumentModelTests, ProfileOrganizedEventsTests, ProfilesBaseTestCase

### Community 55 - "Community 55"
Cohesion: 0.11
Nodes (18): presets, browser, es2021, eslintConfig, env, extends, parser, parserOptions (+10 more)

### Community 57 - "Community 57"
Cohesion: 0.12
Nodes (5): ContentConfig, EventsConfig, ProfilesConfig, TreasuryConfig, UsersConfig

### Community 61 - "Community 61"
Cohesion: 0.18
Nodes (11): CopyHeadersButton, CopyRowButton, DEFAULT_SORT, extractCopyableHeaderValues(), extractCopyableRowValues(), extractFallbackRowValues(), getSortNames(), getSortValue() (+3 more)

### Community 63 - "Community 63"
Cohesion: 0.15
Nodes (7): ProfileListViewSerializer, Meta, CustomTokenObtainPairSerializer, UserGroupEditSerializer, Meta, UserWithProfileAndGroupsSerializer, Meta

### Community 64 - "Community 64"
Cohesion: 0.13
Nodes (8): assert, items, {join}, {jsx, jsxs}, {readFileSync}, {runInNewContext}, {test}, {transformSync}

### Community 68 - "Community 68"
Cohesion: 0.15
Nodes (3): EventAdmin, EventListAdmin, SubscriptionAdmin

### Community 69 - "Community 69"
Cohesion: 0.15
Nodes (7): event_sections(), resolve_subscription_section(), SubscriptionCreateSerializer, Meta, SubscriptionUpdateSerializer, Meta, event_form_view()

### Community 72 - "Community 72"
Cohesion: 0.17
Nodes (9): react-dom@^19.1.1, web-vitals@^5.1.0, isLocalHost, localizedTheme, root, theme, reportWebVitals(), react-dom (+1 more)

### Community 73 - "Community 73"
Cohesion: 0.15
Nodes (7): assert, {join}, {jsx, jsxs}, {readFileSync}, {runInNewContext}, {test}, {transformSync}

### Community 75 - "Community 75"
Cohesion: 0.18
Nodes (4): DocumentAdmin, ProfileAdmin, ProfileAdminForm, Meta

### Community 79 - "Community 79"
Cohesion: 0.17
Nodes (8): assert, findNode(), {join}, {jsx, jsxs, Fragment}, {readFileSync}, {runInNewContext}, {test}, {transformSync}

### Community 80 - "Community 80"
Cohesion: 0.17
Nodes (7): assert, {join}, {jsx, jsxs}, {readFileSync}, {runInNewContext}, {test}, {transformSync}

### Community 88 - "Community 88"
Cohesion: 0.22
Nodes (4): ContentLinkAdmin, ContentSectionAdmin, WhatsAppConfigAdmin, WishlistSubmissionAdmin

### Community 90 - "Community 90"
Cohesion: 0.25
Nodes (5): _get_bool(), _resolve_form_submitter(), send_payment_links(), subscription_send_payment_link(), _user_can_manage_event_payment_links()

### Community 99 - "Community 99"
Cohesion: 0.29
Nodes (4): transactions_export(), _academic_year(), build_descrizione(), compute_amount()

### Community 102 - "Community 102"
Cohesion: 0.25
Nodes (7): background_color, display, icons, name, short_name, start_url, theme_color

### Community 104 - "Community 104"
Cohesion: 0.29
Nodes (4): _handle_payment_status(), _remove_transaction(), _sync_service_transactions(), _upsert_transaction()

### Community 110 - "Community 110"
Cohesion: 0.33
Nodes (5): base_branches, drafts, reviews, auto_review, review_details

### Community 111 - "Community 111"
Cohesion: 0.33
Nodes (4): vite@^7.1.2, @vitejs/plugin-react@^5.0.0, vite, @vitejs/plugin-react

### Community 113 - "Community 113"
Cohesion: 0.40
Nodes (5): overrides, nth-check, postcss, resolve-url-loader, svgo

### Community 118 - "Community 118"
Cohesion: 0.50
Nodes (4): scripts, build, dev, preview

### Community 122 - "Community 122"
Cohesion: 0.67
Nodes (3): browserslist, development, production

### Community 124 - "Community 124"
Cohesion: 0.67
Nodes (3): repository, type, url

## Knowledge Gaps
- **2 isolated node(s):** `eslint:recommended`, `plugin:react/recommended`
  These have ≤1 connection - possible missing edges. (Counts symbols only; 1191 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **67 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Profile` connect `Community 20` to `Community 1`, `Community 2`, `Community 3`, `Community 4`, `Community 5`, `Community 6`, `Community 7`, `Community 14`, `Community 16`, `Community 18`, `Community 22`, `Community 23`, `Community 26`, `Community 27`, `Community 30`, `Community 32`, `Community 33`, `Community 38`, `Community 39`, `Community 42`, `Community 44`, `Community 45`, `Community 51`, `Community 52`, `Community 59`, `Community 63`, `Community 71`, `Community 75`, `Community 90`, `Community 91`, `Community 92`, `Community 109`, `Community 117`?**
  _High betweenness centrality (0.268) - this node is a cross-community bridge._
- **What connects `eslint:recommended`, `plugin:react/recommended` to the rest of the system?**
  _2 weakly-connected nodes found - possible missing edges._
- **Should `Community 0` be split into smaller, more focused modules?**
  _Cohesion score 0.05454716007691947 - nodes in this community are weakly interconnected._
- **Why does `_create_profile()` connect `Community 18` to `Community 96`, `Community 6`, `Community 103`, `Community 10`, `Community 106`, `Community 74`, `Community 13`, `Community 107`, `Community 15`, `Community 17`, `Community 83`, `Community 20`, `Community 21`, `Community 84`, `Community 89`, `Community 62`, `Community 95`?**
  _High betweenness centrality (0.080) - this node is a cross-community bridge._
- **Should `Community 1` be split into smaller, more focused modules?**
  _Cohesion score 0.05088919288645691 - nodes in this community are weakly interconnected._
- **Why does `_create_profile()` connect `Community 39` to `Community 1`, `Community 34`, `Community 98`, `Community 70`, `Community 8`, `Community 41`, `Community 11`, `Community 108`, `Community 19`, `Community 20`, `Community 85`, `Community 58`, `Community 31`?**
  _High betweenness centrality (0.064) - this node is a cross-community bridge._
- **Should `Community 2` be split into smaller, more focused modules?**
  _Cohesion score 0.05477477477477478 - nodes in this community are weakly interconnected._