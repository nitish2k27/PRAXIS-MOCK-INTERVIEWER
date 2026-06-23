import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { Me } from "../lib/api";
import VoiceTest from "./VoiceTest";

const user: Me = {
  id: "u1",
  email: "candidate@example.com",
  name: null,
  provider: "google",
};

describe("VoiceTest", () => {
  it("renders idle controls without touching mic or socket", () => {
    render(
      <MemoryRouter>
        <VoiceTest user={user} />
      </MemoryRouter>,
    );

    expect(screen.getByText("Praxis · Voice test")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Stop" })).toBeDisabled();
    expect(screen.getByText("Idle")).toBeInTheDocument();
    expect(screen.getByText("No turns yet.")).toBeInTheDocument();
  });
});
