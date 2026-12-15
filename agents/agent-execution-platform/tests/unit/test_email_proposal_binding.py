"""Frozen-email source proofs; no SMTP connection, disclosure or effect authority."""

from __future__ import annotations

import hashlib
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from ai_support.contracts import canonical_json
from ai_support.email_effects.proposal_binding import (
    ApprovalPins,
    CurrentEmailPins,
    EmailLimits,
    EmailProposal,
    Envelope,
    RecipientDecision,
    _bind_email_proposal,
)

_NOW = datetime(2026, 12, 1, tzinfo=UTC)
_EXPIRES = _NOW + timedelta(hours=1)
_DIGEST = "a" * 64
_OTHER = "b" * 64


def wire(
    headers=(),
    body=b"Frozen body.\r\n",
    *,
    sender="sender@example.test",
    content_type="text/plain; charset=utf-8",
    encoding="7bit",
):
    fields = [
        f"From: {sender}",
        "To: first@example.test",
        "Date: Tue, 01 Dec 2026 00:00:00 +0000",
        "Message-ID: <frozen@example.test>",
        "Subject: Frozen proposal",
        "MIME-Version: 1.0",
        f"Content-Type: {content_type}",
        f"Content-Transfer-Encoding: {encoding}",
        *headers,
    ]
    return ("\r\n".join(fields) + "\r\n\r\n").encode("utf-8") + body


def public_proposal(proposal):
    value = asdict(proposal)
    for role in ("to", "cc", "bcc"):
        value["envelope"][role] = list(value["envelope"][role])
    value["disclosure_evidence_ids"] = list(value["disclosure_evidence_ids"])
    return value


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def address_digest(address, *, tenant="tenant", project="project"):
    return digest(
        {
            "version": 1,
            "kind": "email-recipient-v1",
            "value": {
                "tenant_id": tenant,
                "application_project_id": project,
                "address": address,
            },
        }
    )


def fixture(
    mime=None, envelope=None, *, smtp_utf8=False, sender="sender@example.test", reply_to=None
):
    mime = wire(sender=sender) if mime is None else mime
    envelope = envelope or Envelope(sender, ("first@example.test",), (), ())
    envelope_wire = {
        "mail_from": envelope.mail_from,
        "to": list(envelope.to),
        "cc": list(envelope.cc),
        "bcc": list(envelope.bcc),
    }
    proposal = EmailProposal(
        "tenant",
        "project",
        "proposal",
        "connection",
        2,
        _DIGEST,
        "mime-artifact",
        hashlib.sha256(mime).hexdigest(),
        envelope,
        digest(envelope_wire),
        _DIGEST,
        ("disclosure-evidence",),
        "action-template",
        "2026-12-01T01:00:00Z",
    )
    approved = ApprovalPins(
        digest(public_proposal(proposal)), 3, _DIGEST, _DIGEST, _DIGEST, "authority", 4, _EXPIRES
    )
    recipients = tuple(dict.fromkeys((*envelope.to, *envelope.cc, *envelope.bcc)))
    decisions = tuple(
        RecipientDecision(address_digest(address), f"decision-{index}", _DIGEST, "allowed")
        for index, address in enumerate(recipients)
    )
    current = CurrentEmailPins(
        "tenant",
        "project",
        "connection",
        2,
        _DIGEST,
        3,
        _DIGEST,
        _DIGEST,
        "action-template",
        _DIGEST,
        _DIGEST,
        "authority",
        4,
        "active",
        _EXPIRES,
        decisions,
    )
    limits = EmailLimits(26_214_400, 100, smtp_utf8, sender, reply_to, envelope.mail_from)
    return proposal, mime, approved, current, limits


def bind(data, *, now=_NOW):
    proposal, mime, approved, current, limits = data
    return _bind_email_proposal(
        proposal, mime=mime, approved=approved, current=current, limits=limits, now=now
    )


def reseal(data, proposal):
    return (
        proposal,
        data[1],
        replace(data[2], proposal_sha256=digest(public_proposal(proposal))),
        data[3],
        data[4],
    )


def denied(result, code):
    assert result.code == code
    assert result.proposal_sha256 is result.mime_sha256 is result.envelope_digest is None
    assert result.recipient_digests == () and result.byte_count == 0
    assert result.qualified_for_runtime is False


def test_exact_public_digests_and_unchanged_frozen_bytes():
    data = fixture()
    before = tuple(asdict(item) if not isinstance(item, bytes) else item for item in data)
    result = bind(data)
    assert result.code == "bound"
    assert result.proposal_sha256 == digest(public_proposal(data[0]))
    assert result.mime_sha256 == hashlib.sha256(data[1]).hexdigest()
    assert result.envelope_digest == digest(
        {"mail_from": "sender@example.test", "to": ["first@example.test"], "cc": [], "bcc": []}
    )
    assert result.recipient_digests == (address_digest("first@example.test"),)
    assert result.byte_count == len(data[1])
    assert result.qualified_for_runtime is False
    assert tuple(asdict(item) if not isinstance(item, bytes) else item for item in data) == before


def test_roles_order_and_exact_addresses_are_preserved_but_rcpt_is_deduplicated():
    a, b, c = "Case@example.test", "case@example.test", "third@example.test"
    envelope = Envelope("sender@example.test", (a, b), (b, c), (a, c))
    data = fixture(envelope=envelope)
    result = bind(data)
    assert result.code == "bound"
    assert result.recipient_digests == tuple(address_digest(item) for item in (a, b, c))
    reordered = replace(envelope, to=(b, a))
    changed = fixture(envelope=reordered)
    assert bind(changed).envelope_digest != result.envelope_digest
    assert bind(changed).proposal_sha256 != result.proposal_sha256
    assert data[0].envelope == envelope


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("tenant_id", "another-tenant", "scope_mismatch"),
        ("application_project_id", "another-project", "scope_mismatch"),
        ("connection_id", "another-connection", "profile_changed"),
        ("connection_revision", 3, "profile_changed"),
        ("profile_digest", _OTHER, "profile_changed"),
        ("credential_generation", 4, "credential_changed"),
        ("credential_generation", None, "credential_changed"),
        ("sender_policy_digest", _OTHER, "policy_changed"),
        ("recipient_policy_digest", _OTHER, "policy_changed"),
        ("action_template_id", "another-template", "policy_changed"),
        ("template_digest", _OTHER, "policy_changed"),
        ("disclosure_digest", _OTHER, "disclosure_changed"),
        ("authority_id", "another-authority", "authority_changed"),
        ("authority_revision", 5, "authority_changed"),
        ("authority_state", "revoked", "authority_revoked"),
        ("authority_state", "unavailable", "authority_unavailable"),
        ("authority_state", "exhausted", "authority_unavailable"),
        ("authority_state", "expired", "expired"),
    ],
)
def test_current_pin_drift_and_authority_states(field, value, code):
    data = fixture()
    denied(bind((*data[:3], replace(data[3], **{field: value}), data[4])), code)


@pytest.mark.parametrize(
    "field,value",
    [
        ("proposal_id", "another"),
        ("mime_artifact_id", "another"),
        ("disclosure_evidence_ids", ("another",)),
        ("expires_at", "2026-12-01T01:00:00+00:00"),
    ],
)
def test_every_public_proposal_field_is_approval_bound(field, value):
    data = fixture()
    denied(bind((replace(data[0], **{field: value}), *data[1:])), "proposal_changed")


def test_mime_and_envelope_digest_barriers_are_distinct():
    data = fixture()
    denied(bind((data[0], data[1] + b"changed", *data[2:])), "mime_changed")
    denied(bind(reseal(data, replace(data[0], envelope_digest=_OTHER))), "envelope_changed")


@pytest.mark.parametrize("owner", ["proposal", "approval", "current"])
def test_each_expiry_is_half_open_at_exact_microsecond(owner):
    data = fixture()
    expiry = _NOW + timedelta(microseconds=1)
    if owner == "proposal":
        data = reseal(data, replace(data[0], expires_at="2026-12-01T00:00:00.000001Z"))
    elif owner == "approval":
        data = (*data[:2], replace(data[2], expires_at=expiry), *data[3:])
    else:
        data = (*data[:3], replace(data[3], expires_at=expiry), data[4])
    assert bind(data).code == "bound"
    denied(bind(data, now=expiry), "expired")


def test_public_timestamp_spelling_is_not_normalized_for_digest():
    data = fixture()
    alternative = reseal(data, replace(data[0], expires_at="2026-12-01t01:00:00.000000z"))
    assert bind(alternative).code == "bound"
    assert bind(alternative).proposal_sha256 != bind(data).proposal_sha256


def test_owner_expiry_changes_cannot_expand_the_minimum_approved_window():
    data = fixture()
    earlier = _NOW + timedelta(minutes=30)
    later = _EXPIRES + timedelta(days=1)
    narrowed = (*data[:3], replace(data[3], expires_at=earlier), data[4])
    assert bind(narrowed).code == "bound"
    denied(bind(narrowed, now=earlier), "expired")
    extended = (*data[:3], replace(data[3], expires_at=later), data[4])
    assert bind(extended, now=_EXPIRES - timedelta(microseconds=1)).code == "bound"
    denied(bind(extended, now=_EXPIRES), "expired")


def test_nullable_and_unbounded_private_credential_generations():
    data = fixture()
    for generation in (None, 10**5000):
        changed = (
            *data[:2],
            replace(data[2], credential_generation=generation),
            replace(data[3], credential_generation=generation),
            data[4],
        )
        assert bind(changed).code == "bound"


@pytest.mark.parametrize(
    "mutation", ["missing", "extra", "duplicate", "wrong_scope", "denied", "unavailable", "policy"]
)
def test_exact_complete_current_recipient_decisions(mutation):
    data = fixture()
    decisions = data[3].recipient_decisions
    if mutation == "missing":
        decisions = ()
    elif mutation == "extra":
        decisions += (
            RecipientDecision(address_digest("extra@example.test"), "extra", _DIGEST, "allowed"),
        )
    elif mutation == "duplicate":
        decisions += decisions
    elif mutation == "wrong_scope":
        decisions = (
            replace(
                decisions[0], address_digest=address_digest("first@example.test", project="other")
            ),
        )
    elif mutation == "policy":
        decisions = (replace(decisions[0], policy_digest=_OTHER),)
    else:
        decisions = (replace(decisions[0], outcome=mutation),)
    code = {"denied": "recipient_denied", "policy": "policy_changed"}.get(
        mutation, "recipient_unavailable"
    )
    denied(bind((*data[:3], replace(data[3], recipient_decisions=decisions), data[4])), code)


def test_recipient_union_limit_counts_exact_addresses_once():
    envelope = Envelope(
        "sender@example.test",
        ("first@example.test",),
        ("first@example.test",),
        ("second@example.test",),
    )
    data = fixture(envelope=envelope)
    assert bind((*data[:4], replace(data[4], max_recipients=2))).code == "bound"
    denied(bind((*data[:4], replace(data[4], max_recipients=1))), "recipient_limit")


def test_exact_public_role_cap_and_current_union_cap():
    addresses = tuple(f"recipient-{index}@example.test" for index in range(100))
    data = fixture(envelope=Envelope("sender@example.test", addresses, (), ()))
    assert bind(data).code == "bound"
    envelope = replace(data[0].envelope, cc=("extra@example.test",))
    wire_envelope = {
        "mail_from": envelope.mail_from,
        "to": list(envelope.to),
        "cc": list(envelope.cc),
        "bcc": list(envelope.bcc),
    }
    data = reseal(data, replace(data[0], envelope=envelope, envelope_digest=digest(wire_envelope)))
    denied(bind(data), "recipient_limit")


def test_exact_message_limit_and_oversize_bytes():
    data = fixture()
    assert bind((*data[:4], replace(data[4], max_message_bytes=len(data[1])))).code == "bound"
    denied(
        bind((*data[:4], replace(data[4], max_message_bytes=len(data[1]) - 1))), "message_too_big"
    )


@pytest.mark.parametrize("field", ["Bcc", "bCc", "Resent-Bcc"])
def test_bcc_is_refused_without_stripping_or_rewriting(field):
    mime = wire((f"{field}: hidden@example.test",))
    data = fixture(mime)
    denied(bind(data), "bcc_header")
    assert data[1] == mime
    assert bind(fixture(wire(body=b"Bcc: this is body text\r\n"))).code == "bound"


@pytest.mark.parametrize(
    "headers,code",
    [
        (("Reply-To: other@example.test",), "sender_changed"),
        (("Sender: other@example.test",), "sender_changed"),
        (("Resent-From: sender@example.test",), "sender_changed"),
        (("Resent-Sender: sender@example.test",), "sender_changed"),
        (("From: sender@example.test",), "invalid_mime"),
        (("Subject: duplicate",), "invalid_mime"),
    ],
)
def test_sender_and_singleton_headers(headers, code):
    denied(bind(fixture(wire(headers))), code)


def test_sender_profile_and_optional_reply_to_are_exact():
    data = fixture(
        wire(("Sender: sender@example.test", "Reply-To: reply@example.test")),
        reply_to="reply@example.test",
    )
    assert bind(data).code == "bound"
    denied(bind((*data[:4], replace(data[4], header_from="other@example.test"))), "sender_changed")
    denied(
        bind((*data[:4], replace(data[4], envelope_from="other@example.test"))), "sender_changed"
    )
    denied(bind(fixture(reply_to="reply@example.test")), "sender_changed")
    assert bind(fixture(wire(sender="Display Name <sender@example.test>"))).code == "bound"


def test_sender_quoting_equivalence_does_not_normalize_approved_bytes():
    data = fixture(wire(sender='"sender"@example.test'))
    assert bind(data).code == "bound"
    quoted_policy = replace(data[4], header_from='"sender"@example.test')
    assert bind((*data[:4], quoted_policy)).code == "bound"
    assert bind((*fixture()[:4], quoted_policy)).code == "bound"
    assert data[1] == wire(sender='"sender"@example.test')
    assert bind(data).mime_sha256 != bind(fixture()).mime_sha256


@pytest.mark.parametrize(
    "sender",
    [
        "Sender@example.test",
        "sender@EXAMPLE.test",
        "other@example.test",
        "sender@example.test, second@example.test",
    ],
)
def test_sender_case_and_distinct_mailboxes_still_deny(sender):
    denied(bind(fixture(wire(sender=sender))), "sender_changed")


@pytest.mark.parametrize(
    "replacement",
    [
        b"Subject: Frozen\rInjected: value\r\n",
        b"Subject: Frozen\nInjected: value\r\n",
        b"Subject: Frozen\x00value\r\n",
    ],
)
def test_header_injection_control_bytes_are_refused(replacement):
    raw = wire().replace(b"Subject: Frozen proposal\r\n", replacement)
    denied(bind(fixture(raw)), "header_injection")


def test_valid_folding_is_preserved_and_unix_newlines_are_refused():
    raw = wire().replace(b"Subject: Frozen proposal\r\n", b"Subject: Frozen\r\n\tproposal\r\n")
    assert bind(fixture(raw)).code == "bound"
    denied(bind(fixture(wire().replace(b"\r\n", b"\n"))), "header_injection")


@pytest.mark.parametrize("separator", [b"\r\n\n", b"\r\n\r"])
@pytest.mark.parametrize("location", ["root", "multipart", "embedded", "delivery-status"])
def test_actual_header_separator_cannot_be_hidden_by_a_body_separator(separator, location):
    body = b"Body with a later legal-looking separator.\r\n\r\nStill body.\r\n"
    if location == "root":
        header = wire().split(b"\r\n\r\n", 1)[0]
        raw = header + separator + body
    elif location == "delivery-status":
        raw = wire(
            body=b"Reporting-MTA: dns; example.test"
            + separator
            + b"Final-Recipient: rfc822; first@example.test\r\nAction: delivered\r\n\r\n",
            content_type="message/delivery-status",
        )
    else:
        part = b"Content-Type: text/plain" + separator + body
        raw = (
            multipart([part])
            if location == "multipart"
            else wire(body=part, content_type="message/rfc822")
        )
    data = fixture(raw)
    denied(bind(data), "header_injection")
    assert data[1] == raw


@pytest.mark.parametrize("blank_start", [8191, 8192, 8193])
@pytest.mark.parametrize("separator", [b"\r\n", b"\n", b"\r"])
def test_actual_header_separator_at_feed_chunk_boundary(blank_start, separator):
    header = wire(("X-Pad: ",)).split(b"\r\n\r\n", 1)[0]
    padding = blank_start - len(header) - 2
    header = header.replace(b"X-Pad: ", b"X-Pad: " + b"x" * padding)
    raw = header + b"\r\n" + separator + b"Body\r\n\r\ncontinued\r\n"
    assert raw[blank_start : blank_start + len(separator)] == separator
    data = fixture(raw)
    if separator == b"\r\n":
        assert bind(data).code == "bound"
        assert bind(data).mime_sha256 == hashlib.sha256(raw).hexdigest()
    else:
        denied(bind(data), "header_injection")


def test_legal_header_boundaries_do_not_restrict_body_line_endings():
    body = b"First\nsecond\rthird\r\nfourth\n\nlast\r\n\r\n"
    raw = wire(body=body)
    assert bind(fixture(raw)).code == "bound"
    nested_raw = multipart([b"Content-Type: text/plain\r\n\r\n" + body])
    assert bind(fixture(nested_raw)).code == "bound"
    assert bind(fixture(nested_raw)).mime_sha256 == hashlib.sha256(nested_raw).hexdigest()


def test_delivery_status_uses_legal_blank_block_boundaries():
    raw = wire(
        body=b"Reporting-MTA: dns; example.test\r\n\r\n"
        b"Final-Recipient: rfc822; first@example.test\r\nAction: delivered\r\n\r\n",
        content_type="message/delivery-status",
    )
    assert bind(fixture(raw)).code == "bound"


@pytest.mark.parametrize(
    "raw",
    [
        b"not a MIME message",
        b"From: sender@example.test\r\n",
        wire(content_type='multipart/mixed; boundary="missing"'),
        wire(body=b"%%%\r\n", encoding="base64"),
        wire(("Date: malformed",)),
    ],
)
def test_parser_and_transfer_defects_do_not_bind(raw):
    denied(bind(fixture(raw)), "invalid_mime")


def test_utf8_body_does_not_require_smtputf8_but_raw_header_does():
    body = wire(body="Body with café.\r\n".encode(), encoding="8bit")
    assert bind(fixture(body)).code == "bound"
    raw = wire().replace(b"Subject: Frozen proposal", "Subject: café".encode())
    denied(bind(fixture(raw)), "smtputf8_required")
    assert bind(fixture(raw, smtp_utf8=True)).code == "bound"
    encoded = wire().replace(b"Subject: Frozen proposal", b"Subject: =?utf-8?b?Y2Fmw6k=?=")
    assert bind(fixture(encoded)).code == "bound"


def test_international_local_part_only_under_enabled_profile():
    sender = "sénder@example.test"
    recipient = "réceiver@example.test"
    envelope = Envelope(sender, (recipient,), (), ())
    data = fixture(envelope=envelope, sender=sender, smtp_utf8=True)
    assert bind(data).code == "bound"
    denied(bind((*data[:4], replace(data[4], smtp_utf8=False))), "smtputf8_required")


def test_international_header_does_not_hide_mixed_parser_defects():
    raw = wire(sender="sénder..invalid@example.test")
    denied(bind(fixture(raw, smtp_utf8=True)), "invalid_mime")
    raw = wire().replace(b"Subject: Frozen proposal", b"Subject: \xff")
    denied(bind(fixture(raw, smtp_utf8=True)), "invalid_mime")


def multipart(parts):
    body = b"".join(b"--boundary\r\n" + part + b"\r\n" for part in parts)
    body += b"--boundary--\r\n"
    return wire(body=body, content_type='multipart/mixed; boundary="boundary"')


def test_multipart_count_cap_and_nested_bcc():
    part = b"Content-Type: text/plain\r\n\r\npart"
    assert bind(fixture(multipart([part] * 255))).code == "bound"
    denied(bind(fixture(multipart([part] * 256))), "invalid_mime")
    denied(bind(fixture(multipart([b"Bcc: hidden@example.test\r\n\r\nbody"]))), "bcc_header")


def nested(depth):
    body = b"Content-Type: text/plain\r\n\r\nleaf"
    for index in range(depth - 1):
        boundary = f"depth-{index}".encode()
        body = (
            b'Content-Type: multipart/mixed; boundary="'
            + boundary
            + b'"\r\n\r\n--'
            + boundary
            + b"\r\n"
            + body
            + b"\r\n--"
            + boundary
            + b"--\r\n"
        )
    # Add sender and other headers to the root without adding a MIME level.
    return b"From: sender@example.test\r\n" + body


def test_mime_depth_guard_applies_before_unbounded_recursive_parsing():
    assert bind(fixture(nested(16))).code == "bound"
    denied(bind(fixture(nested(17))), "invalid_mime")
    denied(bind(fixture(nested(1100))), "invalid_mime")


def test_header_budget_is_cumulative_and_exact():
    base = wire(("X-Pad: ",))
    header, body = base.split(b"\r\n\r\n", 1)
    padding = 65536 - len(header) - 4
    exact = header.replace(b"X-Pad: ", b"X-Pad: " + b"x" * padding) + b"\r\n\r\n" + body
    assert bind(fixture(exact)).code == "bound"
    excessive = exact.replace(b"X-Pad: ", b"X-Pad: x", 1)
    denied(bind(fixture(excessive)), "invalid_mime")
    part = b"X-Pad: " + b"x" * 33000 + b"\r\n\r\nbody"
    denied(bind(fixture(multipart([part, part]))), "invalid_mime")


@pytest.mark.parametrize(
    "address",
    [
        "",
        "x" * 255,
        "a\r\nBcc: x@example.test",
        "a\x00@example.test",
        "display <a@example.test>",
        "a@@example.test",
        "a..b@example.test",
        "a@example.test,other@example.test",
        "a@",
        "@example.test",
        "\ud800@example.test",
    ],
)
def test_malformed_envelope_address_is_fixed_error(address):
    with pytest.raises(ValueError, match="^Invalid email proposal input$"):
        Envelope("sender@example.test", (address,), (), ())


@pytest.mark.parametrize(
    "roles",
    [
        ((), (), ()),
        (("a@example.test", "a@example.test"), (), ()),
        (("a@example.test",), ["b@example.test"], ()),
        (tuple(f"a{i}@example.test" for i in range(101)), (), ()),
    ],
)
def test_role_shape_count_and_uniqueness(roles):
    with pytest.raises(ValueError, match="^Invalid email proposal input$"):
        Envelope("sender@example.test", *roles)


@pytest.mark.parametrize(
    "field,value",
    [
        ("connection_revision", True),
        ("connection_revision", 0),
        ("connection_revision", 2_147_483_648),
        ("tenant_id", ""),
        ("profile_digest", "A" * 64),
        ("mime_sha256", _DIGEST + "\n"),
        ("disclosure_evidence_ids", []),
        ("disclosure_evidence_ids", ("x",) * 101),
    ],
)
def test_proposal_exact_field_validation(field, value):
    with pytest.raises(ValueError, match="^Invalid email proposal input$"):
        replace(fixture()[0], **{field: value})


@pytest.mark.parametrize(
    "expiry",
    [
        "2026-02-30T00:00:00Z",
        "2026-12-01T00:00:00.0000001Z",
        "2026-12-01T00:00:00-00:00",
        "2026-12-01T00:00:00+01:00",
        "2026-12-01T00:00:00",
        "2026-12-01T00:00:60Z",
    ],
)
def test_public_expiry_rejects_precision_loss_and_non_utc(expiry):
    with pytest.raises(ValueError, match="^Invalid email proposal input$"):
        replace(fixture()[0], expires_at=expiry)


@pytest.mark.parametrize(
    "value",
    [
        _NOW.replace(tzinfo=None),
        _NOW.astimezone(timezone(timedelta(hours=1))),
        _NOW.replace(fold=1),
        "2026-12-01T00:00:00Z",
    ],
)
def test_explicit_now_must_be_exact_utc_datetime(value):
    with pytest.raises(ValueError, match="^Invalid email proposal input$"):
        bind(fixture(), now=value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_message_bytes", 0),
        ("max_message_bytes", 26_214_401),
        ("max_recipients", 0),
        ("max_recipients", 101),
        ("max_recipients", True),
        ("smtp_utf8", 1),
        ("reply_to", "bad\r\naddress"),
    ],
)
def test_current_profile_limits_are_validated(field, value):
    with pytest.raises(ValueError, match="^Invalid email proposal input$"):
        replace(fixture()[4], **{field: value})


def test_all_shapes_are_revalidated_before_ordinary_denial():
    data = fixture()
    current = replace(data[3], tenant_id="mismatch")
    object.__setattr__(current.recipient_decisions[0], "outcome", "unknown-outcome")
    with pytest.raises(ValueError, match="^Invalid email proposal input$"):
        bind((*data[:3], current, data[4]))
    with pytest.raises(ValueError, match="^Invalid email proposal input$"):
        bind((data[0], bytearray(data[1]), *data[2:]))


def test_immutable_records_and_sanitized_outputs():
    data = fixture()
    result = bind(data)
    for item in (
        data[0],
        data[0].envelope,
        data[2],
        data[3],
        data[4],
        data[3].recipient_decisions[0],
        result,
    ):
        assert not hasattr(item, "__dict__")
        assert "example.test" not in repr(item) and "Frozen body" not in repr(item)
        with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
            item.injected = "change"
    assert "example.test" not in str(asdict(result))
    with pytest.raises(FrozenInstanceError):
        result.qualified_for_runtime = True


@pytest.fixture(params=["docs/contracts", "src/ai_support/data"])
def current_email_registry(request):
    from pathlib import Path

    from ai_support.contracts import ContractRegistry

    return ContractRegistry(Path(__file__).resolve().parents[2] / request.param)


def current_schema_email_case():
    """Independent public fixtures; do not call the production projections."""
    mime = wire(body=b"Current-schema correspondence.\r\n")
    envelope_wire = {
        "mail_from": "sender@example.test",
        "to": ["first@example.test", "second@example.test"],
        "cc": ["second@example.test"],
        "bcc": ["hidden@example.test"],
    }
    proposal_wire = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "proposal_id": "schema-proposal",
        "connection_id": "connection",
        "connection_revision": 2,
        "profile_digest": _DIGEST,
        "mime_artifact_id": "schema-mime-artifact",
        "mime_sha256": hashlib.sha256(mime).hexdigest(),
        "envelope": envelope_wire,
        "envelope_digest": hashlib.sha256(canonical_json(envelope_wire)).hexdigest(),
        "sender_policy_digest": _DIGEST,
        "disclosure_evidence_ids": ["schema-disclosure-evidence"],
        "action_template_id": "action-template",
        "expires_at": "2026-12-01T01:00:00Z",
    }
    envelope = Envelope(
        envelope_wire["mail_from"],
        tuple(envelope_wire["to"]),
        tuple(envelope_wire["cc"]),
        tuple(envelope_wire["bcc"]),
    )
    proposal = EmailProposal(
        **{
            **proposal_wire,
            "envelope": envelope,
            "disclosure_evidence_ids": tuple(proposal_wire["disclosure_evidence_ids"]),
        }
    )
    approved = ApprovalPins(
        hashlib.sha256(canonical_json(proposal_wire)).hexdigest(),
        3,
        _DIGEST,
        _DIGEST,
        _DIGEST,
        "authority",
        4,
        _EXPIRES,
    )
    _, _, _, current, limits = fixture(mime=mime, envelope=envelope)
    return (proposal, mime, approved, current, limits), envelope_wire, proposal_wire


def test_current_schema_public_proposal_and_envelope_match_approved_hashes(current_email_registry):
    data, envelope_wire, proposal_wire = current_schema_email_case()
    current_email_registry.validate("EmailEnvelope", envelope_wire)
    current_email_registry.validate("EmailProposal", proposal_wire)
    result = bind(data)
    assert result.code == "bound"
    assert result.proposal_sha256 == data[2].proposal_sha256 == digest(proposal_wire)
    assert result.envelope_digest == proposal_wire["envelope_digest"] == digest(envelope_wire)
    assert result.mime_sha256 == proposal_wire["mime_sha256"]
    assert result.qualified_for_runtime is False
    changed_public = {**proposal_wire, "mime_artifact_id": "different-approved-artifact"}
    current_email_registry.validate("EmailProposal", changed_public)
    mismatched = replace(data[2], proposal_sha256=digest(changed_public))
    denied(bind((*data[:2], mismatched, *data[3:])), "proposal_changed")


@pytest.mark.parametrize("location", ["proposal", "envelope", "nested-envelope"])
def test_current_schema_email_public_objects_reject_extra_fields(current_email_registry, location):
    _, envelope_wire, proposal_wire = current_schema_email_case()
    if location == "envelope":
        definition, value = "EmailEnvelope", {**envelope_wire, "private_phase": "prepared"}
    elif location == "nested-envelope":
        definition = "EmailProposal"
        value = {**proposal_wire, "envelope": {**envelope_wire, "private_phase": "prepared"}}
    else:
        definition, value = "EmailProposal", {**proposal_wire, "journal_revision": 0}
    with pytest.raises(ValueError, match="^Contract rejected$"):
        current_email_registry.validate(definition, value)


@pytest.mark.parametrize("part_count", [1, 2])
@pytest.mark.parametrize("excess", [0, 1, 2])
def test_headerless_part_separators_count_toward_cumulative_header_limit(part_count, excess):
    body = b"--boundary\r\n\r\nbody\r\n" * part_count + b"--boundary--\r\n"
    base = wire(("X-Pad: ",), body=body, content_type='multipart/mixed; boundary="boundary"')
    header, payload = base.split(b"\r\n\r\n", 1)
    total_header_bytes = 65536 + excess
    part_separator_bytes = part_count * len(b"\r\n")
    root_header_bytes = total_header_bytes - part_separator_bytes
    padding = root_header_bytes - len(header) - len(b"\r\n\r\n")
    raw = header.replace(b"X-Pad: ", b"X-Pad: " + b"x" * padding) + b"\r\n\r\n" + payload
    assert len(raw.split(b"\r\n\r\n", 1)[0]) + 4 == root_header_bytes
    assert root_header_bytes + part_separator_bytes == total_header_bytes
    data = fixture(raw)
    result = bind(data)
    if excess:
        denied(result, "invalid_mime")
    else:
        assert result.code == "bound"
        assert result.mime_sha256 == hashlib.sha256(raw).hexdigest()
        assert result.byte_count == len(raw)
    assert data[1] == raw
