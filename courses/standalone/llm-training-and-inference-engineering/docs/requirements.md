<!-- markdownlint-disable MD001 MD024 -->
<!-- maintain-project-specs:requirements:start schema=maintain-project-specs/requirements-v2 -->
# Project Requirements

<!-- REQUIREMENT: REQ-001 status=satisfied priority=P0 type=feature -->
### REQ-001: Independent conceptual textbook

#### User Story

AI researchers and engineers can trace how a large language model is
trained and served, then diagnose changes in its output, memory use or latency.

#### Acceptance Criteria

- AC-001: Deliver one offline textbook titled
  *An Intuitive Guide to LLM Training and Inference* in the existing course
  directory. Before “Start here,” introduce its purpose and show readers
  how the lessons build intuition through worked examples.
- AC-002: Teach the full journey from training data to an operating service.
  Keep each topic family together and introduce its simpler ideas first.
- AC-003: Explain difficult mechanisms with original, concrete worked examples,
  plain English and small diagrams. Trace one prompt through prefill and decode.
  Develop quantization from rounding through calibration and advanced methods.
- AC-004: Verify technical claims against primary sources and conduct separate
  technical and English-language reviews of the complete text. Ground each
  example in the actual mechanism, identify assumptions that change its
  outcome and use terminology consistently across lessons and diagrams.
- AC-005: Trace the same tokens through causal training, prompt processing and
  generation. Identify the work, stored state and output unique to each.
  In Lesson 1, distinguish reading a fact supplied by the app from reasoning
  with facts in the prompt while the model’s weights stay fixed.
- AC-006: Use a worked device-memory budget and a joint distribution of
  input and output lengths to reason about batching, precision, topology,
  engine selection and user-visible latency under changing traffic.
- AC-007: Explain the connected engineering decisions across model selection,
  accelerators, runtimes, modalities, measurement and production operations.
  Define terms in the lesson where the reader first needs them. Show how a
  tokenizer uses the same vocabulary to encode a prompt and decode generated
  token IDs, and explain how the next token is selected.
- AC-008: Open each of the 30 numbered lessons with a descriptive title and
  one short, action-oriented Objective. Emphasize the main concept and match
  the title and objective exactly in the syllabus.
- AC-009: In Lesson 1, explain why a foundation model can serve as a starting
  point for many tasks. Compare it with a task-specific model and show how
  specialization in one field can coexist with reuse across tasks. Explain
  how these distinctions guide model selection.
- AC-010: Give each subject a direct heading before the explanation. Keep
  related concepts together. State simple distinctions briefly and work through
  difficult mechanisms intuitively, including what a query seeks, how keys
  match it, what values contribute and which state survives a decoding step.
- AC-011: End every subject with a practical Quiz, an immediately available
  collapsible worked answer and concise Tips about an engineering decision,
  diagnostic or pitfall. Keep this order throughout the textbook.
- AC-012: Place explanatory diagrams beside the subjects they clarify. Check
  their meaning, legibility and consistency. Align the contents and in-lesson
  links with the headings and verify navigation and public references.

#### Negative Criteria

- NC-001: Exclude labs, formulas, setup tasks and cross-course dependencies.
- NC-002: Use original material and public references throughout the package.

#### Validation Method

Read the assembled course offline and follow the worked examples.

#### Test Method

Check publication freshness, navigable headings, source parity and diagram fit.

#### Evaluation Method

Record the findings and dispositions of the technical and language reviews.

<!-- /REQUIREMENT: REQ-001 -->
<!-- maintain-project-specs:requirements:end -->
<!-- markdownlint-enable MD001 MD024 -->
