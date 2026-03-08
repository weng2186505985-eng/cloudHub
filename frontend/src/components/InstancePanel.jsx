import Panel from "./Panel";

export default function InstancePanel({
  images,
  instances,
  instanceForm,
  onInstanceChange,
  onCreateInstance,
  onAction,
  loading,
}) {
  const canCreate = !loading && Boolean(instanceForm.image_id);

  return (
    <Panel title="Cloud Instances" subtitle="Create and manage runtime lifecycle.">
      {images.length === 0 ? (
        <p className="muted">
          No image template available. Create one with an admin account first, then create instance.
        </p>
      ) : null}
      <form className="form-grid form-four" onSubmit={onCreateInstance}>
        <select
          value={instanceForm.image_id}
          onChange={(event) => onInstanceChange("image_id", event.target.value)}
        >
          <option value="">select image</option>
          {images.map((image) => (
            <option key={image.id} value={image.id}>
              {image.id} - {image.name}
            </option>
          ))}
        </select>
        <input
          placeholder="instance name"
          value={instanceForm.name}
          onChange={(event) => onInstanceChange("name", event.target.value)}
        />
        <input
          type="number"
          placeholder="cpu"
          value={instanceForm.cpu_limit}
          onChange={(event) => onInstanceChange("cpu_limit", event.target.value)}
        />
        <input
          type="number"
          placeholder="ram (mb)"
          value={instanceForm.ram_limit}
          onChange={(event) => onInstanceChange("ram_limit", event.target.value)}
        />
        <button disabled={!canCreate} type="submit">
          {loading ? "Creating..." : "Create Instance"}
        </button>
      </form>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>User</th>
              <th>Name</th>
              <th>Status</th>
              <th>VNC</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {instances.map((instance) => (
              <tr key={instance.id}>
                <td>{instance.id}</td>
                <td>{instance.user_id}</td>
                <td>{instance.name}</td>
                <td>
                  <span className={`status ${instance.status}`}>{instance.status}</span>
                </td>
                <td>
                  {instance.internal_ip || "-"}:{instance.vnc_port || "-"}
                </td>
                <td>
                  <button disabled={loading} onClick={() => onAction(instance.id, "start")} type="button">
                    Start
                  </button>
                  <button
                    className="secondary"
                    disabled={loading}
                    onClick={() => onAction(instance.id, "stop")}
                    type="button"
                  >
                    Stop
                  </button>
                  <button
                    className="ghost"
                    disabled={loading}
                    onClick={() => onAction(instance.id, "reboot")}
                    type="button"
                  >
                    Reboot
                  </button>
                </td>
              </tr>
            ))}
            {instances.length === 0 ? (
              <tr>
                <td colSpan="6">No instance yet.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
