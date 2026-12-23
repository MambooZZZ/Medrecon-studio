import React, { useEffect, useRef, useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Bell,
  CheckCheck,
  ClipboardCheck,
  ClipboardList,
  Database,
  FileSearch,
  FolderKanban,
  GitCompare,
  HelpCircle,
  Layers,
  LayoutDashboard,
  Lock,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  ServerCog,
  Tags,
  Trash2,
  UserRound,
  Users,
  Workflow,
} from "lucide-react";
import { apiClient, type NotificationRead } from "../../api/client";
import { AccountSecurityModal } from "../../features/auth/AccountSecurityModal";
import { canWriteRole, useAuth } from "../../features/auth/AuthContext";
import { useProject } from "../../features/projects/ProjectContext";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";

export const ROLE_LABELS: Record<string, string> = {
  ADMIN: "管理员",
  RESEARCHER: "重建技师",
  REVIEWER: "质控审阅员",
  CLINICIAN: "需求发起方",
};

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

interface NavGroup {
  title: string;
  items: NavItem[];
}

export function SidebarLayout({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const { projects, selectedProjectId, setSelectedProjectId } = useProject();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const canWrite = canWriteRole(user?.role);

  const [collapsed, setCollapsed] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.innerWidth <= 1180 : false,
  );
  const [bellOpen, setBellOpen] = useState(false);
  const [securityOpen, setSecurityOpen] = useState(false);
  const bellRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onResize = () => {
      if (window.innerWidth <= 1180) {
        setCollapsed(true);
      }
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    if (!bellOpen) return;
    const onClickOutside = (e: MouseEvent) => {
      if (bellRef.current && !bellRef.current.contains(e.target as Node)) {
        setBellOpen(false);
      }
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, [bellOpen]);

  // 30s notification unread count polling; pauses when tab is in background.
  const unreadQuery = useQuery({
    queryKey: ["notifications-unread"],
    enabled: Boolean(user),
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/notifications/unread-count");
      return data?.unread_count ?? 0;
    },
    refetchInterval: 30000,
    refetchIntervalInBackground: false,
  });

  const notificationsQuery = useQuery({
    queryKey: ["notifications-list"],
    enabled: Boolean(user && bellOpen),
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/notifications", {
        params: { query: { page: 1, size: 15 } },
      });
      return data?.items ?? [];
    },
  });

  const markReadMutation = useMutation({
    mutationFn: async (id: number) => {
      await apiClient.POST("/api/v1/notifications/{notification_id}/read", {
        params: { path: { notification_id: id } },
      });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications-unread"] });
      void queryClient.invalidateQueries({ queryKey: ["notifications-list"] });
    },
  });

  const markAllReadMutation = useMutation({
    mutationFn: async () => {
      await apiClient.POST("/api/v1/notifications/read-all");
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications-unread"] });
      void queryClient.invalidateQueries({ queryKey: ["notifications-list"] });
    },
  });

  const handleNotificationClick = (item: NotificationRead) => {
    if (!item.is_read) {
      markReadMutation.mutate(item.id);
    }
    setBellOpen(false);
    if (item.link_path) {
      navigate(item.link_path);
    }
  };

  const unreadCount = unreadQuery.data ?? 0;

  const governanceItems: NavItem[] = [
    ...(canWrite ? [{ to: "/recycle-bin", label: "回收站", icon: Trash2 }] : []),
    ...(user?.role === "ADMIN"
      ? [
          { to: "/admin/projects", label: "项目与白名单", icon: FolderKanban },
          { to: "/admin/categories", label: "部位分类", icon: Tags },
          { to: "/admin/users", label: "用户管理", icon: Users },
          { to: "/admin/audit", label: "审计日志", icon: FileSearch },
          { to: "/admin/ops", label: "运维与配置", icon: ServerCog },
        ]
      : []),
  ];

  const groups: NavGroup[] = [
    {
      title: "概览",
      items: [{ to: "/dashboard", label: "工作台", icon: LayoutDashboard }],
    },
    {
      title: "数据与委托",
      items: [
        { to: "/patients", label: "脱敏受试者", icon: UserRound },
        { to: "/clinical-records", label: "重建委托单", icon: ClipboardList },
        { to: "/volumes", label: "影像病例", icon: Database },
        { to: "/reviews", label: "质控审阅", icon: ClipboardCheck },
      ],
    },
    {
      title: "三维重建与评测",
      items: [
        ...(canWrite ? [{ to: "/workbench", label: "重建工坊", icon: Workflow }] : []),
        { to: "/runs", label: "运行记录", icon: Activity },
        { to: "/batches", label: "批量作业", icon: Layers },
        { to: "/evaluations", label: "量化对比", icon: GitCompare },
      ],
    },
    ...(governanceItems.length > 0
      ? [{ title: "系统治理", items: governanceItems }]
      : []),
  ];

  const roleBadgeVariant =
    user?.role === "REVIEWER"
      ? "warning"
      : user?.role === "CLINICIAN"
      ? "success"
      : "info";

  return (
    <div className="flex min-h-screen flex-col bg-[#f6f8fb]">
      {/* Global TopBar (56px) */}
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-slate-200 bg-white/95 px-4 backdrop-blur-sm">
        <div className="flex items-center gap-3">
          <button
            type="button"
            title={collapsed ? "展开侧边栏" : "折叠侧边栏"}
            onClick={() => setCollapsed((c) => !c)}
            className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800"
          >
            {collapsed ? (
              <PanelLeftOpen className="h-4 w-4" />
            ) : (
              <PanelLeftClose className="h-4 w-4" />
            )}
          </button>

          <Link to="/dashboard" className="flex items-center gap-2.5 text-slate-900 no-underline">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-600 text-white shadow-xs">
              <Activity className="h-4 w-4" />
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[15px] font-bold tracking-tight">MedRecon Studio</span>
              <span className="mono hidden rounded-md bg-sky-50 px-1.5 py-0.5 text-[10px] font-semibold text-sky-700 ring-1 ring-inset ring-sky-600/15 sm:inline">
                v3.2
              </span>
            </div>
          </Link>

          <div className="hidden h-5 w-px bg-slate-200 sm:block" />

          {/* Global Department / Project Context Switcher */}
          {user && (
            <label className="flex items-center gap-1.5 text-xs text-slate-500">
              <FolderKanban className="h-3.5 w-3.5 shrink-0 text-sky-600" />
              <select
                aria-label="切换科室项目"
                value={selectedProjectId}
                onChange={(e) => setSelectedProjectId(e.target.value)}
                className="max-w-[160px] rounded-lg border border-slate-200 bg-slate-50/80 px-2 py-1.5 text-xs font-medium text-slate-800 focus:border-sky-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-sky-500/15 md:max-w-[230px] md:px-2.5"
              >
                <option value="">全部授权项目（{projects.length}）</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.visibility === "PRIVATE" ? "🔒 " : ""}
                    {p.name}
                    {p.department ? ` · ${p.department}` : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>

        {user && (
          <div className="flex items-center gap-2.5">
            {/* Live PG In-App Notification Bell (30s polling) */}
            <div ref={bellRef} className="relative">
              <button
                type="button"
                aria-label="站内通知"
                onClick={() => setBellOpen((o) => !o)}
                className="relative flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800"
              >
                <Bell className="h-4 w-4" />
                {unreadCount > 0 && (
                  <span className="mono absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white">
                    {unreadCount > 99 ? "99+" : unreadCount}
                  </span>
                )}
              </button>
              {bellOpen && (
                <div className="absolute right-0 mt-2 w-80 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg">
                  <div className="flex items-center justify-between border-b border-slate-100 px-3.5 py-2.5">
                    <span className="text-xs font-semibold text-slate-900">
                      站内通知中心（未读 {unreadCount}）
                    </span>
                    {unreadCount > 0 && (
                      <button
                        type="button"
                        onClick={() => markAllReadMutation.mutate()}
                        className="inline-flex items-center gap-1 text-[11px] font-medium text-sky-600 hover:underline"
                      >
                        <CheckCheck className="h-3.5 w-3.5" />
                        全部标已读
                      </button>
                    )}
                  </div>
                  <div className="max-h-80 divide-y divide-slate-100 overflow-y-auto">
                    {notificationsQuery.isLoading && (
                      <div className="p-4 text-center text-xs text-slate-400">正在加载通知...</div>
                    )}
                    {!notificationsQuery.isLoading &&
                      (notificationsQuery.data?.length ?? 0) === 0 && (
                        <div className="p-6 text-center text-xs text-slate-400">
                          暂无站内通知。入库、重建终态与质控审阅事件将自动推送至此。
                        </div>
                      )}
                    {(notificationsQuery.data ?? []).map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => handleNotificationClick(item)}
                        className={`block w-full px-3.5 py-2.5 text-left transition-colors hover:bg-slate-50 ${
                          item.is_read ? "bg-white" : "bg-sky-50/50"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-xs font-semibold text-slate-900">
                            {!item.is_read && (
                              <span className="mr-1.5 inline-block h-1.5 w-1.5 rounded-full bg-sky-600 align-middle" />
                            )}
                            {item.title}
                          </span>
                          <span className="shrink-0 text-[10px] text-slate-400">
                            {new Date(item.created_at).toLocaleTimeString()}
                          </span>
                        </div>
                        <p className="mt-1 mb-0 line-clamp-2 text-[11px] leading-relaxed text-slate-600">
                          {item.content}
                        </p>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="h-4 w-px bg-slate-200" />

            {/* Clickable User Chip -> AccountSecurityModal */}
            <button
              type="button"
              title="点击打开账户安全设置（改密 / 退出所有设备）"
              onClick={() => setSecurityOpen(true)}
              className="flex items-center gap-2 rounded-lg px-1.5 py-1 text-left transition-colors hover:bg-slate-100"
            >
              <div className="flex h-7 w-7 items-center justify-center rounded-full bg-slate-900 text-xs font-semibold text-white">
                {(user.display_name || user.username).slice(0, 1).toUpperCase()}
              </div>
              <div className="hidden flex-col leading-tight sm:flex">
                <span className="text-xs font-semibold text-slate-800">
                  {user.display_name || user.username}
                </span>
                <span className="mono text-[10px] text-slate-400">
                  {user.department ? `${user.department} · ` : ""}
                  {user.username}
                </span>
              </div>
              <Badge variant={roleBadgeVariant}>{ROLE_LABELS[user.role] ?? user.role}</Badge>
            </button>

            <Button variant="ghost" size="sm" onClick={logout} className="text-slate-500">
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">退出</span>
            </Button>
          </div>
        )}
      </header>

      {/* Main Layout: Left Permanent Grouped Sidebar + Content */}
      <div className="flex flex-1">
        <aside
          className={`sticky top-14 flex h-[calc(100vh-3.5rem)] shrink-0 flex-col border-r border-slate-200 bg-white transition-all duration-150 ${
            collapsed ? "w-16" : "w-[228px]"
          }`}
        >
          <nav className="thin-scroll flex-1 overflow-y-auto px-2.5 py-4">
            <div className="space-y-5">
              {groups.map((group) => (
                <div key={group.title}>
                  {!collapsed && (
                    <div className="mb-1.5 px-2.5 text-[11px] font-semibold tracking-wide text-slate-400">
                      {group.title}
                    </div>
                  )}
                  <div className="space-y-0.5">
                    {group.items.map((item) => {
                      const Icon = item.icon;
                      return (
                        <NavLink
                          key={item.to}
                          to={item.to}
                          title={collapsed ? item.label : undefined}
                          className={({ isActive }) =>
                            `flex items-center rounded-lg px-2.5 py-2 text-[13px] font-medium transition-colors ${
                              collapsed ? "justify-center" : "gap-2.5"
                            } ${
                              isActive
                                ? "bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-600/15"
                                : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                            }`
                          }
                        >
                          <Icon className="h-4 w-4 shrink-0" />
                          {!collapsed && <span className="truncate">{item.label}</span>}
                        </NavLink>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </nav>

          {/* Bottom Static Help Link & Compliance Footer */}
          <div className="border-t border-slate-100 p-2.5">
            <NavLink
              to="/help"
              title={collapsed ? "帮助与术语" : undefined}
              className={({ isActive }) =>
                `flex items-center rounded-lg px-2.5 py-2 text-[13px] font-medium transition-colors ${
                  collapsed ? "justify-center" : "gap-2.5"
                } ${
                  isActive
                    ? "bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-600/15"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`
              }
            >
              <HelpCircle className="h-4 w-4 shrink-0" />
              {!collapsed && <span className="truncate">帮助与术语</span>}
            </NavLink>

            {!collapsed && (
              <div className="mt-2 flex items-start gap-2 rounded-lg bg-slate-50 p-2.5 text-[11px] leading-relaxed text-slate-500">
                <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
                <span>影像后处理与科研质控平台，严禁录入明文个人身份信息（PHI）。</span>
              </div>
            )}
          </div>
        </aside>

        <main className="min-w-0 flex-1">{children}</main>
      </div>

      <AccountSecurityModal open={securityOpen} onClose={() => setSecurityOpen(false)} />
    </div>
  );
}
