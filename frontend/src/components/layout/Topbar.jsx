import { MENU_META } from "../../constants/ui";

export default function Topbar({
  menu,
  health,
  busy,
  onRefresh,
  onLogout,
}) {
  const meta = MENU_META[menu] || MENU_META.dashboard;
  return (
    <header className="topbar">
      <div>
        <h1>{meta.title}</h1>
        <p>
          {meta.subtitle} · {health === "connected" ? "后端在线" : "后端不可用"}
        </p>
      </div>
      <div className="top-actions">
        <button onClick={onRefresh} type="button" disabled={busy}>
          刷新
        </button>
        <button className="danger" onClick={onLogout} type="button" disabled={busy}>
          退出登录
        </button>
      </div>
    </header>
  );
}
