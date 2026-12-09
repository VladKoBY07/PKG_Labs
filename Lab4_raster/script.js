"use strict";

const canvas = document.getElementById("canvas");
const ctx = canvas.getContext("2d");

const rootStyle = getComputedStyle(document.documentElement);
const colors = {
  step: rootStyle.getPropertyValue("--step").trim(),
  dda: rootStyle.getPropertyValue("--dda").trim(),
  bresenham: rootStyle.getPropertyValue("--bresenham").trim(),
  circle: rootStyle.getPropertyValue("--circle").trim()
};

const inputs = {
  x1: document.getElementById("x1"),
  y1: document.getElementById("y1"),
  x2: document.getElementById("x2"),
  y2: document.getElementById("y2"),
  xc: document.getElementById("xc"),
  yc: document.getElementById("yc"),
  radius: document.getElementById("radius"),
  cell: document.getElementById("cell")
};

const switches = {
  step: document.getElementById("useStep"),
  dda: document.getElementById("useDDA"),
  bresenham: document.getElementById("useBresenham"),
  circle: document.getElementById("useCircle")
};

const REPEAT_COUNT = 1000;

// minX, minY — индексы левого и нижнего видимых клеток
const view = { minX: -2, minY: -2, columns: 24, rows: 18 };
const scrollOffset = { x: 0, y: 0 };

let cellSize = 30;
let dragging = null;
let activePointer = null;

function clamp(value, min, max) {
  return Math.min(Math.max(value, min), max);
}

function fitCanvas() {
  const rect = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;

  canvas.width = Math.round(rect.width * ratio);
  canvas.height = Math.round(rect.height * ratio);
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
}

function updateView() {
  cellSize = clamp(
    Number(inputs.cell.value) || 30,
    Number(inputs.cell.min),
    Number(inputs.cell.max)
  );

  view.columns = Math.ceil(canvas.clientWidth / cellSize);
  view.rows = Math.ceil(canvas.clientHeight / cellSize);
}

// Левый верхний угол клетки (x, y) на холсте
function cellOrigin(x, y) {
  const maxY = view.minY + view.rows;
  return [
    (x - view.minX) * cellSize,
    (maxY - y - 1) * cellSize
  ];
}

function cellCenter(x, y) {
  const [left, top] = cellOrigin(x, y);
  return [left + cellSize / 2, top + cellSize / 2];
}

function toGrid(clientX, clientY) {
  const rect = canvas.getBoundingClientRect();
  const maxY = view.minY + view.rows;

  const column = Math.floor((clientX - rect.left) / cellSize);
  const row = Math.floor((clientY - rect.top) / cellSize);

  return [view.minX + column, maxY - 1 - row];
}

function labelStep() {
  if (cellSize >= 28) return 1;
  if (cellSize >= 18) return 2;
  if (cellSize >= 12) return 5;
  return 10;
}

function drawGrid() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;

  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);

  const maxY = view.minY + view.rows;

  ctx.lineWidth = 1;
  ctx.strokeStyle = "#dfe3e8";

  for (let c = 0; c <= view.columns; c++) {
    const px = Math.round(c * cellSize) + 0.5;
    ctx.beginPath();
    ctx.moveTo(px, 0);
    ctx.lineTo(px, height);
    ctx.stroke();
  }

  for (let r = 0; r <= view.rows; r++) {
    const py = Math.round(r * cellSize) + 0.5;
    ctx.beginPath();
    ctx.moveTo(0, py);
    ctx.lineTo(width, py);
    ctx.stroke();
  }

  // Подсветка клеток осей
  ctx.fillStyle = "rgba(100, 116, 139, 0.10)";

  if (view.minY <= 0 && 0 < maxY) {
    const [, top] = cellOrigin(0, 0);
    ctx.fillRect(0, top, width, cellSize);
  }

  if (view.minX <= 0 && 0 < view.minX + view.columns) {
    const [left] = cellOrigin(0, 0);
    ctx.fillRect(left, 0, cellSize, height);
  }
}

function drawAxesAndLabels() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const maxY = view.minY + view.rows;
  const every = labelStep();

  ctx.strokeStyle = "#20262d";
  ctx.fillStyle = "#20262d";
  ctx.lineWidth = 1.5;

  if (view.minY <= 0 && 0 < maxY) {
    const [, cy] = cellCenter(0, 0);
    ctx.beginPath();
    ctx.moveTo(0, cy);
    ctx.lineTo(width - 2, cy);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(width - 10, cy - 4);
    ctx.lineTo(width - 2, cy);
    ctx.lineTo(width - 10, cy + 4);
    ctx.stroke();

    ctx.font = "bold 13px Arial, sans-serif";
    ctx.textAlign = "right";
    ctx.fillText("X", width - 8, cy - 8);
  }

  if (view.minX <= 0 && 0 < view.minX + view.columns) {
    const [cx] = cellCenter(0, 0);
    ctx.beginPath();
    ctx.moveTo(cx, height);
    ctx.lineTo(cx, 2);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(cx - 4, 10);
    ctx.lineTo(cx, 2);
    ctx.lineTo(cx + 4, 10);
    ctx.stroke();

    ctx.font = "bold 13px Arial, sans-serif";
    ctx.textAlign = "left";
    ctx.fillText("Y", cx + 8, 14);
  }

  ctx.font = "11px Arial, sans-serif";
  ctx.fillStyle = "#4b5563";

  ctx.textAlign = "center";
  for (let c = 0; c < view.columns; c++) {
    const x = view.minX + c;
    if (x % every !== 0) continue;
    const [cx] = cellCenter(x, view.minY);
    ctx.fillText(x, cx, height - 4);
  }

  ctx.textAlign = "left";
  for (let r = 0; r < view.rows; r++) {
    const y = maxY - 1 - r;
    if (y % every !== 0) continue;
    const [, cy] = cellCenter(view.minX, y);
    ctx.fillText(y, 3, cy + 4);
  }
}

function drawCells(cellMap) {
  cellMap.forEach((colorList, key) => {
    const [x, y] = key.split(",").map(Number);
    const [left, top] = cellOrigin(x, y);
    const stripeHeight = cellSize / colorList.length;

    colorList.forEach((color, index) => {
      ctx.fillStyle = color;
      ctx.fillRect(
        left + 1,
        top + index * stripeHeight + 1,
        cellSize - 1,
        stripeHeight - (index === colorList.length - 1 ? 1 : 0)
      );
    });
  });
}

function drawIdealLine(x1, y1, x2, y2) {
  const [ax, ay] = cellCenter(x1, y1);
  const [bx, by] = cellCenter(x2, y2);

  ctx.strokeStyle = "#111827";
  ctx.lineWidth = 1;
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(ax, ay);
  ctx.lineTo(bx, by);
  ctx.stroke();
  ctx.setLineDash([]);
}

function drawIdealCircle(xc, yc, radius) {
  const [cx, cy] = cellCenter(xc, yc);

  ctx.strokeStyle = "#111827";
  ctx.lineWidth = 1;
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.arc(cx, cy, radius * cellSize, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);
}

function drawHandle(x, y, text) {
  const [cx, cy] = cellCenter(x, y);

  ctx.beginPath();
  ctx.arc(cx, cy, Math.max(4, cellSize * 0.2), 0, Math.PI * 2);
  ctx.fillStyle = "#ffffff";
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = "#111827";
  ctx.stroke();

  ctx.fillStyle = "#111827";
  ctx.font = "bold 12px Arial, sans-serif";
  ctx.textAlign = "left";
  ctx.fillText(text, cx + 9, cy - 9);
}

//Алгоритмы

function stepAlgorithm(x1, y1, x2, y2) {
  const pixels = [];
  const dx = x2 - x1;
  const dy = y2 - y1;

  if (dx === 0 && dy === 0) {
    return { pixels: [[x1, y1]], iterations: 1 };
  }

  if (Math.abs(dy) <= Math.abs(dx)) {
    const k = dy / dx;
    const b = y1 - k * x1;
    const direction = dx > 0 ? 1 : -1;

    for (let x = x1; x !== x2 + direction; x += direction) {
      pixels.push([x, Math.round(k * x + b)]);
    }
  } else {
    const k = dx / dy;
    const b = x1 - k * y1;
    const direction = dy > 0 ? 1 : -1;

    for (let y = y1; y !== y2 + direction; y += direction) {
      pixels.push([Math.round(k * y + b), y]);
    }
  }

  return { pixels, iterations: pixels.length };
}

function ddaAlgorithm(x1, y1, x2, y2) {
  const pixels = [];
  const dx = x2 - x1;
  const dy = y2 - y1;
  const length = Math.max(Math.abs(dx), Math.abs(dy));

  if (length === 0) {
    return { pixels: [[x1, y1]], iterations: 1 };
  }

  const xIncrement = dx / length;
  const yIncrement = dy / length;

  let x = x1;
  let y = y1;

  for (let i = 0; i <= length; i++) {
    pixels.push([Math.round(x), Math.round(y)]);
    x += xIncrement;
    y += yIncrement;
  }

  return { pixels, iterations: length + 1 };
}

function bresenhamLine(x1, y1, x2, y2) {
  const pixels = [];

  let x = x1;
  let y = y1;

  const dx = Math.abs(x2 - x1);
  const dy = Math.abs(y2 - y1);
  const sx = x1 < x2 ? 1 : -1;
  const sy = y1 < y2 ? 1 : -1;

  let error = dx - dy;

  while (true) {
    pixels.push([x, y]);

    if (x === x2 && y === y2) break;

    const doubled = 2 * error;

    if (doubled > -dy) {
      error -= dy;
      x += sx;
    }

    if (doubled < dx) {
      error += dx;
      y += sy;
    }
  }

  return { pixels, iterations: pixels.length };
}

function bresenhamCircle(xc, yc, radius) {
  const pixels = [];

  let x = 0;
  let y = radius;
  let decision = 3 - 2 * radius;
  let iterations = 0;

  while (y >= x) {
    pixels.push(
      [xc + x, yc + y], [xc - x, yc + y],
      [xc + x, yc - y], [xc - x, yc - y],
      [xc + y, yc + x], [xc - y, yc + x],
      [xc + y, yc - x], [xc - y, yc - x]
    );

    iterations++;

    if (decision <= 0) {
      decision += 4 * x + 6;
    } else {
      decision += 4 * (x - y) + 10;
      y--;
    }

    x++;
  }

  return { pixels, iterations };
}

function measureAlgorithm(algorithm, args) {
  let result;
  const start = performance.now();

  for (let i = 0; i < REPEAT_COUNT; i++) {
    result = algorithm(...args);
  }

  const end = performance.now();

  return {
    pixels: result.pixels,
    iterations: result.iterations,
    averageTimeMs: (end - start) / REPEAT_COUNT
  };
}

function addToCellMap(cellMap, pixels, color) {
  const seen = new Set();

  pixels.forEach(([x, y]) => {
    const key = `${x},${y}`;
    if (seen.has(key)) return;
    seen.add(key);

    if (!cellMap.has(key)) cellMap.set(key, []);
    cellMap.get(key).push(color);
  });

  return seen.size;
}

function addTimingRow(name, result, uniqueCells, color) {
  const row = document.createElement("tr");

  row.innerHTML = `
    <td><i style="background: ${color}"></i>${name}</td>
    <td>${uniqueCells}</td>
    <td>${result.averageTimeMs.toFixed(5)}</td>
    <td>${REPEAT_COUNT}</td>
  `;

  document.getElementById("timing").appendChild(row);
}

function render() {
  fitCanvas();
  updateView();
  drawGrid();

  const x1 = Math.round(Number(inputs.x1.value));
  const y1 = Math.round(Number(inputs.y1.value));
  const x2 = Math.round(Number(inputs.x2.value));
  const y2 = Math.round(Number(inputs.y2.value));
  const xc = Math.round(Number(inputs.xc.value));
  const yc = Math.round(Number(inputs.yc.value));
  const radius = Math.max(1, Math.round(Number(inputs.radius.value)));

  document.getElementById("timing").innerHTML = "";

  const cellMap = new Map();
  const tableRows = [];

  const jobs = [
    { on: switches.step.checked, name: "Пошаговый", fn: stepAlgorithm, args: [x1, y1, x2, y2], color: colors.step },
    { on: switches.dda.checked, name: "ЦДА", fn: ddaAlgorithm, args: [x1, y1, x2, y2], color: colors.dda },
    { on: switches.bresenham.checked, name: "Брезенхем: отрезок", fn: bresenhamLine, args: [x1, y1, x2, y2], color: colors.bresenham },
    { on: switches.circle.checked, name: "Брезенхем: окружность", fn: bresenhamCircle, args: [xc, yc, radius], color: colors.circle }
  ];

  jobs.forEach((job) => {
    if (!job.on) return;
    const result = measureAlgorithm(job.fn, job.args);
    const unique = addToCellMap(cellMap, result.pixels, job.color);
    tableRows.push([job.name, result, unique, job.color]);
  });

  drawCells(cellMap);
  drawGrid.lines = null;
  redrawGridLines();
  drawAxesAndLabels();

  drawIdealLine(x1, y1, x2, y2);
  if (switches.circle.checked) drawIdealCircle(xc, yc, radius);

  drawHandle(x1, y1, "P₁");
  drawHandle(x2, y2, "P₂");

  tableRows.forEach((row) => addTimingRow(...row));

  inputs.x1.value = x1;
  inputs.y1.value = y1;
  inputs.x2.value = x2;
  inputs.y2.value = y2;
  inputs.xc.value = xc;
  inputs.yc.value = yc;
  inputs.radius.value = radius;
}

// Линии сетки поверх закрашенных клеток
function redrawGridLines() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;

  ctx.strokeStyle = "rgba(100, 116, 139, 0.45)";
  ctx.lineWidth = 1;

  for (let c = 0; c <= view.columns; c++) {
    const px = Math.round(c * cellSize) + 0.5;
    ctx.beginPath();
    ctx.moveTo(px, 0);
    ctx.lineTo(px, height);
    ctx.stroke();
  }

  for (let r = 0; r <= view.rows; r++) {
    const py = Math.round(r * cellSize) + 0.5;
    ctx.beginPath();
    ctx.moveTo(0, py);
    ctx.lineTo(width, py);
    ctx.stroke();
  }
}

//Перетаскивание

function getEndpoint(x, y) {
  if (x === Number(inputs.x1.value) && y === Number(inputs.y1.value)) return "start";
  if (x === Number(inputs.x2.value) && y === Number(inputs.y2.value)) return "end";
  return null;
}

canvas.addEventListener("pointerdown", (event) => {
  const [x, y] = toGrid(event.clientX, event.clientY);
  const endpoint = getEndpoint(x, y);

  if (!endpoint) return;

  dragging = endpoint;
  activePointer = event.pointerId;
  canvas.setPointerCapture(event.pointerId);
  canvas.style.cursor = "grabbing";
});

canvas.addEventListener("pointermove", (event) => {
  const [x, y] = toGrid(event.clientX, event.clientY);

  if (!dragging) {
    canvas.style.cursor = getEndpoint(x, y) ? "grab" : "crosshair";
    return;
  }

  if (event.pointerId !== activePointer) return;

  if (dragging === "start") {
    inputs.x1.value = x;
    inputs.y1.value = y;
  } else {
    inputs.x2.value = x;
    inputs.y2.value = y;
  }

  render();
});

function stopDragging(event) {
  if (event.pointerId !== activePointer) return;

  dragging = null;
  activePointer = null;
  canvas.style.cursor = "crosshair";
}

canvas.addEventListener("pointerup", stopDragging);
canvas.addEventListener("pointercancel", stopDragging);

//Прокрутка (мышь и тачпад)

canvas.addEventListener("wheel", (event) => {
  event.preventDefault();

  scrollOffset.x += event.deltaX;
  scrollOffset.y += event.deltaY;

  const moveX = Math.trunc(scrollOffset.x / cellSize);
  const moveY = Math.trunc(scrollOffset.y / cellSize);

  if (moveX !== 0) {
    scrollOffset.x -= moveX * cellSize;
    view.minX -= moveX;
  }

  if (moveY !== 0) {
    scrollOffset.y -= moveY * cellSize;
    view.minY += moveY;
  }

  if (moveX !== 0 || moveY !== 0) render();
}, { passive: false });

Object.values(inputs).forEach((input) => input.addEventListener("input", render));
Object.values(switches).forEach((box) => box.addEventListener("change", render));
window.addEventListener("resize", render);

render();