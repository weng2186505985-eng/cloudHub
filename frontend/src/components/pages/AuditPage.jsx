import { AUDIT_CATEGORIES } from "../../constants/ui";

export default function AuditPage({
  auditKeyword,
  setAuditKeyword,
  auditCategory,
  setAuditCategory,
  auditRange,
  setAuditRange,
  auditSort,
  setAuditSort,
  auditSeverity,
  setAuditSeverity,
  auditCategoryStats,
  filteredLogs,
  totalFiltered,
  totalAll,
  pageSize,
  page,
  totalPages,
  onPageChange,
  onResetFilters,
  onExportCsv,
  summary,
  loginAnomalies,
  auditIntegrity,
  isAdmin,
}) {
  return (
    <section className="panel">
      <div className="panel-headline">
        <h2>审计日志</h2>
        <div className="toolbar">
          <input
            className="search-input"
            placeholder="按用户、动作、目标ID搜索"
            value={auditKeyword}
            onChange={(event) => setAuditKeyword(event.target.value)}
          />
          <select value={auditCategory} onChange={(event) => setAuditCategory(event.target.value)}>
            {AUDIT_CATEGORIES.map((category) => (
              <option key={category} value={category}>
                {category}
              </option>
            ))}
          </select>
          <select value={auditRange} onChange={(event) => setAuditRange(event.target.value)}>
            <option value="all">全部时间</option>
            <option value="24h">近24小时</option>
            <option value="7d">近7天</option>
            <option value="30d">近30天</option>
          </select>
          <select value={auditSort} onChange={(event) => setAuditSort(event.target.value)}>
            <option value="desc">时间降序</option>
            <option value="asc">时间升序</option>
          </select>
          <select value={auditSeverity} onChange={(event) => setAuditSeverity(event.target.value)}>
            <option value="全部">全部风险级别</option>
            <option value="高">高风险</option>
            <option value="中">中风险</option>
            <option value="低">低风险</option>
          </select>
          <button type="button" onClick={onExportCsv}>
            导出CSV
          </button>
          <button type="button" className="ghost-btn" onClick={onResetFilters}>
            重置筛选
          </button>
        </div>
      </div>

      <div className="audit-summary">
        <span>筛选结果：{totalFiltered}</span>
        <span>总日志：{totalAll}</span>
        <span>当前页：{page} / {totalPages}</span>
        <span>每页：{pageSize}</span>
      </div>

      <div className="audit-kpi-grid">
        <article className="stat-card">
          <p>高风险操作</p>
          <strong>{summary?.by_severity?.["高"] ?? 0}</strong>
        </article>
        <article className="stat-card">
          <p>认证相关</p>
          <strong>{summary?.by_category?.["认证"] ?? 0}</strong>
        </article>
        <article className="stat-card">
          <p>实例运维</p>
          <strong>{summary?.by_category?.["实例运维"] ?? 0}</strong>
        </article>
        <article className="stat-card">
          <p>系统事件</p>
          <strong>{summary?.by_category?.["系统"] ?? 0}</strong>
        </article>
      </div>

      <div className="audit-security-grid">
        <article className="panel panel-sub">
          <div className="panel-headline">
            <h2>登录异常账号</h2>
            <p className="hint">60分钟窗口，识别暴力尝试和多IP异常</p>
          </div>
          <table>
            <thead>
              <tr>
                <th>用户名</th>
                <th>失败</th>
                <th>成功</th>
                <th>来源IP数</th>
                <th>最新IP</th>
                <th>风险分</th>
              </tr>
            </thead>
            <tbody>
              {(loginAnomalies || []).slice(0, 6).map((item) => (
                <tr key={item.username}>
                  <td>{item.username}</td>
                  <td>{item.failed_count}</td>
                  <td>{item.success_count}</td>
                  <td>{item.unique_ip_count}</td>
                  <td>{item.latest_ip || "-"}</td>
                  <td>
                    <span
                      className={`util-tag ${
                        item.risk_score >= 70 ? "danger" : item.risk_score >= 40 ? "warn" : "ok"
                      }`}
                    >
                      {item.risk_score}
                    </span>
                  </td>
                </tr>
              ))}
              {(loginAnomalies || []).length === 0 ? (
                <tr>
                  <td colSpan="6">暂无异常登录风险</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </article>

        {isAdmin ? (
          <article className="panel panel-sub">
            <div className="panel-headline">
              <h2>审计链完整性</h2>
              <p className="hint">基于 prev_hash / event_hash 校验</p>
            </div>
            <div className="audit-integrity-box">
              <p>校验数量：{auditIntegrity?.checked || 0}</p>
              <p>断链条目：{auditIntegrity?.broken || 0}</p>
              <p>
                状态：
                <span className={`util-tag ${auditIntegrity?.is_valid ? "ok" : "danger"}`}>
                  {auditIntegrity?.is_valid ? "完整" : "异常"}
                </span>
              </p>
            </div>
          </article>
        ) : null}
      </div>

      <div className="audit-cats">
        {AUDIT_CATEGORIES.map((category) => (
          <span key={category} className={`cat-pill ${auditCategory === category ? "active" : ""}`}>
            {category} {auditCategoryStats[category] ?? 0}
          </span>
        ))}
      </div>

      <table>
        <thead>
          <tr>
            <th>时间</th>
            <th>用户</th>
            <th>角色</th>
            <th>分类</th>
            <th>风险级别</th>
            <th>链完整性</th>
            <th>动作</th>
            <th>目标ID</th>
            <th>日志ID</th>
          </tr>
        </thead>
        <tbody>
          {filteredLogs.map((item) => (
            <tr key={item.id}>
              <td>{String(item.timestamp).replace("T", " ")}</td>
              <td>
                {item.username} (#{item.user_id})
              </td>
              <td>{item.user_role}</td>
              <td>
                <span className="audit-tag">{item.category || "其他"}</span>
              </td>
              <td>
                <span
                  className={`util-tag ${
                    item.severity === "高" ? "danger" : item.severity === "中" ? "warn" : "ok"
                  }`}
                >
                  {item.severity || "低"}
                </span>
              </td>
              <td>
                <span className={`util-tag ${item.chain_valid === false ? "danger" : "ok"}`}>
                  {item.chain_valid === false ? "异常" : "正常"}
                </span>
              </td>
              <td>{item.action}</td>
              <td>{item.target_id}</td>
              <td>{item.id}</td>
            </tr>
          ))}
          {filteredLogs.length === 0 ? (
            <tr>
              <td colSpan="9">暂无日志数据</td>
            </tr>
          ) : null}
        </tbody>
      </table>

      <div className="audit-pagination">
        <button
          type="button"
          className="ghost-btn"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
        >
          上一页
        </button>
        <button
          type="button"
          className="ghost-btn"
          disabled={page >= totalPages}
          onClick={() => onPageChange(page + 1)}
        >
          下一页
        </button>
      </div>
    </section>
  );
}
