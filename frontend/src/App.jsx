import { useEffect, useMemo, useState } from "react";
import { apiRequest, clearToken, loginWithPassword, readToken, setToken } from "./api/client";
import Sidebar from "./components/layout/Sidebar";
import Topbar from "./components/layout/Topbar";
import AuthPage from "./components/pages/AuthPage";
import DashboardPage from "./components/pages/DashboardPage";
import MonitorPage from "./components/pages/MonitorPage";
import CreatePage from "./components/pages/CreatePage";
import ImagesPage from "./components/pages/ImagesPage";
import AuditPage from "./components/pages/AuditPage";
import { MENU, QUICK_INSTANCE_TEMPLATES } from "./constants/ui";
import { classifyAuditAction } from "./utils/audit";

function App() {
  const [token, setTokenState] = useState(readToken());
  const [me, setMe] = useState(null);
  const [health, setHealth] = useState("checking");
  const [menu, setMenu] = useState(MENU.DASHBOARD);

  const [images, setImages] = useState([]);
  const [profiles, setProfiles] = useState([]);
  const [instances, setInstances] = useState([]);
  const [logs, setLogs] = useState([]);
  const [recommendations, setRecommendations] = useState([]);
  const [riskItems, setRiskItems] = useState([]);
  const [instanceMetrics, setInstanceMetrics] = useState([]);
  const [schedulerNodes, setSchedulerNodes] = useState([]);
  const [schedulerQueue, setSchedulerQueue] = useState([]);

  const [busy, setBusy] = useState(false);
  const [creatingInstance, setCreatingInstance] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const [authMode, setAuthMode] = useState("login");
  const [registerForm, setRegisterForm] = useState({ username: "", email: "", password: "" });
  const [loginForm, setLoginForm] = useState({ username: "", password: "" });

  const [imageKeyword, setImageKeyword] = useState("");
  const [instanceKeyword, setInstanceKeyword] = useState("");
  const [auditKeyword, setAuditKeyword] = useState("");
  const [auditCategory, setAuditCategory] = useState("全部");
  const [auditSeverity, setAuditSeverity] = useState("全部");
  const [auditRange, setAuditRange] = useState("all");
  const [auditSort, setAuditSort] = useState("desc");
  const [auditPage, setAuditPage] = useState(1);
  const auditPageSize = 12;

  const [auditSummary, setAuditSummary] = useState({ total: 0, by_category: {}, by_severity: {} });
  const [loginAnomalies, setLoginAnomalies] = useState([]);
  const [auditIntegrity, setAuditIntegrity] = useState({ checked: 0, broken: 0, is_valid: true });

  const [showImageForm, setShowImageForm] = useState(false);
  const [imageForm, setImageForm] = useState({ name: "", docker_image_tag: "", description: "", default_cpu: 2, default_ram: 4096 });
  const [instanceForm, setInstanceForm] = useState({ image_id: "", profile_key: "desktop_standard", name: "新建云桌面", cpu_limit: 2, ram_limit: 4096 });
  const [createPrecheck, setCreatePrecheck] = useState(null);
  const [prechecking, setPrechecking] = useState(false);
  const [createProgress, setCreateProgress] = useState(null);
  const [trackingInstanceId, setTrackingInstanceId] = useState(null);

  const isLoggedIn = Boolean(token);
  const isAdmin = me?.role === "admin";

  const runningCount = useMemo(() => instances.filter((x) => x.status === "running").length, [instances]);
  const totalRam = useMemo(() => instances.reduce((s, x) => s + Number(x.ram_limit || 0), 0), [instances]);
  const totalCpu = useMemo(() => instances.reduce((s, x) => s + Number(x.cpu_limit || 0), 0), [instances]);
  const highRiskCount = useMemo(() => riskItems.filter((x) => Number(x.risk_score || 0) >= 60).length, [riskItems]);
  const avgCpuUsage = useMemo(() => (instanceMetrics.length ? instanceMetrics.reduce((s, x) => s + Number(x.cpu_percent || 0), 0) / instanceMetrics.length : 0), [instanceMetrics]);

  const filteredImages = useMemo(() => {
    const key = imageKeyword.trim().toLowerCase();
    if (!key) return images;
    return images.filter((x) =>
      String(x.id).includes(key) ||
      String(x.name || "").toLowerCase().includes(key) ||
      String(x.docker_image_tag || "").toLowerCase().includes(key)
    );
  }, [images, imageKeyword]);

  const filteredInstances = useMemo(() => {
    const key = instanceKeyword.trim().toLowerCase();
    if (!key) return instances;
    return instances.filter((x) =>
      String(x.name || "").toLowerCase().includes(key) ||
      String(x.id).includes(key) ||
      String(x.internal_ip || "").toLowerCase().includes(key)
    );
  }, [instances, instanceKeyword]);

  const clusterStats = useMemo(() => {
    const totalCpuCap = schedulerNodes.reduce((s, n) => s + Number(n.total_cpu || 0), 0);
    const usedCpuCap = schedulerNodes.reduce((s, n) => s + Number(n.used_cpu || 0), 0);
    const totalRamCap = schedulerNodes.reduce((s, n) => s + Number(n.total_ram || 0), 0);
    const usedRamCap = schedulerNodes.reduce((s, n) => s + Number(n.used_ram || 0), 0);
    const availCpu = Math.max(0, totalCpuCap - usedCpuCap);
    const availRam = Math.max(0, totalRamCap - usedRamCap);
    return {
      cpuPct: totalCpuCap ? (usedCpuCap / totalCpuCap) * 100 : 0,
      ramPct: totalRamCap ? (usedRamCap / totalRamCap) * 100 : 0,
      estFit24: Math.max(0, Math.min(Math.floor(availCpu / 2), Math.floor(availRam / 4096))),
    };
  }, [schedulerNodes]);

  const pendingQueueCount = useMemo(() => schedulerQueue.filter((i) => String(i.status) === "pending").length, [schedulerQueue]);
  const auditTotalPages = useMemo(() => Math.max(1, Math.ceil((auditSummary?.total || 0) / auditPageSize)), [auditSummary?.total]);
  const auditCategoryStats = useMemo(
    () => ({
      全部: auditSummary?.total || 0,
      实例运维: auditSummary?.by_category?.["实例运维"] || 0,
      镜像管理: auditSummary?.by_category?.["镜像管理"] || 0,
      认证: auditSummary?.by_category?.["认证"] || 0,
      系统: auditSummary?.by_category?.["系统"] || 0,
      其他: auditSummary?.by_category?.["其他"] || 0,
    }),
    [auditSummary]
  );

  const buildAuditStartTime = () => {
    const now = new Date();
    if (auditRange === "24h") return new Date(now.getTime() - 24 * 60 * 60 * 1000).toISOString();
    if (auditRange === "7d") return new Date(now.getTime() - 7 * 24 * 60 * 60 * 1000).toISOString();
    if (auditRange === "30d") return new Date(now.getTime() - 30 * 24 * 60 * 60 * 1000).toISOString();
    return "";
  };

  async function runTask(task, ok = "") {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const data = await task();
      if (ok) setMessage(ok);
      return data;
    } catch (e) {
      setError(e.message || "请求失败");
      throw e;
    } finally {
      setBusy(false);
    }
  }

  async function refreshAll(currentUser) {
    const startTime = buildAuditStartTime();
    const auditParams = new URLSearchParams({
      page: String(auditPage),
      page_size: String(auditPageSize),
      keyword: auditKeyword,
      category: auditCategory,
      severity: auditSeverity,
      sort: auditSort,
    });
    if (startTime) auditParams.set("start_time", startTime);

    const summaryParams = new URLSearchParams({ keyword: auditKeyword });
    if (startTime) summaryParams.set("start_time", startTime);

    const [imageData, profileData, instanceData, auditData, summaryData, recData, anomalyData, metricsData, nodeData, queueData] = await Promise.all([
      apiRequest("/system-images"),
      apiRequest("/system-images/profiles"),
      apiRequest(`/instances${currentUser?.role === "admin" ? "?all_users=true" : ""}`),
      apiRequest(`/audit-logs?${auditParams.toString()}`),
      apiRequest(`/audit-logs/summary?${summaryParams.toString()}`),
      apiRequest("/analytics/recommendations?top_k=3"),
      apiRequest("/analytics/anomalies?window_hours=24"),
      apiRequest(`/instances/metrics/running${currentUser?.role === "admin" ? "?all_users=true" : ""}`),
      apiRequest("/scheduler/nodes"),
      currentUser?.role === "admin" ? apiRequest("/scheduler/queue") : Promise.resolve([]),
    ]);

    setImages(imageData || []);
    setProfiles(profileData || []);
    setInstances(instanceData || []);
    setLogs(auditData?.items || []);
    setAuditSummary(summaryData || { total: 0, by_category: {}, by_severity: {} });
    setRecommendations(recData?.items || []);
    setRiskItems(anomalyData?.items || []);
    setInstanceMetrics(metricsData || []);
    setSchedulerNodes(nodeData || []);
    setSchedulerQueue(queueData || []);

    setInstanceForm((prev) => (prev.image_id || !(imageData || []).length ? prev : { ...prev, image_id: String(imageData[0].id), profile_key: prev.profile_key || "desktop_standard" }));
  }

  async function refreshMonitorData(currentUser) {
    const [metricsData, nodeData, queueData] = await Promise.all([
      apiRequest(`/instances/metrics/running${currentUser?.role === "admin" ? "?all_users=true" : ""}`),
      apiRequest("/scheduler/nodes"),
      currentUser?.role === "admin" ? apiRequest("/scheduler/queue") : Promise.resolve([]),
    ]);
    setInstanceMetrics(metricsData || []);
    setSchedulerNodes(nodeData || []);
    setSchedulerQueue(queueData || []);
  }

  async function refreshAuditData(currentUser) {
    const startTime = buildAuditStartTime();
    const auditParams = new URLSearchParams({
      page: String(auditPage),
      page_size: String(auditPageSize),
      keyword: auditKeyword,
      category: auditCategory,
      severity: auditSeverity,
      sort: auditSort,
    });
    const summaryParams = new URLSearchParams({ keyword: auditKeyword });
    if (startTime) {
      auditParams.set("start_time", startTime);
      summaryParams.set("start_time", startTime);
    }

    const [auditData, summaryData, loginData, integrityData] = await Promise.all([
      apiRequest(`/audit-logs?${auditParams.toString()}`),
      apiRequest(`/audit-logs/summary?${summaryParams.toString()}`),
      apiRequest("/security/login-anomalies?window_minutes=60"),
      currentUser?.role === "admin"
        ? apiRequest("/audit-logs/integrity?sample_limit=1000")
        : Promise.resolve({ checked: 0, broken: 0, is_valid: true }),
    ]);

    setLogs(auditData?.items || []);
    setAuditSummary(summaryData || { total: 0, by_category: {}, by_severity: {} });
    setLoginAnomalies(loginData?.items || []);
    setAuditIntegrity(integrityData || { checked: 0, broken: 0, is_valid: true });
  }

  async function refreshCreationProgress(instanceId) {
    const data = await apiRequest(`/instances/${instanceId}/creation-progress`);
    setCreateProgress(data || null);
  }

  useEffect(() => {
    apiRequest("/health").then(() => setHealth("connected")).catch(() => setHealth("disconnected"));
  }, []);

  useEffect(() => {
    setAuditPage(1);
  }, [auditKeyword, auditCategory, auditSeverity, auditRange, auditSort]);

  useEffect(() => {
    if (auditPage > auditTotalPages) setAuditPage(auditTotalPages);
  }, [auditPage, auditTotalPages]);

  useEffect(() => {
    if (!token) {
      setMe(null);
      setImages([]);
      setProfiles([]);
      setInstances([]);
      setLogs([]);
      setRecommendations([]);
      setRiskItems([]);
      setInstanceMetrics([]);
      setSchedulerNodes([]);
      setSchedulerQueue([]);
      setAuditSummary({ total: 0, by_category: {}, by_severity: {} });
      setLoginAnomalies([]);
      setAuditIntegrity({ checked: 0, broken: 0, is_valid: true });
      setCreateProgress(null);
      setTrackingInstanceId(null);
      return;
    }
    runTask(async () => {
      const meData = await apiRequest("/auth/me");
      setMe(meData);
      await refreshAll(meData);
    }).catch(() => {
      clearToken();
      setTokenState("");
    });
  }, [token]);

  useEffect(() => {
    if (!token || !me || menu !== MENU.MONITOR) return;
    let stopped = false;
    const tick = async () => {
      if (stopped) return;
      try {
        await refreshMonitorData(me);
      } catch {
        // noop
      }
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [token, me, menu]);

  useEffect(() => {
    if (!token || !me || menu !== MENU.AUDIT) return;
    runTask(async () => {
      await refreshAuditData(me);
    }).catch(() => {});
  }, [token, me, menu, auditPage, auditKeyword, auditCategory, auditSeverity, auditRange, auditSort]);

  useEffect(() => {
    if (menu !== MENU.CREATE || !instanceForm.image_id) {
      setCreatePrecheck(null);
      return;
    }
    const cpu = Number(instanceForm.cpu_limit || 0);
    const ram = Number(instanceForm.ram_limit || 0);
    if (!String(instanceForm.name || "").trim() || cpu <= 0 || ram <= 0) {
      setCreatePrecheck(null);
      return;
    }
    const timer = setTimeout(() => {
      handlePrecheckCreate().catch(() => {});
    }, 400);
    return () => clearTimeout(timer);
  }, [menu, instanceForm.image_id, instanceForm.name, instanceForm.cpu_limit, instanceForm.ram_limit]);

  useEffect(() => {
    if (menu !== MENU.CREATE || !trackingInstanceId) return;
    let stopped = false;
    const tick = async () => {
      if (stopped) return;
      try {
        await refreshCreationProgress(trackingInstanceId);
      } catch {
        // noop
      }
    };
    tick();
    const timer = setInterval(tick, 2000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [menu, trackingInstanceId]);

  async function handleRegister(event) {
    event.preventDefault();
    const fd = new FormData(event.currentTarget);
    const username = String(registerForm.username || fd.get("username") || "").trim();
    const email = String(registerForm.email || fd.get("email") || "").trim();
    const password = String(registerForm.password || fd.get("password") || "");

    await runTask(
      async () => {
        await apiRequest("/auth/register", {
          method: "POST",
          body: JSON.stringify({ username, email, password, role: "user" }),
        });
        setRegisterForm({ username: "", email: "", password: "" });
        setAuthMode("login");
      },
      "注册成功，请登录"
    );
  }

  async function handleLogin(event) {
    event.preventDefault();
    const fd = new FormData(event.currentTarget);
    const username = String(loginForm.username || fd.get("username") || "").trim();
    const password = String(loginForm.password || fd.get("password") || "");
    if (!username || !password) {
      setError("请输入用户名和密码");
      return;
    }

    await runTask(
      async () => {
        const data = await loginWithPassword(username, password);
        setToken(data.access_token);
        setTokenState(data.access_token);
        setLoginForm({ username: "", password: "" });
      },
      "登录成功"
    );
  }

  function handleLogout() {
    clearToken();
    setTokenState("");
    setMe(null);
    setMessage("已退出登录");
    setError("");
  }

  async function handleRefresh() {
    await runTask(async () => {
      const meData = await apiRequest("/auth/me");
      setMe(meData);
      await refreshAll(meData);
    }, "数据已刷新");
  }

  async function handleCreateImage(event) {
    event.preventDefault();
    await runTask(async () => {
      await apiRequest("/system-images", {
        method: "POST",
        body: JSON.stringify({
          ...imageForm,
          default_cpu: Number(imageForm.default_cpu),
          default_ram: Number(imageForm.default_ram),
        }),
      });
      setImageForm({ name: "", docker_image_tag: "", description: "", default_cpu: 2, default_ram: 4096 });
      setShowImageForm(false);
      await refreshAll(me);
    }, "镜像创建成功");
  }

  async function handleBootstrapImages() {
    await runTask(async () => {
      await apiRequest("/system-images/bootstrap", { method: "POST" });
      await refreshAll(me);
    }, "预置镜像模板已导入");
  }

  function applyQuickTemplate(template) {
    const matched = images.find((item) => item.docker_image_tag === template.image_tag);
    const profileFallbackByTemplate = {
      ubuntu: "desktop_standard",
      fedora: "dev_web",
      debian: "ops_toolkit",
      "webtop-ubuntu": "dev_python",
      "webtop-debian": "data_science",
      "webtop-fedora": "desktop_standard",
    };
    const fallbackProfile = profileFallbackByTemplate[String(template.key || "")] || "desktop_standard";
    setInstanceForm((prev) => ({
      ...prev,
      image_id: matched ? String(matched.id) : prev.image_id,
      profile_key: template.profile_key || fallbackProfile || prev.profile_key || "desktop_standard",
      name: template.name,
      cpu_limit: template.cpu_limit,
      ram_limit: template.ram_limit,
    }));
    setCreatePrecheck(null);
    setError("");
    setMessage(matched ? `已套用模板：${template.label}` : "该模板镜像尚未导入，请先点击“导入预置模板”");
  }

  function applyRecommendation(rec) {
    setInstanceForm((prev) => ({
      ...prev,
      image_id: String(rec.image_id),
      profile_key: prev.profile_key || "desktop_standard",
      name: `${rec.image_name}-智能推荐`,
      cpu_limit: Number(rec.recommended_cpu),
      ram_limit: Number(rec.recommended_ram),
    }));
    setMenu(MENU.CREATE);
    setMessage(`已应用推荐方案：${rec.image_name}（Score ${rec.score}）`);
    setError("");
  }

  function applySuggestedSpec() {
    if (!createPrecheck) return;
    setInstanceForm((prev) => ({
      ...prev,
      cpu_limit: Number(createPrecheck.suggested_cpu || prev.cpu_limit),
      ram_limit: Number(createPrecheck.suggested_ram || prev.ram_limit),
    }));
    setMessage(`已应用建议规格：${createPrecheck.suggested_cpu}C / ${createPrecheck.suggested_ram}MB`);
    setError("");
  }

  async function handlePrecheckCreate() {
    if (!instanceForm.image_id) return;
    setPrechecking(true);
    try {
      const data = await apiRequest("/instances/precheck", {
        method: "POST",
        body: JSON.stringify({
          image_id: Number(instanceForm.image_id),
          name: instanceForm.name,
          profile_key: instanceForm.profile_key,
          cpu_limit: Number(instanceForm.cpu_limit),
          ram_limit: Number(instanceForm.ram_limit),
        }),
      });
      setCreatePrecheck(data);
    } finally {
      setPrechecking(false);
    }
  }

  async function handleCreateInstance(event) {
    event.preventDefault();
    setCreatingInstance(true);
    try {
      await runTask(async () => {
        const data = await apiRequest("/instances/create", {
          method: "POST",
          timeoutMs: 300000,
          body: JSON.stringify({
            image_id: Number(instanceForm.image_id),
            name: instanceForm.name,
            profile_key: instanceForm.profile_key,
            cpu_limit: Number(instanceForm.cpu_limit),
            ram_limit: Number(instanceForm.ram_limit),
          }),
        });
        const createdId = data?.instance?.id;
        if (createdId) {
          setTrackingInstanceId(createdId);
          await refreshCreationProgress(createdId);
        }
        if (data?.queued) {
          setMessage(`实例已排队：${data.detail}${data.queue_reason ? `（${data.queue_reason}）` : ""}`);
        } else {
          setMessage(data?.detail || "创建请求已提交");
        }
        await refreshAll(me);
      });
    } finally {
      setCreatingInstance(false);
    }
  }

  async function handleInstanceAction(instanceId, action) {
    await runTask(async () => {
      await apiRequest(`/instances/${instanceId}/${action}`, { method: "POST" });
      await refreshAll(me);
    }, `实例 ${action} 操作已完成`);
  }

  async function handleOpenDesktop(instanceId) {
    await runTask(async () => {
      const data = await apiRequest(`/instances/${instanceId}/connect`, { method: "GET" });
      window.open(data.access_url, "_blank", "noopener,noreferrer");
    }, "远程桌面已打开");
  }

  async function handleDeleteInstance(instanceId, name) {
    if (!window.confirm(`确认删除实例 "${name}" 吗？该操作不可恢复。`)) return;
    await runTask(async () => {
      await apiRequest(`/instances/${instanceId}`, { method: "DELETE" });
      await refreshAll(me);
    }, "实例已删除");
  }

  async function handleDispatchQueue() {
    await runTask(async () => {
      await apiRequest("/scheduler/dispatch", { method: "POST" });
      await refreshAll(me);
    }, "队列调度已执行");
  }

  async function handleExportAuditCsv() {
    await runTask(async () => {
      const startTime = buildAuditStartTime();
      const allItems = [];
      let page = 1;
      let total = 0;

      do {
        const params = new URLSearchParams({
          page: String(page),
          page_size: "200",
          keyword: auditKeyword,
          category: auditCategory,
          severity: auditSeverity,
          sort: auditSort,
        });
        if (startTime) params.set("start_time", startTime);
        const data = await apiRequest(`/audit-logs?${params.toString()}`);
        total = Number(data?.total || 0);
        allItems.push(...(data?.items || []));
        page += 1;
      } while (allItems.length < total);

      const header = ["id", "timestamp", "user_id", "username", "role", "category", "severity", "chain_valid", "action", "target_id"];
      const lines = allItems.map((item) => {
        const row = [
          item.id,
          item.timestamp,
          item.user_id,
          String(item.username || "").replaceAll('"', '""'),
          item.user_role || "",
          item.category || classifyAuditAction(item.action),
          item.severity || "低",
          item.chain_valid === false ? "false" : "true",
          String(item.action || "").replaceAll('"', '""'),
          item.target_id,
        ];
        return `${row[0]},"${row[1]}",${row[2]},"${row[3]}","${row[4]}","${row[5]}","${row[6]}","${row[7]}","${row[8]}",${row[9]}`;
      });

      const blob = new Blob([`\uFEFF${[header.join(","), ...lines].join("\n")}`], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `cloudhub_audit_logs_${new Date().toISOString().slice(0, 10)}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }, "审计日志导出成功");
  }

  if (!isLoggedIn) {
    return (
      <AuthPage
        health={health}
        authMode={authMode}
        setAuthMode={setAuthMode}
        loginForm={loginForm}
        registerForm={registerForm}
        onLoginChange={(field, value) => setLoginForm((p) => ({ ...p, [field]: value }))}
        onRegisterChange={(field, value) => setRegisterForm((p) => ({ ...p, [field]: value }))}
        onLogin={handleLogin}
        onRegister={handleRegister}
        busy={busy}
        message={message}
        error={error}
      />
    );
  }

  return (
    <main className="app-layout">
      <Sidebar menu={menu} onChange={setMenu} me={me} />
      <section className="main-view">
        <Topbar menu={menu} health={health} busy={busy} onRefresh={handleRefresh} onLogout={handleLogout} />
        {message ? <p className="tip ok">{message}</p> : null}
        {error ? <p className="tip err">{error}</p> : null}

        {menu === MENU.DASHBOARD ? (
          <DashboardPage
            instances={instances}
            filteredInstances={filteredInstances}
            instanceKeyword={instanceKeyword}
            setInstanceKeyword={setInstanceKeyword}
            runningCount={runningCount}
            totalCpu={totalCpu}
            totalRam={totalRam}
            highRiskCount={highRiskCount}
            busy={busy}
            recommendations={recommendations}
            riskItems={riskItems}
            onApplyRecommendation={applyRecommendation}
            onOpenDesktop={handleOpenDesktop}
            onInstanceAction={handleInstanceAction}
            onDeleteInstance={handleDeleteInstance}
          />
        ) : null}

        {menu === MENU.MONITOR ? (
          <MonitorPage
            instanceMetrics={instanceMetrics}
            avgCpuUsage={avgCpuUsage}
            clusterStats={clusterStats}
            pendingQueueCount={pendingQueueCount}
            isAdmin={isAdmin}
            schedulerNodes={schedulerNodes}
            schedulerQueue={schedulerQueue}
            busy={busy}
            onDispatchQueue={handleDispatchQueue}
          />
        ) : null}

        {menu === MENU.CREATE ? (
          <CreatePage
            quickTemplates={QUICK_INSTANCE_TEMPLATES}
            onApplyTemplate={applyQuickTemplate}
            onApplySuggestedSpec={applySuggestedSpec}
            instanceForm={instanceForm}
            setInstanceForm={setInstanceForm}
            images={images}
            profiles={profiles}
            creatingInstance={creatingInstance}
            onCreateInstance={handleCreateInstance}
            precheck={createPrecheck}
            prechecking={prechecking}
            onPrecheck={handlePrecheckCreate}
            progress={createProgress}
          />
        ) : null}

        {menu === MENU.IMAGES ? (
          <ImagesPage
            isAdmin={isAdmin}
            imageKeyword={imageKeyword}
            setImageKeyword={setImageKeyword}
            handleBootstrapImages={handleBootstrapImages}
            showImageForm={showImageForm}
            setShowImageForm={setShowImageForm}
            imageForm={imageForm}
            setImageForm={setImageForm}
            handleCreateImage={handleCreateImage}
            filteredImages={filteredImages}
            busy={busy}
          />
        ) : null}

        {menu === MENU.AUDIT ? (
          <AuditPage
            auditKeyword={auditKeyword}
            setAuditKeyword={setAuditKeyword}
            auditCategory={auditCategory}
            setAuditCategory={setAuditCategory}
            auditRange={auditRange}
            setAuditRange={setAuditRange}
            auditSort={auditSort}
            setAuditSort={setAuditSort}
            auditSeverity={auditSeverity}
            setAuditSeverity={setAuditSeverity}
            auditCategoryStats={auditCategoryStats}
            filteredLogs={logs}
            totalFiltered={auditSummary.total || 0}
            totalAll={auditSummary.total || 0}
            pageSize={auditPageSize}
            page={auditPage}
            totalPages={auditTotalPages}
            onPageChange={setAuditPage}
            onResetFilters={() => {
              setAuditKeyword("");
              setAuditCategory("全部");
              setAuditSeverity("全部");
              setAuditRange("all");
              setAuditSort("desc");
              setAuditPage(1);
            }}
            onExportCsv={handleExportAuditCsv}
            summary={auditSummary}
            loginAnomalies={loginAnomalies}
            auditIntegrity={auditIntegrity}
            isAdmin={isAdmin}
          />
        ) : null}
      </section>
    </main>
  );
}

export default App;




