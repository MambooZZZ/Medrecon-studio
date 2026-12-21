import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient, extractErrorMessage, type ProjectRead } from "../../api/client";
import { useAuth } from "../auth/AuthContext";

const STORAGE_KEY = "medrecon_selected_project_id";

interface ProjectContextValue {
  projects: ProjectRead[];
  selectedProjectId: string; // "" means all authorized projects
  selectedProject: ProjectRead | null;
  setSelectedProjectId: (id: string) => void;
  refreshProjects: () => void;
  loading: boolean;
}

const ProjectContext = createContext<ProjectContextValue | null>(null);

export function ProjectProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [selectedProjectId, setSelectedState] = useState<string>(() => {
    try {
      return sessionStorage.getItem(STORAGE_KEY) ?? "";
    } catch {
      return "";
    }
  });

  const projectsQuery = useQuery({
    queryKey: ["projects", user?.id ?? "anon"],
    enabled: Boolean(user),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/projects");
      if (error || !data) {
        throw new Error(extractErrorMessage(error, "加载项目列表失败"));
      }
      return data;
    },
  });

  const projects = projectsQuery.data ?? [];

  const setSelectedProjectId = useCallback((id: string) => {
    setSelectedState(id);
    try {
      if (id) sessionStorage.setItem(STORAGE_KEY, id);
      else sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      // ignore storage errors
    }
  }, []);

  // Reset invalid selection when user switches or loses access
  useEffect(() => {
    if (!user) {
      setSelectedState("");
      try {
        sessionStorage.removeItem(STORAGE_KEY);
      } catch {
        // ignore
      }
      return;
    }
    if (
      selectedProjectId &&
      projectsQuery.isSuccess &&
      !projects.some((p) => p.id === selectedProjectId)
    ) {
      setSelectedProjectId("");
    }
  }, [user, selectedProjectId, projects, projectsQuery.isSuccess, setSelectedProjectId]);

  const refreshProjects = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["projects"] });
  }, [queryClient]);

  const selectedProject = projects.find((p) => p.id === selectedProjectId) ?? null;

  return (
    <ProjectContext.Provider
      value={{
        projects,
        selectedProjectId,
        selectedProject,
        setSelectedProjectId,
        refreshProjects,
        loading: projectsQuery.isLoading,
      }}
    >
      {children}
    </ProjectContext.Provider>
  );
}

export function useProject(): ProjectContextValue {
  const ctx = useContext(ProjectContext);
  if (!ctx) {
    throw new Error("useProject must be used inside ProjectProvider");
  }
  return ctx;
}
