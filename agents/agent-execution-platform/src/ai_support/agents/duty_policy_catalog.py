"""Exact PostgreSQL 18 catalog contract for the closed M64 policy schema."""

import hashlib
import re

from ai_support.contracts import canonical_json

TABLES = ("duty_policy_heads", "duty_policy_originals")
# Source-owned PostgreSQL 18 expectations for the accepted policy DDL. The
# canonical-byte CHECK is represented by its complete catalog-definition hash.
# Static rows follow the SELECT column order below.
# fmt: off
EXPECTED_CATALOG = {'foreign_triggers': [['duty_policy_heads_tenant_id_application_project_id_policy__fkey',
                       'duty_policy_heads', 5, False, False, 'O', 'pg_catalog', 'RI_FKey_check_ins',
                       '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_heads_tenant_id_application_project_id_policy__fkey',
                       'duty_policy_heads', 17, False, False, 'O', 'pg_catalog',
                       'RI_FKey_check_upd', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_heads_tenant_id_application_project_id_policy__fkey',
                       'duty_policy_originals', 9, False, False, 'O', 'pg_catalog',
                       'RI_FKey_noaction_del', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_heads_tenant_id_application_project_id_policy__fkey',
                       'duty_policy_originals', 17, False, False, 'O', 'pg_catalog',
                       'RI_FKey_noaction_upd', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_application_project_id_fkey',
                       'access_projects', 9, False, False, 'O', 'pg_catalog',
                       'RI_FKey_noaction_del', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_application_project_id_fkey',
                       'access_projects', 17, False, False, 'O', 'pg_catalog',
                       'RI_FKey_noaction_upd', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_application_project_id_fkey',
                       'duty_policy_originals', 5, False, False, 'O', 'pg_catalog',
                       'RI_FKey_check_ins', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_application_project_id_fkey',
                       'duty_policy_originals', 17, False, False, 'O', 'pg_catalog',
                       'RI_FKey_check_upd', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_application_project_id_pub_fkey',
                       'duty_policy_originals', 5, False, False, 'O', 'pg_catalog',
                       'RI_FKey_check_ins', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_application_project_id_pub_fkey',
                       'duty_policy_originals', 9, False, False, 'O', 'pg_catalog',
                       'RI_FKey_noaction_del', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_application_project_id_pub_fkey',
                       'duty_policy_originals', 17, False, False, 'O', 'pg_catalog',
                       'RI_FKey_check_upd', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_application_project_id_pub_fkey',
                       'duty_policy_originals', 17, False, False, 'O', 'pg_catalog',
                       'RI_FKey_noaction_upd', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_publisher_principal_id_fkey',
                       'duty_policy_originals', 5, False, False, 'O', 'pg_catalog',
                       'RI_FKey_check_ins', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_publisher_principal_id_fkey',
                       'duty_policy_originals', 17, False, False, 'O', 'pg_catalog',
                       'RI_FKey_check_upd', '', 0, '', True, '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_publisher_principal_id_fkey', 'principals',
                       9, False, False, 'O', 'pg_catalog', 'RI_FKey_noaction_del', '', 0, '', True,
                       '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_publisher_principal_id_fkey', 'principals',
                       17, False, False, 'O', 'pg_catalog', 'RI_FKey_noaction_upd', '', 0, '', True,
                       '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_session_hash_fkey', 'duty_policy_originals',
                       5, False, False, 'O', 'pg_catalog', 'RI_FKey_check_ins', '', 0, '', True, '',
                       None, None, True, True],
                      ['duty_policy_originals_tenant_id_session_hash_fkey', 'duty_policy_originals',
                       17, False, False, 'O', 'pg_catalog', 'RI_FKey_check_upd', '', 0, '', True,
                       '', None, None, True, True],
                      ['duty_policy_originals_tenant_id_session_hash_fkey', 'sessions', 9, False,
                       False, 'O', 'pg_catalog', 'RI_FKey_noaction_del', '', 0, '', True, '', None,
                       None, True, True],
                      ['duty_policy_originals_tenant_id_session_hash_fkey', 'sessions', 17, False,
                       False, 'O', 'pg_catalog', 'RI_FKey_noaction_upd', '', 0, '', True, '', None,
                       None, True, True]],
 'function_grants': [['duty_policy_final_head_guard', '', '$owner', 'EXECUTE', False],
                     ['duty_policy_head_guard', '', '$owner', 'EXECUTE', False],
                     ['duty_policy_original_guard', '', '$owner', 'EXECUTE', False]],
 'functions': [['duty_policy_final_head_guard', '',
                '08797e0e9640507936176ce492d631a65147b6a2d245f8248b5006bb79c4d099', False,
                ['search_path=pg_catalog, aep'], 'plpgsql', True, 'trigger', 'v', 'f', False, False,
                False, 'u', True, True, 0, None, None, None, True],
               ['duty_policy_head_guard', '',
                '680f4db8f0cb81881738830a01ffb26e581b789f5d5e9ecc571b502c31741988', False,
                ['search_path=pg_catalog, aep'], 'plpgsql', True, 'trigger', 'v', 'f', False, False,
                False, 'u', True, True, 0, None, None, None, True],
               ['duty_policy_original_guard', '',
                'db9405ec2a5030f8215ff807319ef8725c7cef3c9f26b4fe6059d7634518e25f', False,
                ['search_path=pg_catalog, aep'], 'plpgsql', True, 'trigger', 'v', 'f', False, False,
                False, 'u', True, True, 0, None, None, None, True]],
 'relations': [['duty_policy_heads', 'r', True, True, True, 'p', False],
               ['duty_policy_originals', 'r', True, True, True, 'p', False]],
 'tables': {'aep.duty_policy_heads': {'column_grants': [['head_revision', '$runtime', 'UPDATE',
                                                         False],
                                                        ['state', '$runtime', 'UPDATE', False]],
                                      'columns': [['tenant_id', 'text', True, '', '', False, None,
                                                   True],
                                                  ['application_project_id', 'text', True, '', '',
                                                   False, None, True],
                                                  ['policy_id', 'text', True, '', '', False, None,
                                                   True],
                                                  ['publication_id', 'text', True, '', '', False,
                                                   None, True],
                                                  ['head_revision', 'bigint', True, '', '', False,
                                                   None, True],
                                                  ['state', 'text', True, '', '', False, None,
                                                   True]],
                                      'constraints': [['duty_policy_head_final_original', 't',
                                                       'TRIGGER DEFERRABLE INITIALLY DEFERRED',
                                                       True, True, True, True, True, True, 0, True,
                                                       False],
                                                      ['duty_policy_heads_application_project_id_not_null',
                                                       'n', 'NOT NULL application_project_id', True,
                                                       True, False, False, False, True, 0, True,
                                                       False],
                                                      ['duty_policy_heads_check', 'c',
                                                       'CHECK ((((head_revision = 1) AND (state = '
                                                       "'published'::text)) OR ((head_revision = "
                                                       "2) AND (state = 'withdrawn'::text))))",
                                                       True, True, False, False, False, True, 0,
                                                       True, False],
                                                      ['duty_policy_heads_head_revision_check', 'c',
                                                       'CHECK ((head_revision = ANY '
                                                       '(ARRAY[(1)::bigint, (2)::bigint])))',
                                                       True, True, False, False, False, True, 0,
                                                       True, False],
                                                      ['duty_policy_heads_head_revision_not_null',
                                                       'n', 'NOT NULL head_revision', True, True,
                                                       False, False, False, True, 0, True, False],
                                                      ['duty_policy_heads_pkey', 'p',
                                                       'PRIMARY KEY (tenant_id, '
                                                       'application_project_id, policy_id)',
                                                       True, True, True, False, False, True, 0,
                                                       True, False],
                                                      ['duty_policy_heads_policy_id_check', 'c',
                                                       'CHECK ((policy_id = '
                                                       "'mandatory-duty-assignment-v1'::text))",
                                                       True, True, False, False, False, True, 0,
                                                       True, False],
                                                      ['duty_policy_heads_policy_id_not_null', 'n',
                                                       'NOT NULL policy_id', True, True, False,
                                                       False, False, True, 0, True, False],
                                                      ['duty_policy_heads_publication_id_not_null',
                                                       'n', 'NOT NULL publication_id', True, True,
                                                       False, False, False, True, 0, True, False],
                                                      ['duty_policy_heads_state_not_null', 'n',
                                                       'NOT NULL state', True, True, False, False,
                                                       False, True, 0, True, False],
                                                      ['duty_policy_heads_tenant_id_application_project_id_policy__fkey',
                                                       'f',
                                                       'FOREIGN KEY (tenant_id, '
                                                       'application_project_id, policy_id, '
                                                       'publication_id, head_revision, state) '
                                                       'REFERENCES '
                                                       'aep.duty_policy_originals(tenant_id, '
                                                       'application_project_id, policy_id, '
                                                       'publication_id, head_revision, state)',
                                                       True, True, True, False, False, True, 0,
                                                       True, False],
                                                      ['duty_policy_heads_tenant_id_not_null', 'n',
                                                       'NOT NULL tenant_id', True, True, False,
                                                       False, False, True, 0, True, False]],
                                      'grants': [['$owner', 'DELETE', False],
                                                 ['$owner', 'INSERT', False],
                                                 ['$owner', 'MAINTAIN', False],
                                                 ['$owner', 'REFERENCES', False],
                                                 ['$owner', 'SELECT', False],
                                                 ['$owner', 'TRIGGER', False],
                                                 ['$owner', 'TRUNCATE', False],
                                                 ['$owner', 'UPDATE', False],
                                                 ['$runtime', 'INSERT', False],
                                                 ['$runtime', 'SELECT', False]],
                                      'indexes': [['CREATE UNIQUE INDEX duty_policy_heads_pkey ON '
                                                   'aep.duty_policy_heads USING btree (tenant_id, '
                                                   'application_project_id, policy_id)',
                                                   True, True, False, True, True, True, True]],
                                      'policies': [['scoped', '*', True, [0],
                                                    '((tenant_id = '
                                                    "NULLIF(current_setting('aep.tenant_id'::text, "
                                                    "true), ''::text)) AND (application_project_id "
                                                    '= '
                                                    "NULLIF(current_setting('aep.project_id'::text, "
                                                    "true), ''::text)))",
                                                    '((tenant_id = '
                                                    "NULLIF(current_setting('aep.tenant_id'::text, "
                                                    "true), ''::text)) AND (application_project_id "
                                                    '= '
                                                    "NULLIF(current_setting('aep.project_id'::text, "
                                                    "true), ''::text)))"]]},
            'aep.duty_policy_originals': {'column_grants': [],
                                          'columns': [['tenant_id', 'text', True, '', '', False,
                                                       None, True],
                                                      ['application_project_id', 'text', True, '',
                                                       '', False, None, True],
                                                      ['policy_id', 'text', True, '', '', False,
                                                       None, True],
                                                      ['publication_id', 'text', True, '', '',
                                                       False, None, True],
                                                      ['head_revision', 'bigint', True, '', '',
                                                       False, None, True],
                                                      ['publication_revision', 'bigint', True, '',
                                                       '', False, '1', True],
                                                      ['state', 'text', True, '', '', False, None,
                                                       True],
                                                      ['publisher_principal_id', 'text', True, '',
                                                       '', False, None, True],
                                                      ['session_hash', 'text', True, '', '', False,
                                                       None, True],
                                                      ['policy_bytes', 'bytea', True, '', '', False,
                                                       None, True],
                                                      ['policy_sha256', 'text', True, '', '', False,
                                                       None, True],
                                                      ['original_bytes', 'bytea', True, '', '',
                                                       False, None, True],
                                                      ['original_sha256', 'text', True, '', '',
                                                       False, None, True],
                                                      ['record', 'jsonb', True, '', '', False, None,
                                                       True],
                                                      ['recorded_at', 'timestamp with time zone',
                                                       True, '', '', False, None, True]],
                                          'constraints': [['duty_policy_definition_pin', 'c',
                                                           'CHECK ((policy_sha256 = '
                                                           "'89b525464d0debead9152a400810bd639c2d41717aa887cf3870fef41b0c0a7e'::text))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_original_canonical', 'c',
                                                           'sha256:fed956361243c4f0d17b2cd48f60b2e8ee7fe7e6c2dc0fd0d4715d2e2a809f11',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_original_final_head', 't',
                                                           'TRIGGER DEFERRABLE INITIALLY DEFERRED',
                                                           True, True, True, True, True, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_application_project_id_check',
                                                           'c',
                                                           'CHECK '
                                                           '(((length(application_project_id) >= '
                                                           '1) AND (length(application_project_id) '
                                                           '<= 512)))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_application_project_id_not_null',
                                                           'n', 'NOT NULL application_project_id',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check', 'c',
                                                           'CHECK ((((head_revision = 1) AND '
                                                           "(state = 'published'::text)) OR "
                                                           '((head_revision = 2) AND (state = '
                                                           "'withdrawn'::text))))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check1', 'c',
                                                           'CHECK ((policy_sha256 = '
                                                           'encode(sha256(policy_bytes), '
                                                           "'hex'::text)))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check10', 'c',
                                                           'CHECK (((((record -> '
                                                           "'session_original'::text) ->> "
                                                           "'session_id'::text) = session_hash) "
                                                           'AND (((record -> '
                                                           "'session_original'::text) ->> "
                                                           "'principal_id'::text) = "
                                                           'publisher_principal_id)))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check11', 'c',
                                                           'CHECK ((((record -> '
                                                           "'session_original'::text) ->> "
                                                           "'tenant_id'::text) = tenant_id))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check12', 'c',
                                                           'CHECK ((((record -> '
                                                           "'server_contract_identity'::text) ->> "
                                                           "'mandatory_duty_policy_sha256'::text) "
                                                           '= policy_sha256))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check2', 'c',
                                                           'CHECK ((original_sha256 = '
                                                           'encode(sha256(original_bytes), '
                                                           "'hex'::text)))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check3', 'c',
                                                           'CHECK (((jsonb_typeof(record) = '
                                                           "'object'::text) AND (record = "
                                                           '(convert_from(original_bytes, '
                                                           "'UTF8'::name))::jsonb)))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check4', 'c',
                                                           "CHECK (((((record -> 'receipt'::text) "
                                                           "->> 'tenant_id'::text) = tenant_id) "
                                                           "AND (((record -> 'receipt'::text) ->> "
                                                           "'application_project_id'::text) = "
                                                           'application_project_id)))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check5', 'c',
                                                           "CHECK (((((record -> 'receipt'::text) "
                                                           "->> 'publication_id'::text) = "
                                                           'publication_id) AND (((record -> '
                                                           "'receipt'::text) ->> "
                                                           "'policy_id'::text) = policy_id)))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check6', 'c',
                                                           "CHECK (((((record -> 'receipt'::text) "
                                                           "->> 'policy_revision'::text) = "
                                                           "'1'::text) AND (((record -> "
                                                           "'receipt'::text) ->> "
                                                           "'policy_sha256'::text) = "
                                                           'policy_sha256)))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check7', 'c',
                                                           "CHECK (((((record -> 'receipt'::text) "
                                                           "->> 'head_revision'::text) = "
                                                           '(head_revision)::text) AND (((record '
                                                           "-> 'receipt'::text) ->> "
                                                           "'state_at_commit'::text) = state)))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check8', 'c',
                                                           "CHECK ((((record -> 'receipt'::text) "
                                                           "->> 'publisher_principal_id'::text) = "
                                                           'publisher_principal_id))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_check9', 'c',
                                                           "CHECK (((((record -> 'receipt'::text) "
                                                           "->> 'recorded_at'::text))::timestamp "
                                                           'with time zone = recorded_at))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_head_revision_check',
                                                           'c',
                                                           'CHECK ((head_revision = ANY '
                                                           '(ARRAY[(1)::bigint, (2)::bigint])))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_head_revision_not_null',
                                                           'n', 'NOT NULL head_revision', True,
                                                           True, False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_original_bytes_check',
                                                           'c',
                                                           'CHECK (((octet_length(original_bytes) '
                                                           '>= 1) AND '
                                                           '(octet_length(original_bytes) <= '
                                                           '65536)))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_original_bytes_not_null',
                                                           'n', 'NOT NULL original_bytes', True,
                                                           True, False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_original_sha256_not_null',
                                                           'n', 'NOT NULL original_sha256', True,
                                                           True, False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_pkey', 'p',
                                                           'PRIMARY KEY (tenant_id, '
                                                           'application_project_id, '
                                                           'publication_id, head_revision)',
                                                           True, True, True, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_policy_bytes_check',
                                                           'c',
                                                           'CHECK (((octet_length(policy_bytes) >= '
                                                           '1) AND (octet_length(policy_bytes) <= '
                                                           '16384)))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_policy_bytes_not_null',
                                                           'n', 'NOT NULL policy_bytes', True, True,
                                                           False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_policy_id_check',
                                                           'c',
                                                           'CHECK ((policy_id = '
                                                           "'mandatory-duty-assignment-v1'::text))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_policy_id_not_null',
                                                           'n', 'NOT NULL policy_id', True, True,
                                                           False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_policy_sha256_not_null',
                                                           'n', 'NOT NULL policy_sha256', True,
                                                           True, False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_publication_id_check',
                                                           'c',
                                                           'CHECK (((length(publication_id) >= 1) '
                                                           'AND (length(publication_id) <= 512)))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_publication_id_not_null',
                                                           'n', 'NOT NULL publication_id', True,
                                                           True, False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_publication_revision_check',
                                                           'c',
                                                           'CHECK ((publication_revision = 1))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_publication_revision_not_null',
                                                           'n', 'NOT NULL publication_revision',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_publisher_principal_id_check',
                                                           'c',
                                                           'CHECK '
                                                           '(((length(publisher_principal_id) >= '
                                                           '1) AND (length(publisher_principal_id) '
                                                           '<= 512)))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_publisher_principal_id_not_null',
                                                           'n', 'NOT NULL publisher_principal_id',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_record_check',
                                                           'c',
                                                           'CHECK ((((record ->> '
                                                           "'schema_version'::text) = '1'::text) "
                                                           'AND (jsonb_typeof((record -> '
                                                           "'schema_version'::text)) = "
                                                           "'number'::text)))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_record_check1',
                                                           'c',
                                                           'CHECK ((((record ->> '
                                                           "'policy_raw_sha256'::text) ~ "
                                                           "'^[a-f0-9]{64}$'::text) AND ((record "
                                                           "->> 'catalog_raw_sha256'::text) ~ "
                                                           "'^[a-f0-9]{64}$'::text) AND ((record "
                                                           "->> 'catalog_canonical_sha256'::text) "
                                                           "~ '^[a-f0-9]{64}$'::text)))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_record_check2',
                                                           'c',
                                                           'CHECK ((((record -> '
                                                           "'session_original'::text) ->> "
                                                           "'recovery_generation'::text) = (record "
                                                           "->> 'recovery_generation'::text)))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_record_not_null',
                                                           'n', 'NOT NULL record', True, True,
                                                           False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_recorded_at_not_null',
                                                           'n', 'NOT NULL recorded_at', True, True,
                                                           False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_session_hash_check',
                                                           'c',
                                                           'CHECK ((session_hash ~ '
                                                           "'^[a-f0-9]{64}$'::text))",
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_session_hash_not_null',
                                                           'n', 'NOT NULL session_hash', True, True,
                                                           False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_state_not_null',
                                                           'n', 'NOT NULL state', True, True, False,
                                                           False, False, True, 0, True, False],
                                                          ['duty_policy_originals_tenant_id_application_project_id_fkey',
                                                           'f',
                                                           'FOREIGN KEY (tenant_id, '
                                                           'application_project_id) REFERENCES '
                                                           'aep.access_projects(tenant_id, '
                                                           'application_project_id)',
                                                           True, True, True, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_tenant_id_application_project_id_pol_key1',
                                                           'u',
                                                           'UNIQUE (tenant_id, '
                                                           'application_project_id, policy_id, '
                                                           'publication_id, head_revision, state)',
                                                           True, True, True, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_tenant_id_application_project_id_poli_key',
                                                           'u',
                                                           'UNIQUE (tenant_id, '
                                                           'application_project_id, policy_id, '
                                                           'head_revision)',
                                                           True, True, True, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_tenant_id_application_project_id_pub_fkey',
                                                           'f',
                                                           'FOREIGN KEY (tenant_id, '
                                                           'application_project_id, '
                                                           'publication_id, publication_revision) '
                                                           'REFERENCES '
                                                           'aep.duty_policy_originals(tenant_id, '
                                                           'application_project_id, '
                                                           'publication_id, head_revision)',
                                                           True, True, True, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_tenant_id_check',
                                                           'c',
                                                           'CHECK (((length(tenant_id) >= 1) AND '
                                                           '(length(tenant_id) <= 512)))',
                                                           True, True, False, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_tenant_id_not_null',
                                                           'n', 'NOT NULL tenant_id', True, True,
                                                           False, False, False, True, 0, True,
                                                           False],
                                                          ['duty_policy_originals_tenant_id_publisher_principal_id_fkey',
                                                           'f',
                                                           'FOREIGN KEY (tenant_id, '
                                                           'publisher_principal_id) REFERENCES '
                                                           'aep.principals(tenant_id, '
                                                           'principal_id)',
                                                           True, True, True, False, False, True, 0,
                                                           True, False],
                                                          ['duty_policy_originals_tenant_id_session_hash_fkey',
                                                           'f',
                                                           'FOREIGN KEY (tenant_id, session_hash) '
                                                           'REFERENCES aep.sessions(tenant_id, '
                                                           'session_hash)',
                                                           True, True, True, False, False, True, 0,
                                                           True, False]],
                                          'grants': [['$owner', 'DELETE', False],
                                                     ['$owner', 'INSERT', False],
                                                     ['$owner', 'MAINTAIN', False],
                                                     ['$owner', 'REFERENCES', False],
                                                     ['$owner', 'SELECT', False],
                                                     ['$owner', 'TRIGGER', False],
                                                     ['$owner', 'TRUNCATE', False],
                                                     ['$owner', 'UPDATE', False],
                                                     ['$runtime', 'INSERT', False],
                                                     ['$runtime', 'SELECT', False]],
                                          'indexes': [['CREATE UNIQUE INDEX '
                                                       'duty_policy_originals_pkey ON '
                                                       'aep.duty_policy_originals USING btree '
                                                       '(tenant_id, application_project_id, '
                                                       'publication_id, head_revision)',
                                                       True, True, False, True, True, True, True],
                                                      ['CREATE UNIQUE INDEX '
                                                       'duty_policy_originals_tenant_id_application_project_id_poli_key '
                                                       'ON aep.duty_policy_originals USING btree '
                                                       '(tenant_id, application_project_id, '
                                                       'policy_id, head_revision)',
                                                       True, False, False, True, True, True, True],
                                                      ['CREATE UNIQUE INDEX '
                                                       'duty_policy_originals_tenant_id_application_project_id_pol_key1 '
                                                       'ON aep.duty_policy_originals USING btree '
                                                       '(tenant_id, application_project_id, '
                                                       'policy_id, publication_id, head_revision, '
                                                       'state)',
                                                       True, False, False, True, True, True,
                                                       True]],
                                          'policies': [['scoped', '*', True, [0],
                                                        '((tenant_id = '
                                                        "NULLIF(current_setting('aep.tenant_id'::text, "
                                                        "true), ''::text)) AND "
                                                        '(application_project_id = '
                                                        "NULLIF(current_setting('aep.project_id'::text, "
                                                        "true), ''::text)))",
                                                        '((tenant_id = '
                                                        "NULLIF(current_setting('aep.tenant_id'::text, "
                                                        "true), ''::text)) AND "
                                                        '(application_project_id = '
                                                        "NULLIF(current_setting('aep.project_id'::text, "
                                                        "true), ''::text)))"]]}},
 'triggers': [['duty_policy_heads', 'duty_policy_head_final_original', 21, True, True, 'O', 'aep',
               'duty_policy_final_head_guard', '', 0, '', True, '', None, None, True, 't', True,
               True],
              ['duty_policy_heads', 'duty_policy_head_monotonic', 31, False, False, 'O', 'aep',
               'duty_policy_head_guard', '', 0, '', True, '', None, None, True, '', False, False],
              ['duty_policy_originals', 'duty_policy_original_final_head', 5, True, True, 'O',
               'aep', 'duty_policy_final_head_guard', '', 0, '', True, '', None, None, True, 't',
               True, True],
              ['duty_policy_originals', 'duty_policy_original_immutable', 31, False, False, 'O',
               'aep', 'duty_policy_original_guard', '', 0, '', True, '', None, None, True, '',
               False, False]]}
# fmt: on


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _catalog(connection, runtime):
    """Observe only metadata; never execute DDL, infer grants or repair a catalog."""
    names = ["aep." + name for name in TABLES]
    result = {
        "relations": connection.execute(
            "SELECT c.relname,c.relkind,c.relrowsecurity,c.relforcerowsecurity,"
            "c.relowner=current_user::regrole,c.relpersistence,c.relispartition "
            "FROM pg_class c WHERE c.relnamespace='aep'::regnamespace "
            "AND left(c.relname,12)='duty_policy_' AND c.relkind IN ('r','p','v','m','f') ORDER BY 1"
        ).fetchall(),
    }
    tables = {}
    for name in names:
        table = {
            "columns": connection.execute(
                "SELECT a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,"
                "a.attidentity,a.attgenerated,a.attisdropped,pg_get_expr(d.adbin,d.adrelid),"
                "a.attcollation=CASE WHEN a.atttypid='text'::regtype THEN 'default'::regcollation ELSE 0 END "
                "FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
                "WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 ORDER BY a.attnum",
                (name,),
            ).fetchall(),
            "constraints": [],
            "policies": connection.execute(
                "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid),"
                "pg_get_expr(polwithcheck,polrelid) FROM pg_policy "
                "WHERE polrelid=to_regclass(%s) ORDER BY 1",
                (name,),
            ).fetchall(),
            "grants": connection.execute(
                "SELECT CASE WHEN x.grantee=c.relowner THEN '$owner' "
                "WHEN x.grantee=%s::regrole THEN '$runtime' ELSE pg_get_userbyid(x.grantee) END,"
                "x.privilege_type,x.is_grantable FROM pg_class c CROSS JOIN LATERAL "
                "aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) x "
                "WHERE c.oid=to_regclass(%s) ORDER BY 1,2",
                (runtime, name),
            ).fetchall(),
            "column_grants": connection.execute(
                "SELECT a.attname,CASE WHEN x.grantee=c.relowner THEN '$owner' "
                "WHEN x.grantee=%s::regrole THEN '$runtime' ELSE pg_get_userbyid(x.grantee) END,"
                "x.privilege_type,x.is_grantable FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid "
                "CROSS JOIN LATERAL aclexplode(a.attacl) x WHERE c.oid=to_regclass(%s) ORDER BY 1,2,3",
                (runtime, name),
            ).fetchall(),
            "indexes": connection.execute(
                "SELECT pg_get_indexdef(i.indexrelid),i.indisunique,i.indisprimary,i.indisexclusion,"
                "i.indimmediate,i.indisvalid,i.indisready,i.indislive "
                "FROM pg_index i WHERE i.indrelid=to_regclass(%s) ORDER BY 1",
                (name,),
            ).fetchall(),
        }
        constraints = connection.execute(
            "SELECT conname,contype,pg_get_constraintdef(oid),convalidated,conenforced,"
            "connoinherit,condeferrable,condeferred,conislocal,coninhcount,conparentid=0,conperiod "
            "FROM pg_constraint WHERE conrelid=to_regclass(%s) ORDER BY conname",
            (name,),
        ).fetchall()
        for row in constraints:
            if row[0] == "duty_policy_original_canonical":
                row = (*row[:2], "sha256:" + _digest(row[2]), *row[3:])
            table["constraints"].append(row)
        tables[name] = table
    result["tables"] = tables
    result["triggers"] = connection.execute(
        "SELECT c.relname,t.tgname,t.tgtype,t.tgdeferrable,t.tginitdeferred,t.tgenabled,"
        "n.nspname,p.proname,oidvectortypes(p.proargtypes),t.tgnargs,encode(t.tgargs,'hex'),"
        "t.tgqual IS NULL,t.tgattr::text,t.tgoldtable,t.tgnewtable,t.tgparentid=0,"
        "coalesce(k.contype::text,''),coalesce(k.condeferrable,false),coalesce(k.condeferred,false) "
        "FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid "
        "JOIN pg_namespace n ON n.oid=p.pronamespace LEFT JOIN pg_constraint k ON k.oid=t.tgconstraint "
        "WHERE t.tgrelid=ANY(%s::regclass[]) AND NOT t.tgisinternal ORDER BY 1,2",
        (names,),
    ).fetchall()
    result["foreign_triggers"] = connection.execute(
        "SELECT c.conname,r.relname,t.tgtype,t.tgdeferrable,t.tginitdeferred,t.tgenabled,"
        "n.nspname,p.proname,oidvectortypes(p.proargtypes),t.tgnargs,encode(t.tgargs,'hex'),"
        "t.tgqual IS NULL,t.tgattr::text,t.tgoldtable,t.tgnewtable,t.tgparentid=0,t.tgisinternal "
        "FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid "
        "JOIN pg_class r ON r.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid "
        "JOIN pg_namespace n ON n.oid=p.pronamespace WHERE c.contype='f' "
        "AND c.conrelid=ANY(%s::regclass[]) ORDER BY 1,2,3,8",
        (names,),
    ).fetchall()
    functions = connection.execute(
        "SELECT p.proname,oidvectortypes(p.proargtypes),p.prosrc,p.prosecdef,p.proconfig,l.lanname,"
        "p.proowner=current_user::regrole,p.prorettype::regtype::text,p.provolatile,p.prokind,"
        "p.proleakproof,p.proisstrict,p.proretset,p.proparallel,p.prosupport=0,p.provariadic=0,"
        "p.pronargdefaults,p.proargnames,p.proargmodes,p.probin,p.prosqlbody IS NULL "
        "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang "
        "WHERE p.pronamespace='aep'::regnamespace AND left(p.proname,12)='duty_policy_' "
        "ORDER BY 1,2"
    ).fetchall()
    result["functions"] = [(*row[:2], _digest(row[2]), *row[3:]) for row in functions]
    result["function_grants"] = connection.execute(
        "SELECT p.proname,oidvectortypes(p.proargtypes),CASE WHEN x.grantee=p.proowner THEN '$owner' "
        "WHEN x.grantee=%s::regrole THEN '$runtime' ELSE pg_get_userbyid(x.grantee) END,"
        "x.privilege_type,x.is_grantable FROM pg_proc p CROSS JOIN LATERAL "
        "aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x "
        "WHERE p.pronamespace='aep'::regnamespace AND left(p.proname,12)='duty_policy_' ORDER BY 1,2,3,4",
        (runtime,),
    ).fetchall()
    return result


def verify_schema(connection, runtime):
    """Require the exact current catalog under the schema owner, without mutation."""
    if type(runtime) is not str or re.fullmatch(r"[a-z][a-z0-9_]{0,62}", runtime) is None:
        raise ValueError("duty_policy_schema")
    if canonical_json(_catalog(connection, runtime)) != canonical_json(EXPECTED_CATALOG):
        raise ValueError("duty_policy_schema")
