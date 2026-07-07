import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Report } from "../lib/api";
import ReportView from "./ReportView";

function makeReport(overrides: Partial<Report> = {}): Report {
  return {
    session_id: "s1",
    overall_band: "lean hire",
    round_score: 0.68,
    per_competency: [
      { name: "leadership", score: 0.8, evidence: "I led a launch." },
      { name: "teamwork", score: 0.5, evidence: "" },
    ],
    strengths: ["clear ownership"],
    gaps: ["few specifics"],
    remediation: ["practice STAR"],
    transcript: [],
    ...overrides,
  };
}

describe("ReportView", () => {
  it("renders band, round score, competencies and lists", () => {
    render(<ReportView report={makeReport()} />);

    expect(screen.getByTestId("report-band")).toHaveTextContent("lean hire");
    expect(screen.getByText("68")).toBeInTheDocument();
    expect(screen.getByText("leadership")).toBeInTheDocument();
    expect(screen.getByText("80%")).toBeInTheDocument();
    expect(screen.getByText(/I led a launch/)).toBeInTheDocument();
    expect(screen.getByText("clear ownership")).toBeInTheDocument();
    expect(screen.getByText("practice STAR")).toBeInTheDocument();
  });

  it("handles an incomplete round with no score", () => {
    render(
      <ReportView
        report={makeReport({
          overall_band: "incomplete",
          round_score: null,
          per_competency: [],
        })}
      />,
    );
    expect(screen.getByTestId("report-band")).toHaveTextContent("incomplete");
    expect(screen.getByText("No competencies scored.")).toBeInTheDocument();
  });
});
