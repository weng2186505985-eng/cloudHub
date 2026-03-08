import Panel from "./Panel";

export default function ImagePanel({
  isAdmin,
  images,
  imageForm,
  onChange,
  onSubmit,
  loading,
}) {
  return (
    <Panel
      title="Image Templates"
      subtitle="Use templates to create cloud desktop instances."
    >
      {isAdmin ? (
        <form className="form-grid form-five" onSubmit={onSubmit}>
          <input
            placeholder="name"
            value={imageForm.name}
            onChange={(event) => onChange("name", event.target.value)}
          />
          <input
            placeholder="docker image tag"
            value={imageForm.docker_image_tag}
            onChange={(event) => onChange("docker_image_tag", event.target.value)}
          />
          <input
            placeholder="description"
            value={imageForm.description}
            onChange={(event) => onChange("description", event.target.value)}
          />
          <input
            type="number"
            placeholder="default cpu"
            value={imageForm.default_cpu}
            onChange={(event) => onChange("default_cpu", event.target.value)}
          />
          <input
            type="number"
            placeholder="default ram"
            value={imageForm.default_ram}
            onChange={(event) => onChange("default_ram", event.target.value)}
          />
          <button disabled={loading} type="submit">
            Create Image
          </button>
        </form>
      ) : (
        <p className="muted">Read-only view. Admin role required to create image templates.</p>
      )}

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Name</th>
              <th>Tag</th>
              <th>CPU</th>
              <th>RAM</th>
            </tr>
          </thead>
          <tbody>
            {images.map((image) => (
              <tr key={image.id}>
                <td>{image.id}</td>
                <td>{image.name}</td>
                <td>{image.docker_image_tag}</td>
                <td>{image.default_cpu}</td>
                <td>{image.default_ram}</td>
              </tr>
            ))}
            {images.length === 0 ? (
              <tr>
                <td colSpan="5">No image template yet.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
