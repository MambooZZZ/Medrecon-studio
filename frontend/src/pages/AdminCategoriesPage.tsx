import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Pencil, Plus, Tags } from "lucide-react";
import { apiClient, extractErrorMessage, type ClinicalCategoryRead } from "../api/client";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { Modal } from "../components/ui/Modal";

export function AdminCategoriesPage() {
  const queryClient = useQueryClient();

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ClinicalCategoryRead | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [anatomyRegion, setAnatomyRegion] = useState("");
  const [description, setDescription] = useState("");
  const [sortOrder, setSortOrder] = useState("10");
  const [formError, setFormError] = useState<string | null>(null);

  const catsQuery = useQuery({
    queryKey: ["admin-clinical-categories"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/clinical-categories", {
        params: { query: { include_inactive: true } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载分类字典失败"));
      return data;
    },
  });

  const saveMutation = useMutation({
    mutationFn: async () => {
      if (editing) {
        const { data, error } = await apiClient.PATCH(
          "/api/v1/clinical-categories/{category_id}",
          {
            params: { path: { category_id: editing.id } },
            body: {
              name: name.trim(),
              anatomy_region: anatomyRegion.trim(),
              description: description.trim() || null,
              sort_order: Number(sortOrder) || 0,
            },
          },
        );
        if (error || !data) throw new Error(extractErrorMessage(error, "更新分类失败"));
        return data;
      }
      const { data, error } = await apiClient.POST("/api/v1/clinical-categories", {
        body: {
          code: code.trim(),
          name: name.trim(),
          anatomy_region: anatomyRegion.trim(),
          description: description.trim() || null,
          is_active: true,
          sort_order: Number(sortOrder) || 0,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "新增分类失败"));
      return data;
    },
    onSuccess: () => {
      setModalOpen(false);
      setEditing(null);
      setFormError(null);
      void queryClient.invalidateQueries({ queryKey: ["admin-clinical-categories"] });
      void queryClient.invalidateQueries({ queryKey: ["clinical-categories"] });
    },
    onError: (err) => setFormError(err instanceof Error ? err.message : "操作失败"),
  });

  const toggleMutation = useMutation({
    mutationFn: async (cat: ClinicalCategoryRead) => {
      const { error } = await apiClient.PATCH("/api/v1/clinical-categories/{category_id}", {
        params: { path: { category_id: cat.id } },
        body: { is_active: !cat.is_active },
      });
      if (error) throw new Error(extractErrorMessage(error, "切换状态失败"));
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin-clinical-categories"] });
      void queryClient.invalidateQueries({ queryKey: ["clinical-categories"] });
    },
  });

  const openCreate = () => {
    setEditing(null);
    setCode("");
    setName("");
    setAnatomyRegion("");
    setDescription("");
    setSortOrder("50");
    setFormError(null);
    setModalOpen(true);
  };

  const openEdit = (cat: ClinicalCategoryRead) => {
    setEditing(cat);
    setCode(cat.code);
    setName(cat.name);
    setAnatomyRegion(cat.anatomy_region);
    setDescription(cat.description ?? "");
    setSortOrder(String(cat.sort_order));
    setFormError(null);
    setModalOpen(true);
  };

  const items = catsQuery.data ?? [];

  return (
    <div className="mx-auto max-w-[1380px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">部位与重建分类字典</h1>
          <p className="mt-1 text-sm text-slate-500">
            维护解剖部位与重建任务分类字典（停用分类不在新建下拉展示，历史记录不受影响）
          </p>
        </div>
        <Button variant="primary" size="md" onClick={openCreate}>
          <Plus className="h-4 w-4" />
          新增分类
        </Button>
      </div>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">排序</th>
                <th className="px-4 py-3">分类编码</th>
                <th className="px-4 py-3">分类名称</th>
                <th className="px-4 py-3">解剖部位</th>
                <th className="px-4 py-3">说明</th>
                <th className="px-4 py-3">状态</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {catsQuery.isLoading && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载分类字典...
                  </td>
                </tr>
              )}
              {!catsQuery.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={7}>
                    <EmptyState
                      icon={<Tags className="h-5 w-5" />}
                      title="暂无分类项"
                      description="点击右上角「新增分类」添加临床分类。"
                    />
                  </td>
                </tr>
              )}
              {items.map((cat) => (
                <tr key={cat.id} className="hover:bg-slate-50/70">
                  <td className="tabular-nums px-4 py-3 text-xs text-slate-500">
                    {cat.sort_order}
                  </td>
                  <td className="mono px-4 py-3 font-semibold text-slate-900">{cat.code}</td>
                  <td className="px-4 py-3 font-medium text-slate-800">{cat.name}</td>
                  <td className="px-4 py-3 text-xs text-slate-600">{cat.anatomy_region}</td>
                  <td className="max-w-xs truncate px-4 py-3 text-xs text-slate-500">
                    {cat.description || "—"}
                  </td>
                  <td className="px-4 py-3">
                    {cat.is_active ? (
                      <Badge variant="success" dot>
                        启用中
                      </Badge>
                    ) : (
                      <Badge variant="neutral" dot>
                        已停用
                      </Badge>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex items-center gap-1.5">
                      <Button variant="ghost" size="xs" onClick={() => openEdit(cat)}>
                        <Pencil className="h-3.5 w-3.5" />
                        编辑
                      </Button>
                      <Button
                        variant="secondary"
                        size="xs"
                        loading={toggleMutation.isPending}
                        onClick={() => toggleMutation.mutate(cat)}
                      >
                        {cat.is_active ? "停用" : "启用"}
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editing ? "编辑临床分类" : "新增临床分类"}
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="sm" onClick={() => setModalOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              loading={saveMutation.isPending}
              onClick={() => {
                setFormError(null);
                saveMutation.mutate();
              }}
            >
              保存
            </Button>
          </div>
        }
      >
        <div className="space-y-4">
          {formError && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              <span>{formError}</span>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              分类编码 *
              <input
                value={code}
                disabled={Boolean(editing)}
                onChange={(e) => setCode(e.target.value)}
                placeholder="如 pelvis_bone"
                className="mono w-full rounded-lg border border-slate-200 px-3 py-2 text-sm disabled:bg-slate-50 focus:border-sky-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              排序号
              <input
                type="number"
                value={sortOrder}
                onChange={(e) => setSortOrder(e.target.value)}
                className="mono w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
              />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              分类名称 *
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="如 骨盆骨骼"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              解剖部位 *
              <input
                value={anatomyRegion}
                onChange={(e) => setAnatomyRegion(e.target.value)}
                placeholder="如 骨盆"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
              />
            </label>
          </div>
          <label className="block space-y-1 text-xs font-medium text-slate-700">
            描述说明
            <textarea
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
            />
          </label>
        </div>
      </Modal>
    </div>
  );
}
