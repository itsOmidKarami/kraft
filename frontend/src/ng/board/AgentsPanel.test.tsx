import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { roleRequest } from "../agents/testkit";
import { stubFetch } from "../item/testkit";
import { AgentsPanel } from "./AgentsPanel";

const R = roleRequest({ scopes: ["once", "item"], work_item_id: "w1" });
const mount = () => render(<MemoryRouter><AgentsPanel /></MemoryRouter>);
afterEach(() => vi.unstubAllGlobals());

describe("AgentsPanel", () => {
  it("is absent with nothing pending", async () => {
    const calls = stubFetch({ "GET /agents/role-requests": [200, { requests: [] }], "GET /agents/grants": [200, { grants: [] }] });
    const { container } = mount();
    await waitFor(() => expect(calls.some((c) => c.path === "/agents/role-requests")).toBe(true));
    expect(container).toBeEmptyDOMElement();
  });

  it("lists a pending request and approves it with the chosen scope", async () => {
    const calls = stubFetch({
      "GET /agents/role-requests": [200, { requests: [R] }],
      "GET /agents/role-requests/rr_000000000001": [200, R],
      "POST /agents/role-requests/rr_000000000001/approve": [200, { request: R, grant: null }],
    });
    mount();
    const panel = await screen.findByRole("status");
    expect(panel).toHaveTextContent("1 agent asks for a role");
    expect(panel).toHaveTextContent("reviewer says it is Claude Code · gate review");
    expect(within(panel).getByRole("link", { name: "Settings › Agents" })).toHaveAttribute("href", "/settings/agents");
    await userEvent.click(screen.getByRole("button", { name: "Review reviewer" }));
    const dialog = screen.getByRole("dialog", { name: "Approve reviewer?" });
    await userEvent.click(within(dialog).getByRole("radio", { name: "this work item" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ scope: "item", who: "session", decides: false, gates: ["default:plan_approval", "*:spec_approval"] });
  });

  it("shows a refusal inside the dialog", async () => {
    stubFetch({
      "GET /agents/role-requests": [200, { requests: [R] }],
      "POST /agents/role-requests/rr_000000000001/approve": [409, { detail: "this request is no longer pending" }],
    });
    mount();
    await userEvent.click(await screen.findByRole("button", { name: "Review reviewer" }));
    const dialog = screen.getByRole("dialog", { name: "Approve reviewer?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("this request is no longer pending");
  });
});
