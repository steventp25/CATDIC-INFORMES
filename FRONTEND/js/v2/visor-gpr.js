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

  /* =========================================================================
     Editor GPR en la Nube (geometría Proceq 1600x960 idéntica a guardar_edicion.py)
     ========================================================================= */
  var PROCEQ_PLOT = { W: 1600, H: 960, RX: 70, RY: 102, RW: 1470, RH: 680 };

  function fmtComa(v, dec) {
    if (v == null || !isFinite(Number(v))) return '-';
    return Number(v).toFixed(dec == null ? 1 : dec).replace('.', ',');
  }

  function calcularBarrasOrdenadas(barras, longitudM) {
    var ord = (barras || []).slice().sort(function (a, b) { return Number(a.x_m) - Number(b.x_m); });
    var out = ord.map(function (b, i) {
      var xm = Number(b.x_m) || 0;
      var zcm = Number(b.z_cm) || 0;
      var dx = i > 0 ? Math.round((xm - Number(ord[i - 1].x_m)) * 1000) / 10 : null;
      return {
        id: b.id || ('bar_' + (i + 1)),
        num: i + 1,
        x_m: Math.round(xm * 10000) / 10000,
        z_cm: Math.round(zcm * 10) / 10,
        dx_cm: dx,
        manual: b.manual !== false,
        nota: b.nota || ''
      };
    });
    var res = {
      n: out.length,
      n_manual: out.filter(function (b) { return b.manual; }).length,
      longitud_m: isFinite(Number(longitudM)) && Number(longitudM) > 0 ? Number(longitudM) : null
    };
    if (out.length) {
      var zs = out.map(function (b) { return b.z_cm; });
      res.z_mean = zs.reduce(function (a, b) { return a + b; }, 0) / zs.length;
      res.z_min = Math.min.apply(null, zs);
      res.z_max = Math.max.apply(null, zs);
      var dxs = out.map(function (b) { return b.dx_cm; }).filter(function (d) { return d != null && isFinite(d); });
      if (dxs.length) {
        res.dx_mean = dxs.reduce(function (a, b) { return a + b; }, 0) / dxs.length;
        res.dx_min = Math.min.apply(null, dxs);
        res.dx_max = Math.max.apply(null, dxs);
      }
    }
    return { barras: out, resumen: res };
  }

  function _dibujarMatrizEnProceq(ctx, scan, ficha, opts) {
    var G = PROCEQ_PLOT;
    var mat = scan.matriz;
    var nRows = mat.length;
    var nCols = mat[0].length;
    var tArr = scan.t_ns || [];
    var xArr = scan.x_m || [];
    var er = Number(opts.er) || Number(ficha && ficha.er) || 7.2;
    var gainDb = opts.gainDb != null ? Number(opts.gainDb) : (Number(ficha && ficha.gain) || 0);
    var tgc = opts.tgc != null ? Number(opts.tgc) : (Number(ficha && ficha.tgc) || 1.8);
    var noiseFilter = opts.noiseFilter !== false;
    var paleta = opts.paleta || 'proceq';

    var tMax = tArr.length ? Number(tArr[tArr.length - 1]) : 12;
    var zMaxCm = Math.max(10, tNsToZCm(tMax, er));
    var xMin = xArr.length ? Number(xArr[0]) : 0;
    var xMax = xArr.length ? Number(xArr[xArr.length - 1]) : (Number(ficha && ficha.length_m) || 1.0);
    var xSpan = Math.max(0.05, xMax - xMin);

    // Marco oscuro Proceq
    ctx.fillStyle = '#080b0a';
    ctx.fillRect(0, 0, G.W, G.H);
    ctx.fillStyle = '#007a6e';
    ctx.fillRect(0, 0, G.W, 56);
    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 22px system-ui, Segoe UI, sans-serif';
    var titulo = ((ficha && ficha.proyecto_gpr) || 'CATDIC GPR') + ' · ' + (scan.id || '');
    ctx.textAlign = 'center';
    ctx.fillText(titulo, G.W / 2, 36);
    ctx.textAlign = 'left';

    // Media horizontal por fila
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

    var img = ctx.createImageData(G.RW, G.RH);
    var data = img.data;
    var gain = Math.pow(10, gainDb / 20);
    for (var py = 0; py < G.RH; py++) {
      var rIdx = Math.min(nRows - 1, Math.floor((py / G.RH) * nRows));
      var depthGain = gain * (1 + (py / G.RH) * tgc * 0.9);
      var row = mat[rIdx];
      var rm = rowMean[rIdx];
      for (var px = 0; px < G.RW; px++) {
        var cIdx = Math.min(nCols - 1, Math.floor((px / G.RW) * nCols));
        var raw = (row[cIdx] - rm) / maxAbs;
        var sig = Math.tanh(raw * depthGain * 2.2);
        var rgb = paleta === 'proceq' ? lutProceq(Math.abs(sig)) : lutAmbar(sig);
        var idx = (py * G.RW + px) * 4;
        data[idx] = rgb[0]; data[idx + 1] = rgb[1]; data[idx + 2] = rgb[2]; data[idx + 3] = 255;
      }
    }
    ctx.putImageData(img, G.RX, G.RY);

    // Rejilla Z (cm) y X (m)
    ctx.strokeStyle = 'rgba(255,255,255,0.20)';
    ctx.lineWidth = 1;
    ctx.fillStyle = '#c8d2ce';
    ctx.font = '15px Consolas, monospace';
    var zStep = zMaxCm > 50 ? 9 : 5;
    for (var z = 0; z <= zMaxCm + 0.1; z += zStep) {
      var y = G.RY + (z / zMaxCm) * G.RH;
      ctx.beginPath(); ctx.moveTo(G.RX, y); ctx.lineTo(G.RX + G.RW, y); ctx.stroke();
      ctx.fillText(Math.round(z).toString(), 18, y + 5);
    }
    ctx.fillText('cm', 18, G.RY - 14);

    var xStep = xSpan > 2.5 ? 0.5 : (xSpan > 1.0 ? 0.2 : 0.1);
    for (var xv = Math.ceil(xMin / xStep) * xStep; xv <= xMax + 0.001; xv += xStep) {
      var x = G.RX + ((xv - xMin) / xSpan) * G.RW;
      ctx.beginPath(); ctx.moveTo(x, G.RY); ctx.lineTo(x, G.RY + G.RH); ctx.stroke();
      ctx.fillText(xv.toFixed(1), x - 12, G.RY + G.RH + 24);
    }
    ctx.fillText('m', G.RX + G.RW + 12, G.RY + G.RH + 24);

    // Pie técnico estilo Proceq
    ctx.fillStyle = '#9db0a8';
    ctx.font = '15px Consolas, monospace';
    var vel = C_M_NS / Math.sqrt(Math.max(1.5, er));
    ctx.fillText('Trazas: ' + (scan.trazas_original || nCols) + '   εr: ' + er.toFixed(2) + '   Ganancia: ' + gainDb.toFixed(1) + ' dB   TGC: ' + tgc.toFixed(2) + ' dB/ns', G.RX, G.H - 72);
    ctx.fillText('Longitud: ' + xSpan.toFixed(2) + ' m   Prof. máx.: ' + zMaxCm.toFixed(1) + ' cm   Velocidad: ' + vel.toFixed(4) + ' m/ns   Filtro: ' + (noiseFilter ? 'Sí' : 'No'), G.RX, G.H - 42);

    return { W: G.W, H: G.H, RX: G.RX, RY: G.RY, RW: G.RW, RH: G.RH, xMin: xMin, xMax: xMax, xSpan: xSpan, zMaxCm: zMaxCm };
  }

  function renderEditorNube(canvas, estado) {
    if (!canvas || !estado) return null;
    var G = PROCEQ_PLOT;
    if (canvas.width !== G.W) canvas.width = G.W;
    if (canvas.height !== G.H) canvas.height = G.H;
    var ctx = canvas.getContext('2d');
    var ficha = estado.ficha || {};
    var opts = estado.opts || {};
    var geo;

    if (estado.matrizScan && estado.usarMatriz) {
      geo = _dibujarMatrizEnProceq(ctx, estado.matrizScan, ficha, opts);
    } else if (estado.imgOriginal && estado.imgOriginal.complete && estado.imgOriginal.naturalWidth) {
      ctx.fillStyle = '#080b0a';
      ctx.fillRect(0, 0, G.W, G.H);
      var br = Number(opts.brillo != null ? opts.brillo : 100);
      var ct = Number(opts.contraste != null ? opts.contraste : 100);
      ctx.save();
      if (br !== 100 || ct !== 100) {
        ctx.filter = 'brightness(' + br + '%) contrast(' + ct + '%)';
      }
      ctx.drawImage(estado.imgOriginal, 0, 0, G.W, G.H);
      ctx.restore();

      var xMax = Number(ficha.length_m);
      if (!isFinite(xMax) || xMax <= 0) xMax = 1.0;
      var zMaxCm = Number(estado.profundidadMaxCm);
      if (!isFinite(zMaxCm) || zMaxCm <= 0) {
        var dm = Number(ficha.max_depth_m);
        zMaxCm = (isFinite(dm) && dm > 0) ? (dm * 100) : 98.0;
      }
      geo = { W: G.W, H: G.H, RX: G.RX, RY: G.RY, RW: G.RW, RH: G.RH, xMin: 0, xMax: xMax, xSpan: xMax, zMaxCm: zMaxCm };
    } else {
      ctx.fillStyle = '#0c100e';
      ctx.fillRect(0, 0, G.W, G.H);
      ctx.fillStyle = '#a0aba6';
      ctx.font = '24px system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('Cargando radargrama desde Supabase Storage…', G.W / 2, G.H / 2);
      ctx.textAlign = 'left';
      return null;
    }

    // Dibujar marcas de varillas estilo guardar_edicion.py (círculo lima + #k con contorno oscuro)
    var calc = calcularBarrasOrdenadas(estado.barras || [], geo.xSpan);
    var selId = estado.barraSelId || null;
    calc.barras.forEach(function (b) {
      var px = geo.RX + ((b.x_m - geo.xMin) / geo.xSpan) * geo.RW;
      var py = geo.RY + (b.z_cm / geo.zMaxCm) * geo.RH;
      var sel = b.id === selId;
      var r = sel ? 14 : 11;
      if (sel) {
        ctx.beginPath();
        ctx.arc(px, py, r + 6, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(242, 183, 5, 0.28)';
        ctx.fill();
      }
      ctx.beginPath();
      ctx.arc(px, py, r, 0, Math.PI * 2);
      ctx.lineWidth = sel ? 4 : 3;
      ctx.strokeStyle = sel ? '#f2b705' : '#c5d92d';
      ctx.stroke();

      ctx.font = 'bold 18px system-ui, Segoe UI, sans-serif';
      ctx.textAlign = 'center';
      ctx.lineWidth = 4;
      ctx.strokeStyle = '#000000';
      ctx.strokeText('#' + b.num, px, py - r - 6);
      ctx.fillStyle = sel ? '#f2b705' : '#c5d92d';
      ctx.fillText('#' + b.num, px, py - r - 6);
      ctx.textAlign = 'left';
    });

    return geo;
  }

  function exportarEditadoProceqPng(estado) {
    var G = PROCEQ_PLOT;
    var baseCanvas = document.createElement('canvas');
    baseCanvas.width = G.W;
    baseCanvas.height = G.H;
    var estadoSinSel = Object.assign({}, estado, { barraSelId: null });
    var geo = renderEditorNube(baseCanvas, estadoSinSel);
    if (!geo) return null;

    var calc = calcularBarrasOrdenadas(estado.barras || [], geo.xSpan);
    var barras = calc.barras;
    var res = calc.resumen;

    if (!barras.length) {
      return { dataUrl: baseCanvas.toDataURL('image/png'), barras: barras, resumen: res };
    }

    // Calcular altura del bloque resumen (4 tarjetas) + tabla de barras estilo guardar_edicion.py
    var pad = 16;
    var cardH = 82;
    var resumenH = pad + cardH + pad;
    var rh = 24, hh = 32;
    var cw = [70, 110, 125, 130];
    var bw = cw[0] + cw[1] + cw[2] + cw[3] + 24;
    var nb = Math.max(1, Math.floor((G.W - 2 * pad) / bw));
    var porBloque = Math.ceil(barras.length / nb);
    var tablaH = pad + hh + porBloque * rh + pad;

    var out = document.createElement('canvas');
    out.width = G.W;
    out.height = G.H + resumenH + tablaH;
    var ctx = out.getContext('2d');
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, out.width, out.height);
    ctx.drawImage(baseCanvas, 0, 0);

    // 4 tarjetas resumen
    var longTxt = '-';
    if (res.longitud_m != null) {
      longTxt = res.longitud_m >= 1 ? (fmtComa(res.longitud_m, 2) + ' m') : (fmtComa(res.longitud_m * 100, 0) + ' cm');
    }
    var tarjetas = [
      ['Cant. Barras', String(res.n), res.n_manual + ' manual(es)'],
      ['Separación Media ΔX', res.dx_mean != null ? (fmtComa(res.dx_mean, 1) + ' cm') : '-', res.dx_mean != null ? ('mín ' + fmtComa(res.dx_min, 1) + ' · máx ' + fmtComa(res.dx_max, 1)) : ''],
      ['Recubrimiento Medio Z', res.z_mean != null ? (fmtComa(res.z_mean, 1) + ' cm') : '-', res.z_mean != null ? ('mín ' + fmtComa(res.z_min, 1) + ' · máx ' + fmtComa(res.z_max, 1)) : ''],
      ['Longitud de escaneo', longTxt, 'Editado en CATDIC Suite']
    ];
    var gap = 12;
    var cardW = Math.floor((G.W - 2 * pad - gap * 3) / 4);
    var yCard = G.H + pad;
    for (var i = 0; i < tarjetas.length; i++) {
      var x0 = pad + i * (cardW + gap);
      ctx.fillStyle = '#f8faf6';
      ctx.strokeStyle = '#c8cdc8';
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(x0, yCard, cardW, cardH, 8);
      else ctx.rect(x0, yCard, cardW, cardH);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = '#5a5a5a';
      ctx.font = '14px system-ui, Segoe UI, sans-serif';
      ctx.fillText(tarjetas[i][0], x0 + 12, yCard + 20);
      ctx.fillStyle = '#141414';
      ctx.font = 'bold 28px system-ui, Segoe UI, sans-serif';
      ctx.fillText(tarjetas[i][1], x0 + 12, yCard + 52);
      ctx.fillStyle = '#6e6e6e';
      ctx.font = '13px system-ui, Segoe UI, sans-serif';
      ctx.fillText(tarjetas[i][2], x0 + 12, yCard + 72);
    }

    // Tabla de barras en bloques paralelos (Barra | Pos. X (m) | Sep. dX (cm) | Recub. Z (cm))
    var cols = ['Barra', 'Pos. X (m)', 'Sep. dX (cm)', 'Recub. Z (cm)'];
    var sumCw = cw[0] + cw[1] + cw[2] + cw[3];
    var yTabBase = G.H + resumenH + pad;
    for (var bi = 0; bi < nb; bi++) {
      var trozo = barras.slice(bi * porBloque, (bi + 1) * porBloque);
      if (!trozo.length) break;
      var tx0 = pad + bi * bw;
      var ty = yTabBase;
      ctx.fillStyle = '#008577';
      ctx.fillRect(tx0, ty, sumCw, hh - 4);
      ctx.fillStyle = '#ffffff';
      ctx.font = 'bold 15px system-ui, Segoe UI, sans-serif';
      var cx = tx0;
      for (var ci = 0; ci < cols.length; ci++) {
        ctx.fillText(cols[ci], cx + 6, ty + 19);
        cx += cw[ci];
      }
      ty += hh;
      ctx.font = '15px Consolas, monospace';
      for (var ri = 0; ri < trozo.length; ri++) {
        var b = trozo[ri];
        if (ri % 2 === 1) {
          ctx.fillStyle = '#f0f4ec';
          ctx.fillRect(tx0, ty, sumCw, rh);
        }
        ctx.fillStyle = '#1e1e1e';
        var vals = ['#' + b.num, b.x_m.toFixed(3), b.dx_cm != null ? b.dx_cm.toFixed(1) : '-', b.z_cm.toFixed(1)];
        cx = tx0;
        for (var vi = 0; vi < vals.length; vi++) {
          ctx.fillText(vals[vi], cx + 6, ty + 17);
          cx += cw[vi];
        }
        ty += rh;
      }
    }

    return { dataUrl: out.toDataURL('image/png'), barras: barras, resumen: res };
  }

  C.visorGpr = {
    PROCEQ_PLOT: PROCEQ_PLOT,
    parseProceqCsvText: parseProceqCsvText,
    tNsToZCm: tNsToZCm,
    renderCanvas: renderCanvas,
    calcularMetricasMarcas: calcularMetricasMarcas,
    calcularBarrasOrdenadas: calcularBarrasOrdenadas,
    renderEditorNube: renderEditorNube,
    exportarEditadoProceqPng: exportarEditadoProceqPng
  };
})();
