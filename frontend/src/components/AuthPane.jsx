export default function AuthPane({
  registerForm,
  loginForm,
  onRegisterChange,
  onLoginChange,
  onRegister,
  onLogin,
  loading,
}) {
  return (
    <div className="auth-wrap">
      <section className="auth-card">
        <h3>Create Account</h3>
        <form className="form-grid" onSubmit={onRegister}>
          <input
            placeholder="username"
            value={registerForm.username}
            onChange={(event) => onRegisterChange("username", event.target.value)}
          />
          <input
            placeholder="email"
            value={registerForm.email}
            onChange={(event) => onRegisterChange("email", event.target.value)}
          />
          <input
            type="password"
            placeholder="password"
            value={registerForm.password}
            onChange={(event) => onRegisterChange("password", event.target.value)}
          />
          <button disabled={loading} type="submit">
            Register
          </button>
        </form>
      </section>

      <section className="auth-card">
        <h3>Sign In</h3>
        <form className="form-grid" onSubmit={onLogin}>
          <input
            placeholder="username"
            value={loginForm.username}
            onChange={(event) => onLoginChange("username", event.target.value)}
          />
          <input
            type="password"
            placeholder="password"
            value={loginForm.password}
            onChange={(event) => onLoginChange("password", event.target.value)}
          />
          <button disabled={loading} type="submit">
            Login
          </button>
        </form>
      </section>
    </div>
  );
}
