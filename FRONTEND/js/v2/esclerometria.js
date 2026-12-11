/* CATDIC Suite v2 · Motor puro de cálculo de Esclerometría
   Soporta criterios: sin-descarte (decisión Steven), astm-c805 (±6, máx 2 descartes), silverschmidt. */
(function () {
  'use strict';
  var C = window.CATDIC = window.CATDIC || {};

  function num(v) {
    if (v === null || v === undefined || v === '') return null;
    var x = typeof v === 'number' ? v : parseFloat(String(v).trim().replace(',', '.'));
    return isFinite(x) ? x : null;
  }

  function mean(arr) {
    if (!arr.length) return null;
    var s = 0;
    for (var i = 0; i < arr.length; i++) s += arr[i];
    return s / arr.length;
  }

  function sd(arr, modo) {
    var n = arr.length;
    if (n < 1) return null;
    if (modo !== 'poblacional' && n < 2) return null;
    var m = mean(arr), ss = 0;
    for (var i = 0; i < n; i++) ss += (arr[i] - m) * (arr[i] - m);
    return Math.sqrt(ss / (modo === 'poblacional' ? n : n - 1));
  }

  function calcularPunto(lecturas, fcEquipo, fcDiseno, cfg) {
    var c = Object.assign({ criterio: 'sin-descarte', umbral: 6, maxDescartes: 2, desviacion: 'muestral' }, cfg || {});
    var vals = (lecturas || []).map(num).filter(function (x) { return x !== null; });
    var n = vals.length;
    if (!n) return { n: 0, validas: 0, descartadas: 0, anulado: false, qMedio: null, desvQ: null, fcEst: null, cumple: 'Sin datos', aviso: 'Sin lecturas' };

    var buenas = vals.slice();
    var descartadas = 0;

    if (c.criterio === 'astm-c805') {
      var m0 = mean(vals);
      var um = num(c.umbral) || 6;
      var mx = num(c.maxDescartes) || 2;
      var keep = vals.filter(function (v) { return Math.abs(v - m0) <= um; });
      descartadas = n - keep.length;
      if (descartadas > mx) {
        return {
          n: n, validas: keep.length, descartadas: descartadas, anulado: true,
          qMedio: m0, desvQ: null, fcEst: null, cumple: 'Anulado',
          aviso: 'Anulado ASTM C805: ' + descartadas + ' lecturas difieren > ' + um + ' del promedio.'
        };
      }
      buenas = keep;
    } else if (c.criterio === 'silverschmidt' && n >= 3) {
      var sorted = vals.slice().sort(function (a, b) { return a - b; });
      buenas = sorted.slice(1, sorted.length - 1);
      descartadas = n - buenas.length;
    }

    var qMedio = mean(buenas);
    var desvQ = sd(buenas, c.desviacion);
    var fcEst = num(fcEquipo);
    var fd = num(fcDiseno);
    var cumple = '';
    if (fd === null || fd <= 0) cumple = "Sin f'c diseño";
    else if (fcEst === null) cumple = 'Falta equipo';
    else cumple = fcEst >= fd ? 'Sí' : 'No';

    return {
      n: n, validas: buenas.length, descartadas: descartadas, anulado: false,
      qMedio: qMedio, desvQ: desvQ, fcEst: fcEst, cumple: cumple, aviso: ''
    };
  }

  function resumirPuntos(puntos, cfg) {
    var c = Object.assign({ criterio: 'sin-descarte', unidad: 'kg/cm²', desviacion: 'muestral' }, cfg || {});
    var detallados = (puntos || []).map(function (p) {
      return Object.assign({}, p, { res: calcularPunto(p.lecturas, p.fcEquipo, p.fcDiseno, c) });
    });
    var fcs = detallados
      .filter(function (p) { return !p.res.anulado && p.res.fcEst !== null; })
      .map(function (p) { return p.res.fcEst; });
    var media = fcs.length ? mean(fcs) : null;
    var menor = fcs.length ? Math.min.apply(null, fcs) : null;
    var desv = fcs.length > 1 ? sd(fcs, c.desviacion) : (fcs.length === 1 ? 0 : null);
    var anulados = detallados.filter(function (p) { return p.res.anulado; }).length;
    var parrafo = '';
    if (media !== null) {
      parrafo = 'Los ensayos de esclerometría ejecutados sobre ' + fcs.length +
        ' punto(s) válido(s) arrojaron una resistencia estimada promedio de ' + Math.round(media) + ' ' + c.unidad +
        (desv !== null ? ' (desviación ' + c.desviacion + ' ±' + desv.toFixed(1) + ' ' + c.unidad + ')' : '') +
        ' y un valor mínimo registrado de ' + Math.round(menor) + ' ' + c.unidad +
        ', según la resistencia directa reportada por el equipo.';
    }
    return {
      puntos: detallados,
      validos: fcs.length,
      anulados: anulados,
      media: media,
      menor: menor,
      desv: desv,
      parrafo: parrafo
    };
  }

  C.esclerometria = {
    calcularPunto: calcularPunto,
    resumirPuntos: resumirPuntos
  };
})();
