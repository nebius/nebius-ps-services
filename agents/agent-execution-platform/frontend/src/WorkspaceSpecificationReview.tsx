import { useState } from "react";
import {
  assessmentCommand,
  namedAnchors,
} from "./lib/workspace-specifications";
import type {
  AnchorChoice,
  Assessment,
  AssessmentBody,
  FinalReview,
  ReadinessPreview,
  ReviewAnchor,
} from "./lib/workspace-specifications";

function AnchorPicker({
  label,
  choices,
  value,
  onChange,
}: {
  label: string;
  choices: AnchorChoice[];
  value: string[];
  onChange: (value: string[]) => void;
}) {
  const [choice, setChoice] = useState("");
  return (
    <div>
      <label>
        {label}
        <select
          value={choice}
          onChange={(event) => setChoice(event.target.value)}
        >
          <option value="">Choose a named source reference</option>
          {choices.map((item) => (
            <option key={item.key} value={item.key}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        disabled={!choice || value.includes(choice) || value.length >= 64}
        onClick={() => {
          onChange([...value, choice]);
          setChoice("");
        }}
      >
        Add {label.toLowerCase()}
      </button>
      <ol>
        {value.map((key, index) => (
          <li key={key}>
            {choices.find((item) => item.key === key)?.label}
            <button
              type="button"
              onClick={() => onChange(value.filter((_, at) => at !== index))}
            >
              Remove {label.toLowerCase()} {index + 1}
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
}

type NarrativeInput = { text: string; anchors: string[] };
type QuestionInput = NarrativeInput & {
  id: string;
  answer: NarrativeInput | null;
};
type DispositionInput = {
  requirement_id: string;
  disposition: "" | FinalReview["dispositions"][number]["disposition"];
  rationale: string;
  replacements: string[];
};

export function FinalReviewEditor({
  preview,
  disabled,
  onSubmit,
}: {
  preview: ReadinessPreview;
  disabled: boolean;
  onSubmit: (body: AssessmentBody) => void;
}) {
  const choices = namedAnchors(preview);
  const requirements = [
    ...new Set(
      preview.inventory.requirements.map((item) => item.requirement_id),
    ),
  ];
  const [dispositions, setDispositions] = useState<DispositionInput[]>(() =>
    requirements.map((id) => ({
      requirement_id: id,
      disposition: "",
      rationale: "",
      replacements: [],
    })),
  );
  const [questions, setQuestions] = useState<QuestionInput[]>([]);
  const [dependencies, setDependencies] = useState<NarrativeInput[]>([]);
  const [statement, setStatement] = useState<NarrativeInput>({
    text: "",
    anchors: [],
  });
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const anchors = (keys: string[]): ReviewAnchor[] =>
    keys.map((key) => {
      const item = choices.find((option) => option.key === key);
      if (!item) throw new Error("Unavailable named anchor");
      return item.anchor;
    });
  function finish() {
    if (disabled || !confirmed || choices.length === 0) return;
    try {
      const body = assessmentCommand(preview, {
        dispositions: dispositions.map((item) => {
          if (item.disposition === "")
            throw new Error("Choose every disposition");
          return {
            requirement_id: item.requirement_id,
            disposition: item.disposition,
            rationale: item.disposition === "included" ? null : item.rationale,
            replacement_requirement_ids:
              item.disposition === "superseded" ? item.replacements : [],
          };
        }),
        questions: questions.map((item) => ({
          question_id: item.id,
          text: item.text,
          anchors: anchors(item.anchors),
          answer:
            item.answer === null
              ? null
              : {
                  text: item.answer.text,
                  anchors: anchors(item.answer.anchors),
                },
        })),
        external_normative_dependencies: dependencies.map((item) => ({
          description: item.text,
          anchors: anchors(item.anchors),
        })),
        review_statement: {
          text: statement.text,
          anchors: anchors(statement.anchors),
        },
      });
      setError("");
      onSubmit(body);
    } catch {
      setError(
        "Choose each disposition and required named references. Keep text nonempty and at most 2,048 Unicode characters, the command at most 64 KiB, and questions/dependencies and total references at most 64. Invalid values are not trimmed.",
      );
    }
  }
  return (
    <section aria-label="Final readiness review">
      <h5>Explicit final human review</h5>
      <p>
        Review included scope, completeness, decisions, assumptions and
        self-contained acceptance definitions. Authored delivery labels are not
        evidence of completed work.
      </p>
      <p>
        Submitting creates one immutable final assessment. A blocked or mistaken
        assessment requires a new proposal.
      </p>
      {error && <p role="alert">{error}</p>}
      <fieldset disabled={disabled || choices.length === 0}>
        <legend>Requirement decisions</legend>
        {dispositions.map((item, index) => (
          <div key={item.requirement_id}>
            <label>
              Disposition for {item.requirement_id}
              <select
                value={item.disposition}
                onChange={(event) =>
                  setDispositions(
                    dispositions.map((row, at) =>
                      at === index
                        ? {
                            ...row,
                            disposition: event.target
                              .value as DispositionInput["disposition"],
                          }
                        : row,
                    ),
                  )
                }
              >
                <option value="">Choose a disposition</option>
                <option value="included">Included</option>
                <option value="deferred">Deferred</option>
                <option value="rejected">Rejected</option>
                <option value="superseded">Superseded</option>
              </select>
            </label>
            {item.disposition && item.disposition !== "included" && (
              <label>
                Rationale for {item.requirement_id}
                <textarea
                  value={item.rationale}
                  onChange={(event) =>
                    setDispositions(
                      dispositions.map((row, at) =>
                        at === index
                          ? { ...row, rationale: event.target.value }
                          : row,
                      ),
                    )
                  }
                />
              </label>
            )}
            {item.disposition === "superseded" && (
              <label>
                Replacements for {item.requirement_id}
                <select
                  multiple
                  value={item.replacements}
                  onChange={(event) =>
                    setDispositions(
                      dispositions.map((row, at) =>
                        at === index
                          ? {
                              ...row,
                              replacements: Array.from(
                                event.target.selectedOptions,
                                (option) => option.value,
                              ),
                            }
                          : row,
                      ),
                    )
                  }
                >
                  {requirements
                    .filter((id) => id !== item.requirement_id)
                    .map((id) => (
                      <option key={id} value={id}>
                        {id}
                      </option>
                    ))}
                </select>
              </label>
            )}
          </div>
        ))}
        <h6>Questions</h6>
        {questions.map((item, index) => {
          const update = (value: QuestionInput) =>
            setQuestions(
              questions.map((row, at) => (at === index ? value : row)),
            );
          return (
            <fieldset key={index}>
              <legend>Question {index + 1}</legend>
              <label>
                Question ID {index + 1}
                <input
                  value={item.id}
                  onChange={(event) =>
                    update({ ...item, id: event.target.value })
                  }
                />
              </label>
              <label>
                Question text {index + 1}
                <textarea
                  value={item.text}
                  onChange={(event) =>
                    update({ ...item, text: event.target.value })
                  }
                />
              </label>
              <AnchorPicker
                label={`Question ${index + 1} reference`}
                choices={choices}
                value={item.anchors}
                onChange={(value) => update({ ...item, anchors: value })}
              />
              <label>
                <input
                  type="checkbox"
                  checked={item.answer !== null}
                  onChange={(event) =>
                    update({
                      ...item,
                      answer: event.target.checked
                        ? { text: "", anchors: [] }
                        : null,
                    })
                  }
                />
                Question {index + 1} has an answer
              </label>
              {item.answer !== null && (
                <>
                  <label>
                    Answer text {index + 1}
                    <textarea
                      value={item.answer.text}
                      onChange={(event) =>
                        update({
                          ...item,
                          answer: { ...item.answer!, text: event.target.value },
                        })
                      }
                    />
                  </label>
                  <AnchorPicker
                    label={`Answer ${index + 1} reference`}
                    choices={choices}
                    value={item.answer.anchors}
                    onChange={(value) =>
                      update({
                        ...item,
                        answer: { ...item.answer!, anchors: value },
                      })
                    }
                  />
                </>
              )}
              <button
                type="button"
                onClick={() =>
                  setQuestions(questions.filter((_, at) => at !== index))
                }
              >
                Remove question {index + 1}
              </button>
            </fieldset>
          );
        })}
        <button
          type="button"
          disabled={questions.length + dependencies.length >= 64}
          onClick={() =>
            setQuestions([
              ...questions,
              { id: "", text: "", anchors: [], answer: null },
            ])
          }
        >
          Add question
        </button>
        <h6>External normative dependencies</h6>
        <p>
          Declare unresolved external requirements, including plain-text
          references. Markdown links are not automatically classified.
        </p>
        {dependencies.map((item, index) => (
          <fieldset key={index}>
            <legend>Dependency {index + 1}</legend>
            <label>
              Dependency description {index + 1}
              <textarea
                value={item.text}
                onChange={(event) =>
                  setDependencies(
                    dependencies.map((row, at) =>
                      at === index ? { ...row, text: event.target.value } : row,
                    ),
                  )
                }
              />
            </label>
            <AnchorPicker
              label={`Dependency ${index + 1} reference`}
              choices={choices}
              value={item.anchors}
              onChange={(value) =>
                setDependencies(
                  dependencies.map((row, at) =>
                    at === index ? { ...row, anchors: value } : row,
                  ),
                )
              }
            />
            <button
              type="button"
              onClick={() =>
                setDependencies(dependencies.filter((_, at) => at !== index))
              }
            >
              Remove dependency {index + 1}
            </button>
          </fieldset>
        ))}
        <button
          type="button"
          disabled={questions.length + dependencies.length >= 64}
          onClick={() =>
            setDependencies([...dependencies, { text: "", anchors: [] }])
          }
        >
          Add external dependency
        </button>
        <label>
          Human review statement
          <textarea
            value={statement.text}
            onChange={(event) =>
              setStatement({ ...statement, text: event.target.value })
            }
          />
        </label>
        <AnchorPicker
          label="Review statement reference"
          choices={choices}
          value={statement.anchors}
          onChange={(value) => setStatement({ ...statement, anchors: value })}
        />
        <label>
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(event) => setConfirmed(event.target.checked)}
          />
          I understand this final assessment is immutable and corrections
          require a new proposal.
        </label>
        <button type="button" disabled={!confirmed} onClick={finish}>
          Submit final assessment
        </button>
      </fieldset>
    </section>
  );
}

export function AssessmentDetails({
  value,
  preview,
}: {
  value: Assessment;
  preview: ReadinessPreview | null;
}) {
  const choices = preview ? namedAnchors(preview) : [];
  const references = (anchors: ReviewAnchor[]) => (
    <ul>
      {anchors.map((anchor, index) => (
        <li key={index}>
          {choices.find(
            (item) =>
              item.anchor.document === anchor.document &&
              item.anchor.start_byte === anchor.start_byte &&
              item.anchor.end_byte === anchor.end_byte,
          )?.label ??
            `${anchor.document} source reference; load the exact preview for its name`}
        </li>
      ))}
    </ul>
  );
  return (
    <section aria-label="Stored final assessment">
      <h5>Immutable final assessment {value.assessment_id}</h5>
      <p>
        Reviewer: {value.reviewer.principal_id}. Recorded: {value.created_at}.
      </p>
      <p>
        {value.blocking_codes.length
          ? `Blocked: ${value.blocking_codes.join(" · ")}`
          : "Clear assessment. Acceptance is a separate decision."}
      </p>
      <ul>
        {value.review.dispositions.map((item) => (
          <li key={item.requirement_id}>
            {item.requirement_id}: {item.disposition}
            {item.rationale !== null && ` · ${item.rationale}`}
            {item.replacement_requirement_ids.length > 0 &&
              ` · Replacements: ${item.replacement_requirement_ids.join(", ")}`}
          </li>
        ))}
      </ul>
      <ul>
        {value.review.questions.map((item) => (
          <li key={item.question_id}>
            {item.question_id}: {item.text}
            {references(item.anchors)}
            {item.answer === null ? (
              "Unanswered"
            ) : (
              <>
                {`Answer: ${item.answer.text}`}
                {references(item.answer.anchors)}
              </>
            )}
          </li>
        ))}
      </ul>
      <ul>
        {value.review.external_normative_dependencies.map((item, index) => (
          <li key={index}>
            {item.description}
            {references(item.anchors)}
          </li>
        ))}
      </ul>
      <p>Human review statement: {value.review.review_statement.text}</p>
      {references(value.review.review_statement.anchors)}
    </section>
  );
}
