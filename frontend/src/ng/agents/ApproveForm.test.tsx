import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import type { RoleRequest } from "../../types";
import { COORDINATOR_WARNING, SANDBOX_WARNING } from "./agentsWords";
import { ApproveForm, defaultChoice, type ApproveChoice } from "./ApproveForm";
import { roleRequest } from "./testkit";

function mount(r: RoleRequest, start: Partial<ApproveChoice> = {}) {
  const seen = vi.fn();
  function Host() {
    const [v, setV] = useState<ApproveChoice>({ ...defaultChoice(r), ...start });
    return <ApproveForm request={r} value={v} onChange={(n) => { seen(n); setV(n); }} />;
  }
  render(<Host />);
  return seen;
}

describe("ApproveForm", () => {
  it("defaults to once, this session, advises", () => {
    const r = roleRequest();
    expect(defaultChoice(r)).toEqual({ scope: "once", who: "session", decides: false, gates: ["default:plan_approval", "*:spec_approval"] });
    mount(r);
    expect(screen.getByRole("radio", { name: "once" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "this session only" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Decides/ })).not.toBeChecked();
  });

  it.each([["item", ["once", "item"]], ["all", ["once", "all"]]] as const)("offers only the scopes asked for: %s", (_, scopes) => {
    mount(roleRequest({ scopes: [...scopes] }));
    const set = screen.getByRole("group", { name: "Scope" });
    expect(within(set).getAllByRole("radio").map((x) => (x as HTMLInputElement).value)).toEqual(scopes);
  });

  it("cannot tick decides the agent didn't ask for", () => {
    mount(roleRequest({ decides: false }));
    expect(screen.getByRole("checkbox", { name: /Decides/ })).toBeDisabled();
  });

  it("lists only the asked gates, and unticks one", async () => {
    const seen = mount(roleRequest());
    const set = screen.getByRole("group", { name: "Gates" });
    expect(within(set).getAllByRole("checkbox").map((c) => c.parentElement!.textContent!.trim())).toEqual(["default:plan_approval", "*:spec_approval"]);
    expect(within(set).queryByRole("button")).toBeNull();
    expect(within(set).queryByRole("textbox")).toBeNull();
    await userEvent.click(within(set).getByRole("checkbox", { name: "default:plan_approval" }));
    expect(seen).toHaveBeenLastCalledWith(expect.objectContaining({ gates: ["*:spec_approval"] }));
  });

  it("says per gate where deciding can't take effect", () => {
    mount(roleRequest());
    expect(screen.getByText(/default:plan_approval is checks_first/)).toBeInTheDocument();
    expect(screen.queryByText(/spec_approval is checks_first/)).toBeNull();
  });

  it("lists the chains a pattern matches today", () => {
    mount(roleRequest());
    const list = screen.getByRole("list", { name: "*:spec_approval matches today" });
    expect(within(list).getAllByRole("listitem").map((l) => l.textContent)).toEqual(["default:spec_approval", "quick-task:spec_approval"]);
  });

  it.each(["once", "all"] as const)("warns of unsandboxed repos for scope %s", (scope) => {
    mount(roleRequest({ scopes: ["once", "all"], unsandboxed: { [scope]: ["/code/bare"] } }), { scope });
    expect(screen.getByText(SANDBOX_WARNING(["/code/bare"]))).toBeInTheDocument();
  });

  it("warns that a coordinator acts as you", () => {
    mount(roleRequest({ kind: "coordinator", gates: null, gate_matches: [], scopes: ["repo"] }));
    expect(screen.getByText(COORDINATOR_WARNING)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "this repo" })).toBeChecked();
  });

  it("markup-is-text: shows the reason as text", () => {
    const { container } = render(<ApproveForm request={roleRequest({ reason: "<b>x</b>\nsecond line" })} value={defaultChoice(roleRequest())} onChange={() => {}} />);
    expect(screen.getByText(/<b>x<\/b>/)).toBeInTheDocument();
    expect(container.querySelector("b")).toBeNull();
  });
});
