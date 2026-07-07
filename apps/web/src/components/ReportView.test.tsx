import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Report, RoundReport } from "../lib/api";
import ReportView from "./ReportView";

function makeRound(overrides: Partial<RoundReport> = {}): RoundReport {
  return {
    round_type: "hr",
    round_label: "HR / Behavioral",
    score: 0.68,
    band: "lean hire",
    per_competency: [
      { name: "leadership", score: 0.8, evidence: "I led a launch." },
      { name: "teamwork", score: 0.5, evidence: "" },
    ],
    transcript: [],
    ...overrides,
  };
}

function makeReport(overrides: Partial<Report> = {}): Report {
  return {
    session_id: "s1",
    overall_band: "lean hire",
    overall_score: 0.7,
    summary: "Solid across both rounds.",
    strengths: ["clear ownership"],
    gaps: ["few specifics"],
    remediation: ["practice STAR"],
    rounds: [
      makeRound({
        round_type: "system_design",
        round_label: "System Design",
        score: 0.72,
        per_competency: [
          { name: "requirements", score: 0.9, evidence: "Token bucket." },
        ],
      }),
      makeRound(),
    ],
    ...overrides,
  };
}

describe("ReportView", () => {
  it("renders overall band/score, summary, and per-round sections", () => {
    render(<ReportView report={makeReport()} />);

    expect(screen.getByTestId("report-band")).toHaveTextContent("lean hire");
    expect(screen.getByText("70")).toBeInTheDocument(); // overall score
    expect(screen.getByText(/Solid across both rounds/)).toBeInTheDocument();
    // One collapsible section per round.
    expect(screen.getAllByTestId("round-section")).toHaveLength(2);
    expect(screen.getByText("System Design")).toBeInTheDocument();
    expect(screen.getByText("HR / Behavioral")).toBeInTheDocument();
    // First round is open by default → its dimension + evidence render.
    expect(screen.getByText("requirements")).toBeInTheDocument();
    expect(screen.getByText(/Token bucket/)).toBeInTheDocument();
    // Cross-round lists.
    expect(screen.getByText("clear ownership")).toBeInTheDocument();
    expect(screen.getByText("practice STAR")).toBeInTheDocument();
  });

  it("handles a report with no rounds and no overall score", () => {
    render(
      <ReportView
        report={makeReport({
          overall_band: "incomplete",
          overall_score: null,
          rounds: [],
        })}
      />,
    );
    expect(screen.getByTestId("report-band")).toHaveTextContent("incomplete");
    expect(screen.getByText("No rounds recorded.")).toBeInTheDocument();
  });
});
