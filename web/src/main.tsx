import * as THREE from "three";
// The simulator frame is metres with +Z up.
THREE.Object3D.DEFAULT_UP.set(0, 0, 1);

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
