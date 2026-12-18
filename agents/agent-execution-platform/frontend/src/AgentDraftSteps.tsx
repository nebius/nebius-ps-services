import { useEffect, useRef } from "react";

const steps = [
  ["purpose", "Purpose"],
  ["capabilities", "Capabilities"],
  ["review", "Review"],
] as const;

export function AgentDraftSteps({
  step,
  label,
}: {
  step: (typeof steps)[number][0];
  label: string;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const previous = useRef(step);
  useEffect(() => {
    if (previous.current !== step) heading.current?.focus();
    previous.current = step;
  }, [step]);
  const index = steps.findIndex(([value]) => value === step);
  return (
    <>
      <ol className="draft-steps" aria-label={label}>
        {steps.map(([value, title]) => (
          <li key={value} aria-current={value === step ? "step" : undefined}>
            {title}
          </li>
        ))}
      </ol>
      <h5 ref={heading} tabIndex={-1}>
        {steps[index]![1]} (step {index + 1} of {steps.length})
      </h5>
    </>
  );
}
