import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App";
import { createAlarm } from "@/features/alarm";
import { armAudioOnFirstGesture, createAlerter } from "@/features/alerts";
import { attachScrollbars } from "@/features/scrollbars";
import { MonitorProvider } from "./state/MonitorContext";
import { MuteProvider } from "./state/MuteContext";
import { applyTheme, readTheme } from "./state/theme";

// Before the first render, so a stored dark choice never flashes light.
applyTheme(readTheme());

const alarm = createAlarm();
const alerter = createAlerter({ setTitle: alarm.setNormalTitle });
// Browsers only allow audio after a gesture: arm it on the first one.
armAudioOnFirstGesture(window);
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

// After the first render: the library loads in the background, native scrolling covers the gap.
attachScrollbars(document.body);
