import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import "./styles/app.css";
import { App } from "./App";

// Hold Cmd+C over an element while developing to copy its source location; the build leaves it out
if (import.meta.env.DEV) void import("react-grab");

createRoot(document.getElementById("root")!).render(<StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>);
