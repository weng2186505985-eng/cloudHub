export default function MonitorPage({
  instanceMetrics,
  avgCpuUsage,
  clusterStats,
  pendingQueueCount,
  isAdmin,
  schedulerNodes,
  schedulerQueue,
  busy,
  onDispatchQueue,
}) {
  const totalMemUsage = instanceMetrics.reduce((s, i) => s + Number(i.memory_usage_mb || 0), 0);
  const totalMemLimit = instanceMetrics.reduce((s, i) => s + Number(i.memory_limit_mb || 0), 0);
  const avgMemPct = instanceMetrics.length
    ? instanceMetrics.reduce((s, i) => s + Number(i.memory_percent || 0), 0) / instanceMetrics.length
    : 0;
  const totalNetRx = instanceMetrics.reduce((s, i) => s + Number(i.net_rx_mb || 0), 0);
  const totalNetTx = instanceMetrics.reduce((s, i) => s + Number(i.net_tx_mb || 0), 0);
  const totalDiskRead = instanceMetrics.reduce((s, i) => s + Number(i.blk_read_mb || 0), 0);
  const totalDiskWrite = instanceMetrics.reduce((s, i) => s + Number(i.blk_write_mb || 0), 0);

  const latestSample = instanceMetrics
    .map((i) => i.sampled_at)
    .filter(Boolean)
    .sort()
    .at(-1);

  return (
    <section className="panel">
      <div className="panel-headline">
        <h2>运行实例资源监控</h2>
        <p className="hint">文本模式，每秒刷新真实容器指标</p>
      </div>

      <section className="stats-grid">
        <article className="stat-card">
          <p>运行实例数</p>
          <strong>{instanceMetrics.length}</strong>
        </article>
        <article className="stat-card">
          <p>平均 CPU</p>
          <strong>{avgCpuUsage.toFixed(2)}%</strong>
        </article>
        <article className="stat-card">
          <p>平均内存占比</p>
          <strong>{avgMemPct.toFixed(2)}%</strong>
        </article>
        <article className="stat-card">
          <p>网络总吞吐</p>
          <strong>{(totalNetRx + totalNetTx).toFixed(2)} MB</strong>
        </article>
        <article className="stat-card">
          <p>磁盘总吞吐</p>
          <strong>{(totalDiskRead + totalDiskWrite).toFixed(2)} MB</strong>
        </article>
      </section>

      <section className="panel panel-sub">
        <div className="panel-headline">
          <h2>文本资源摘要</h2>
          <p className="hint">不展示图表，仅显示关键聚合值</p>
        </div>
        <table>
          <tbody>
            <tr>
              <th>总内存占用 / 限额</th>
              <td>{totalMemUsage.toFixed(2)} / {totalMemLimit.toFixed(2)} MB</td>
            </tr>
            <tr>
              <th>网络接收 / 发送</th>
              <td>{totalNetRx.toFixed(2)} / {totalNetTx.toFixed(2)} MB</td>
            </tr>
            <tr>
              <th>磁盘读取 / 写入</th>
              <td>{totalDiskRead.toFixed(2)} / {totalDiskWrite.toFixed(2)} MB</td>
            </tr>
            <tr>
              <th>最近采样时间</th>
              <td>{latestSample ? String(latestSample).replace("T", " ").replace("Z", "") : "-"}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section className="panel panel-sub">
        <div className="panel-headline">
          <h2>调度节点容量</h2>
          <p className="hint">Best-Fit 准入调度，防止资源超卖</p>
        </div>
        <section className="stats-grid">
          <article className="stat-card"><p>集群 CPU 利用率</p><strong>{clusterStats.cpuPct.toFixed(1)}%</strong></article>
          <article className="stat-card"><p>集群内存利用率</p><strong>{clusterStats.ramPct.toFixed(1)}%</strong></article>
          <article className="stat-card"><p>可承载 2C/4G 数</p><strong>{clusterStats.estFit24} 台</strong></article>
          {isAdmin ? <article className="stat-card"><p>排队任务数</p><strong>{pendingQueueCount}</strong></article> : null}
        </section>
        <table>
          <thead>
            <tr>
              <th>节点</th><th>CPU 使用</th><th>CPU 利用率</th><th>内存使用</th><th>内存利用率</th><th>可用 CPU</th><th>可用内存</th><th>调度判定</th>
            </tr>
          </thead>
          <tbody>
            {schedulerNodes.map((node) => {
              const cpuUsed = Number(node.used_cpu || 0);
              const cpuTotal = Number(node.total_cpu || 0);
              const ramUsed = Number(node.used_ram || 0);
              const ramTotal = Number(node.total_ram || 0);
              const cpuPct = cpuTotal > 0 ? (cpuUsed / cpuTotal) * 100 : 0;
              const ramPct = ramTotal > 0 ? (ramUsed / ramTotal) * 100 : 0;
              const bottleneck = Math.max(cpuPct, ramPct);
              const level = bottleneck >= 90 ? "高压" : bottleneck >= 70 ? "紧张" : "充足";
              return (
                <tr key={node.id}>
                  <td>{node.name}</td>
                  <td>{node.used_cpu}/{node.total_cpu}</td>
                  <td><span className={`util-tag ${cpuPct >= 90 ? "danger" : cpuPct >= 70 ? "warn" : "ok"}`}>{cpuPct.toFixed(1)}%</span></td>
                  <td>{node.used_ram}/{node.total_ram} MB</td>
                  <td><span className={`util-tag ${ramPct >= 90 ? "danger" : ramPct >= 70 ? "warn" : "ok"}`}>{ramPct.toFixed(1)}%</span></td>
                  <td>{Math.max(0, Number(node.total_cpu) - Number(node.used_cpu))}</td>
                  <td>{Math.max(0, Number(node.total_ram) - Number(node.used_ram))} MB</td>
                  <td>{level}</td>
                </tr>
              );
            })}
            {schedulerNodes.length === 0 ? <tr><td colSpan="8">暂无节点容量数据</td></tr> : null}
          </tbody>
        </table>
      </section>

      {isAdmin ? (
        <section className="panel panel-sub">
          <div className="panel-headline">
            <h2>实例调度队列</h2>
            <button type="button" onClick={onDispatchQueue} disabled={busy}>手动调度队列</button>
          </div>
          <table>
            <thead>
              <tr><th>队列ID</th><th>实例ID</th><th>用户ID</th><th>请求类型</th><th>优先级</th><th>状态</th><th>原因</th></tr>
            </thead>
            <tbody>
              {schedulerQueue.map((item) => (
                <tr key={item.id}>
                  <td>{item.id}</td><td>{item.instance_id}</td><td>{item.user_id}</td><td>{item.request_type}</td><td>{item.priority}</td><td>{item.status}</td><td>{item.reason || "-"}</td>
                </tr>
              ))}
              {schedulerQueue.length === 0 ? <tr><td colSpan="7">当前无排队任务</td></tr> : null}
            </tbody>
          </table>
        </section>
      ) : null}

      <table>
        <thead>
          <tr><th>实例</th><th>CPU 使用率</th><th>内存使用</th><th>内存占比</th><th>网络接收</th><th>网络发送</th><th>磁盘读</th><th>磁盘写</th><th>采样时间</th></tr>
        </thead>
        <tbody>
          {instanceMetrics.map((item) => (
            <tr key={item.instance_id}>
              <td>{item.instance_name} #{item.instance_id}</td>
              <td>{Number(item.cpu_percent).toFixed(2)}%</td>
              <td>{Number(item.memory_usage_mb).toFixed(2)} / {Number(item.memory_limit_mb).toFixed(2)} MB</td>
              <td>{Number(item.memory_percent).toFixed(2)}%</td>
              <td>{Number(item.net_rx_mb).toFixed(2)} MB</td>
              <td>{Number(item.net_tx_mb).toFixed(2)} MB</td>
              <td>{Number(item.blk_read_mb).toFixed(2)} MB</td>
              <td>{Number(item.blk_write_mb).toFixed(2)} MB</td>
              <td>{String(item.sampled_at).replace("T", " ").replace("Z", "")}</td>
            </tr>
          ))}
          {instanceMetrics.length === 0 ? <tr><td colSpan="9">暂无运行实例监控数据（请先启动实例）</td></tr> : null}
        </tbody>
      </table>
    </section>
  );
}
