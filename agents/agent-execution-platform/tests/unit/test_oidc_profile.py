"""Independent profile oracle. These isolated checks do not qualify live OIDC.

Product imports stay inside tests so absent SLICE-005 modules are test failures,
not collection failures. All providers and URLs below are synthetic.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping

import pytest


def metadata(issuer="https://issuer.example.invalid/tenant"):
    return {
        "issuer": issuer,
        "authorization_endpoint": issuer + "/authorize",
        "token_endpoint": issuer + "/token",
        "jwks_uri": issuer + "/jwks",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic"],
        "code_challenge_methods_supported": ["S256"],
        "authorization_response_iss_parameter_supported": True,
        "claims_supported": ["iss", "sub", "aud", "exp", "iat", "nonce", "auth_time"],
    }


def canonical_digest(document):
    # This fixture uses only ASCII, booleans, null and arrays: ordinary sorted
    # compact JSON has the same RFC 8785 bytes. The expected digest is computed
    # independently instead of asking the product to calculate its own oracle.
    content = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def approved(document=None):
    document = metadata() if document is None else document
    return {
        "profile_id": "synthetic-approved-oidc",
        "issuer": document["issuer"],
        "authorization_endpoint": document["authorization_endpoint"],
        "token_endpoint": document["token_endpoint"],
        "jwks_uri": document["jwks_uri"],
        "client_auth_method": "client_secret_basic",
        "id_token_algorithms": ["RS256"],
        "authorization_response_iss_supported": True,
        "pkce_s256": True,
        "auth_time_max_age": True,
        "metadata_digest": canonical_digest(document),
        "client_assertion_algorithm": None,
    }


def test_profile_uses_complete_canonical_schema_and_digest():
    from ai_support.oidc_profile import OIDCProfile

    from ai_support.contracts import ContractRegistry, canonical_json

    value = approved()
    assert ContractRegistry().validate("OIDCProviderProfile", value) == value
    assert canonical_digest(value) == hashlib.sha256(canonical_json(value)).hexdigest()
    profile = OIDCProfile.from_mapping(value)
    assert isinstance(profile.data, Mapping)
    assert set(profile.data) == set(value)
    for field in value:
        actual = (
            list(profile.data[field]) if field == "id_token_algorithms" else profile.data[field]
        )
        assert actual == value[field]
    assert profile.digest == canonical_digest(value)
    reversed_value = dict(reversed(list(value.items())))
    assert OIDCProfile.from_mapping(reversed_value).digest == profile.digest


def test_profile_is_deeply_immutable_and_detached_from_input():
    from ai_support.oidc_profile import OIDCProfile

    value = approved()
    original = copy.deepcopy(value)
    profile = OIDCProfile.from_mapping(value)
    value["token_endpoint"] += "/substitution"
    value["id_token_algorithms"].append("PS256")
    assert profile.endpoint("token") == original["token_endpoint"]
    assert tuple(profile.data["id_token_algorithms"]) == ("RS256",)
    assert profile.digest == canonical_digest(original)
    with pytest.raises((AttributeError, TypeError)):
        profile.data["token_endpoint"] = value["token_endpoint"]
    with pytest.raises((AttributeError, TypeError)):
        profile.data["id_token_algorithms"][0] = "PS256"
    with pytest.raises((AttributeError, TypeError)):
        profile.digest = "0" * 64
    with pytest.raises((AttributeError, TypeError)):
        profile.data = {}


@pytest.mark.parametrize("field", list(approved()), ids=list(approved()))
def test_profile_rejects_each_missing_required_field(field):
    from ai_support.oidc_profile import OIDCProfile

    value = approved()
    del value[field]
    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("extra", True),
        ("profile_id", ""),
        ("profile_id", "x" * 513),
        ("metadata_digest", "A" * 64),
        ("metadata_digest", "0" * 63),
        ("metadata_digest", 123),
        ("id_token_algorithms", "RS256"),
        ("id_token_algorithms", []),
        ("id_token_algorithms", ["RS256", "RS256"]),
        ("id_token_algorithms", ["none"]),
        ("pkce_s256", False),
        ("pkce_s256", 1),
        ("auth_time_max_age", False),
        ("auth_time_max_age", "true"),
        ("authorization_response_iss_supported", 1),
    ],
    ids=[
        "extra-property",
        "empty-id",
        "long-id",
        "uppercase-digest",
        "short-digest",
        "numeric-digest",
        "scalar-algorithms",
        "empty-algorithms",
        "duplicate-algorithms",
        "unsigned-token",
        "no-pkce",
        "coerced-pkce",
        "no-auth-time",
        "coerced-auth-time",
        "coerced-issuer-response",
    ],
)
def test_profile_rejects_malformed_schema_without_coercion(field, value):
    from ai_support.oidc_profile import OIDCProfile

    candidate = approved()
    candidate[field] = value
    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(candidate)


@pytest.mark.parametrize(
    "value", [None, [], "profile", 42, True], ids=["null", "array", "string", "number", "boolean"]
)
def test_profile_requires_mapping(value):
    from ai_support.oidc_profile import OIDCProfile

    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(value)


@pytest.mark.parametrize(
    ("method", "outbound", "inbound"),
    [
        ("client_secret_post", None, ["RS256"]),
        ("private_key_jwt", "RS256", ["RS256"]),
        ("private_key_jwt", "PS256", ["RS256"]),
        ("private_key_jwt", "ES256", ["RS256"]),
        ("client_secret_basic", None, ["PS256"]),
        ("client_secret_basic", None, ["ES256"]),
        ("client_secret_basic", None, ["RS256", "PS256"]),
        ("client_secret_basic", None, ["RS256", "ES256"]),
    ],
    ids=[
        "secret-post",
        "outbound-rs256",
        "outbound-ps256",
        "outbound-es256",
        "inbound-ps256",
        "inbound-es256",
        "mixed-inbound-ps256",
        "mixed-inbound-es256",
    ],
)
def test_schema_valid_but_unqualified_capabilities_remain_disabled(method, outbound, inbound):
    from ai_support.oidc_profile import OIDCProfile

    from ai_support.contracts import ContractRegistry

    value = approved()
    value.update(
        client_auth_method=method, client_assertion_algorithm=outbound, id_token_algorithms=inbound
    )
    ContractRegistry().validate("OIDCProviderProfile", value)
    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(value)


@pytest.mark.parametrize("outbound", ["RS256", "PS256", "ES256"])
def test_secret_profile_never_infers_outbound_support_from_inbound_rs256(outbound):
    from ai_support.oidc_profile import OIDCProfile

    value = approved()
    value["client_assertion_algorithm"] = outbound
    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(value)


def test_unqualified_distinct_callback_mixup_fallback_is_disabled():
    from ai_support.oidc_profile import OIDCProfile

    from ai_support.contracts import ContractRegistry

    value = approved()
    value["authorization_response_iss_supported"] = False
    ContractRegistry().validate("OIDCProviderProfile", value)
    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(value)


@pytest.mark.parametrize(
    "issuer",
    ["https://issuer.example.invalid/tenant", "https://issuer.example.invalid/tenant/"],
    ids=["without-trailing-slash", "with-trailing-slash"],
)
def test_discovery_uses_existing_exact_issuer_well_known_rule(issuer):
    from ai_support.oidc_profile import OIDCProfile

    profile = OIDCProfile.from_mapping(approved(metadata(issuer)))
    assert profile.data["issuer"] == issuer
    assert profile.endpoint("discovery") == issuer.rstrip("/") + "/.well-known/openid-configuration"


@pytest.mark.parametrize("purpose", ["discovery", "authorization", "token", "jwks"])
def test_endpoint_accepts_only_exact_approved_purpose_url(purpose):
    from ai_support.oidc_profile import OIDCProfile

    value = approved()
    expected = {
        "discovery": value["issuer"] + "/.well-known/openid-configuration",
        "authorization": value["authorization_endpoint"],
        "token": value["token_endpoint"],
        "jwks": value["jwks_uri"],
    }
    profile = OIDCProfile.from_mapping(value)
    assert profile.endpoint(purpose) == expected[purpose]
    profile.require_endpoint(purpose, expected[purpose])
    for other in expected:
        if other != purpose:
            with pytest.raises(ValueError):
                profile.require_endpoint(purpose, expected[other])


@pytest.mark.parametrize(
    "purpose",
    ["", "metadata", "userinfo", "JWKS", "TOKEN", None],
    ids=["empty", "metadata", "userinfo", "uppercase-jwks", "uppercase-token", "null"],
)
def test_unknown_endpoint_purposes_fail_closed(purpose):
    from ai_support.oidc_profile import OIDCProfile

    profile = OIDCProfile.from_mapping(approved())
    with pytest.raises(ValueError):
        profile.endpoint(purpose)
    with pytest.raises(ValueError):
        profile.require_endpoint(purpose, approved()["token_endpoint"])


@pytest.mark.parametrize(
    "url",
    [
        "http://issuer.example.invalid/tenant/token",
        "https://other.example.invalid/tenant/token",
        "https://ISSUER.example.invalid/tenant/token",
        "https://issuer.example.invalid:443/tenant/token",
        "https://issuer.example.invalid:444/tenant/token",
        "https://issuer.example.invalid/tenant/token/",
        "https://issuer.example.invalid/tenant/other",
        "https://issuer.example.invalid/tenant/%74oken",
        "https://issuer.example.invalid/tenant/token?substitute=1",
        "https://issuer.example.invalid/tenant/token?",
        "https://user@issuer.example.invalid/tenant/token",
        "https://issuer.example.invalid/tenant/token#fragment",
    ],
    ids=[
        "scheme",
        "host",
        "host-case",
        "explicit-default-port",
        "port",
        "slash",
        "path",
        "path-encoding",
        "query",
        "empty-query",
        "userinfo",
        "fragment",
    ],
)
def test_endpoint_substitution_is_rejected_without_normalization(url):
    from ai_support.oidc_profile import OIDCProfile

    profile = OIDCProfile.from_mapping(approved())
    with pytest.raises(ValueError):
        profile.require_endpoint("token", url)


@pytest.mark.parametrize(
    "field", ["issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"]
)
@pytest.mark.parametrize(
    "url",
    [
        "http://issuer.example.invalid/",
        "https://user:password@issuer.example.invalid/",
        "https://issuer.example.invalid/#fragment",
        "https://127.0.0.1/",
        "https://10.0.0.1/",
        "https://169.254.169.254/",
        "https://[::1]/",
        "https://[fc00::1]/",
    ],
    ids=[
        "http",
        "userinfo",
        "fragment",
        "loopback",
        "private",
        "linklocal",
        "ipv6-loopback",
        "ipv6-private",
    ],
)
def test_profile_rejects_invalid_or_literal_private_endpoints(field, url):
    from ai_support.oidc_profile import OIDCProfile

    value = approved()
    value[field] = url
    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(value)


def test_metadata_accepts_exact_digest_independent_of_mapping_order():
    from ai_support.oidc_profile import OIDCProfile

    document = metadata()
    profile = OIDCProfile.from_mapping(approved(document))
    profile.verify_metadata(copy.deepcopy(document))
    profile.verify_metadata(dict(reversed(list(document.items()))))


@pytest.mark.parametrize(
    "change", ["extra", "issuer", "token", "jwks", "authorization", "capability"]
)
def test_any_metadata_byte_semantics_drift_rejects_pinned_digest(change):
    from ai_support.oidc_profile import OIDCProfile

    document = metadata()
    profile = OIDCProfile.from_mapping(approved(document))
    if change == "extra":
        document["unapproved_extension"] = True
    elif change == "capability":
        document["response_types_supported"].append("id_token")
    else:
        field = {
            "issuer": "issuer",
            "token": "token_endpoint",
            "jwks": "jwks_uri",
            "authorization": "authorization_endpoint",
        }[change]
        document[field] += "/drift"
    with pytest.raises(ValueError):
        profile.verify_metadata(document)


@pytest.mark.parametrize(
    "field", ["issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"]
)
def test_matching_metadata_digest_does_not_override_pinned_relationships(field):
    from ai_support.oidc_profile import OIDCProfile

    document = metadata()
    value = approved(document)
    document[field] += "/different"
    value["metadata_digest"] = canonical_digest(document)
    profile = OIDCProfile.from_mapping(value)
    with pytest.raises(ValueError):
        profile.verify_metadata(document)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("response_types_supported", ["id_token"]),
        ("response_modes_supported", ["fragment"]),
        ("grant_types_supported", ["client_credentials"]),
        ("token_endpoint_auth_methods_supported", ["client_secret_post"]),
        ("id_token_signing_alg_values_supported", ["PS256"]),
        ("code_challenge_methods_supported", ["plain"]),
        ("authorization_response_iss_parameter_supported", False),
        ("authorization_response_iss_parameter_supported", "true"),
        ("claims_supported", ["iss", "sub", "aud", "exp", "iat", "nonce"]),
        ("response_types_supported", "code"),
        ("response_modes_supported", "query"),
        ("grant_types_supported", "authorization_code"),
        ("token_endpoint_auth_methods_supported", "client_secret_basic"),
        ("id_token_signing_alg_values_supported", "RS256"),
        ("code_challenge_methods_supported", "S256"),
        ("claims_supported", "auth_time"),
    ],
    ids=[
        "no-code",
        "no-query",
        "no-code-grant",
        "no-basic",
        "no-rs256",
        "no-s256",
        "no-mixup",
        "coerced-mixup",
        "no-auth-time",
        "scalar-code",
        "scalar-query",
        "scalar-code-grant",
        "scalar-basic",
        "scalar-rs256",
        "scalar-s256",
        "scalar-auth-time",
    ],
)
def test_matching_digest_cannot_qualify_unsupported_metadata(field, replacement):
    from ai_support.oidc_profile import OIDCProfile

    document = metadata()
    document[field] = replacement
    profile = OIDCProfile.from_mapping(approved(document))
    with pytest.raises(ValueError):
        profile.verify_metadata(document)


@pytest.mark.parametrize(
    "field",
    [
        "response_types_supported",
        "response_modes_supported",
        "grant_types_supported",
        "token_endpoint_auth_methods_supported",
        "id_token_signing_alg_values_supported",
        "code_challenge_methods_supported",
        "authorization_response_iss_parameter_supported",
    ],
)
def test_matching_digest_cannot_hide_missing_required_metadata_capability(field):
    from ai_support.oidc_profile import OIDCProfile

    document = metadata()
    del document[field]
    profile = OIDCProfile.from_mapping(approved(document))
    with pytest.raises(ValueError):
        profile.verify_metadata(document)


def test_optional_claims_catalog_does_not_invent_max_age_discovery_flag():
    from ai_support.oidc_profile import OIDCProfile

    document = metadata()
    del document["claims_supported"]
    profile = OIDCProfile.from_mapping(approved(document))
    profile.verify_metadata(document)


@pytest.mark.parametrize(
    "document", [None, [], "metadata", 123], ids=["null", "array", "string", "number"]
)
def test_metadata_requires_object(document):
    from ai_support.oidc_profile import OIDCProfile

    profile = OIDCProfile.from_mapping(approved())
    with pytest.raises(ValueError):
        profile.verify_metadata(document)
