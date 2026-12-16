import { useCallback, useEffect, useState } from "react";
import type { Grant, RoleRequest } from "../../types";
import { detailOf, request } from "../http";

const EVERY_MS = 30_000;

/** The pending role requests and the live grants, read again every 30 s while mounted. */
export function useAgents(): { requests: RoleRequest[]; grants: Grant[]; error: string | null; reload: () => void } {
  const [requests, setRequests] = useState<RoleRequest[]>([]);
  const [grants, setGrants] = useState<Grant[]>([]);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(() => {
    void Promise.all([request<{ requests: RoleRequest[] }>("/agents/role-requests"), request<{ grants: Grant[] }>("/agents/grants")]).then(([r, g]) => {
      const bad = [r, g].find((a) => a.status !== 200);
      setError(bad ? detailOf(bad.body) : null);
      if (r.status === 200) setRequests(r.body.requests ?? []);
      if (g.status === 200) setGrants(g.body.grants ?? []);
    });
  }, []);
  useEffect(() => {
    reload();
    const t = setInterval(reload, EVERY_MS);
    return () => clearInterval(t);
  }, [reload]);
  return { requests, grants, error, reload };
}

/** One request with its detail (`gate_matches`, `unsandboxed`), which the list route leaves out. */
export function useRoleRequest(listed: RoleRequest): RoleRequest {
  const [full, setFull] = useState<RoleRequest>(listed);
  useEffect(() => {
    let live = true;
    void request<RoleRequest>(`/agents/role-requests/${encodeURIComponent(listed.id)}`).then((r) => live && r.status === 200 && setFull({ ...listed, ...r.body }));
    return () => {
      live = false;
    };
  }, [listed.id]);
  return full;
}
