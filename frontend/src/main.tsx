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

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><Workspace /></React.StrictMode>,
);
