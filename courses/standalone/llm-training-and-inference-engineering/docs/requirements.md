<!-- markdownlint-disable MD001 MD024 -->
<!-- maintain-project-specs:requirements:start schema=maintain-project-specs/requirements-v2 -->
# Project Requirements

<!-- REQUIREMENT: REQ-001 status=satisfied priority=P0 type=feature -->
### REQ-001: Independent conceptual textbook

#### User Story

A reader who has used a text prompt can learn how a large language model is
trained and served, then reason about a change in its output, memory or timing.

#### Acceptance Criteria

- AC-001: Deliver one offline textbook titled LLM Training and Inference Engineering.
- AC-002: Teach the full journey from training data to an operating service.
  Keep each topic family together and introduce its simpler ideas first.
- AC-003: Explain difficult mechanisms with original, concrete worked examples,
  plain English and small diagrams. Trace one prompt through prefill and decode.
  Develop quantization from rounding through calibration and advanced methods.
- AC-004: Verify technical claims against primary sources and conduct separate
  technical and English-language reviews of the complete text.
- AC-005: Trace the same tokens through causal training, prompt processing and
  generation. Identify the work, stored state and output unique to each.
- AC-006: Use a worked device-memory budget and a joint distribution of
  input and output lengths to reason about batching, precision, topology,
  engine selection and user-visible latency under changing traffic.
- AC-007: Explain the connected engineering decisions across model selection,
  accelerators, runtimes, modalities, measurement and production operations.
  Define terms in the lesson where the reader first needs them.

#### Negative Criteria

- NC-001: Exclude labs, formulas, setup tasks and cross-course dependencies.

#### Validation Method

Read the assembled course offline and follow the worked examples.

#### Test Method

Check publication freshness, navigable headings, source parity and diagram fit.

#### Evaluation Method

Record the findings and dispositions of the technical and language reviews.

<!-- /REQUIREMENT: REQ-001 -->
<!-- maintain-project-specs:requirements:end -->
<!-- markdownlint-enable MD001 MD024 -->
