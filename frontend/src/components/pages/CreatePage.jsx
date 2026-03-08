export default function CreatePage({
  quickTemplates,
  onApplyTemplate,
  onApplySuggestedSpec,
  instanceForm,
  setInstanceForm,
  images,
  profiles,
  creatingInstance,
  onCreateInstance,
  precheck,
  prechecking,
  onPrecheck,
  progress,
}) {
  const canSubmit =
    Boolean(instanceForm.image_id) &&
    Number(instanceForm.cpu_limit) > 0 &&
    Number(instanceForm.ram_limit) > 0 &&
    String(instanceForm.name || "").trim().length > 0 &&
    !creatingInstance;

  const showApplySuggestion =
    Boolean(precheck) &&
    !precheck.capacity_ok &&
    (Number(precheck?.suggested_cpu || 0) !== Number(instanceForm.cpu_limit || 0) ||
      Number(precheck?.suggested_ram || 0) !== Number(instanceForm.ram_limit || 0));

  const selectedProfile = (profiles || []).find((p) => p.key === instanceForm.profile_key) || null;

  return (
    <section className="panel">
      <div className="panel-headline">
        <h2>创建新实例</h2>
        <div className="quick-template-row">
          {quickTemplates.map((tpl) => (
            <button className="quick-tag" key={tpl.key} onClick={() => onApplyTemplate(tpl)} type="button">
              {tpl.label}
            </button>
          ))}
        </div>
      </div>

      <div className="create-grid">
        <form className="create-page-form create-page-form-vertical" onSubmit={onCreateInstance}>
          <label>系统镜像（Base）</label>
          <select
            value={instanceForm.image_id}
            onChange={(event) => setInstanceForm((prev) => ({ ...prev, image_id: event.target.value }))}
          >
            <option value="">选择镜像</option>
            {images.map((img) => (
              <option key={img.id} value={img.id}>
                #{img.id} {img.name} ({img.docker_image_tag})
              </option>
            ))}
          </select>

          <label>运行配置（Profile）</label>
          <select
            value={instanceForm.profile_key || "desktop_standard"}
            onChange={(event) => setInstanceForm((prev) => ({ ...prev, profile_key: event.target.value }))}
          >
            {(profiles || []).map((profile) => (
              <option key={profile.key} value={profile.key}>
                {profile.label} ({profile.recommended_cpu}C/{profile.recommended_ram}MB)
              </option>
            ))}
            {(!profiles || profiles.length === 0) ? (
              <option value="desktop_standard">标准桌面 (2C/4096MB)</option>
            ) : null}
          </select>
          {selectedProfile ? (
            <p className="hint">{selectedProfile.description}</p>
          ) : null}

          <label>实例名称</label>
          <input
            value={instanceForm.name}
            onChange={(event) => setInstanceForm((prev) => ({ ...prev, name: event.target.value }))}
            placeholder="例如：Dev-Ubuntu-01"
          />

          <div className="create-inline">
            <div>
              <label>CPU 核数</label>
              <input
                type="number"
                min="1"
                value={instanceForm.cpu_limit}
                onChange={(event) => setInstanceForm((prev) => ({ ...prev, cpu_limit: event.target.value }))}
              />
            </div>
            <div>
              <label>内存 (MB)</label>
              <input
                type="number"
                min="512"
                step="256"
                value={instanceForm.ram_limit}
                onChange={(event) => setInstanceForm((prev) => ({ ...prev, ram_limit: event.target.value }))}
              />
            </div>
          </div>

          <div className="create-actions">
            <button
              type="button"
              className="ghost-btn"
              onClick={onPrecheck}
              disabled={!instanceForm.image_id || prechecking}
            >
              {prechecking ? "预检中..." : "手动预检"}
            </button>
            <button disabled={!canSubmit} type="submit">
              {creatingInstance ? "正在创建..." : "创建实例"}
            </button>
          </div>
        </form>

        <aside className="create-check-panel">
          <h3>创建前检查</h3>
          {!precheck ? (
            <p className="hint">填写参数后会自动预检，也可以点击“手动预检”。</p>
          ) : (
            <ul className="create-check-list">
              <li>
                镜像可用：
                <span className={`util-tag ${precheck.image_exists ? "ok" : "danger"}`}>
                  {precheck.image_exists ? "可用" : "不存在"}
                </span>
              </li>
              <li>
                名称冲突：
                <span className={`util-tag ${precheck.duplicate_name ? "danger" : "ok"}`}>
                  {precheck.duplicate_name ? "已存在" : "无冲突"}
                </span>
              </li>
              <li>
                资源可即时分配：
                <span className={`util-tag ${precheck.capacity_ok ? "ok" : "warn"}`}>
                  {precheck.capacity_ok ? "可分配" : "可能排队"}
                </span>
              </li>
              <li>
                规范名称：<strong>{precheck.normalized_name}</strong>
              </li>
              <li>
                建议规格：{precheck.suggested_cpu}C / {precheck.suggested_ram}MB
              </li>
              {precheck.queue_reason ? <li>排队原因：{precheck.queue_reason}</li> : null}
              {showApplySuggestion ? (
                <li>
                  <button type="button" className="ghost-btn" onClick={onApplySuggestedSpec}>
                    应用建议规格
                  </button>
                </li>
              ) : null}
            </ul>
          )}
        </aside>
      </div>

      {progress ? (
        <section className="create-progress-panel">
          <div className="panel-headline">
            <h2>创建任务状态</h2>
            <p className="hint">
              实例 #{progress.instance_id} · {progress.instance_name} · 当前阶段：{progress.current_stage}
            </p>
          </div>
          <div className="create-progress-steps">
            {(progress.steps || []).map((step) => (
              <article key={step.key} className={`progress-step ${step.status}`}>
                <div className="progress-dot" />
                <div>
                  <strong>{step.title}</strong>
                  <p className="hint">
                    状态：{step.status}
                    {step.timestamp ? ` · ${String(step.timestamp).replace("T", " ").replace("Z", "")}` : ""}
                  </p>
                  {step.detail ? <p className="hint">{step.detail}</p> : null}
                </div>
              </article>
            ))}
          </div>
        </section>
      ) : null}

      {images.length === 0 ? <p className="hint">请先由管理员创建或导入镜像模板。</p> : null}
    </section>
  );
}
