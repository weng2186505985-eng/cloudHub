function badgeClass(status) {
  if (status === "running") return "badge success";
  if (status === "provisioning") return "badge warning";
  if (status === "stopped") return "badge muted";
  return "badge";
}

export default function StatusBadge({ status }) {
  return <span className={badgeClass(status)}>{status}</span>;
}
