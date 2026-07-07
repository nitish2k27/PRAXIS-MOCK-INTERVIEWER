import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { RoundReport } from "../lib/api";
import RoundSection from "./RoundSection";

function makeRound(overrides: Partial<RoundReport> = {}): RoundReport {
  return {
    round_type: "system_design",
    round_label: "System Design",
    score: 0.72,
    band: "lean hire",
    per_competency: [
      { name: "requirements", score: 0.9, evidence: "Clarified scope first." },
      { name: "scalability", score: null, evidence: "" },
    ],
    transcript: [
      {
        seq: 0,
        speaker: "interviewer",
        text: "Design a rate limiter.",
        intent: null,
        scores: null,
      },
      {
        seq: 1,
        speaker: "candidate",
        text: "Token bucket.",
        intent: "answer",
        scores: null,
      },
    ],
    ...overrides,
  };
}

describe("RoundSection", () => {
  it("renders the round label, score, band, dimensions, evidence and transcript", () => {
    render(<RoundSection round={makeRound()} defaultOpen />);

    expect(screen.getByText("System Design")).toBeInTheDocument();
    expect(screen.getByTestId("round-band")).toHaveTextContent("lean hire");
    expect(screen.getByText("72%")).toBeInTheDocument(); // round score
    expect(screen.getByText("requirements")).toBeInTheDocument();
    expect(screen.getByText("90%")).toBeInTheDocument();
    expect(screen.getByText(/Clarified scope first/)).toBeInTheDocument();
    // Transcript rendered.
    expect(screen.getByText(/Design a rate limiter/)).toBeInTheDocument();
    expect(screen.getByText(/Token bucket/)).toBeInTheDocument();
  });

  it("shows a dash for an unscored round header", () => {
    render(
      <RoundSection
        round={makeRound({
          score: null,
          per_competency: [{ name: "requirements", score: 0.9, evidence: "" }],
        })}
        defaultOpen
      />,
    );
    expect(screen.getByText("—")).toBeInTheDocument(); // only the round header score
  });
});
