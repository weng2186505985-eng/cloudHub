export default function AuthPage({
  health,
  authMode,
  setAuthMode,
  loginForm,
  registerForm,
  onLoginChange,
  onRegisterChange,
  onLogin,
  onRegister,
  busy,
  message,
  error,
}) {
  return (
    <main className="login-page">
      <section className="login-hero">
        <div className="hero-pill">CloudHub | 基于云电脑服务的集成式业务平台</div>
        <h1>简洁、安全、可观测的云桌面交付与运维</h1>
        <p>支持镜像管理、实例生命周期控制、远程桌面接入、调度与审计分析。</p>
        <div className="hero-status">
          <span className={`dot ${health === "connected" ? "ok" : "bad"}`} />
          <div>
            <strong>系统状态</strong>
            <p>{health === "connected" ? "后端连接正常" : "后端不可用，请检查服务"}</p>
          </div>
        </div>
      </section>

      <section className="login-form-wrap">
        <div className="auth-box">
          <h2>{authMode === "login" ? "管理员 / 用户登录" : "创建新账号"}</h2>
          <div className="auth-switch">
            <button
              className={authMode === "login" ? "active" : ""}
              onClick={() => setAuthMode("login")}
              type="button"
            >
              登录
            </button>
            <button
              className={authMode === "register" ? "active" : ""}
              onClick={() => setAuthMode("register")}
              type="button"
            >
              注册
            </button>
          </div>

          {authMode === "login" ? (
            <form onSubmit={onLogin} className="auth-form">
              <label>用户名</label>
              <input
                name="username"
                value={loginForm.username}
                onChange={(event) => onLoginChange("username", event.target.value)}
              />
              <label>密码</label>
              <input
                name="password"
                type="password"
                value={loginForm.password}
                onChange={(event) => onLoginChange("password", event.target.value)}
              />
              <button disabled={busy} type="submit">
                {busy ? "登录中..." : "进入控制台"}
              </button>
            </form>
          ) : (
            <form onSubmit={onRegister} className="auth-form">
              <label>用户名</label>
              <input
                name="username"
                value={registerForm.username}
                onChange={(event) => onRegisterChange("username", event.target.value)}
              />
              <label>邮箱</label>
              <input
                name="email"
                value={registerForm.email}
                onChange={(event) => onRegisterChange("email", event.target.value)}
              />
              <label>密码</label>
              <input
                name="password"
                type="password"
                value={registerForm.password}
                onChange={(event) => onRegisterChange("password", event.target.value)}
              />
              <button disabled={busy} type="submit">
                {busy ? "提交中..." : "立即注册"}
              </button>
            </form>
          )}

          {message ? <p className="tip ok">{message}</p> : null}
          {error ? <p className="tip err">{error}</p> : null}
        </div>
      </section>
    </main>
  );
}
