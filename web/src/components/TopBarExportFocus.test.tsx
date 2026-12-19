import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import TopBar from "./TopBar";

// The real lazy dialog, not a mock: focus must come back to the button that opened it.
describe("TopBar with the real Export all dialog", () => {
  it("returns focus to the Export all button when the dialog closes", async () => {
    const user = userEvent.setup();
    render(<TopBar connected onAdd={() => {}} />);
    const button = screen.getByRole("button", { name: "Export all" });
    await user.click(button);
    await screen.findByRole("dialog", { name: "Export all" });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(button).toHaveFocus());
  });
});
