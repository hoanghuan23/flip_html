import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { StudioProvider } from "./store";
import "./global.css";
import { refreshStyleConfig } from "./styleConfig";

function Workspace() {
  const [ready, setReady] = React.useState(false);
  const [error, setError] = React.useState("");
  const load = React.useCallback(() => {
    setError("");
    void refreshStyleConfig().then(() => setReady(true))
      .catch(error => setError(error instanceof Error ? error.message : "Không tải được phong cách."));
  }, []);
  React.useEffect(load, [load]);
  if (!ready) return <main style={{ padding: 32 }}>
    <p role={error ? "alert" : "status"}>{error || "Đang mở không gian sáng tạo…"}</p>
    {error && <button onClick={load}>Thử kết nối lại</button>}
  </main>;
  return <StudioProvider><App /></StudioProvider>;
}

/** Shows a render error instead of leaving the whole page blank. */
class AppErrorBoundary extends React.Component<{ children: React.ReactNode }, { error?: Error }> {
  state: { error?: Error } = {};
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error, info: React.ErrorInfo) { console.error(error, info.componentStack); }
  render() {
    if (!this.state.error) return this.props.children;
    return <main style={{ padding: 32 }}>
      <p role="alert">Giao diện gặp lỗi: {this.state.error.message}</p>
      <button onClick={() => location.reload()}>Tải lại trang</button>
    </main>;
  }
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><AppErrorBoundary><Workspace /></AppErrorBoundary></React.StrictMode>,
);
