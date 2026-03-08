export function classifyAuditAction(action) {
  const upper = String(action || "").toUpperCase();
  if (
    upper.includes("INSTANCE") ||
    upper.includes("DESKTOP") ||
    upper.includes("OPEN_REMOTE") ||
    upper.includes("REBOOT")
  ) {
    return "实例运维";
  }
  if (upper.includes("IMAGE")) return "镜像管理";
  if (upper.includes("REGISTER") || upper.includes("LOGIN") || upper.includes("AUTH")) {
    return "认证";
  }
  if (upper.includes("SYSTEM")) return "系统";
  return "其他";
}
