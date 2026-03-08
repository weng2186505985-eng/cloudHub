export default function ImagesPage({
  isAdmin,
  imageKeyword,
  setImageKeyword,
  handleBootstrapImages,
  showImageForm,
  setShowImageForm,
  imageForm,
  setImageForm,
  handleCreateImage,
  filteredImages,
  busy,
}) {
  return (
    <section className="panel">
      <div className="panel-headline">
        <h2>系统镜像管理</h2>
        <div className="toolbar">
          <input
            className="search-input"
            placeholder="按名称、Tag、ID 搜索"
            value={imageKeyword}
            onChange={(event) => setImageKeyword(event.target.value)}
          />
          {isAdmin ? (
            <>
              <button onClick={handleBootstrapImages} type="button" disabled={busy}>导入预置模板</button>
              <button onClick={() => setShowImageForm((v) => !v)} type="button">{showImageForm ? "收起" : "新增镜像"}</button>
            </>
          ) : null}
        </div>
      </div>

      {showImageForm && isAdmin ? (
        <form className="image-form" onSubmit={handleCreateImage}>
          <input placeholder="镜像名称" value={imageForm.name} onChange={(event) => setImageForm((prev) => ({ ...prev, name: event.target.value }))} />
          <input placeholder="Docker 镜像 Tag" value={imageForm.docker_image_tag} onChange={(event) => setImageForm((prev) => ({ ...prev, docker_image_tag: event.target.value }))} />
          <input placeholder="描述" value={imageForm.description} onChange={(event) => setImageForm((prev) => ({ ...prev, description: event.target.value }))} />
          <input type="number" placeholder="默认 CPU" value={imageForm.default_cpu} onChange={(event) => setImageForm((prev) => ({ ...prev, default_cpu: event.target.value }))} />
          <input type="number" placeholder="默认内存(MB)" value={imageForm.default_ram} onChange={(event) => setImageForm((prev) => ({ ...prev, default_ram: event.target.value }))} />
          <button disabled={busy} type="submit">创建</button>
        </form>
      ) : null}

      <table>
        <thead>
          <tr><th>ID</th><th>名称</th><th>Docker Tag</th><th>CPU</th><th>内存</th><th>描述</th></tr>
        </thead>
        <tbody>
          {filteredImages.map((item) => (
            <tr key={item.id}>
              <td>{item.id}</td>
              <td>{item.name}</td>
              <td>{item.docker_image_tag}</td>
              <td>{item.default_cpu}</td>
              <td>{item.default_ram}</td>
              <td>{item.description || "-"}</td>
            </tr>
          ))}
          {filteredImages.length === 0 ? (
            <tr><td colSpan="6">暂无镜像数据</td></tr>
          ) : null}
        </tbody>
      </table>
    </section>
  );
}
