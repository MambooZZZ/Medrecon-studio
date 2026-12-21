import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  apiClient,
  extractErrorMessage,
  getAccessToken,
  setAccessToken,
  type UserRead,
} from "../../api/client";

interface AuthContextValue {
  user: UserRead | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserRead | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  const logout = useCallback(() => {
    setAccessToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    let cancelled = false;
    const token = getAccessToken();
    if (!token) {
      setLoading(false);
      return;
    }
    apiClient
      .GET("/api/v1/auth/me")
      .then(({ data, error }) => {
        if (cancelled) return;
        if (error || !data) {
          logout();
        } else {
          setUser(data);
        }
      })
      .catch(() => {
        if (!cancelled) logout();
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [logout]);

  const login = useCallback(async (username: string, password: string) => {
    const { data, error } = await apiClient.POST("/api/v1/auth/login", {
      body: { username, password },
    });
    if (error || !data) {
      throw new Error(extractErrorMessage(error, "登录失败，请检查用户名与密码"));
    }
    setAccessToken(data.access_token);
    setUser(data.user);
  }, []);

  return (
    <AuthContext.Provider value={{ user, loading, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function canWriteRole(role?: UserRead["role"]): boolean {
  return role === "ADMIN" || role === "RESEARCHER";
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
