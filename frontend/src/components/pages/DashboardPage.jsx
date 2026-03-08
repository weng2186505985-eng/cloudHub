import StatusBadge from "../shared/StatusBadge";

export default function DashboardPage({
  instances,
  filteredInstances,
  instanceKeyword,
  setInstanceKeyword,
  runningCount,
  totalCpu,
  totalRam,
  highRiskCount,
  busy,
  recommendations,
  riskItems,
  onApplyRecommendation,
  onOpenDesktop,
  onInstanceAction,
  onDeleteInstance,
}) {
  return (
    <>
      <section className="stats-grid">
        <article className="stat-card">
          <p>实例总数</p>
          <strong>{instances.length}</strong>
        </article>
        <article className="stat-card">
          <p>运行中</p>
          <strong>{runningCount}</strong>
        </article>
        <article className="stat-card">
          <p>vCPU 总计</p>
          <strong>{totalCpu}</strong>
        </article>
        <article className="stat-card">
          <p>内存总计</p>
          <strong>{totalRam} MB</strong>
        </article>
        <article className="stat-card">
          <p>高风险告警</p>
          <strong>{highRiskCount}</strong>
        </article>
      </section>

      <section className="panel">
        <div className="panel-headline">
          <h2>我的云桌面</h2>
          <input
            className="search-input"
            placeholder="按实例名、IP、ID 搜索"
            value={instanceKeyword}
            onChange={(event) => setInstanceKeyword(event.target.value)}
          />
        </div>

        <div className="instance-grid">
          {filteredInstances.map((item) => (
            <article className="instance-card" key={item.id}>
              <header>
                <div>
                  <h3>{item.name}</h3>
                  <p>
                    #{item.id} | {item.internal_ip || "-"}:{item.vnc_port || "-"}
                  </p>
                </div>
                <StatusBadge status={item.status} />
              </header>
              <div className="instance-meta">
                <span>CPU: {item.cpu_limit}</span>
                <span>RAM: {item.ram_limit} MB</span>
                <span>Profile: {item.profile_key || "desktop_standard"}</span>
              </div>
              <div className="instance-actions">
                <button className="remote-btn" disabled={busy} onClick={() => onOpenDesktop(item.id)} type="button">
                  进入桌面
                </button>
                <button disabled={busy} onClick={() => onInstanceAction(item.id, "start")} type="button">
                  启动
                </button>
                <button className="sub-btn" disabled={busy} onClick={() => onInstanceAction(item.id, "stop")} type="button">
                  停止
                </button>
                <button className="ghost-btn" disabled={busy} onClick={() => onInstanceAction(item.id, "reboot")} type="button">
                  重启
                </button>
                <button className="danger" disabled={busy} onClick={() => onDeleteInstance(item.id, item.name)} type="button">
                  删除
                </button>
              </div>
            </article>
          ))}

          {filteredInstances.length === 0 ? (
            <article className="instance-card empty-card">
              <h3>暂无实例</h3>
              <p>请进入“创建实例”页面完成创建。</p>
            </article>
          ) : null}
        </div>
      </section>

      <section className="panel">
        <div className="panel-headline">
          <h2>智能建议与风险洞察</h2>
          <p className="hint">算法引擎：TOPSIS 多指标推荐 + 审计异常评分</p>
        </div>
        <div className="ai-grid">
          <div className="ai-card">
            <h3>TOPSIS 镜像推荐</h3>
            {recommendations.length === 0 ? (
              <p className="hint">暂无推荐数据</p>
            ) : (
              <ul className="ai-list">
                {recommendations.map((item) => (
                  <li key={item.image_id}>
                    <div>
                      <strong>{item.image_name}</strong>
                      <p>
                        建议规格: {item.recommended_cpu} CPU / {item.recommended_ram} MB
                      </p>
                      <p className="hint">{item.reason}</p>
                      <button className="apply-reco" onClick={() => onApplyRecommendation(item)} type="button">
                        应用并去创建
                      </button>
                    </div>
                    <span className="score-chip">Score {item.score}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="ai-card">
            <h3>审计异常检测</h3>
            {riskItems.length === 0 ? (
              <p className="hint">暂无风险数据</p>
            ) : (
              <ul className="ai-list">
                {riskItems.slice(0, 5).map((item) => (
                  <li key={item.user_id}>
                    <div>
                      <strong>用户 {item.user_id}</strong>
                      <p>
                        近 1 小时行为值 {item.latest_hour_actions}，基线 {item.baseline_avg}，Z={item.z_score}
                      </p>
                      <p>{item.reasons.join(" / ")}</p>
                    </div>
                    <span className={`score-chip ${item.risk_score >= 60 ? "high" : ""}`}>
                      Risk {item.risk_score}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </section>
    </>
  );
}
