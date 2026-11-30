
export function drawMachine(canvas, type) {
  const ctx = canvas.getContext("2d");
  ctx.scale(2, 2);
  const outline = "#243f44";
  const dark = "#426568";
  const steel = "#90b1ac";
  const light = "#c8d9cb";
  const yellow = "#e0ae53";

  function path(points, fill, close = true) {
    ctx.beginPath();
    ctx.moveTo(...points[0]);
    for (const point of points.slice(1)) ctx.lineTo(...point);
    if (close) ctx.closePath();
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    ctx.strokeStyle = outline;
    ctx.lineWidth = 1.2;
    ctx.stroke();
  }
  function box(x, y, w, h, fill, radius = 2) {
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, radius);
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.strokeStyle = outline;
    ctx.lineWidth = 1.2;
    ctx.stroke();
  }
  function disc(x, y, rx, ry, fill) {
    ctx.beginPath();
    ctx.ellipse(x, y, rx, ry, 0, 0, 2 * Math.PI);
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.strokeStyle = outline;
    ctx.lineWidth = 1.2;
    ctx.stroke();
  }
  function base() {
    path([[22, 59], [106, 59], [116, 53], [32, 53]], light);
    path([[22, 59], [106, 59], [106, 64], [22, 64]], dark);
    path([[106, 59], [116, 53], [116, 58], [106, 64]], steel);
  }
  function motor(x, y) {
    box(x + 6, y + 28, 32, 8, dark);
    box(x + 3, y + 4, 40, 25, steel, 4);
    for (let line = 0; line < 5; line++) {
      path([[x + 6, y + 8 + line * 4], [x + 32, y + 8 + line * 4]], null, false);
    }
    disc(x + 41, y + 16.5, 8, 12.5, dark);
    disc(x + 43, y + 16.5, 5, 8, steel);
    box(x + 44, y + 15, 13, 4, light);
    box(x + 15, y - 2, 13, 7, yellow);
  }

  if (type === "motor") {
    base();
    motor(39, 21);
  } else if (type === "pump") {
    base();
    motor(31, 24);
    box(83, 41, 19, 16, dark);
    disc(90, 35, 16, 16, steel);
    disc(93, 35, 9, 9, light);
    disc(93, 35, 3, 3, dark);
    box(87, 11, 11, 12, dark);
    box(84, 10, 17, 4, yellow);
    box(102, 31, 13, 8, steel);
  } else if (type === "compressor") {
    box(40, 53, 7, 10, dark);
    box(93, 53, 7, 10, dark);
    box(26, 37, 88, 22, steel, 11);
    disc(101, 48, 11, 10, light);
    box(48, 20, 39, 17, dark, 3);
    for (const x of [52, 58, 64, 70, 76, 82]) path([[x, 22], [x, 35]], null, false);
    box(53, 13, 26, 8, steel);
    box(40, 30, 10, 5, yellow);
    disc(91, 27, 6, 6, light);
    path([[91, 27], [93, 24]], null, false);
    path([[88, 35], [91, 35], [91, 32]], null, false);
  } else {
    const start = [31, 45];
    box(35, 44, 6, 18, dark);
    box(100, 44, 6, 18, dark);
    path([[38, 45], [107, 45], [107, 51], [38, 51]], dark);
    path([start, [104, 45], [117, 34], [44, 34]], steel);
    for (let x = 35; x < 104; x += 8) path([[x, 44], [x + 12, 35]], null, false);
    path([[48, 37], [65, 37], [65, 24], [48, 24]], yellow);
    path([[65, 37], [72, 31], [72, 18], [65, 24]], "#b58b4b");
    path([[48, 24], [65, 24], [72, 18], [55, 18]], "#efd18b");
    disc(108, 47, 4, 4, light);
  }
}
