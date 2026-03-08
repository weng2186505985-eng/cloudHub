import Panel from "./Panel";

export default function AuditPanel({ logs }) {
  return (
    <Panel title="Audit Trail" subtitle="Every action is tracked for review.">
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>User</th>
              <th>Action</th>
              <th>Target</th>
              <th>Timestamp</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((log) => (
              <tr key={log.id}>
                <td>{log.id}</td>
                <td>{log.user_id}</td>
                <td>{log.action}</td>
                <td>{log.target_id}</td>
                <td>{String(log.timestamp).replace("T", " ")}</td>
              </tr>
            ))}
            {logs.length === 0 ? (
              <tr>
                <td colSpan="5">No audit record yet.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
