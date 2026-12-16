import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { grant } from "../agents/testkit";
import { stubFetch } from "../item/testkit";
import { AgentsPage } from "./AgentsPage";
import { WithHeader } from "./testkit";

const mount = () => render(<WithHeader><MemoryRouter><AgentsPage /></MemoryRouter></WithHeader>);
const G = grant();
const ANY = grant({ id: "gr_000000000002", name: "boss", kind: "coordinator", session: null, gates: null, scope: "all", decides: true, uses: 0, unsandboxed: true });
afterEach(() => vi.unstubAllGlobals());

describe("Settings › Agents", () => {
  it("lists grants with their uses", async () => {
    stubFetch({ "GET /agents/grants": [200, { grants: [G, ANY] }], "GET /agents/role-requests": [200, { requests: [] }] });
    mount();
    const table = await screen.findByRole("table", { name: "Grants" });
    const [one, two] = within(table).getAllByRole("row").slice(1);
    expect(one).toHaveTextContent(/^reviewersays it is Claude Codes-1gate review, advisesdefault:plan_approvalthis repo3Revoke$/);
    expect(two).toHaveTextContent(/^bosssays it is Claude Codeany sessioncoordinator, decides unsandboxed—every repo0Revoke$/);
    expect(screen.getByText("No agent is asking for a role.")).toBeInTheDocument();
  });

  it("marks an unsandboxed grant", async () => {
    stubFetch({ "GET /agents/grants": [200, { grants: [G, ANY] }] });
    mount();
    const table = await screen.findByRole("table", { name: "Grants" });
    const [one, two] = within(table).getAllByRole("row").slice(1);
    expect(within(two).getByText("unsandboxed")).toHaveClass("is-warn");
    expect(within(one).queryByText("unsandboxed")).toBeNull();
  });

  it("revokes a grant", async () => {
    const calls = stubFetch({ "GET /agents/grants": [200, { grants: [G] }], "POST /agents/grants/gr_000000000001/revoke": [200, { ...G, revoked_at: "2026-12-15T10:00:00Z" }] });
    mount();
    await userEvent.click(await screen.findByRole("button", { name: "Revoke reviewer" }));
    const dialog = screen.getByRole("dialog", { name: "Revoke reviewer?" });
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    const reads = calls.filter((c) => c.path === "/agents/grants").length;
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual(["/agents/grants/gr_000000000001/revoke"]);
    await waitFor(() => expect(calls.filter((c) => c.path === "/agents/grants").length).toBe(reads + 1));
  });
});
