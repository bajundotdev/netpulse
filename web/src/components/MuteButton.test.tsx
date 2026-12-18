import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import MuteButton from "./MuteButton";
import type { DeviceStatus, LiveDevice } from "@/types";

vi.mock("@/state/MuteContext", async () => await import("@/test/mockMutes"));

const dev = (status: DeviceStatus) => ({ id: 3, status }) as LiveDevice;

describe("MuteButton", () => {
  it("is hidden unless the device is Down", () => {
    render(<MuteButton device={dev("UP")} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("toggles mute", async () => {
    render(<MuteButton device={dev("DOWN")} />);
    const btn = screen.getByRole("button", { name: "Mute alarm" });
    expect(btn).not.toHaveAttribute("aria-pressed");
    expect(btn).toHaveAttribute("data-variant", "outline");
    await userEvent.click(btn);
    const after = screen.getByRole("button", { name: "Unmute alarm" });
    expect(after).not.toHaveAttribute("aria-pressed");
    expect(after).toHaveAttribute("data-variant", "secondary");
  });

  it("shows the label as text unless compact", () => {
    const { rerender } = render(<MuteButton device={dev("DOWN")} />);
    expect(screen.getByRole("button")).toHaveTextContent("Mute alarm");
    rerender(<MuteButton device={dev("DOWN")} compact />);
    expect(screen.getByRole("button")).toHaveTextContent("");
    expect(screen.getByRole("button", { name: "Mute alarm" })).toBeInTheDocument();
  });
});
