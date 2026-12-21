import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient, extractErrorMessage, type RunDetailRead } from "../../api/client";

export const NON_TERMINAL_RUN_STATUSES = new Set(["QUEUED", "RUNNING", "CANCELLING"]);

export function isRunTerminal(status?: string | null): boolean {
  if (!status) return false;
  return !NON_TERMINAL_RUN_STATUSES.has(status);
}

export function useRunDetailQuery(runId: string) {
  const queryClient = useQueryClient();
  const prevStatusRef = useRef<string | undefined>(undefined);

  const query = useQuery<RunDetailRead>({
    queryKey: ["run", runId],
    enabled: Boolean(runId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/runs/{run_id}", {
        params: { path: { run_id: runId } },
      });
      if (error || !data) {
        throw new Error(extractErrorMessage(error, "加载运行详情失败"));
      }
      return data;
    },
    refetchInterval: (q) => {
      const status = q.state.data?.status;
      return status && NON_TERMINAL_RUN_STATUSES.has(status) ? 1000 : false;
    },
  });

  useEffect(() => {
    const curr = query.data?.status;
    const prev = prevStatusRef.current;
    if (prev && NON_TERMINAL_RUN_STATUSES.has(prev) && curr && isRunTerminal(curr)) {
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
    }
    prevStatusRef.current = curr;
  }, [query.data?.status, queryClient]);

  return query;
}
