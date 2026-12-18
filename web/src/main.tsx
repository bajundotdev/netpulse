import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App";
import { createAlarm } from "@/features/alarm";
import { createAlerter, primeAudio } from "@/features/alerts";
import { MonitorProvider } from "./state/MonitorContext";
import { MuteProvider } from "./state/MuteContext";
import { applyTheme, readTheme } from "./state/theme";

// Before the first render, so a stored dark choice never flashes light.
applyTheme(readTheme());

const alarm = createAlarm();
const alerter = createAlerter({ setTitle: alarm.setNormalTitle });
// Browsers only allow audio after a gesture: arm it on the first one.
window.addEventListener("pointerdown", primeAudio, { once: true });
window.addEventListener("keydown", primeAudio, { once: true });
window.addEventListener("focus", alerter.focus);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) alerter.focus();
});

const rootElement = document.getElementById("root");
if (!rootElement) throw new Error("Missing #root element");

createRoot(rootElement).render(
  <StrictMode>
    <MonitorProvider onEvent={alerter.push}>
      <MuteProvider onRinging={alarm.update}>
        <App />
      </MuteProvider>
    </MonitorProvider>
  </StrictMode>,
);
