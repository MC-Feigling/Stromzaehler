"use strict";
// Hell/Dunkel: folgt dem System, bis man selbst umschaltet.
(() => {
  const modes = { auto: ["◐", "wie System"], light: ["☀", "hell"], dark: ["☾", "dunkel"] };
  const order = Object.keys(modes);
  const button = document.getElementById("theme");
  const apply = (mode) => {
    if (mode === "auto") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = mode;
    button.textContent = modes[mode][0];
    button.title = `Darstellung: ${modes[mode][1]}`;
    button.setAttribute("aria-label", button.title);
  };
  let mode = modes[localStorage.getItem("theme")] ? localStorage.getItem("theme") : "auto";
  apply(mode);
  button.onclick = () => {
    mode = order[(order.indexOf(mode) + 1) % order.length];
    localStorage.setItem("theme", mode);
    apply(mode);
  };
})();
