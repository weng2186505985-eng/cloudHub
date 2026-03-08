function CountCard({ label, value, tone }) {
  return (
    <article className={`count-card ${tone}`}>
      <p>{label}</p>
      <strong>{value}</strong>
    </article>
  );
}

export default function StatCards({ instances, images, logs }) {
  const running = instances.filter((item) => item.status === "running").length;
  const stopped = instances.filter((item) => item.status === "stopped").length;

  return (
    <div className="count-grid">
      <CountCard label="Images" value={images.length} tone="blue" />
      <CountCard label="Instances" value={instances.length} tone="teal" />
      <CountCard label="Running" value={running} tone="green" />
      <CountCard label="Stopped" value={stopped} tone="orange" />
      <CountCard label="Audit Logs" value={logs.length} tone="slate" />
    </div>
  );
}
