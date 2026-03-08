import { MENU } from "../../constants/ui";

const NAV_ITEMS = [
  { key: MENU.DASHBOARD, label: "仪表盘" },
  { key: MENU.MONITOR, label: "运行监控" },
  { key: MENU.CREATE, label: "创建实例" },
  { key: MENU.IMAGES, label: "镜像管理" },
  { key: MENU.AUDIT, label: "审计日志" },
];

export default function Sidebar({ menu, onChange, me }) {
  return (
    <aside className="sidebar">
      <div className="brand-box">
        <div className="brand-mark">CH</div>
        <div>
          <strong>CloudHub</strong>
          <p>云电脑集成平台</p>
        </div>
      </div>

      <nav className="menu-list">
        {NAV_ITEMS.map((item) => (
          <button
            key={item.key}
            className={menu === item.key ? "active" : ""}
            onClick={() => onChange(item.key)}
            type="button"
          >
            {item.label}
          </button>
        ))}
      </nav>

      <div className="sidebar-foot">
        <p>{me?.username || "-"}</p>
        <span>{me?.role || "-"}</span>
      </div>
    </aside>
  );
}
