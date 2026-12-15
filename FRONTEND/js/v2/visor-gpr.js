/* CATDIC Suite v2 · Visor GPR interactivo para archivos CSV Proceq GP8000 / GP8800.
   Soporta:
   - Lectura directa de CSV Proceq (desde GET /api/suite/gpr/scan o abierto localmente en el navegador).
   - Paleta real PROCEQ_COLORS (de gpr_engine.py) o escala técnica carbón/ámbar.
   - Calibración dieléctrica εr (Z = c * t / (2 * sqrt(εr))), ganancia dB, TGC y filtro de fondo.
   - Marcaje interactivo de hipérbolas / varillas sobre el radargrama con cálculo automático de recubrimiento y @ separación. */
(function () {
  'use strict';
  var C = window.CATDIC = window.CATDIC || {};
  var C_M_NS = 0.299792458;

  // Paleta oficial de gpr_engine.py (PROCEQ_COLORS)
  var PROCEQ_STOPS = [
    [0.00, [0, 0, 0]],
    [0.18, [0, 4, 40]],
    [0.35, [0, 30, 150]],
    [0.52, [0, 120, 255]],
    [0.68, [0, 229, 255]],
    [0.80, [90, 255, 61]],
    [0.90, [255, 234, 0]],
    [0.96, [255, 85, 0]],
    [1.00, [255, 0, 0]]
  ];

  function lutProceq(v01) {
    var v = Math.max(0, Math.min(1, v01));
    for (var i = 0; i < PROCEQ_STOPS.length - 1; i++) {
      var s0 = PROCEQ_STOPS[i], s1 = PROCEQ_STOPS[i + 1];
      if (v >= s0[0] && v <= s1[0]) {
        var t = (v - s0[0]) / (s1[0] - s0[0] || 1);
        return [
          Math.round(s0[1][0] + (s1[1][0] - s0[1][0]) * t),
          Math.round(s0[1][1] + (s1[1][1] - s0[1][1]) * t),
          Math.round(s0[1][2] + (s1[1][2] - s0[1][2]) * t)
        ];
      }
    }
    return [255, 0, 0];
  }

  function lutAmbar(vSigned) {
    if (vSigned >= 0) {
      return [Math.round(34 + vSigned * 221), Math.round(39 + vSigned * 195), Math.round(37 + vSigned * 110)];
    }
    var a = -vSigned;
    return [Math.round(34 - a * 26), Math.round(39 + a * 34), Math.round(37 + a * 76)];
  }

  /* Parser client-side de CSV Proceq (misma lógica que gpr_engine.sanitize_csv_bytes). */
  function parseProceqCsvText(rawText, maxCols, maxRows) {
    maxCols = maxCols || 240;
    maxRows = maxRows || 160;
    var m = /t(\\)?_ns,z(\\)?_m/.exec(rawText);
    if (!m) throw new Error('El archivo no contiene cabecera Proceq (t_ns,z_m).');
    var clean = rawText.slice(m.index).replace(/\\_/g, '_');
    var lines = clean.split(/\r?\n/);
    var header = lines[0].split(',').map(function (h) { return h.trim(); });
    var ncol = header.length;
    if (ncol < 3) throw new Error('El archivo no contiene suficientes trazas B-scan.');

    var xVals = [];
    for (var c = 2; c < ncol; c++) {
      var xm = /[-+]?\d+(?:\.\d+)?/.exec(header[c]);
      xVals.push(xm ? parseFloat(xm[0]) : (c - 2) * 0.01);
    }
    var tVals = [], rows = [];
    for (var r = 1; r < lines.length; r++) {
      var ln = lines[r].trim();
      if (!ln) continue;
      var parts = ln.split(',');
      if (parts.length !== ncol) continue;
      var vals = [], ok = true;
      for (var k = 0; k < ncol; k++) {
        var f = parseFloat(parts[k]);
        if (!isFinite(f)) { ok = false; break; }
        vals.push(f);
      }
      if (!ok) continue;
      tVals.push(vals[0]);
      rows.push(vals.slice(2));
    }
    if (!rows.length) throw new Error('No se encontraron filas numéricas válidas en el CSV.');
    var rStep = Math.max(1, Math.floor(rows.length / maxRows));
    var cStep = Math.max(1, Math.floor(xVals.length / maxCols));
    var tSub = [], xSub = [], mat = [];
    for (var j = 0; j < xVals.length; j += cStep) xSub.push(xVals[j]);
    for (var i = 0; i < rows.length; i += rStep) {
      tSub.push(tVals[i]);
      var subRow = [];
      for (var j2 = 0; j2 < xVals.length; j2 += cStep) subRow.push(rows[i][j2]);
      mat.push(subRow);
    }
    return { t_ns: tSub, x_m: xSub, matriz: mat, filas_original: rows.length, trazas_original: xVals.length };
  }

  /* Convierte t_ns a profundidad z_cm usando constante dieléctrica εr. */
  function tNsToZCm(tNs, er) {
    var vMNs = C_M_NS / Math.sqrt(Math.max(1.5, er || 7.2));
    return (vMNs * tNs * 0.5) * 100.0;
  }

  /* Dibuja el B-scan real en un <canvas> y devuelve geometría para clics de marcaje. */
  function renderCanvas(canvas, scan, opts, marcas, marcaSelId) {
    if (!canvas || !scan || !scan.matriz || !scan.matriz.length) return null;
    var ctx = canvas.getContext('2d');
    var W = canvas.width, H = canvas.height;
    var padL = 56, padT = 26, padR = 16, padB = 28;
    var plotW = W - padL - padR;
    var plotH = H - padT - padB;

    var er = opts.er || 7.2;
    var gainDb = opts.gainDb != null ? opts.gainDb : 6;
    var tgc = opts.tgc != null ? opts.tgc : 1.8;
    var noiseFilter = opts.noiseFilter !== false;
    var paleta = opts.paleta || 'proceq';

    var mat = scan.matriz;
    var nRows = mat.length;
    var nCols = mat[0].length;
    var tArr = scan.t_ns;
    var xArr = scan.x_m;
    var tMax = tArr[tArr.length - 1] || 12;
    var zMaxCm = Math.max(5, tNsToZCm(tMax, er));
    var xMin = xArr[0] || 0;
    var xMax = xArr[xArr.length - 1] || Math.max(0.5, nCols * 0.01);
    var xSpan = Math.max(0.05, xMax - xMin);

    // Media horizontal por fila (background removal / filtro de ruido)
    var rowMean = new Array(nRows);
    var maxAbs = 1e-6;
    for (var r = 0; r < nRows; r++) {
      var sum = 0;
      for (var c = 0; c < nCols; c++) sum += mat[r][c];
      rowMean[r] = noiseFilter ? (sum / nCols) : 0;
      for (var c2 = 0; c2 < nCols; c2++) {
        var a = Math.abs(mat[r][c2] - rowMean[r]);
        if (a > maxAbs) maxAbs = a;
      }
    }

    ctx.fillStyle = '#0c100e';
    ctx.fillRect(0, 0, W, H);

    var img = ctx.createImageData(plotW, plotH);
    var data = img.data;
    var gain = Math.pow(10, gainDb / 20);

    for (var py = 0; py < plotH; py++) {
      var rIdx = Math.min(nRows - 1, Math.floor((py / plotH) * nRows));
      var depthGain = gain * (1 + (py / plotH) * tgc * 0.9);
      var row = mat[rIdx];
      var rm = rowMean[rIdx];
      for (var px = 0; px < plotW; px++) {
        var cIdx = Math.min(nCols - 1, Math.floor((px / plotW) * nCols));
        var raw = (row[cIdx] - rm) / maxAbs;
        var sig = Math.tanh(raw * depthGain * 2.2);
        var rgb = paleta === 'proceq' ? lutProceq(Math.abs(sig)) : lutAmbar(sig);
        var idx = (py * plotW + px) * 4;
        data[idx] = rgb[0]; data[idx + 1] = rgb[1]; data[idx + 2] = rgb[2]; data[idx + 3] = 255;
      }
    }
    ctx.putImageData(img, padL, padT);

    // Cuadrícula Z (cm) y X (m)
    ctx.strokeStyle = 'rgba(255,255,255,0.18)';
    ctx.lineWidth = 1;
    ctx.fillStyle = '#d3dbd5';
    ctx.font = '11px Consolas, monospace';

    var zStep = zMaxCm > 35 ? 10 : 5;
    for (var z = 0; z <= zMaxCm; z += zStep) {
      var y = padT + (z / zMaxCm) * plotH;
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + plotW, y); ctx.stroke();
      ctx.fillText(z.toFixed(0) + ' cm', 6, y + 4);
    }
    var xStep = xSpan > 2.5 ? 0.5 : (xSpan > 1.2 ? 0.25 : 0.2);
    for (var xv = Math.ceil(xMin / xStep) * xStep; xv <= xMax + 0.001; xv += xStep) {
      var x = padL + ((xv - xMin) / xSpan) * plotW;
      ctx.beginPath(); ctx.moveTo(x, padT); ctx.lineTo(x, padT + plotH); ctx.stroke();
      ctx.fillText(xv.toFixed(2) + 'm', x - 16, H - 8);
    }

    // Marcas de varillas puestas por el ingeniero
    (marcas || []).forEach(function (m) {
      var mx = padL + ((m.xM - xMin) / xSpan) * plotW;
      var zCm = tNsToZCm(m.tNs, er);
      var my = padT + (zCm / zMaxCm) * plotH;
      var sel = m.id === marcaSelId;
      ctx.beginPath();
      ctx.arc(mx, my, sel ? 9 : 6, 0, Math.PI * 2);
      ctx.fillStyle = sel ? 'rgba(242,183,5,0.42)' : 'rgba(242,183,5,0.20)';
      ctx.fill();
      ctx.lineWidth = sel ? 2.5 : 1.5;
      ctx.strokeStyle = sel ? '#f2b705' : '#ffffff';
      ctx.stroke();
      ctx.fillStyle = sel ? '#f2b705' : '#ffffff';
      ctx.font = (sel ? 'bold 11px' : '10px') + ' Consolas, monospace';
      ctx.fillText(m.id, mx - 7, my - 10);
    });

    ctx.fillStyle = '#f2b705';
    ctx.font = 'bold 11px Consolas, monospace';
    ctx.fillText(
      'PROCEQ B-SCAN · ' + (scan.id || 'CSV local') + ' · εr=' + er.toFixed(1) + ' · Gain ' + gainDb + 'dB · ' + nCols + ' trazas',
      padL, 16
    );

    return { padL: padL, padT: padT, plotW: plotW, plotH: plotH, xMin: xMin, xSpan: xSpan, tMax: tMax, zMaxCm: zMaxCm };
  }

  function calcularMetricasMarcas(marcas, er) {
    if (!marcas || !marcas.length) return { count: 0, recMedioCm: null, sepMediaCm: null };
    var ord = marcas.slice().sort(function (a, b) { return a.xM - b.xM; });
    var sumZ = 0;
    ord.forEach(function (m) { sumZ += tNsToZCm(m.tNs, er); });
    var seps = [];
    for (var i = 1; i < ord.length; i++) seps.push((ord[i].xM - ord[i - 1].xM) * 100);
    var sepM = seps.length ? seps.reduce(function (a, b) { return a + b; }, 0) / seps.length : null;
    return {
      count: ord.length,
      recMedioCm: sumZ / ord.length,
      sepMediaCm: sepM
    };
  }

  C.visorGpr = {
    parseProceqCsvText: parseProceqCsvText,
    tNsToZCm: tNsToZCm,
    renderCanvas: renderCanvas,
    calcularMetricasMarcas: calcularMetricasMarcas
  };
})();
