import { BookOpen, Compass, HelpCircle, Keyboard, ShieldAlert, Workflow } from "lucide-react";
import { Card } from "../components/ui/Card";

const GLOSSARY_ITEMS = [
  {
    term: "RAS+ 毫米世界坐标",
    desc: "Right-Anterior-Superior 右手坐标系，本平台所有持久化体数据、掩码与二进制 STL（头含 SPACE=RAS）统一采用该坐标系，杜绝 LPS/RAS 混用导致的左右镜像翻转。",
  },
  {
    term: "HU（Hounsfield Unit）",
    desc: "CT 影像物理衰减刻度：空气约 -1000 HU、水 0 HU、肺实质约 -900~-500 HU、皮质骨 ≥ +300 HU。若最小体素值 > -500 HU，系统将触发非真实 HU 警告。",
  },
  {
    term: "门禁一（DICOM 脱敏复核放行）",
    desc: "DICOM 压缩包经 PS3.15 规则清理隐私字段、同步 file_meta UID 与负向日期偏移后落入「待脱敏复核」状态；须经技师核验零明文脱敏报告并放行至 READY 后方可重建。",
  },
  {
    term: "门禁二（质控审阅与 SoD 制审分离）",
    desc: "重建完成后提交质控审阅员（REVIEWER）核验 2D/3D 叠图、登记带 RAS (x,y,z) 毫米坐标的缺陷批注并签收定稿；严禁重建执行人对自己触发的结果自审签收。",
  },
  {
    term: "节点内容哈希缓存（0 ms 复用）",
    desc: "依据上游产物 SHA-256、算子版本与冻结参数计算确定性缓存键；改参重跑时未变更的上游节点直接 0 ms 克隆逻辑产物，仅重算下游分支。",
  },
  {
    term: "离线质控预检（recon_qc_precheck / benchmark_protocol）",
    desc: "零外部依赖的确定性检查引擎，基于真实体素层厚、各向异性比、水密性、三角面数、掩码与抽稀前网格体积偏差及 GT 评测记录输出 PASS/WARN/BLOCK 或 READY/PARTIAL/INCOMPLETE。",
  },
];

export function HelpPage() {
  return (
    <div className="mx-auto max-w-[1160px] space-y-5 px-6 py-6">
      <div>
        <h1 className="m-0 flex items-center gap-2 text-xl font-bold tracking-tight text-slate-900">
          <HelpCircle className="h-5 w-5 text-sky-600" />
          帮助与影像质控术语中心
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          纯静态离线参考指南 · 面向影像后处理技师、医工科研与医学教学协作的可复现三维重建工作台
        </p>
      </div>

      {/* 3-Step Quickstart */}
      <Card className="p-5">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
          <Workflow className="h-4 w-4 text-sky-600" />
          三步上手闭环（定位 A 核心工作流）
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
            <div className="mono text-xs font-bold text-sky-700">STEP 01 · 数据接入与门禁一</div>
            <div className="mt-1 text-sm font-semibold text-slate-900">建档委托与脱敏放行</div>
            <p className="mt-1.5 mb-0 text-xs leading-relaxed text-slate-600">
              需求发起方建档脱敏受试者并提交重建委托单；重建技师上传 DICOM 压缩包或公开 NRRD/NIfTI。DICOM 脱敏完成后先在病例详情核验零明文报告并执行门禁一放行。
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
            <div className="mono text-xs font-bold text-sky-700">STEP 02 · DAG 编排与质控预检</div>
            <div className="mt-1 text-sm font-semibold text-slate-900">可复现三维重建与跑批</div>
            <p className="mt-1.5 mb-0 text-xs leading-relaxed text-slate-600">
              在重建工坊选用骨骼或肺部 SOP 模板（或在批量作业页一键跑批），调参重跑时上游节点 0 ms 缓存复用；在委托核验台运行离线质控预检并按需与 GT 做 3D Dice/IoU 对比。
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
            <div className="mono text-xs font-bold text-sky-700">STEP 03 · 门禁二签收与交付</div>
            <div className="mt-1 text-sm font-semibold text-slate-900">RAS 批注核验与离线报告</div>
            <p className="mt-1.5 mb-0 text-xs leading-relaxed text-slate-600">
              技师提审后，质控审阅员在 NiiVue 2D/3D 视口点击拾取 RAS 坐标登记缺陷批注（可打回返工或转派），核验合格后经 SoD 签收定稿，一键导出含预检与签核结论的自包含 HTML 报告与 SPACE=RAS STL。
            </p>
          </div>
        </div>
      </Card>

      {/* NiiVue Controls Cheat Sheet */}
      <Card className="p-5">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
          <Keyboard className="h-4 w-4 text-sky-600" />
          NiiVue 2D / 3D 阅片视口交互速查
        </div>
        <div className="grid grid-cols-1 gap-2.5 text-xs sm:grid-cols-2 lg:grid-cols-3">
          <div className="rounded-lg border border-slate-200 p-3">
            <div className="font-semibold text-slate-900">左键点击 / 拖拽（2D 切片）</div>
            <p className="mt-1 mb-0 text-slate-600">移动三维联动十字线，底部状态栏实时更新 RAS (x, y, z) mm 坐标与当前体素 HU 值。</p>
          </div>
          <div className="rounded-lg border border-slate-200 p-3">
            <div className="font-semibold text-slate-900">滚轮缩放 / 切层</div>
            <p className="mt-1 mb-0 text-slate-600">在轴位、冠状位或矢状位画布上滚动滚轮可逐层浏览 CT 切片与离散掩码轮廓。</p>
          </div>
          <div className="rounded-lg border border-slate-200 p-3">
            <div className="font-semibold text-slate-900">左键拖拽（3D 视图）</div>
            <p className="mt-1 mb-0 text-slate-600">自由旋转三维 STL 网格，支持切换 Phong/Outline 着色器与 3D 剖切面检查内部空腔。</p>
          </div>
          <div className="rounded-lg border border-slate-200 p-3">
            <div className="font-semibold text-slate-900">窗宽窗位快捷切换</div>
            <p className="mt-1 mb-0 text-slate-600">顶栏一键切换肺窗（-1350~150）、软组织窗（-160~240）与骨窗（-450~1050）。</p>
          </div>
          <div className="rounded-lg border border-slate-200 p-3">
            <div className="font-semibold text-slate-900">一键截图与 RAS 拾取</div>
            <p className="mt-1 mb-0 text-slate-600">点击工具栏「截图存档」自动入库供离线报告内联；审阅面板可一键拾取当前十字线 RAS 坐标。</p>
          </div>
          <div className="rounded-lg border border-slate-200 p-3">
            <div className="font-semibold text-slate-900">3D Slicer 跨软件互操作</div>
            <p className="mt-1 mb-0 text-slate-600">导出的二进制 STL 80 字节头写入 SPACE=RAS，拖入 3D Slicer 无需人工翻转即可与原始 CT 空间重合。</p>
          </div>
        </div>
      </Card>

      {/* Domain Glossary */}
      <Card className="p-5">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
          <BookOpen className="h-4 w-4 text-sky-600" />
          影像后处理与质控术语表
        </div>
        <div className="divide-y divide-slate-100">
          {GLOSSARY_ITEMS.map((item) => (
            <div key={item.term} className="py-3 first:pt-0 last:pb-0">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-900">
                <Compass className="h-3.5 w-3.5 text-sky-600" />
                {item.term}
              </div>
              <p className="mt-1 mb-0 text-xs leading-relaxed text-slate-600">{item.desc}</p>
            </div>
          ))}
        </div>
      </Card>

      {/* Compliance Disclaimer */}
      <Card className="border-amber-200 bg-amber-50/70 p-4">
        <div className="flex items-start gap-2.5 text-xs leading-relaxed text-amber-900">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div>
            <div className="font-semibold">合规边界与免责声明</div>
            <p className="mt-1 mb-0">
              MedRecon Studio 定位于影像后处理质控、科研复现、医学教学与择期术前规划参考平台，并非经 NMPA / FDA 注册批准的临床诊断或急诊决策类医疗器械软件（SaMD）。平台输出的三维模型、几何指标及质控预检结果仅供辅助参考，在用于人体相关场景前须经具备资质的人员结合原始 CT 核验并签收；所有受试者档案须严格遵守匿名编码规范，严禁录入明文个人身份信息（PHI）。
            </p>
          </div>
        </div>
      </Card>
    </div>
  );
}
