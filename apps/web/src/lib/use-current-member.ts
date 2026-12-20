"use client";

import { useCallback, useEffect, useState } from "react";

import { getCurrentUser, type CurrentUserResponse } from "@/lib/auth";
import type { WorkspaceRole } from "@/lib/api";

export interface CurrentMemberState {
  user: CurrentUserResponse | null;
  role: WorkspaceRole | null;
  loading: boolean;
  isAdmin: boolean;
  isBuilder: boolean;
  isOperator: boolean;
  isViewer: boolean;
  canManageMembers: boolean;
  canEditTopology: boolean;
  canDelete: boolean;
  canViewSecrets: boolean;
  refetch: () => Promise<void>;
}

export function computeMemberPermissions(role: WorkspaceRole | null) {
  const isAdmin = role === "admin";
  const isBuilder = role === "admin" || role === "builder";
  const isOperator = role === "admin" || role === "builder" || role === "operator";
  const isViewer = Boolean(role);

  return {
    isAdmin,
    isBuilder,
    isOperator,
    isViewer,
    canManageMembers: isAdmin,
    canEditTopology: isBuilder,
    canDelete: isBuilder,
    canViewSecrets: isBuilder,
  };
}

export function useCurrentMember(): CurrentMemberState {
  const [user, setUser] = useState<CurrentUserResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchMember = useCallback(async () => {
    try {
      const data = await getCurrentUser();
      setUser(data);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    getCurrentUser()
      .then((data) => {
        if (active) {
          setUser(data);
          setLoading(false);
        }
      })
      .catch(() => {
        if (active) {
          setUser(null);
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const role: WorkspaceRole | null = (user?.active_role as WorkspaceRole) ?? null;
  const permissions = computeMemberPermissions(role);

  return {
    user,
    role,
    loading,
    ...permissions,
    refetch: fetchMember,
  };
}
