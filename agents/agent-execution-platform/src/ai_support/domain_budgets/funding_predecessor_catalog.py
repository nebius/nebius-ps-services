"""Fixed ordinary M73 plus publication/gate/custody comparison; no authority.

The complete additive tuples were frozen before candidate qualification from
independent accepted owner references. They are never learned from the observed
catalog. Existing amount and Archive owners reverse their own fixed changes.
"""

import copy
import hashlib
import json
from collections import Counter

from ai_support.cloud_workspaces.archive_lifecycle_schema import (
    predecessor_projection as archive_projection,
)
from ai_support.contracts import canonical_json
from ai_support.db.current_source_registration_schema import ORDINARY_CATALOG_SHA256
from ai_support.domain_budgets.model_call_schema import COLUMNS as AMOUNT_COLUMNS
from ai_support.domain_budgets.model_call_schema import CONSTRAINTS as AMOUNT_CONSTRAINTS
from ai_support.domain_budgets.model_call_schema import (
    predecessor_projection as amount_projection,
)

# Exact immutable reference tuples, including generated types and FK triggers.

_CUSTODY = json.loads(r"""{
  "rows": {
    "function_grants": [
      ["domain_current_ack","bytea","$owner","EXECUTE",false],
      ["domain_current_authority","jsonb","$owner","EXECUTE",false],
      ["domain_current_binding_bytes","jsonb","$owner","EXECUTE",false],
      ["domain_current_command","jsonb","$owner","EXECUTE",false],
      ["domain_current_consistency","","$owner","EXECUTE",false],
      ["domain_current_denial_bytes","jsonb","$owner","EXECUTE",false],
      ["domain_current_guard","","$owner","EXECUTE",false],
      ["domain_current_original","jsonb","$owner","EXECUTE",false],
      ["domain_current_reservation","jsonb","$owner","EXECUTE",false],
      ["domain_current_seal_bytes","jsonb","$owner","EXECUTE",false]
    ],
    "functions": [
      ["domain_current_ack","bytea","a7dee25b9fa87d2bf50bf62583f586c7200e78274e17e236076c016f5cb5167a",false,["search_path=pg_catalog"],"plpgsql",true,"bytea","v","f",false,false,false,"u",true,true,0,["raw"],null,null,true],
      ["domain_current_authority","jsonb","307c82adf7175bdf4f0ae4b389361807a88dc76f2ac2dcb348ddcc7a8a6bd65b",false,["search_path=pg_catalog"],"plpgsql",true,"bytea","v","f",false,false,false,"u",true,true,0,["v"],null,null,true],
      ["domain_current_binding_bytes","jsonb","29ea9007c80580aa8ec9c4fff8d5fb8a149e9e282fb73d2a607670278c991436",false,["search_path=pg_catalog"],"plpgsql",true,"bytea","v","f",false,false,false,"u",true,true,0,["v"],null,null,true],
      ["domain_current_command","jsonb","45610180a50029683a93a63a1019502b7107d2b738ee63f7b86dc5a552cc557d",false,["search_path=pg_catalog"],"plpgsql",true,"bytea","v","f",false,false,false,"u",true,true,0,["v"],null,null,true],
      ["domain_current_consistency","","abc174f569d04cb519a3661a2327574ff9f5e732c68b49ad33d8244648bc64b0",false,["search_path=pg_catalog"],"plpgsql",true,"trigger","v","f",false,false,false,"u",true,true,0,null,null,null,true],
      ["domain_current_denial_bytes","jsonb","dcfd3d178db4e3adc28fd6c1f276b3c7ead14d360099d545037b0c98a76786b1",false,["search_path=pg_catalog"],"plpgsql",true,"bytea","v","f",false,false,false,"u",true,true,0,["v"],null,null,true],
      ["domain_current_guard","","0726420bbd320000726da1a5c3e3e958ee6a2f867792376029e24f81df0264e7",false,["search_path=pg_catalog"],"plpgsql",true,"trigger","v","f",false,false,false,"u",true,true,0,null,null,null,true],
      ["domain_current_original","jsonb","45b820352a1f01c44cf8c9b48124d0b8ffeb7aa74fd63aacd8cb3bf60ab88f9d",false,["search_path=pg_catalog"],"plpgsql",true,"bytea","v","f",false,false,false,"u",true,true,0,["v"],null,null,true],
      ["domain_current_reservation","jsonb","3edcbe86d0ef2dacae5c9bead5690697b48b0ee7cf347e66ebd9cb19ac44046c",false,["search_path=pg_catalog"],"plpgsql",true,"bytea","v","f",false,false,false,"u",true,true,0,["v"],null,null,true],
      ["domain_current_seal_bytes","jsonb","2f6cbcc3afb31526febb465491de11f2b386ff38d8b3e8cb1c785769031b2fcb",false,["search_path=pg_catalog"],"plpgsql",true,"bytea","v","f",false,false,false,"u",true,true,0,["v"],null,null,true]
    ],
    "relations": [
      ["domain_current_binding","r",true,true,true,"p",false,null,true,true],
      ["domain_current_denial","r",true,true,true,"p",false,null,true,true]
    ],
    "triggers": [
      ["domain_current_binding","current_custody",31,false,false,"O","aep","domain_current_guard","",0,"",true,"",null,null,true,"",false,false],
      ["domain_current_binding","current_custody_truncate",34,false,false,"O","aep","domain_current_guard","",0,"",true,"",null,null,true,"",false,false],
      ["domain_current_denial","current_custody",31,false,false,"O","aep","domain_current_guard","",0,"",true,"",null,null,true,"",false,false],
      ["domain_current_denial","current_custody_truncate",34,false,false,"O","aep","domain_current_guard","",0,"",true,"",null,null,true,"",false,false],
      ["domain_enrollment_head","current_custody",23,false,false,"O","aep","domain_current_guard","",0,"",true,"",null,null,true,"",false,false],
      ["domain_enrollment_head","current_custody_complete",21,true,true,"O","aep","domain_current_consistency","",0,"",true,"",null,null,true,"t",true,true],
      ["domain_enrollment_operations","current_custody",23,false,false,"O","aep","domain_current_guard","",0,"",true,"",null,null,true,"",false,false],
      ["domain_enrollment_operations","current_custody_complete",21,true,true,"O","aep","domain_current_consistency","",0,"",true,"",null,null,true,"t",true,true],
      ["domain_enrollment_tail","current_custody",23,false,false,"O","aep","domain_current_guard","",0,"",true,"",null,null,true,"",false,false],
      ["domain_enrollment_tail","current_custody_complete",21,true,true,"O","aep","domain_current_consistency","",0,"",true,"",null,null,true,"t",true,true]
    ],
    "types": [
      ["_domain_current_binding","b","A",true,false,"-",-1,null,"aep.domain_current_binding","array_in","array_out"],
      ["_domain_current_denial","b","A",true,false,"-",-1,null,"aep.domain_current_denial","array_in","array_out"],
      ["domain_current_binding","c","C",true,false,"-",-1,null,"-","record_in","record_out"],
      ["domain_current_denial","c","C",true,false,"-",-1,null,"-","record_in","record_out"]
    ]
  },
  "table_rows": {
    "aep.domain_enrollment_head": {
      "constraints": [
        ["current_custody_complete","t","TRIGGER DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false]
      ]
    },
    "aep.domain_enrollment_operations": {
      "constraints": [
        ["current_custody_complete","t","TRIGGER DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false]
      ]
    },
    "aep.domain_enrollment_tail": {
      "constraints": [
        ["current_custody_complete","t","TRIGGER DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false]
      ]
    }
  },
  "tables": {
    "aep.domain_current_binding": {
      "column_grants": [],
      "columns": [
        ["singleton","boolean",true,"","",false,null,true],
        ["original","bytea",true,"","",false,null,true],
        ["original_sha256","text",true,"","",false,null,true],
        ["seal","bytea",false,"","",false,null,true],
        ["seal_sha256","text",false,"","",false,null,true]
      ],
      "constraints": [
        ["domain_current_binding_check","c","CHECK ((original_sha256 = encode(sha256(original), 'hex'::text)))",true,true,false,false,false,true,0,true,false],
        ["domain_current_binding_check1","c","CHECK ((seal_sha256 = encode(sha256(seal), 'hex'::text)))",true,true,false,false,false,true,0,true,false],
        ["domain_current_binding_check2","c","CHECK (((seal IS NULL) = (seal_sha256 IS NULL)))",true,true,false,false,false,true,0,true,false],
        ["domain_current_binding_check3","c","CHECK ((((octet_length(original) + COALESCE(octet_length(seal), 0)) + 129) <= 65536))",true,true,false,false,false,true,0,true,false],
        ["domain_current_binding_original_check","c","CHECK (((octet_length(original) >= 1) AND (octet_length(original) <= 32768)))",true,true,false,false,false,true,0,true,false],
        ["domain_current_binding_original_not_null","n","NOT NULL original",true,true,false,false,false,true,0,true,false],
        ["domain_current_binding_original_sha256_not_null","n","NOT NULL original_sha256",true,true,false,false,false,true,0,true,false],
        ["domain_current_binding_pkey","p","PRIMARY KEY (singleton)",true,true,true,false,false,true,0,true,false],
        ["domain_current_binding_seal_check","c","CHECK (((octet_length(seal) >= 1) AND (octet_length(seal) <= 32768)))",true,true,false,false,false,true,0,true,false],
        ["domain_current_binding_singleton_check","c","CHECK (singleton)",true,true,false,false,false,true,0,true,false],
        ["domain_current_binding_singleton_not_null","n","NOT NULL singleton",true,true,false,false,false,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX domain_current_binding_pkey ON aep.domain_current_binding USING btree (singleton)",true,true,false,true,true,true,true,true]
      ],
      "policies": [
        ["original_owner","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    },
    "aep.domain_current_denial": {
      "column_grants": [],
      "columns": [
        ["singleton","boolean",true,"","",false,null,true],
        ["record","bytea",true,"","",false,null,true],
        ["record_sha256","text",true,"","",false,null,true]
      ],
      "constraints": [
        ["domain_current_denial_check","c","CHECK ((record_sha256 = encode(sha256(record), 'hex'::text)))",true,true,false,false,false,true,0,true,false],
        ["domain_current_denial_pkey","p","PRIMARY KEY (singleton)",true,true,true,false,false,true,0,true,false],
        ["domain_current_denial_record_check","c","CHECK (((octet_length(record) >= 1) AND (octet_length(record) <= 32768)))",true,true,false,false,false,true,0,true,false],
        ["domain_current_denial_record_not_null","n","NOT NULL record",true,true,false,false,false,true,0,true,false],
        ["domain_current_denial_record_sha256_not_null","n","NOT NULL record_sha256",true,true,false,false,false,true,0,true,false],
        ["domain_current_denial_singleton_check","c","CHECK (singleton)",true,true,false,false,false,true,0,true,false],
        ["domain_current_denial_singleton_not_null","n","NOT NULL singleton",true,true,false,false,false,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX domain_current_denial_pkey ON aep.domain_current_denial USING btree (singleton)",true,true,false,true,true,true,true,true]
      ],
      "policies": [
        ["original_owner","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    }
  }
}""")

_GATE = json.loads(r"""{
  "rows": {
    "foreign_triggers": [
      ["allocation_current_heads_authority_fk","allocation_current_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["allocation_current_heads_authority_fk","allocation_current_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["allocation_current_heads_authority_fk","allocation_current_heads",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["allocation_current_heads_authority_fk","allocation_current_heads",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true],
      ["allocation_current_records_authority_fk","allocation_current_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["allocation_current_records_authority_fk","allocation_current_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["allocation_current_records_authority_fk","allocation_current_records",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["allocation_current_records_authority_fk","allocation_current_records",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true]
    ],
    "function_grants": [
      ["current_custody_consistency","","$owner","EXECUTE",false],
      ["current_custody_guard","","$owner","EXECUTE",false],
      ["current_custody_record","bytea, text, integer","$owner","EXECUTE",false],
      ["current_custody_text","text, integer","$owner","EXECUTE",false]
    ],
    "functions": [
      ["current_custody_consistency","","aa827268b361c430b8dc4cae392357a240aa7f97471814a5153cb2cc861d4161",false,["search_path=pg_catalog"],"plpgsql",true,"trigger","v","f",false,false,false,"u",true,true,0,null,null,null,true],
      ["current_custody_guard","","4eb87a8c5d3f032a323ae63c912c70d537796ec8206f8abc6978cd309859440b",false,["search_path=pg_catalog"],"plpgsql",true,"trigger","v","f",false,false,false,"u",true,true,0,null,null,null,true],
      ["current_custody_record","bytea, text, integer","59fb367db2a8ec8801f45444e340ff329313a0f48d29a8787ab8909353309066",false,["search_path=pg_catalog"],"sql",true,"boolean","i","f",false,false,false,"u",true,true,0,["value","hash_","maximum"],null,null,true],
      ["current_custody_text","text, integer","b2f90dcff9c5304d84bcf01bd01594730ec4d40368b5be6cdf7f1b668b98b6a7",false,["search_path=pg_catalog"],"sql",true,"boolean","i","f",false,false,false,"u",true,true,0,["value","maximum"],null,null,true]
    ],
    "incoming_foreign_constraints": [
      ["aep.allocation_current_heads","aep.allocation_current_authorities","allocation_current_heads_authority_fk","aep","FOREIGN KEY (deployment_id, authority_sha256) REFERENCES aep.allocation_current_authorities(deployment_id, purpose_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.allocation_current_authorities_purpose_key"],
      ["aep.allocation_current_records","aep.allocation_current_authorities","allocation_current_records_authority_fk","aep","FOREIGN KEY (deployment_id) REFERENCES aep.allocation_current_authorities(deployment_id) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.allocation_current_authorities_pk"]
    ],
    "incoming_foreign_triggers": [
      ["aep.allocation_current_heads","aep.allocation_current_authorities","allocation_current_heads_authority_fk","aep.allocation_current_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.allocation_current_heads","aep.allocation_current_authorities_purpose_key"],
      ["aep.allocation_current_heads","aep.allocation_current_authorities","allocation_current_heads_authority_fk","aep.allocation_current_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.allocation_current_heads","aep.allocation_current_authorities_purpose_key"],
      ["aep.allocation_current_heads","aep.allocation_current_authorities","allocation_current_heads_authority_fk","aep.allocation_current_heads",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.allocation_current_authorities","aep.allocation_current_authorities_purpose_key"],
      ["aep.allocation_current_heads","aep.allocation_current_authorities","allocation_current_heads_authority_fk","aep.allocation_current_heads",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.allocation_current_authorities","aep.allocation_current_authorities_purpose_key"],
      ["aep.allocation_current_records","aep.allocation_current_authorities","allocation_current_records_authority_fk","aep.allocation_current_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.allocation_current_records","aep.allocation_current_authorities_pk"],
      ["aep.allocation_current_records","aep.allocation_current_authorities","allocation_current_records_authority_fk","aep.allocation_current_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.allocation_current_records","aep.allocation_current_authorities_pk"],
      ["aep.allocation_current_records","aep.allocation_current_authorities","allocation_current_records_authority_fk","aep.allocation_current_records",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.allocation_current_authorities","aep.allocation_current_authorities_pk"],
      ["aep.allocation_current_records","aep.allocation_current_authorities","allocation_current_records_authority_fk","aep.allocation_current_records",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.allocation_current_authorities","aep.allocation_current_authorities_pk"]
    ],
    "relations": [
      ["allocation_current_authorities","r",true,true,true,"p",false,null,true,true],
      ["allocation_current_heads","r",true,true,true,"p",false,null,true,true],
      ["allocation_current_records","r",true,true,true,"p",false,null,true,true]
    ],
    "triggers": [
      ["allocation_current_authorities","custody_consistency",29,true,true,"O","aep","current_custody_consistency","",0,"",true,"",null,null,true,"t",true,true],
      ["allocation_current_authorities","custody_guard",31,false,false,"O","aep","current_custody_guard","",0,"",true,"",null,null,true,"",false,false],
      ["allocation_current_authorities","custody_truncate",34,false,false,"O","aep","current_custody_guard","",0,"",true,"",null,null,true,"",false,false],
      ["allocation_current_heads","custody_consistency",29,true,true,"O","aep","current_custody_consistency","",0,"",true,"",null,null,true,"t",true,true],
      ["allocation_current_heads","custody_guard",31,false,false,"O","aep","current_custody_guard","",0,"",true,"",null,null,true,"",false,false],
      ["allocation_current_heads","custody_truncate",34,false,false,"O","aep","current_custody_guard","",0,"",true,"",null,null,true,"",false,false],
      ["allocation_current_records","custody_consistency",29,true,true,"O","aep","current_custody_consistency","",0,"",true,"",null,null,true,"t",true,true],
      ["allocation_current_records","custody_guard",31,false,false,"O","aep","current_custody_guard","",0,"",true,"",null,null,true,"",false,false],
      ["allocation_current_records","custody_truncate",34,false,false,"O","aep","current_custody_guard","",0,"",true,"",null,null,true,"",false,false]
    ],
    "types": [
      ["_allocation_current_authorities","b","A",true,false,"-",-1,null,"aep.allocation_current_authorities","array_in","array_out"],
      ["_allocation_current_heads","b","A",true,false,"-",-1,null,"aep.allocation_current_heads","array_in","array_out"],
      ["_allocation_current_records","b","A",true,false,"-",-1,null,"aep.allocation_current_records","array_in","array_out"],
      ["allocation_current_authorities","c","C",true,false,"-",-1,null,"-","record_in","record_out"],
      ["allocation_current_heads","c","C",true,false,"-",-1,null,"-","record_in","record_out"],
      ["allocation_current_records","c","C",true,false,"-",-1,null,"-","record_in","record_out"]
    ]
  },
  "table_rows": {

  },
  "tables": {
    "aep.allocation_current_authorities": {
      "column_grants": [],
      "columns": [
        ["deployment_id","text",true,"","",false,null,true],
        ["purpose","bytea",true,"","",false,null,true],
        ["purpose_sha256","text",true,"","",false,null,true]
      ],
      "constraints": [
        ["allocation_current_authorities_deployment_id_not_null","n","NOT NULL deployment_id",true,true,false,false,false,true,0,true,false],
        ["allocation_current_authorities_deployment_id_text","c","CHECK (aep.current_custody_text(deployment_id, 512))",true,true,false,false,false,true,0,true,false],
        ["allocation_current_authorities_pk","p","PRIMARY KEY (deployment_id)",true,true,true,false,false,true,0,true,false],
        ["allocation_current_authorities_purpose_key","u","UNIQUE (deployment_id, purpose_sha256)",true,true,true,false,false,true,0,true,false],
        ["allocation_current_authorities_purpose_not_null","n","NOT NULL purpose",true,true,false,false,false,true,0,true,false],
        ["allocation_current_authorities_purpose_payload","c","CHECK (aep.current_custody_record(purpose, purpose_sha256, 32768))",true,true,false,false,false,true,0,true,false],
        ["allocation_current_authorities_purpose_sha256_not_null","n","NOT NULL purpose_sha256",true,true,false,false,false,true,0,true,false],
        ["allocation_current_authorities_purpose_sha256_text","c","CHECK (aep.current_custody_text(purpose_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["custody_consistency","t","TRIGGER DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX allocation_current_authorities_pk ON aep.allocation_current_authorities USING btree (deployment_id)",true,true,false,true,true,true,true,true],
        ["CREATE UNIQUE INDEX allocation_current_authorities_purpose_key ON aep.allocation_current_authorities USING btree (deployment_id, purpose_sha256)",true,false,false,true,true,true,true,true]
      ],
      "policies": [
        ["custody_owner","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    },
    "aep.allocation_current_heads": {
      "column_grants": [],
      "columns": [
        ["deployment_id","text",true,"","",false,null,true],
        ["authority_sha256","text",true,"","",false,null,true],
        ["state","text",true,"","",false,null,true],
        ["revision","bigint",true,"","",false,null,true],
        ["record","bytea",true,"","",false,null,true],
        ["record_sha256","text",true,"","",false,null,true]
      ],
      "constraints": [
        ["allocation_current_heads_authority_fk","f","FOREIGN KEY (deployment_id, authority_sha256) REFERENCES aep.allocation_current_authorities(deployment_id, purpose_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["allocation_current_heads_authority_sha256_not_null","n","NOT NULL authority_sha256",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_authority_sha256_text","c","CHECK (aep.current_custody_text(authority_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_deployment_id_not_null","n","NOT NULL deployment_id",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_deployment_id_text","c","CHECK (aep.current_custody_text(deployment_id, 512))",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_pk","p","PRIMARY KEY (deployment_id)",true,true,true,false,false,true,0,true,false],
        ["allocation_current_heads_record_not_null","n","NOT NULL record",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_record_payload","c","CHECK (aep.current_custody_record(record, record_sha256, 32768))",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_record_sha256_not_null","n","NOT NULL record_sha256",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_record_sha256_text","c","CHECK (aep.current_custody_text(record_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_revision_not_null","n","NOT NULL revision",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_state_not_null","n","NOT NULL state",true,true,false,false,false,true,0,true,false],
        ["allocation_current_heads_state_text","c","CHECK (aep.current_custody_text(state, 512))",true,true,false,false,false,true,0,true,false],
        ["custody_consistency","t","TRIGGER DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX allocation_current_heads_pk ON aep.allocation_current_heads USING btree (deployment_id)",true,true,false,true,true,true,true,true]
      ],
      "policies": [
        ["custody_owner","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    },
    "aep.allocation_current_records": {
      "column_grants": [],
      "columns": [
        ["deployment_id","text",true,"","",false,null,true],
        ["slot","text",true,"","",false,null,true],
        ["record","bytea",true,"","",false,null,true],
        ["record_sha256","text",true,"","",false,null,true]
      ],
      "constraints": [
        ["allocation_current_records_authority_fk","f","FOREIGN KEY (deployment_id) REFERENCES aep.allocation_current_authorities(deployment_id) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["allocation_current_records_deployment_id_not_null","n","NOT NULL deployment_id",true,true,false,false,false,true,0,true,false],
        ["allocation_current_records_deployment_id_text","c","CHECK (aep.current_custody_text(deployment_id, 512))",true,true,false,false,false,true,0,true,false],
        ["allocation_current_records_pk","p","PRIMARY KEY (deployment_id, slot)",true,true,true,false,false,true,0,true,false],
        ["allocation_current_records_record_not_null","n","NOT NULL record",true,true,false,false,false,true,0,true,false],
        ["allocation_current_records_record_payload","c","CHECK (aep.current_custody_record(record, record_sha256, 32768))",true,true,false,false,false,true,0,true,false],
        ["allocation_current_records_record_sha256_not_null","n","NOT NULL record_sha256",true,true,false,false,false,true,0,true,false],
        ["allocation_current_records_record_sha256_text","c","CHECK (aep.current_custody_text(record_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["allocation_current_records_slot_not_null","n","NOT NULL slot",true,true,false,false,false,true,0,true,false],
        ["allocation_current_records_slot_text","c","CHECK (aep.current_custody_text(slot, 512))",true,true,false,false,false,true,0,true,false],
        ["custody_consistency","t","TRIGGER DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX allocation_current_records_pk ON aep.allocation_current_records USING btree (deployment_id, slot)",true,true,false,true,true,true,true,true]
      ],
      "policies": [
        ["custody_owner","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    }
  }
}""")

_PUBLICATION = json.loads(r"""{
  "rows": {
    "foreign_triggers": [
      ["budget_allocation_authorities_operation_fk","budget_allocation_authorities",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["budget_allocation_authorities_operation_fk","budget_allocation_authorities",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_authorities_operation_fk","budget_allocation_operations",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["budget_allocation_authorities_operation_fk","budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_authority_fk","budget_allocation_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_authority_fk","budget_allocation_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_authority_fk","budget_allocation_heads",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_authority_fk","budget_allocation_heads",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_publication_fk","budget_allocation_heads",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_publication_fk","budget_allocation_heads",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_publication_fk","budget_allocation_publications",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_publication_fk","budget_allocation_publications",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_terminal_fk","budget_allocation_heads",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_terminal_fk","budget_allocation_heads",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_terminal_fk","budget_allocation_operations",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["budget_allocation_heads_terminal_fk","budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_operations_authority_fk","budget_allocation_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["budget_allocation_operations_authority_fk","budget_allocation_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_operations_authority_fk","budget_allocation_operations",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["budget_allocation_operations_authority_fk","budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_publications_authority_fk","budget_allocation_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["budget_allocation_publications_authority_fk","budget_allocation_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_publications_authority_fk","budget_allocation_publications",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["budget_allocation_publications_authority_fk","budget_allocation_publications",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_publications_operation_fk","budget_allocation_operations",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["budget_allocation_publications_operation_fk","budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_publications_operation_fk","budget_allocation_publications",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["budget_allocation_publications_operation_fk","budget_allocation_publications",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_verifications_operation_fk","budget_allocation_operations",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["budget_allocation_verifications_operation_fk","budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_verifications_operation_fk","budget_allocation_verifications",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["budget_allocation_verifications_operation_fk","budget_allocation_verifications",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_verifications_publication_fk","budget_allocation_publications",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true],
      ["budget_allocation_verifications_publication_fk","budget_allocation_publications",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true],
      ["budget_allocation_verifications_publication_fk","budget_allocation_verifications",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true],
      ["budget_allocation_verifications_publication_fk","budget_allocation_verifications",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true]
    ],
    "function_grants": [
      ["allocation_meta_guard","","$owner","EXECUTE",false],
      ["allocation_meta_record","bytea, text, integer","$owner","EXECUTE",false],
      ["allocation_meta_text","text, integer","$owner","EXECUTE",false]
    ],
    "functions": [
      ["allocation_meta_guard","","08945839d638916d0cf3921aa4b0de630b28d3dc65d0580976c081e841d34434",false,["search_path=pg_catalog"],"plpgsql",true,"trigger","v","f",false,false,false,"u",true,true,0,null,null,null,true],
      ["allocation_meta_record","bytea, text, integer","59fb367db2a8ec8801f45444e340ff329313a0f48d29a8787ab8909353309066",false,["search_path=pg_catalog"],"sql",true,"boolean","i","f",false,false,false,"u",true,true,0,["value","hash_","maximum"],null,null,true],
      ["allocation_meta_text","text, integer","b2f90dcff9c5304d84bcf01bd01594730ec4d40368b5be6cdf7f1b668b98b6a7",false,["search_path=pg_catalog"],"sql",true,"boolean","i","f",false,false,false,"u",true,true,0,["value","maximum"],null,null,true]
    ],
    "incoming_foreign_constraints": [
      ["aep.budget_allocation_authorities","aep.budget_allocation_operations","budget_allocation_authorities_operation_fk","aep","FOREIGN KEY (deployment_id, registration_operation_id, registration_request_sha256) REFERENCES aep.budget_allocation_operations(deployment_id, operation_id, request_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_authorities","budget_allocation_heads_authority_fk","aep","FOREIGN KEY (deployment_id, authority_sha256) REFERENCES aep.budget_allocation_authorities(deployment_id, purpose_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_operations","budget_allocation_heads_terminal_fk","aep","FOREIGN KEY (deployment_id, terminal_operation_id) REFERENCES aep.budget_allocation_operations(deployment_id, operation_id) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.budget_allocation_operations_pk"],
      ["aep.budget_allocation_heads","aep.budget_allocation_publications","budget_allocation_heads_publication_fk","aep","FOREIGN KEY (deployment_id, publication_revision, publication_sha256) REFERENCES aep.budget_allocation_publications(deployment_id, revision, record_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.budget_allocation_publications_record_key"],
      ["aep.budget_allocation_operations","aep.budget_allocation_authorities","budget_allocation_operations_authority_fk","aep","FOREIGN KEY (deployment_id) REFERENCES aep.budget_allocation_authorities(deployment_id) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.budget_allocation_authorities_pk"],
      ["aep.budget_allocation_publications","aep.budget_allocation_authorities","budget_allocation_publications_authority_fk","aep","FOREIGN KEY (deployment_id, authority_sha256) REFERENCES aep.budget_allocation_authorities(deployment_id, purpose_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_publications","aep.budget_allocation_operations","budget_allocation_publications_operation_fk","aep","FOREIGN KEY (deployment_id, operation_id, request_sha256) REFERENCES aep.budget_allocation_operations(deployment_id, operation_id, request_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_operations","budget_allocation_verifications_operation_fk","aep","FOREIGN KEY (deployment_id, allocation_operation_id, request_sha256) REFERENCES aep.budget_allocation_operations(deployment_id, operation_id, request_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_publications","budget_allocation_verifications_publication_fk","aep","FOREIGN KEY (deployment_id, publication_revision, publication_sha256) REFERENCES aep.budget_allocation_publications(deployment_id, revision, record_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false,"aep.budget_allocation_publications_record_key"]
    ],
    "incoming_foreign_triggers": [
      ["aep.budget_allocation_authorities","aep.budget_allocation_operations","budget_allocation_authorities_operation_fk","aep.budget_allocation_authorities",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_authorities","aep.budget_allocation_operations","budget_allocation_authorities_operation_fk","aep.budget_allocation_authorities",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_authorities","aep.budget_allocation_operations","budget_allocation_authorities_operation_fk","aep.budget_allocation_operations",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.budget_allocation_authorities","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_authorities","aep.budget_allocation_operations","budget_allocation_authorities_operation_fk","aep.budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_authorities","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_authorities","budget_allocation_heads_authority_fk","aep.budget_allocation_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.budget_allocation_heads","aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_authorities","budget_allocation_heads_authority_fk","aep.budget_allocation_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_heads","aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_authorities","budget_allocation_heads_authority_fk","aep.budget_allocation_heads",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.budget_allocation_authorities","aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_authorities","budget_allocation_heads_authority_fk","aep.budget_allocation_heads",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_authorities","aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_operations","budget_allocation_heads_terminal_fk","aep.budget_allocation_heads",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_operations_pk"],
      ["aep.budget_allocation_heads","aep.budget_allocation_operations","budget_allocation_heads_terminal_fk","aep.budget_allocation_heads",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_operations_pk"],
      ["aep.budget_allocation_heads","aep.budget_allocation_operations","budget_allocation_heads_terminal_fk","aep.budget_allocation_operations",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.budget_allocation_heads","aep.budget_allocation_operations_pk"],
      ["aep.budget_allocation_heads","aep.budget_allocation_operations","budget_allocation_heads_terminal_fk","aep.budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_heads","aep.budget_allocation_operations_pk"],
      ["aep.budget_allocation_heads","aep.budget_allocation_publications","budget_allocation_heads_publication_fk","aep.budget_allocation_heads",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.budget_allocation_publications","aep.budget_allocation_publications_record_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_publications","budget_allocation_heads_publication_fk","aep.budget_allocation_heads",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_publications","aep.budget_allocation_publications_record_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_publications","budget_allocation_heads_publication_fk","aep.budget_allocation_publications",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.budget_allocation_heads","aep.budget_allocation_publications_record_key"],
      ["aep.budget_allocation_heads","aep.budget_allocation_publications","budget_allocation_heads_publication_fk","aep.budget_allocation_publications",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_heads","aep.budget_allocation_publications_record_key"],
      ["aep.budget_allocation_operations","aep.budget_allocation_authorities","budget_allocation_operations_authority_fk","aep.budget_allocation_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_authorities_pk"],
      ["aep.budget_allocation_operations","aep.budget_allocation_authorities","budget_allocation_operations_authority_fk","aep.budget_allocation_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_authorities_pk"],
      ["aep.budget_allocation_operations","aep.budget_allocation_authorities","budget_allocation_operations_authority_fk","aep.budget_allocation_operations",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.budget_allocation_authorities","aep.budget_allocation_authorities_pk"],
      ["aep.budget_allocation_operations","aep.budget_allocation_authorities","budget_allocation_operations_authority_fk","aep.budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_authorities","aep.budget_allocation_authorities_pk"],
      ["aep.budget_allocation_publications","aep.budget_allocation_authorities","budget_allocation_publications_authority_fk","aep.budget_allocation_authorities",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.budget_allocation_publications","aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_publications","aep.budget_allocation_authorities","budget_allocation_publications_authority_fk","aep.budget_allocation_authorities",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_publications","aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_publications","aep.budget_allocation_authorities","budget_allocation_publications_authority_fk","aep.budget_allocation_publications",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.budget_allocation_authorities","aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_publications","aep.budget_allocation_authorities","budget_allocation_publications_authority_fk","aep.budget_allocation_publications",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_authorities","aep.budget_allocation_authorities_purpose_key"],
      ["aep.budget_allocation_publications","aep.budget_allocation_operations","budget_allocation_publications_operation_fk","aep.budget_allocation_operations",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.budget_allocation_publications","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_publications","aep.budget_allocation_operations","budget_allocation_publications_operation_fk","aep.budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_publications","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_publications","aep.budget_allocation_operations","budget_allocation_publications_operation_fk","aep.budget_allocation_publications",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_publications","aep.budget_allocation_operations","budget_allocation_publications_operation_fk","aep.budget_allocation_publications",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_operations","budget_allocation_verifications_operation_fk","aep.budget_allocation_operations",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.budget_allocation_verifications","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_operations","budget_allocation_verifications_operation_fk","aep.budget_allocation_operations",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_verifications","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_operations","budget_allocation_verifications_operation_fk","aep.budget_allocation_verifications",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_operations","budget_allocation_verifications_operation_fk","aep.budget_allocation_verifications",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_operations","aep.budget_allocation_operations_request_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_publications","budget_allocation_verifications_publication_fk","aep.budget_allocation_publications",9,true,true,"O","pg_catalog","RI_FKey_noaction_del","",0,"",true,"",null,null,true,true,"aep.budget_allocation_verifications","aep.budget_allocation_publications_record_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_publications","budget_allocation_verifications_publication_fk","aep.budget_allocation_publications",17,true,true,"O","pg_catalog","RI_FKey_noaction_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_verifications","aep.budget_allocation_publications_record_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_publications","budget_allocation_verifications_publication_fk","aep.budget_allocation_verifications",5,true,true,"O","pg_catalog","RI_FKey_check_ins","",0,"",true,"",null,null,true,true,"aep.budget_allocation_publications","aep.budget_allocation_publications_record_key"],
      ["aep.budget_allocation_verifications","aep.budget_allocation_publications","budget_allocation_verifications_publication_fk","aep.budget_allocation_verifications",17,true,true,"O","pg_catalog","RI_FKey_check_upd","",0,"",true,"",null,null,true,true,"aep.budget_allocation_publications","aep.budget_allocation_publications_record_key"]
    ],
    "relations": [
      ["budget_allocation_authorities","r",true,true,true,"p",false,null,true,true],
      ["budget_allocation_heads","r",true,true,true,"p",false,null,true,true],
      ["budget_allocation_operations","r",true,true,true,"p",false,null,true,true],
      ["budget_allocation_publications","r",true,true,true,"p",false,null,true,true],
      ["budget_allocation_verifications","r",true,true,true,"p",false,null,true,true]
    ],
    "triggers": [
      ["budget_allocation_authorities","allocation_guard",31,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false],
      ["budget_allocation_authorities","allocation_truncate",34,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false],
      ["budget_allocation_heads","allocation_guard",31,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false],
      ["budget_allocation_heads","allocation_truncate",34,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false],
      ["budget_allocation_operations","allocation_guard",31,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false],
      ["budget_allocation_operations","allocation_truncate",34,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false],
      ["budget_allocation_publications","allocation_guard",31,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false],
      ["budget_allocation_publications","allocation_truncate",34,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false],
      ["budget_allocation_verifications","allocation_guard",31,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false],
      ["budget_allocation_verifications","allocation_truncate",34,false,false,"O","aep","allocation_meta_guard","",0,"",true,"",null,null,true,"",false,false]
    ],
    "types": [
      ["_budget_allocation_authorities","b","A",true,false,"-",-1,null,"aep.budget_allocation_authorities","array_in","array_out"],
      ["_budget_allocation_heads","b","A",true,false,"-",-1,null,"aep.budget_allocation_heads","array_in","array_out"],
      ["_budget_allocation_operations","b","A",true,false,"-",-1,null,"aep.budget_allocation_operations","array_in","array_out"],
      ["_budget_allocation_publications","b","A",true,false,"-",-1,null,"aep.budget_allocation_publications","array_in","array_out"],
      ["_budget_allocation_verifications","b","A",true,false,"-",-1,null,"aep.budget_allocation_verifications","array_in","array_out"],
      ["budget_allocation_authorities","c","C",true,false,"-",-1,null,"-","record_in","record_out"],
      ["budget_allocation_heads","c","C",true,false,"-",-1,null,"-","record_in","record_out"],
      ["budget_allocation_operations","c","C",true,false,"-",-1,null,"-","record_in","record_out"],
      ["budget_allocation_publications","c","C",true,false,"-",-1,null,"-","record_in","record_out"],
      ["budget_allocation_verifications","c","C",true,false,"-",-1,null,"-","record_in","record_out"]
    ]
  },
  "table_rows": {

  },
  "tables": {
    "aep.budget_allocation_authorities": {
      "column_grants": [],
      "columns": [
        ["deployment_id","text",true,"","",false,null,true],
        ["purpose","bytea",true,"","",false,null,true],
        ["purpose_sha256","text",true,"","",false,null,true],
        ["registration","bytea",true,"","",false,null,true],
        ["registration_sha256","text",true,"","",false,null,true],
        ["registration_operation_id","text",true,"","",false,null,true],
        ["registration_request_sha256","text",true,"","",false,null,true]
      ],
      "constraints": [
        ["budget_allocation_authoriti_registration_request_sha25_not_null","n","NOT NULL registration_request_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authoritie_registration_operation_id_not_null","n","NOT NULL registration_operation_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_deployment_id_not_null","n","NOT NULL deployment_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_deployment_id_text","c","CHECK (aep.allocation_meta_text(deployment_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_operation_fk","f","FOREIGN KEY (deployment_id, registration_operation_id, registration_request_sha256) REFERENCES aep.budget_allocation_operations(deployment_id, operation_id, request_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["budget_allocation_authorities_pk","p","PRIMARY KEY (deployment_id)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_authorities_purpose_key","u","UNIQUE (deployment_id, purpose_sha256)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_authorities_purpose_not_null","n","NOT NULL purpose",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_purpose_payload","c","CHECK (aep.allocation_meta_record(purpose, purpose_sha256, 1048576))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_purpose_sha256_not_null","n","NOT NULL purpose_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_purpose_sha256_text","c","CHECK (aep.allocation_meta_text(purpose_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_registration_not_null","n","NOT NULL registration",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_registration_operation_id_text","c","CHECK (aep.allocation_meta_text(registration_operation_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_registration_payload","c","CHECK (aep.allocation_meta_record(registration, registration_sha256, 32768))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_registration_request_sha256_text","c","CHECK (aep.allocation_meta_text(registration_request_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_registration_sha256_not_null","n","NOT NULL registration_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_authorities_registration_sha256_text","c","CHECK (aep.allocation_meta_text(registration_sha256, 512))",true,true,false,false,false,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX budget_allocation_authorities_pk ON aep.budget_allocation_authorities USING btree (deployment_id)",true,true,false,true,true,true,true,true],
        ["CREATE UNIQUE INDEX budget_allocation_authorities_purpose_key ON aep.budget_allocation_authorities USING btree (deployment_id, purpose_sha256)",true,false,false,true,true,true,true,true]
      ],
      "policies": [
        ["allocation_publisher","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    },
    "aep.budget_allocation_heads": {
      "column_grants": [],
      "columns": [
        ["deployment_id","text",true,"","",false,null,true],
        ["authority_sha256","text",true,"","",false,null,true],
        ["revision","bigint",true,"","",false,null,true],
        ["fence","bigint",true,"","",false,null,true],
        ["state","text",true,"","",false,null,true],
        ["publication_revision","bigint",true,"","",false,null,true],
        ["publication_sha256","text",false,"","",false,null,true],
        ["terminal_operation_id","text",false,"","",false,null,true],
        ["record","bytea",true,"","",false,null,true],
        ["record_sha256","text",true,"","",false,null,true]
      ],
      "constraints": [
        ["budget_allocation_heads_authority_fk","f","FOREIGN KEY (deployment_id, authority_sha256) REFERENCES aep.budget_allocation_authorities(deployment_id, purpose_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["budget_allocation_heads_authority_sha256_not_null","n","NOT NULL authority_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_authority_sha256_text","c","CHECK (aep.allocation_meta_text(authority_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_deployment_id_not_null","n","NOT NULL deployment_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_deployment_id_text","c","CHECK (aep.allocation_meta_text(deployment_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_fence_maximum","c","CHECK ((fence <= 2))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_fence_minimum","c","CHECK ((fence >= 1))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_fence_not_null","n","NOT NULL fence",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_pk","p","PRIMARY KEY (deployment_id)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_heads_publication_fk","f","FOREIGN KEY (deployment_id, publication_revision, publication_sha256) REFERENCES aep.budget_allocation_publications(deployment_id, revision, record_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["budget_allocation_heads_publication_revision_maximum","c","CHECK ((publication_revision <= 256))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_publication_revision_minimum","c","CHECK ((publication_revision >= 0))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_publication_revision_not_null","n","NOT NULL publication_revision",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_publication_sha256_text","c","CHECK (aep.allocation_meta_text(publication_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_record_not_null","n","NOT NULL record",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_record_payload","c","CHECK (aep.allocation_meta_record(record, record_sha256, 8192))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_record_sha256_not_null","n","NOT NULL record_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_record_sha256_text","c","CHECK (aep.allocation_meta_text(record_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_revision_maximum","c","CHECK ((revision <= 257))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_revision_minimum","c","CHECK ((revision >= 0))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_revision_not_null","n","NOT NULL revision",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_state_not_null","n","NOT NULL state",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_state_text","c","CHECK (aep.allocation_meta_text(state, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_heads_terminal_fk","f","FOREIGN KEY (deployment_id, terminal_operation_id) REFERENCES aep.budget_allocation_operations(deployment_id, operation_id) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["budget_allocation_heads_terminal_operation_id_text","c","CHECK (aep.allocation_meta_text(terminal_operation_id, 512))",true,true,false,false,false,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX budget_allocation_heads_pk ON aep.budget_allocation_heads USING btree (deployment_id)",true,true,false,true,true,true,true,true]
      ],
      "policies": [
        ["allocation_publisher","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    },
    "aep.budget_allocation_operations": {
      "column_grants": [],
      "columns": [
        ["deployment_id","text",true,"","",false,null,true],
        ["operation_id","text",true,"","",false,null,true],
        ["action","text",true,"","",false,null,true],
        ["command","bytea",true,"","",false,null,true],
        ["request_sha256","text",true,"","",false,null,true],
        ["receipt","bytea",true,"","",false,null,true],
        ["receipt_sha256","text",true,"","",false,null,true]
      ],
      "constraints": [
        ["budget_allocation_operations_action_not_null","n","NOT NULL action",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_action_text","c","CHECK (aep.allocation_meta_text(action, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_authority_fk","f","FOREIGN KEY (deployment_id) REFERENCES aep.budget_allocation_authorities(deployment_id) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["budget_allocation_operations_command_not_null","n","NOT NULL command",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_command_payload","c","CHECK (aep.allocation_meta_record(command, request_sha256, 8192))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_deployment_id_not_null","n","NOT NULL deployment_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_deployment_id_text","c","CHECK (aep.allocation_meta_text(deployment_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_operation_id_not_null","n","NOT NULL operation_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_operation_id_text","c","CHECK (aep.allocation_meta_text(operation_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_pk","p","PRIMARY KEY (deployment_id, operation_id)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_operations_receipt_not_null","n","NOT NULL receipt",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_receipt_payload","c","CHECK (aep.allocation_meta_record(receipt, receipt_sha256, 8192))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_receipt_sha256_not_null","n","NOT NULL receipt_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_receipt_sha256_text","c","CHECK (aep.allocation_meta_text(receipt_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_request_key","u","UNIQUE (deployment_id, operation_id, request_sha256)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_operations_request_sha256_not_null","n","NOT NULL request_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_operations_request_sha256_text","c","CHECK (aep.allocation_meta_text(request_sha256, 512))",true,true,false,false,false,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX budget_allocation_operations_pk ON aep.budget_allocation_operations USING btree (deployment_id, operation_id)",true,true,false,true,true,true,true,true],
        ["CREATE UNIQUE INDEX budget_allocation_operations_request_key ON aep.budget_allocation_operations USING btree (deployment_id, operation_id, request_sha256)",true,false,false,true,true,true,true,true]
      ],
      "policies": [
        ["allocation_publisher","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    },
    "aep.budget_allocation_publications": {
      "column_grants": [],
      "columns": [
        ["deployment_id","text",true,"","",false,null,true],
        ["revision","bigint",true,"","",false,null,true],
        ["tenant_id","text",true,"","",false,null,true],
        ["operation_id","text",true,"","",false,null,true],
        ["request_sha256","text",true,"","",false,null,true],
        ["authority_sha256","text",true,"","",false,null,true],
        ["record","bytea",true,"","",false,null,true],
        ["record_sha256","text",true,"","",false,null,true]
      ],
      "constraints": [
        ["budget_allocation_publications_authority_fk","f","FOREIGN KEY (deployment_id, authority_sha256) REFERENCES aep.budget_allocation_authorities(deployment_id, purpose_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["budget_allocation_publications_authority_sha256_not_null","n","NOT NULL authority_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_authority_sha256_text","c","CHECK (aep.allocation_meta_text(authority_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_deployment_id_not_null","n","NOT NULL deployment_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_deployment_id_text","c","CHECK (aep.allocation_meta_text(deployment_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_operation_fk","f","FOREIGN KEY (deployment_id, operation_id, request_sha256) REFERENCES aep.budget_allocation_operations(deployment_id, operation_id, request_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["budget_allocation_publications_operation_id_not_null","n","NOT NULL operation_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_operation_id_text","c","CHECK (aep.allocation_meta_text(operation_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_operation_key","u","UNIQUE (deployment_id, operation_id)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_publications_pk","p","PRIMARY KEY (deployment_id, revision)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_publications_record_key","u","UNIQUE (deployment_id, revision, record_sha256)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_publications_record_not_null","n","NOT NULL record",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_record_payload","c","CHECK (aep.allocation_meta_record(record, record_sha256, 32768))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_record_sha256_not_null","n","NOT NULL record_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_record_sha256_text","c","CHECK (aep.allocation_meta_text(record_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_request_sha256_not_null","n","NOT NULL request_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_request_sha256_text","c","CHECK (aep.allocation_meta_text(request_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_revision_maximum","c","CHECK ((revision <= 256))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_revision_minimum","c","CHECK ((revision >= 1))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_revision_not_null","n","NOT NULL revision",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_tenant_id_not_null","n","NOT NULL tenant_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_tenant_id_text","c","CHECK (aep.allocation_meta_text(tenant_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_publications_tenant_key","u","UNIQUE (deployment_id, tenant_id)",true,true,true,false,false,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX budget_allocation_publications_operation_key ON aep.budget_allocation_publications USING btree (deployment_id, operation_id)",true,false,false,true,true,true,true,true],
        ["CREATE UNIQUE INDEX budget_allocation_publications_pk ON aep.budget_allocation_publications USING btree (deployment_id, revision)",true,true,false,true,true,true,true,true],
        ["CREATE UNIQUE INDEX budget_allocation_publications_record_key ON aep.budget_allocation_publications USING btree (deployment_id, revision, record_sha256)",true,false,false,true,true,true,true,true],
        ["CREATE UNIQUE INDEX budget_allocation_publications_tenant_key ON aep.budget_allocation_publications USING btree (deployment_id, tenant_id)",true,false,false,true,true,true,true,true]
      ],
      "policies": [
        ["allocation_publisher","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    },
    "aep.budget_allocation_verifications": {
      "column_grants": [],
      "columns": [
        ["verification_id","text",true,"","",false,null,true],
        ["deployment_id","text",true,"","",false,null,true],
        ["allocation_operation_id","text",true,"","",false,null,true],
        ["request_sha256","text",true,"","",false,null,true],
        ["operation_id","text",true,"","",false,null,true],
        ["publication_revision","bigint",true,"","",false,null,true],
        ["publication_sha256","text",true,"","",false,null,true],
        ["record","bytea",true,"","",false,null,true],
        ["record_sha256","text",true,"","",false,null,true]
      ],
      "constraints": [
        ["budget_allocation_verification_allocation_operation_id_not_null","n","NOT NULL allocation_operation_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_allocation_operation_id_text","c","CHECK (aep.allocation_meta_text(allocation_operation_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_deployment_id_not_null","n","NOT NULL deployment_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_deployment_id_text","c","CHECK (aep.allocation_meta_text(deployment_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_operation_fk","f","FOREIGN KEY (deployment_id, allocation_operation_id, request_sha256) REFERENCES aep.budget_allocation_operations(deployment_id, operation_id, request_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["budget_allocation_verifications_operation_id_not_null","n","NOT NULL operation_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_operation_id_text","c","CHECK (aep.allocation_meta_text(operation_id, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_operation_key","u","UNIQUE (deployment_id, allocation_operation_id)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_verifications_pk","p","PRIMARY KEY (verification_id)",true,true,true,false,false,true,0,true,false],
        ["budget_allocation_verifications_publication_fk","f","FOREIGN KEY (deployment_id, publication_revision, publication_sha256) REFERENCES aep.budget_allocation_publications(deployment_id, revision, record_sha256) DEFERRABLE INITIALLY DEFERRED",true,true,true,true,true,true,0,true,false],
        ["budget_allocation_verifications_publication_revision_maximum","c","CHECK ((publication_revision <= 256))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_publication_revision_minimum","c","CHECK ((publication_revision >= 1))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_publication_revision_not_null","n","NOT NULL publication_revision",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_publication_sha256_not_null","n","NOT NULL publication_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_publication_sha256_text","c","CHECK (aep.allocation_meta_text(publication_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_record_not_null","n","NOT NULL record",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_record_payload","c","CHECK (aep.allocation_meta_record(record, record_sha256, 32768))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_record_sha256_not_null","n","NOT NULL record_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_record_sha256_text","c","CHECK (aep.allocation_meta_text(record_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_request_sha256_not_null","n","NOT NULL request_sha256",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_request_sha256_text","c","CHECK (aep.allocation_meta_text(request_sha256, 512))",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_verification_id_not_null","n","NOT NULL verification_id",true,true,false,false,false,true,0,true,false],
        ["budget_allocation_verifications_verification_id_text","c","CHECK (aep.allocation_meta_text(verification_id, 512))",true,true,false,false,false,true,0,true,false]
      ],
      "grants": [
        ["$owner","DELETE",false],
        ["$owner","INSERT",false],
        ["$owner","MAINTAIN",false],
        ["$owner","REFERENCES",false],
        ["$owner","SELECT",false],
        ["$owner","TRIGGER",false],
        ["$owner","TRUNCATE",false],
        ["$owner","UPDATE",false]
      ],
      "indexes": [
        ["CREATE UNIQUE INDEX budget_allocation_verifications_operation_key ON aep.budget_allocation_verifications USING btree (deployment_id, allocation_operation_id)",true,false,false,true,true,true,true,true],
        ["CREATE UNIQUE INDEX budget_allocation_verifications_pk ON aep.budget_allocation_verifications USING btree (verification_id)",true,true,false,true,true,true,true,true]
      ],
      "policies": [
        ["allocation_publisher","*",true,["$owner"],"$migration","$migration"]
      ],
      "rewrites": []
    }
  }
}""")

_CATEGORIES = frozenset(
    {
        "relations",
        "tables",
        "triggers",
        "external_triggers",
        "foreign_triggers",
        "incoming_foreign_constraints",
        "incoming_foreign_triggers",
        "functions",
        "function_grants",
        "schema",
        "schema_grants",
        "types",
        "enum_values",
        "sequences",
        "extensions",
    }
)
_TABLE_FIELDS = frozenset(
    {
        "columns",
        "rewrites",
        "constraints",
        "policies",
        "grants",
        "column_grants",
        "indexes",
    }
)


def _require(value):
    if not value:
        raise ValueError("funding_predecessor_catalog")


def _rows(value):
    _require(type(value) is list)
    _require(all(type(row) in (list, tuple) for row in value))
    # Only the observer's outer row representation is normalized. Nested values,
    # role normalization and scalar types retain their exact canonical bytes.
    return [tuple(copy.deepcopy(row)) for row in value]


def _detached(catalog):
    _require(type(catalog) is dict and set(catalog) == _CATEGORIES)
    _require(type(catalog["tables"]) is dict)
    result = {key: _rows(rows) for key, rows in catalog.items() if key != "tables"}
    result["tables"] = {}
    for name, table in catalog["tables"].items():
        _require(type(name) is str and type(table) is dict and set(table) == _TABLE_FIELDS)
        result["tables"][name] = {key: _rows(rows) for key, rows in table.items()}
    # Archive's historical projection indexes constraints by name. Refuse
    # duplicate identities before that immutable owner can collapse a row.
    for table in result["tables"].values():
        for field in ("columns", "constraints", "indexes", "policies", "rewrites"):
            rows = table[field]
            _require(all(len(row) > 0 for row in rows))
            identities = [canonical_json(row[0]) for row in rows]
            _require(len(set(identities)) == len(identities))
    canonical_json(result)
    return result


def _remove(rows, expected):
    actual = Counter(canonical_json(row) for row in rows)
    required = Counter(canonical_json(row) for row in expected)
    _require(all(actual[key] == count for key, count in required.items()))
    # Unknown rows survive. The immutable full-catalog anchor must reject them.
    return [row for row in rows if canonical_json(row) not in required]


def _subtract(result, declaration):
    for name, expected in declaration["tables"].items():
        _require(name in result["tables"])
        _require(canonical_json(result["tables"][name]) == canonical_json(expected))
        del result["tables"][name]
    for name, fields in declaration["table_rows"].items():
        for field, expected in fields.items():
            result["tables"][name][field] = _remove(result["tables"][name][field], expected)
    for category, expected in declaration["rows"].items():
        result[category] = _remove(result[category], expected)


def _strict_row(observed, expected):
    """Closed scalar catalog rows: Boolean/integer equality is insufficient."""
    _require(len(observed) == len(expected))
    _require(
        all(
            type(actual) is type(fixed) and actual == fixed
            for actual, fixed in zip(observed, expected, strict=True)
        )
    )


def _removed_constraint(table, name, kind, definition):
    rows = [row for row in table["constraints"] if row[0] == name]
    _require(len(rows) == 1)
    _strict_row(
        rows[0],
        (name, kind, definition, True, True, False, False, False, True, 0, True, False),
    )


def _authenticate_removed_rows(catalog):
    """Check all erased M72/M73 scalar fields before their immutable projectors."""
    for name, columns in AMOUNT_COLUMNS.items():
        table = catalog["tables"]["aep." + name]
        observed = table["columns"][-len(columns) :]
        _require(len(observed) == len(columns))
        for row, column in zip(observed, columns, strict=True):
            _strict_row(row, (column, "bigint", False, "", "", False, None, True))
        _removed_constraint(table, name + "_model_calls", "c", AMOUNT_CONSTRAINTS[name])
    table = catalog["tables"]["aep.workspace_suspensions"]
    _strict_row(table["columns"][-1], ("target_state", "text", True, "", "", False, None, True))
    _removed_constraint(
        table,
        "workspace_suspension_target_state",
        "c",
        "CHECK ((target_state = ANY (ARRAY['suspended'::text, 'archived'::text])))",
    )
    _removed_constraint(
        table, "workspace_suspensions_target_state_not_null", "n", "NOT NULL target_state"
    )


def project_to_m71(catalog: dict) -> dict:
    """Return a detached exact ordinary-M71 comparison, refusing undeclared state."""
    try:
        result = _detached(catalog)
        for declaration in (_CUSTODY, _GATE, _PUBLICATION):
            _subtract(result, declaration)
        _authenticate_removed_rows(result)
        result = archive_projection(amount_projection(result))
        _require(hashlib.sha256(canonical_json(result)).hexdigest() == ORDINARY_CATALOG_SHA256)
        return result
    except (KeyError, IndexError, TypeError, RecursionError, ValueError):
        raise ValueError("funding_predecessor_catalog") from None
