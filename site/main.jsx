import "@astryxdesign/core/reset.css";
import "@astryxdesign/core/astryx.css";
import "./src/site.css";
import React, {useState} from "react";
import {createRoot} from "react-dom/client";
import {Theme} from "@astryxdesign/core/theme";
import {themes, defaultThemeSlug} from "./src/astryx-themes.js";
import CenteredHero from "./src/CenteredHero.jsx";

document.documentElement.classList.add("reveal-armed");

createRoot(document.getElementById("root")).render(
  <Theme theme={themes[defaultThemeSlug]} mode="light">
    <CenteredHero />
  </Theme>
);
