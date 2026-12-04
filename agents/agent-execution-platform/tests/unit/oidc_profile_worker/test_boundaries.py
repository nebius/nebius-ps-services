"""Extra local boundary checks; the coordinator's frozen oracle stays intact."""

from types import MappingProxyType

import pytest

from ai_support.contracts import canonical_json
from ai_support.oidc_profile import OIDCProfile


@pytest.fixture
def profile_data():
    return {
        "profile_id": "boundary-profile",
        "issuer": "https://issuer.example.invalid/tenant",
        "authorization_endpoint": "https://issuer.example.invalid/authorize",
        "token_endpoint": "https://issuer.example.invalid/token",
        "jwks_uri": "https://keys.example.invalid/keys",
        "client_auth_method": "client_secret_basic",
        "id_token_algorithms": ["RS256"],
        "authorization_response_iss_supported": True,
        "pkce_s256": True,
        "auth_time_max_age": True,
        "metadata_digest": "0" * 64,
        "client_assertion_algorithm": None,
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://issuer.example.invalid/to\nken",
        "https://issuer.example.invalid/to\tken",
        "https://issuer.example.invalid/token#",
        "https://issuer.example.invalid\\other/token",
        "https://issuer.example.invalid:/token",
        "https://issuer.example.invalid:0/token",
        "https://issuer.example.invalid:65536/token",
        "https://issuer.example.invalid:not-a-port/token",
        "https:///token",
        "https://bad..example.invalid/token",
        "https://%31%32%37.0.0.1/token",
        "https://127.1/token",
        "https://2130706433/token",
        "https://100.64.0.1/token",
        "https://224.0.0.1/token",
        "https://[fe80::1%25lo0]/token",
        "https://[fec0::1]/token",
    ],
)
def test_unsafe_url_rejects_before_transport(profile_data, url):
    profile_data["token_endpoint"] = url
    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(profile_data)


@pytest.mark.parametrize("suffix", ["?", "?parameter=value", "#"])
def test_issuer_cannot_contain_query_or_fragment(profile_data, suffix):
    profile_data["issuer"] += suffix
    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(profile_data)


def test_mapping_input_and_direct_constructor_share_validation(profile_data):
    profile = OIDCProfile(MappingProxyType(profile_data))
    assert profile.endpoint("jwks") == profile_data["jwks_uri"]
    profile_data["pkce_s256"] = False
    with pytest.raises(ValueError):
        OIDCProfile(profile_data)


def test_selected_url_is_preserved_without_round_trip_normalization(profile_data):
    url = "https://ISSUER.example.invalid:443/token?"
    profile_data["token_endpoint"] = url
    profile = OIDCProfile.from_mapping(profile_data)
    assert profile.endpoint("token") == url
    profile.require_endpoint("token", url)
    with pytest.raises(ValueError):
        profile.require_endpoint("token", "https://issuer.example.invalid/token")


@pytest.mark.parametrize("purpose", [[], {}, 1, True])
def test_non_string_purpose_is_a_validation_error(profile_data, purpose):
    with pytest.raises(ValueError):
        OIDCProfile.from_mapping(profile_data).endpoint(purpose)


def test_profile_digest_uses_rfc8785_unicode_order(profile_data):
    import hashlib

    profile_data["profile_id"] = "approved-\U0001f600-\ue000"
    assert (
        OIDCProfile.from_mapping(profile_data).digest
        == hashlib.sha256(canonical_json(profile_data)).hexdigest()
    )
