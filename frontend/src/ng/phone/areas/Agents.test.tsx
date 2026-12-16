import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { grant, roleRequest } from "../../agents/testkit";
import { AgentsScreen } from "./Agents";
import { mountAt, posts } from "./testkit";

const R = roleRequest();
const G = grant();
const READS: Record<string, [number, unknown]> = {
  "GET /agents/role-requests": [200, { requests: [R] }],
  "GET /agents/role-requests/rr_000000000001": [200, R],
  "GET /agents/grants": [200, { grants: [G] }],
};
const mount = (answers: Record<string, [number, unknown]> = {}) => mountAt(<AgentsScreen />, "/settings/agents", "/settings/agents", { ...READS, ...answers });
afterEach(() => vi.unstubAllGlobals());

describe("phone Agents", () => {
  it("approves a request from its sheet with the defaults", async () => {
    const { calls } = mount({ "POST /agents/role-requests/rr_000000000001/approve": [200, { request: R, grant: G }] });
    expect(await screen.findByRole("heading", { name: "Agents" })).toBeInTheDocument();
    await userEvent.click(await screen.findByText("gate review"));
    const sheet = screen.getByRole("dialog", { name: "Approve reviewer?" });
    await userEvent.click(within(sheet).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0].body).toEqual({ scope: "once", who: "session", decides: false, gates: ["default:plan_approval", "*:spec_approval"] });
  });

  it("rejects with a note", async () => {
    const { calls } = mount({ "POST /agents/role-requests/rr_000000000001/reject": [200, { request: { ...R, status: "rejected" }, grant: null }] });
    await userEvent.click(await screen.findByText("gate review"));
    await userEvent.click(within(screen.getByRole("dialog", { name: "Approve reviewer?" })).getByRole("button", { name: "Reject…" }));
    const sheet = screen.getByRole("dialog", { name: "Reject reviewer?" });
    await userEvent.type(within(sheet).getByRole("textbox"), "not this repo");
    await userEvent.click(within(sheet).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0]).toMatchObject({ path: "/agents/role-requests/rr_000000000001/reject", body: { note: "not this repo" } });
  });

  it("revokes a grant", async () => {
    const { calls } = mount({ "POST /agents/grants/gr_000000000001/revoke": [200, { ...G, revoked_at: "2026-12-15T10:00:00Z" }] });
    await userEvent.click(await screen.findByText(/3 uses/));
    const sheet = screen.getByRole("dialog", { name: "Revoke reviewer?" });
    await userEvent.click(within(sheet).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0].path).toBe("/agents/grants/gr_000000000001/revoke");
  });
});
