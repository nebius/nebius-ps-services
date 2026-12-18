# Private email proposal and SMTP submission kernels

The proposal binder and SMTP transition helper are pure source components for the
[SMTP email contract](smtp-email.md). They inspect supplied values and return
binding results or proposed journal transitions. They perform no transport,
credential lookup, approval authentication, quota reservation or durable write.
Both return `qualified_for_runtime=False`.

## Authority and ownership

`ApprovalPins` and `CurrentEmailPins` are caller-supplied snapshots. Matching their
identifiers, revisions and digests establishes correspondence between those
values; it does not authenticate their producer or establish current authority.
A successful binding is neither a submission effect nor a reusable delivery
capability. The owner must supply authentic, current inputs and retain the exact
approved MIME bytes, envelope and immutable connection/profile revision.

The SMTP owner supplies an already bound proposal and observations from the same
fenced transport attempt. It must persist every proposed journal revision and win
the durable compare-and-swap (CAS) before executing any returned command. The
helper cannot perform or verify that CAS, authenticate an observation, or prove
worker and socket quiescence.

## Proposal binding API

The private API is defined in
[proposal_binding.py](../../../src/ai_support/email_effects/proposal_binding.py):

```python
def _bind_email_proposal(
    proposal: EmailProposal,
    *,
    mime: bytes,
    approved: ApprovalPins,
    current: CurrentEmailPins,
    limits: EmailLimits,
    now: datetime,
) -> EmailBindingResult:
    ...
```

`EmailProposal` includes the envelope, MIME artifact/hash, immutable connection
revision/profile, sender-policy digest, disclosure evidence, action template and
expiry. The binder joins the complete proposal hash, original MIME hash and
envelope digest to the supplied approval and current pins. It checks scope,
credential generation, policies, template, disclosure, authority revision/state
and the earliest supplied expiry. `now` must be an exact UTC `datetime` with
`fold=0`; the binder does not read a clock.

The recipient set is the deduplicated To/Cc/Bcc envelope union in first-seen order,
preserving address spelling. Every recipient needs exactly one supplied decision
under the current recipient-policy digest, with no missing or extra decision.
Denied or unavailable recipients refuse binding. Sender mailbox components and
envelope sender must match the selected limits. MIME is parsed for validation;
the frozen bytes used for hashing are never rewritten or reserialized.

| Bound | Maximum |
| --- | --- |
| Original MIME bytes | 25 MiB (26,214,400 bytes); the supplied limit may be lower |
| Cumulative MIME headers | 64 KiB (65,536 bytes), including every terminating CRLF separator, even for a headerless part |
| Parser nesting depth | 16 |
| Constructed MIME parts | 256 |
| Unique envelope recipients | 100; the supplied limit may be lower |

Header and separator validation covers nested parts. Bare CR/LF separators,
malformed headers, forbidden controls and parser defects refuse binding. Bcc and
Resent-Bcc headers are forbidden in every part. Root From is required; Sender and
Reply-To must agree with the selected sender policy, and Resent-From/Resent-Sender
are refused. Non-ASCII addresses or headers require the supplied SMTPUTF8 flag;
this flag does not prove relay negotiation.

Success returns `code="bound"`, proposal/MIME/envelope digests, ordered recipient
digests and the original byte count. Ordinary mismatches return a denial code
without MIME or recipient data. Malformed input raises `ValueError` with the fixed
message `Invalid email proposal input`.

## SMTP transition API

The private API is defined in
[submission_state.py](../../../src/ai_support/email_effects/submission_state.py):

```python
def _smtp_transition(state, event, *, limits, now):
    ...
```

Inputs are `SmtpState`, `Observation` and `SmtpLimits`. `SmtpTransition` contains
the result code, proposed state, command and `journal_before_command` flag. The
flag is true whenever a command is returned; a false flag or `next_command="none"`
does not prove that a revision was committed or a socket was closed. Every
transition has `may_retry=False` and `qualified_for_runtime=False`.

Observations must match the attempt ID, dispatch generation and expected journal
revision. Stale or duplicate observations emit no command. Supplied timestamps
must be concrete standard-library datetimes with a valid zero-offset timezone;
caller-defined datetime/timezone adapters are refused. Malformed values raise
`ValueError` with the fixed message `email_submission_state_invalid`.

| Supplied timing limit | Allowed integer seconds |
| --- | --- |
| Connection | 1–60 |
| Each later phase | 1–120 |
| Entire attempt | 1–600 |

Each phase deadline is the earlier of its phase limit and the original attempt's
total deadline. Advancing phases never renews the total attempt clock. The caller
supplies `now`; the helper performs no waiting or clock reads.

The ordinary sequence proposes connect, authenticate, MAIL and each RCPT command.
The owner must supply verified TLS and authentication observations; their names
alone establish neither property. Every recipient must receive an accepted 2xx
reply before the state reaches `recipients_validated`. Any recipient refusal
stops the attempt before DATA. Each recipient reply must name the exact next
recipient digest. A separate `begin_data` transition proposes DATA with
`submission_started`, which the owner must journal before that command. Only reply
**354** permits a body
command; an unrelated 2xx or 3xx cannot authorize body transmission.

| Terminal state | Meaning |
| --- | --- |
| `accepted_by_server` | A concrete final DATA 2xx reply records relay acceptance, not recipient delivery |
| `rejected_before_acceptance` | A known refusal, including a final DATA 4xx/5xx, or an interruption before DATA records no relay acceptance |
| `outcome_unknown` | Cancellation, failure or deadline at `submission_started` or `body_pending` leaves acceptance uncertain |

A correctly fenced concrete final DATA reply remains known evidence even when it
arrives after the deadline: before a terminal outcome has been recorded, it
records acceptance or refusal without another command. Once terminal, the outcome
is sticky; a later reply cannot change even `outcome_unknown` or trigger a retry.
Lost QUIT replies cannot downgrade recorded acceptance.

Uncertain DATA mode emits no RSET: those bytes could become message content.
Before DATA, an interruption proposes `rset_close` only from the known idle
`recipients_validated` state; pending TLS, authentication, MAIL or RCPT replies do
not establish safe command mode. Explicit known refusals can propose
`rset_close`. The owner must close the exact socket and prove quiescence separately.
No transition authorizes automatic resend, including after a transient 4xx reply
or an unknown outcome.

## Source evidence

The current focused source suites pass **550 cases**: 146
[proposal-binding cases](../../../tests/unit/test_email_proposal_binding.py) and
404 [SMTP-state cases](../../../tests/unit/test_email_submission_state.py).
Coverage includes public-schema/hash correspondence, exact sender/recipient
binding, fencing, deadlines, late replies and uncertainty. Six separator-budget
boundary controls retained meaningful failing and passing cases before a two-line
cumulative-cap repair; all six pass afterward. Independent static rereview found
no remaining material findings in that repair.

## Installed component evidence

The ordinary source-distribution-to-wheel build and a fresh offline installation
preserve three Email files byte-for-byte with current source: the package
initializer, proposal binder and SMTP transition module. Isolated Python outside
the checkout imports these modules only from the installed environment.

Two installed positive paths bind exact frozen MIME/envelope/recipient inputs and
complete a two-recipient sequence of nine fenced SMTP transitions. Two denial
controls reject changed MIME and refuse body transmission after a DATA 250 reply;
a terminal control preserves accepted relay state without another command or
retry. All inputs are synthetic supplied snapshots, with no external I/O attempts
and all qualification flags false. Archive and installed-resource checks also
verify the runtime lock, three catalogs and 26 support-instruction files.

## Remaining integration

These results establish source and selected installed pure-component behavior.
Transport and TLS, authenticated approval/current snapshot producers, the durable
database journal/CAS, exact socket quiescence, full installed application and
runtime qualification remain unproven. Full-feature delivery remains unassessed.
These kernels establish no delivery, current external authority or permission to
retry.
