"use strict";
// Kleine SVG-Diagramme ohne externe Abhängigkeiten.
const Charts = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const L = 48, R = 8, T = 10, B = 24;
  let H = 260; // wird an die Höhe des Containers angepasst
  const MONTHS = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];

  function el(parent, tag, attrs = {}, text) {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    parent.appendChild(node);
    return node;
  }

  function niceStep(max) {
    const raw = max / (H < 200 ? 3 : 4);
    const pow = 10 ** Math.floor(Math.log10(raw));
    return [1, 2, 2.5, 5, 10].map((m) => m * pow).find((s) => s >= raw);
  }

  function frame(container, max) {
    container.replaceChildren();
    const W = Math.max(container.clientWidth, 280);
    H = Math.max(container.clientHeight, 120);
    const svg = el(container, "svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
    const step = niceStep(max || 1);
    const top = Math.max(step, Math.ceil((max || 1) / step) * step);
    const y = (v) => T + (H - T - B) * (1 - v / top);
    for (let v = 0; v <= top + step / 2; v += step) {
      el(svg, "line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: v ? "gridline" : "baseline" });
      el(svg, "text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, v.toLocaleString("de-DE"));
    }
    const slot = (W - L - R) / 12;
    const every = slot < 30 ? 2 : 1;
    MONTHS.forEach((m, i) => {
      if (i % every === 0) el(svg, "text", { x: L + slot * (i + 0.5), y: H - 6, "text-anchor": "middle" }, m);
    });
    return { svg, y, slot };
  }

  function tooltips(svg, slot, text) {
    const tip = document.getElementById("tooltip");
    MONTHS.forEach((_, i) => {
      const hit = el(svg, "rect", { x: L + slot * i, y: T, width: slot, height: H - T - B, class: "hit", tabindex: 0 });
      const show = (x, y) => {
        tip.textContent = text(i);
        tip.hidden = false;
        tip.style.left = `${Math.max(4, Math.min(x + 12, innerWidth - tip.offsetWidth - 4))}px`;
        tip.style.top = `${Math.max(4, y - tip.offsetHeight - 8)}px`;
      };
      hit.addEventListener("pointermove", (e) => show(e.clientX, e.clientY));
      hit.addEventListener("pointerdown", (e) => show(e.clientX, e.clientY));
      hit.addEventListener("focus", () => { const r = hit.getBoundingClientRect(); show(r.x, r.y + 40); });
      hit.addEventListener("pointerleave", () => { tip.hidden = true; });
      hit.addEventListener("blur", () => { tip.hidden = true; });
    });
  }

  // Balken mit abgerundetem oberen Ende, an der Grundlinie verankert
  function bar(svg, x, yTop, yBottom, width, cls, round = true) {
    const h = yBottom - yTop;
    if (h <= 0) return;
    const r = round ? Math.min(4, h, width / 2) : 0;
    el(svg, "path", {
      class: cls,
      d: `M${x},${yBottom}V${yTop + r}Q${x},${yTop} ${x + r},${yTop}H${x + width - r}Q${x + width},${yTop} ${x + width},${yTop + r}V${yBottom}Z`,
    });
  }

  function monthly(container, current, previous, text) {
    const totals = current.map((m) => (m.actual || 0) + (m.forecast || 0));
    const prev = previous.map((m) => (m.actual || 0) + (m.forecast || 0));
    const { svg, y, slot } = frame(container, Math.max(...totals, ...prev, 1));
    const w = Math.max(3, Math.min(22, slot * 0.36));
    current.forEach((m, i) => {
      const mid = L + slot * (i + 0.5);
      bar(svg, mid - w - 1, y(prev[i]), y(0), w, "bar-prev");
      const actual = m.actual || 0;
      bar(svg, mid + 1, y(actual), y(0), w, "bar-cur", !m.forecast);
      if (m.forecast) bar(svg, mid + 1, y(totals[i]), y(actual) - (actual ? 2 : 0), w, "bar-fcst");
    });
    tooltips(svg, slot, text);
  }

  function cumulative(container, current, previous, text) {
    const sums = (months) => {
      let sum = 0;
      return months.map((m) => (m.days ? (sum += (m.actual || 0) + (m.forecast || 0)) : null));
    };
    const cur = sums(current), prev = sums(previous);
    const { svg, y, slot } = frame(container, Math.max(...cur, ...prev, 1));
    const x = (i) => L + slot * (i + 0.5);
    const line = (values, cls, from, to) => {
      let d = "", pen = "M";
      for (let i = from; i <= to; i++) {
        if (values[i] === null) { pen = "M"; continue; }
        d += `${pen}${x(i)},${y(values[i])}`;
        pen = "L";
      }
      if (d) el(svg, "path", { d, class: cls });
    };
    const dots = (values, cls) => values.forEach((v, i) => {
      if (v !== null) el(svg, "circle", { cx: x(i), cy: y(v), r: 4, class: cls });
    });
    // Ab dem ersten Monat mit Prognoseanteil gestrichelt
    const firstForecast = current.findIndex((m) => m.forecast);
    line(prev, "line-prev", 0, 11);
    if (firstForecast < 0) line(cur, "line-cur", 0, 11);
    else {
      line(cur, "line-cur", 0, firstForecast - 1);
      line(cur, "line-fcst", Math.max(0, firstForecast - 1), 11);
    }
    dots(prev, "dot-prev");
    dots(cur, "dot-cur");
    tooltips(svg, slot, (i) => text(i, cur[i], prev[i]));
  }

  return { monthly, cumulative, MONTHS };
})();
