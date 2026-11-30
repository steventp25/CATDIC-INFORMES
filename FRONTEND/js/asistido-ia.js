/* CATDIC-WEB · Lectura asistida con IA (Columnas y Muros) y confirmación por lote anclado.
   props   obra (Object, obligatoria: fila de `proyectos`) · planoId (Number|String, opcional: id del plano vigente)
   emite   actualizar (se importó una hoja o se confirmó un lote: la pestaña relee dudas y tablero)

   Rutas del servidor (todas las mutaciones pasan por C.api con X-CATDIC-Peticion: 1):
     GET  /api/asistido/estado
     GET  /api/proyectos/{id}/asistido/hojas
     POST /api/proyectos/{id}/asistido/extraer-ia            { paginas: [...], modelo }
     POST /api/proyectos/{id}/asistido/hojas/{pag}/propuesta (propuesta.json manual · Modo B)
     GET  /api/proyectos/{id}/asistido/elementos[?pagina=...]
     POST /api/proyectos/{id}/asistido/confirmar-lote        { uids: [...] } | { pagina: int }
     GET  /api/proyectos/{id}/visor/hojas/{pag}.png?dpi=90   (vista previa visual de la hoja)

   Regla de Oro: solo se confirman por lote campos anclados (`literal`, `partes`, `conversion`) sin dudas abiertas.
   Los valores con evidencia `zona` o con duda abierta permanecen pendientes y se resuelven uno a uno en la Mesa de Dudas.
   Un elemento se identifica siempre por `uid`, nunca por `id_elemento`. Ningún POST se reintenta solo. */
(function () {
  'use strict';
  var C = window.CATDIC = window.CATDIC || {};
  C.componentes = C.componentes || {};

  var MAX_PAGINAS = 10;
  var MODELOS_DEFECTO = ['gemini-2.5-flash', 'gemini-2.5-pro'];
  var DPI_PREVIA = 90;
  var contador = 0;

  function enc(s) { return encodeURIComponent(s); }
  function soltar(u) { if (u) { try { URL.revokeObjectURL(u); } catch (e) { /* nada */ } } }
  function bboxOk(b) {
    return Array.isArray(b) && b.length === 4 && b.every(function (v) { return typeof v === 'number' && isFinite(v); });
  }
  function numSeguro(v) { return typeof v === 'number' && isFinite(v) ? v : 0; }
  function plural(n, uno, varios) { return n + ' ' + (n === 1 ? uno : varios); }

  function evidenciaMeta(ev) {
    var k = typeof ev === 'string' ? ev.trim().toLowerCase() : '';
    if (k === 'literal') return { clase: 'est-ok', icono: 'check', texto: 'literal' };
    if (k === 'partes') return { clase: 'est-proc', icono: 'info', texto: 'partes' };
    if (k === 'conversion' || k === 'conversión') return { clase: 'est-proc', icono: 'info', texto: 'conversión' };
    if (k === 'zona') return { clase: 'est-dudas', icono: 'alerta', texto: 'zona' };
    return { clase: 'est-sin', icono: 'info', texto: k || 'sin evidencia' };
  }

  function resumirExtraccion(r) {
    r = r || {};
    var res = r.resumen || {};
    var hojas = Array.isArray(r.hojas) ? r.hojas : [];
    var nuevos = res.nuevos !== undefined ? numSeguro(res.nuevos) : 0;
    var actualizados = res.actualizados !== undefined ? numSeguro(res.actualizados) : 0;
    var dudas = res.dudas_abiertas !== undefined ? numSeguro(res.dudas_abiertas) : 0;
    var rechazadas = res.rechazadas !== undefined ? numSeguro(res.rechazadas) : 0;
    var errores = res.errores !== undefined ? numSeguro(res.errores) : 0;
    var detalles = [];

    if (hojas.length) {
      var sumaNuevos = 0, sumaAct = 0, sumaDudas = 0, sumaRech = 0, sumaErr = 0;
      hojas.forEach(function (h) {
        var imp = h && h.importacion ? h.importacion : null;
        if (h && h.error) {
          sumaErr++;
          detalles.push('Pág. ' + h.pagina + ': error (' + h.error + ')');
          return;
        }
        if (imp) {
          var n = numSeguro(imp.nuevo), a = numSeguro(imp.actualizado), d = numSeguro(imp.dudas_abiertas);
          sumaNuevos += n; sumaAct += a; sumaDudas += d;
          if (imp.estado === 'rechazada') {
            sumaRech++;
            detalles.push('Pág. ' + h.pagina + (h.hoja ? ' (' + h.hoja + ')' : '') + ': rechazada — ' + (imp.motivo || 'revisar propuesta'));
          } else {
            detalles.push('Pág. ' + h.pagina + (h.hoja ? ' (' + h.hoja + ')' : '') + ': ' + n + ' nuevos' +
              (a ? ', ' + a + ' actualizados' : '') + ', ' + d + ' dudas abiertas');
          }
        }
      });
      if (res.nuevos === undefined) nuevos = sumaNuevos;
      if (res.actualizados === undefined) actualizados = sumaAct;
      if (res.dudas_abiertas === undefined) dudas = sumaDudas;
      if (res.rechazadas === undefined) rechazadas = sumaRech;
      if (res.errores === undefined) errores = sumaErr;
    }

    var totalErrores = rechazadas + errores;
    var partes = [
      plural(nuevos, 'elemento nuevo', 'elementos nuevos'),
      plural(dudas, 'duda abierta', 'dudas abiertas'),
      plural(totalErrores, 'error/rechazada', 'errores/rechazadas')
    ];
    if (actualizados) partes.splice(1, 0, plural(actualizados, 'actualizado', 'actualizados'));
    return {
      titulo: 'Lectura IA completada' + (r.modelo ? ' (' + r.modelo + ')' : '') + ': ' + partes.join(' · ') + '.',
      hayErrores: totalErrores > 0,
      detalles: detalles
    };
  }

  function resumirPropuestaManual(pagina, r) {
    var imp = (r && r.importacion && typeof r.importacion === 'object') ? r.importacion : (r || {});
    if (imp.estado === 'rechazada') {
      return {
        titulo: 'Propuesta de la pág. ' + pagina + ' rechazada: ' + (imp.motivo || 'revisa el formato de propuesta.json') + '.',
        hayErrores: true,
        detalles: []
      };
    }
    var n = numSeguro(imp.nuevo), a = numSeguro(imp.actualizado), d = numSeguro(imp.dudas_abiertas), s = numSeguro(imp.sin_cambios);
    var partes = [plural(n, 'nuevo', 'nuevos')];
    if (a) partes.push(plural(a, 'actualizado', 'actualizados'));
    if (s) partes.push(plural(s, 'sin cambios', 'sin cambios'));
    partes.push(plural(d, 'duda abierta', 'dudas abiertas'));
    return {
      titulo: 'Propuesta manual importada (pág. ' + pagina + '): ' + partes.join(' · ') + '.',
      hayErrores: false,
      detalles: []
    };
  }

  C.componentes.AsistidoIA = {
    props: {
      obra: { type: Object, required: true },
      planoId: { type: [Number, String], default: null }
    },
    emits: ['actualizar'],
    data: function () {
      contador++;
      return {
        uid: 'ia' + contador,
        // Estado API Gemini
        estadoApi: 'cargando', // cargando | listo | error
        apiInfo: { configurada: false, proveedor: 'google', modelo: MODELOS_DEFECTO[0], modelos_disponibles: MODELOS_DEFECTO.slice() },
        modelo: MODELOS_DEFECTO[0],
        nApi: 0,
        // Hojas del plano
        estadoHojas: 'cargando',
        mensajeHojas: '',
        hojas: [],
        seleccionadas: [],
        nHojas: 0,
        // Extracción IA
        extrayendo: false,
        avisoExtraccion: null,
        errorExtraccion: '',
        // Modo B manual
        paginaManual: null,
        nombreArchivoManual: '',
        textoPropuesta: '',
        errorManual: '',
        subiendoManual: false,
        // Revisión y confirmación de elementos IA
        estadoEl: 'cargando',
        mensajeEl: '',
        elementos: [],
        nEl: 0,
        filtroPagina: 'todas',
        seleccionUids: [],
        activoUid: '',
        confirmando: false,
        avisoConfirmacion: '',
        errorConfirmacion: '',
        // Vista previa visual de la hoja del elemento activo
        previaPagina: null,
        previaUrl: '',
        previaEstado: 'ninguna', // ninguna | cargando | listo | error
        previaError: '',
        nPrevia: 0,
        cachePrevias: {},
        verVisorPlano: false
      };
    },
    computed: {
      hrefMesa: function () { return C.rutas.hashMesaObra(this.obra.id); },
      modelosDisponibles: function () {
        var l = this.apiInfo && Array.isArray(this.apiInfo.modelos_disponibles) && this.apiInfo.modelos_disponibles.length
          ? this.apiInfo.modelos_disponibles : MODELOS_DEFECTO;
        return l;
      },
      apiConfigurada: function () { return this.estadoApi === 'listo' && !!(this.apiInfo && this.apiInfo.configurada); },
      ocupado: function () { return this.extrayendo || this.subiendoManual || this.confirmando; },
      puedeExtraer: function () {
        return this.apiConfigurada && this.seleccionadas.length > 0 && this.seleccionadas.length <= MAX_PAGINAS && !this.ocupado;
      },
      estadoBloqueHojas: function () {
        return this.estadoHojas === 'listo' && !this.hojas.length ? 'vacio' : this.estadoHojas;
      },
      estadoBloqueEl: function () {
        return this.estadoEl === 'listo' && !this.elementos.length ? 'vacio' : this.estadoEl;
      },
      paginasConElementos: function () {
        var mapa = {}, lista = [];
        this.elementos.forEach(function (el) {
          var p = el.pagina;
          if (p === null || p === undefined) return;
          if (!mapa[p]) {
            mapa[p] = { pagina: p, hoja: el.hoja_plano_origen || '', total: 0, confirmables: 0 };
            lista.push(mapa[p]);
          }
          mapa[p].total++;
          if (el.confirmable_lote) mapa[p].confirmables++;
        });
        lista.sort(function (a, b) { return a.pagina - b.pagina; });
        return lista;
      },
      elementosVisibles: function () {
        if (this.filtroPagina === 'todas') return this.elementos;
        var p = Number(this.filtroPagina);
        return this.elementos.filter(function (el) { return Number(el.pagina) === p; });
      },
      gruposVisibles: function () {
        var mapa = {}, grupos = [];
        this.elementosVisibles.forEach(function (el) {
          var p = el.pagina !== null && el.pagina !== undefined ? el.pagina : 0;
          if (!mapa[p]) {
            mapa[p] = { pagina: p, hoja: el.hoja_plano_origen || '', elementos: [] };
            grupos.push(mapa[p]);
          }
          mapa[p].elementos.push(el);
        });
        grupos.sort(function (a, b) { return a.pagina - b.pagina; });
        return grupos;
      },
      confirmablesVisibles: function () {
        return this.elementosVisibles.filter(function (el) { return !!el.confirmable_lote; });
      },
      uidsAConfirmar: function () {
        var validos = {};
        this.confirmablesVisibles.forEach(function (el) { validos[el.uid] = true; });
        var elegidos = this.seleccionUids.filter(function (u) { return !!validos[u]; });
        if (elegidos.length) return elegidos;
        return this.confirmablesVisibles.map(function (el) { return el.uid; });
      },
      puedeConfirmarLote: function () {
        return !this.ocupado && this.uidsAConfirmar.length > 0;
      },
      textoBotonConfirmar: function () {
        if (this.confirmando) return 'Confirmando lote…';
        var n = this.uidsAConfirmar.length;
        if (!n) return 'Confirmar lote anclado';
        return 'Confirmar lote anclado (' + n + ')';
      },
      elementoActivo: function () {
        var uid = this.activoUid;
        var encontrados = this.elementosVisibles.filter(function (el) { return el.uid === uid; });
        if (encontrados.length) return encontrados[0];
        return this.elementosVisibles[0] || null;
      },
      detalleVisor: function () {
        var el = this.elementoActivo;
        if (!el || !el.pagina || !bboxOk(el.zona)) return null;
        return { pagina: el.pagina, rect: el.zona, origen: 'propuesta' };
      },
      etiquetaVisor: function () {
        var el = this.elementoActivo;
        if (!el) return '';
        return [el.id_elemento, el.tipo_elemento, el.nivel_rango].filter(Boolean).join(' · ');
      },
      hayPendientesMesa: function () {
        return this.elementosVisibles.some(function (el) {
          return (el.campos || []).some(function (c) {
            return c.estado !== 'confirmado' && (!c.confirmable_lote || c.evidencia === 'zona');
          });
        });
      }
    },
    watch: {
      'obra.id': function () { this.reiniciarYCargar(); },
      planoId: function () { this.reiniciarYCargar(); },
      elementoActivo: function (el) {
        if (el && el.pagina) this.cargarPrevia(el.pagina);
        else { this.previaPagina = null; this.previaUrl = ''; this.previaEstado = 'ninguna'; this.previaError = ''; }
      },
      filtroPagina: function () {
        this.seleccionUids = [];
        var primero = this.elementosVisibles[0];
        this.activoUid = primero ? primero.uid : '';
      }
    },
    created: function () {
      this.cargarEstadoApi();
      this.cargarHojas();
      this.cargarElementos();
    },
    beforeUnmount: function () {
      this.nApi++; this.nHojas++; this.nEl++; this.nPrevia++;
      this.limpiarPrevias();
    },
    methods: {
      evidenciaMeta: evidenciaMeta,
      txt: function (v) { return C.formato.texto(v); },
      plural: plural,
      limpiarPrevias: function () {
        var c = this.cachePrevias || {};
        Object.keys(c).forEach(function (k) { soltar(c[k]); });
        this.cachePrevias = {};
        this.previaUrl = '';
        this.previaPagina = null;
        this.previaEstado = 'ninguna';
        this.previaError = '';
      },
      reiniciarYCargar: function () {
        this.seleccionadas = [];
        this.seleccionUids = [];
        this.filtroPagina = 'todas';
        this.activoUid = '';
        this.avisoExtraccion = null;
        this.errorExtraccion = '';
        this.avisoConfirmacion = '';
        this.errorConfirmacion = '';
        this.errorManual = '';
        this.limpiarPrevias();
        this.cargarHojas();
        this.cargarElementos();
      },
      // ---- 1. Estado de Gemini API ----
      cargarEstadoApi: function () {
        var self = this, n = ++this.nApi;
        this.estadoApi = 'cargando';
        return C.api.get('/api/asistido/estado').then(function (d) {
          if (n !== self.nApi) return;
          if (!d || typeof d !== 'object') { self.estadoApi = 'error'; return; }
          self.apiInfo = d;
          var mods = Array.isArray(d.modelos_disponibles) && d.modelos_disponibles.length ? d.modelos_disponibles : MODELOS_DEFECTO;
          self.modelo = d.modelo && mods.indexOf(d.modelo) !== -1 ? d.modelo : mods[0];
          self.estadoApi = 'listo';
        }, function () {
          if (n !== self.nApi) return;
          self.estadoApi = 'error';
        });
      },
      // ---- 2. Hojas del plano ----
      cargarHojas: function () {
        var self = this, n = ++this.nHojas;
        this.estadoHojas = this.hojas.length ? this.estadoHojas : 'cargando';
        this.mensajeHojas = '';
        return C.api.get('/api/proyectos/' + enc(this.obra.id) + '/asistido/hojas', { tiempo: 30000 }).then(function (d) {
          if (n !== self.nHojas) return;
          if (!d || !Array.isArray(d.hojas)) {
            self.mensajeHojas = 'El servidor respondió algo que no se pudo leer.';
            self.estadoHojas = 'error';
            return;
          }
          self.hojas = d.hojas;
          self.estadoHojas = 'listo';
          // Mantener selección solo sobre páginas existentes
          var existentes = {};
          d.hojas.forEach(function (h) { existentes[h.pagina] = true; });
          self.seleccionadas = self.seleccionadas.filter(function (p) { return !!existentes[p]; });
          if (!self.paginaManual || !existentes[self.paginaManual]) {
            self.paginaManual = d.hojas.length ? d.hojas[0].pagina : null;
          }
        }, function (e) {
          if (n !== self.nHojas) return;
          self.mensajeHojas = (e && e.mensaje) || 'No se pudieron leer las hojas del plano.';
          self.estadoHojas = 'error';
        });
      },
      estaSeleccionada: function (pag) { return this.seleccionadas.indexOf(pag) !== -1; },
      alternarPagina: function (pag) {
        if (this.ocupado) return;
        var idx = this.seleccionadas.indexOf(pag);
        if (idx !== -1) {
          this.seleccionadas.splice(idx, 1);
        } else if (this.seleccionadas.length < MAX_PAGINAS) {
          this.seleccionadas.push(pag);
          this.seleccionadas.sort(function (a, b) { return a - b; });
        }
      },
      limpiarSeleccion: function () { this.seleccionadas = []; },
      tituloHoja: function (h) {
        return (h && Array.isArray(h.titulos) && h.titulos.length) ? String(h.titulos[0]) : '';
      },
      insigniaHoja: function (h) {
        if (h.elementos_ia > 0) {
          if (h.pendientes > 0) {
            return { clase: 'est-cola', icono: 'reloj', texto: h.elementos_ia + ' IA · ' + h.pendientes + ' pend.' };
          }
          return { clase: 'est-ok', icono: 'check', texto: h.elementos_ia + ' IA · confirmados' };
        }
        if (h.importacion && h.importacion.estado === 'rechazada') {
          return { clase: 'est-mal', icono: 'alerta', texto: 'Rechazada' };
        }
        if (h.tiene_propuesta) {
          return { clase: 'est-proc', icono: 'info', texto: 'Con propuesta' };
        }
        return { clase: 'est-sin', icono: 'plano', texto: 'Sin leer' };
      },
      verHojaEnPanel: function (pag) {
        this.filtroPagina = String(pag);
        var panel = this.$refs.panelRevision;
        if (panel && panel.scrollIntoView) panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
      },
      // ---- 3. Extraer hojas con IA (Modo A) ----
      extraerIA: function () {
        var self = this;
        if (!this.puedeExtraer) return;
        var pags = this.seleccionadas.slice().sort(function (a, b) { return a - b; });
        this.extrayendo = true;
        this.errorExtraccion = '';
        this.avisoExtraccion = null;
        return C.api.post('/api/proyectos/' + enc(this.obra.id) + '/asistido/extraer-ia',
          { paginas: pags, modelo: this.modelo },
          { tiempo: 300000 }
        ).then(function (r) {
          self.avisoExtraccion = resumirExtraccion(r);
          self.seleccionadas = [];
          if (pags.length === 1) self.filtroPagina = String(pags[0]);
          self.$emit('actualizar');
          return Promise.all([self.cargarHojas(), self.cargarElementos()]);
        }, function (e) {
          self.errorExtraccion = (e && e.mensaje) || 'No se pudo completar la extracción con IA.';
        }).then(function () {
          self.extrayendo = false;
        });
      },
      // ---- 4. Modo B: subir propuesta.json manual ----
      alElegirArchivoJson: function (ev) {
        var self = this;
        var archivo = ev && ev.target && ev.target.files && ev.target.files[0];
        this.errorManual = '';
        if (!archivo) { this.nombreArchivoManual = ''; return; }
        this.nombreArchivoManual = archivo.name;
        var lector = new FileReader();
        lector.onload = function () {
          self.textoPropuesta = typeof lector.result === 'string' ? lector.result : '';
        };
        lector.onerror = function () {
          self.errorManual = 'No se pudo leer el archivo JSON seleccionado.';
        };
        lector.readAsText(archivo, 'utf-8');
      },
      importarPropuestaManual: function () {
        var self = this;
        if (this.ocupado) return;
        this.errorManual = '';
        this.errorExtraccion = '';
        this.avisoExtraccion = null;
        var pag = Number(this.paginaManual);
        if (!pag || !isFinite(pag) || pag < 1) {
          this.errorManual = 'Elige primero la hoja (página) del plano a la que corresponde la propuesta.';
          return;
        }
        var bruto = String(this.textoPropuesta || '').trim();
        if (!bruto) {
          this.errorManual = 'Sube un archivo propuesta.json o pega su contenido JSON antes de importar.';
          return;
        }
        var objeto;
        try {
          objeto = JSON.parse(bruto);
        } catch (err) {
          this.errorManual = 'El texto no es un JSON válido: ' + (err && err.message ? err.message : 'revisa llaves y comillas.');
          return;
        }
        if (!objeto || typeof objeto !== 'object' || Array.isArray(objeto)) {
          this.errorManual = 'La propuesta debe ser un objeto JSON (con versión, hoja y elementos).';
          return;
        }
        this.subiendoManual = true;
        return C.api.post('/api/proyectos/' + enc(this.obra.id) + '/asistido/hojas/' + enc(pag) + '/propuesta',
          objeto,
          { tiempo: 120000 }
        ).then(function (r) {
          self.avisoExtraccion = resumirPropuestaManual(pag, r);
          self.textoPropuesta = '';
          self.nombreArchivoManual = '';
          if (self.$refs.archivoJson) self.$refs.archivoJson.value = '';
          self.filtroPagina = String(pag);
          self.$emit('actualizar');
          return Promise.all([self.cargarHojas(), self.cargarElementos()]);
        }, function (e) {
          self.errorManual = (e && e.mensaje) || 'No se pudo importar la propuesta manual.';
        }).then(function () {
          self.subiendoManual = false;
        });
      },
      // ---- 5. Elementos IA y vista previa ----
      cargarElementos: function () {
        var self = this, n = ++this.nEl;
        this.estadoEl = this.elementos.length ? this.estadoEl : 'cargando';
        this.mensajeEl = '';
        return C.api.get('/api/proyectos/' + enc(this.obra.id) + '/asistido/elementos', { tiempo: 30000 }).then(function (d) {
          if (n !== self.nEl) return;
          if (!d || !Array.isArray(d.elementos)) {
            self.mensajeEl = 'El servidor respondió algo que no se pudo leer.';
            self.estadoEl = 'error';
            return;
          }
          self.elementos = d.elementos;
          self.estadoEl = 'listo';
          // Limpiar selección de UIDs que ya no sean confirmables
          var confs = {};
          d.elementos.forEach(function (el) { if (el.confirmable_lote) confs[el.uid] = true; });
          self.seleccionUids = self.seleccionUids.filter(function (u) { return !!confs[u]; });
          // Si la página filtrada ya no tiene elementos, volver a «todas»
          if (self.filtroPagina !== 'todas') {
            var p = Number(self.filtroPagina);
            if (!d.elementos.some(function (el) { return Number(el.pagina) === p; })) {
              self.filtroPagina = 'todas';
            }
          }
          // Seleccionar un elemento activo para mostrar su hoja
          var visibles = self.elementosVisibles;
          if (!visibles.some(function (el) { return el.uid === self.activoUid; })) {
            self.activoUid = visibles.length ? visibles[0].uid : '';
          }
          if (self.elementoActivo && self.elementoActivo.pagina) {
            self.cargarPrevia(self.elementoActivo.pagina);
          }
        }, function (e) {
          if (n !== self.nEl) return;
          self.mensajeEl = (e && e.mensaje) || 'No se pudieron leer los elementos extraídos por IA.';
          self.estadoEl = 'error';
        });
      },
      inspeccionar: function (el) {
        this.activoUid = el.uid;
      },
      alternarUid: function (uid) {
        var idx = this.seleccionUids.indexOf(uid);
        if (idx === -1) this.seleccionUids.push(uid);
        else this.seleccionUids.splice(idx, 1);
      },
      estaUidSeleccionado: function (uid) {
        return this.seleccionUids.indexOf(uid) !== -1;
      },
      estadoElemento: function (el) {
        var campos = Array.isArray(el.campos) ? el.campos : [];
        var pendCampos = campos.filter(function (c) { return c.estado !== 'confirmado'; }).length;
        var pendId = Array.isArray(el.identidad_pendiente) ? el.identidad_pendiente.length : 0;
        if (pendCampos === 0 && pendId === 0) {
          return { clase: 'est-ok', icono: 'check', texto: 'Confirmado' };
        }
        if (el.confirmable_lote) {
          return { clase: 'est-proc', icono: 'reloj', texto: 'Confirmable por lote' };
        }
        return { clase: 'est-dudas', icono: 'alerta', texto: 'Revisar en Mesa de Dudas' };
      },
      cargarPrevia: function (pagina) {
        var self = this;
        if (!pagina) return;
        if (this.previaPagina === pagina && this.previaEstado === 'cargando') return;
        this.previaPagina = pagina;
        this.previaError = '';
        if (this.cachePrevias[pagina]) {
          this.previaUrl = this.cachePrevias[pagina];
          this.previaEstado = 'listo';
          return;
        }
        var n = ++this.nPrevia;
        this.previaUrl = '';
        this.previaEstado = 'cargando';
        return C.api.get('/api/proyectos/' + enc(this.obra.id) + '/visor/hojas/' + enc(pagina) + '.png', {
          consulta: { dpi: DPI_PREVIA },
          respuesta: 'blob',
          tiempo: 120000
        }).then(function (blob) {
          if (n !== self.nPrevia) return;
          var url = URL.createObjectURL(blob);
          self.cachePrevias[pagina] = url;
          self.previaUrl = url;
          self.previaEstado = 'listo';
        }, function (e) {
          if (n !== self.nPrevia) return;
          self.previaEstado = 'error';
          self.previaError = (e && e.mensaje) || 'No se pudo cargar la vista previa de la hoja ' + pagina + '.';
        });
      },
      // ---- 6. Confirmar lote anclado ----
      confirmarLote: function () {
        var self = this;
        if (!this.puedeConfirmarLote) return;
        this.confirmando = true;
        this.avisoConfirmacion = '';
        this.errorConfirmacion = '';

        var cuerpo;
        var seleccionManual = this.seleccionUids.filter(function (u) {
          return self.confirmablesVisibles.some(function (el) { return el.uid === u; });
        });
        if (seleccionManual.length > 0) {
          cuerpo = { uids: seleccionManual };
        } else if (this.filtroPagina !== 'todas') {
          cuerpo = { pagina: Number(this.filtroPagina) };
        } else {
          cuerpo = { uids: this.confirmablesVisibles.map(function (el) { return el.uid; }) };
        }

        return C.api.post('/api/proyectos/' + enc(this.obra.id) + '/asistido/confirmar-lote', cuerpo, { tiempo: 120000 }).then(function (r) {
          r = r || {};
          var partes = [];
          if (r.lote) partes.push('Lote ' + r.lote);
          partes.push(plural(numSeguro(r.elementos_confirmados), 'elemento', 'elementos'));
          partes.push(plural(numSeguro(r.campos_confirmados), 'campo confirmado', 'campos confirmados'));
          if (numSeguro(r.identidad_confirmada) > 0) {
            partes.push(plural(numSeguro(r.identidad_confirmada), 'campo de identidad', 'campos de identidad'));
          }
          if (numSeguro(r.omitidos_por_duda_o_zona) > 0) {
            partes.push(plural(numSeguro(r.omitidos_por_duda_o_zona), 'omitido por zona o duda (Mesa de Dudas)', 'omitidos por zona o duda (Mesa de Dudas)'));
          }
          self.avisoConfirmacion = 'Confirmación aplicada: ' + partes.join(' · ') + '.';
          self.seleccionUids = [];
          self.$emit('actualizar');
          return Promise.all([self.cargarHojas(), self.cargarElementos()]);
        }, function (e) {
          self.errorConfirmacion = (e && e.mensaje) || 'No se pudo confirmar el lote.';
        }).then(function () {
          self.confirmando = false;
        });
      }
    },
    template: `
      <section class="caja ia-caja" :aria-labelledby="uid + '-tit'" data-asistido-ia>
        <div class="caja-cabeza">
          <h2 :id="uid + '-tit'">Lectura asistida con IA (Columnas y Muros)</h2>
          <span v-if="estadoApi === 'cargando'" class="est est-sin" data-ia-estado="cargando"><Icono nombre="reloj"/>Comprobando Gemini API…</span>
          <span v-else-if="apiConfigurada" class="est est-ok" data-ia-estado="lista"><Icono nombre="check"/>Gemini API lista · {{ apiInfo.modelo || modelo }}</span>
          <span v-else-if="estadoApi === 'listo'" class="est est-cola" data-ia-estado="offline"><Icono nombre="info"/>Sin API key · Modo B manual</span>
          <span v-else class="est est-mal" data-ia-estado="error"><Icono nombre="alerta"/>Sin respuesta de la API</span>
        </div>

        <p class="ayuda ia-intro">Selecciona entre 1 y 10 hojas del plano vigente para leer columnas y muros con IA, o importa un <code>propuesta.json</code> manual (Modo B). Todo entra como propuesto y pendiente hasta que lo confirmes.</p>

        <div class="ia-controles">
          <label class="campo ia-modelo">
            <span>Modelo Gemini</span>
            <select v-model="modelo" :disabled="ocupado || !apiConfigurada" data-ia-modelo>
              <option v-for="m in modelosDisponibles" :key="m" :value="m">{{ m }}</option>
            </select>
          </label>
          <div class="ia-acciones">
            <button type="button" class="btn btn-pri" data-ia-extraer :disabled="!puedeExtraer" :aria-busy="extrayendo ? 'true' : null" @click="extraerIA">
              <Icono nombre="rayo"/>{{ extrayendo ? 'Extrayendo con IA…' : 'Extraer hojas con IA' }}
            </button>
            <button v-if="seleccionadas.length" type="button" class="btn btn-sec" :disabled="ocupado" @click="limpiarSeleccion">
              Limpiar selección ({{ seleccionadas.length }})
            </button>
          </div>
          <p class="ayuda ia-cuenta-sel num" data-ia-seleccionadas>{{ seleccionadas.length }} / 10 hojas seleccionadas</p>
        </div>

        <p v-if="estadoApi === 'listo' && !apiConfigurada" class="ayuda ia-offline-nota" data-ia-sin-api>
          La extracción directa requiere <code>GEMINI_API_KEY</code> en el entorno local. Mientras tanto puedes importar propuestas con el Modo B manual.
        </p>

        <p v-if="extrayendo" class="ayuda ia-espera" role="status" aria-live="polite" data-ia-extrayendo>
          <Icono nombre="reloj"/>Extrayendo {{ plural(seleccionadas.length, 'hoja', 'hojas') }} con {{ modelo }}… puede tardar varios segundos por hoja.
        </p>

        <div v-if="errorExtraccion" class="dlg-error ia-msg" role="alert" data-ia-error>
          <Icono nombre="alerta"/><span>{{ errorExtraccion }}</span>
        </div>

        <div v-if="avisoExtraccion" class="aviso ia-msg" :class="avisoExtraccion.hayErrores ? 'aviso-mal' : 'aviso-ok'" role="status" data-ia-resumen>
          <div>
            <p><Icono :nombre="avisoExtraccion.hayErrores ? 'alerta' : 'check'"/>{{ avisoExtraccion.titulo }}</p>
            <ul v-if="avisoExtraccion.detalles.length" class="ia-detalles">
              <li v-for="(d, i) in avisoExtraccion.detalles" :key="i" class="num">{{ d }}</li>
            </ul>
          </div>
          <button type="button" class="btn btn-sec panel-x" aria-label="Cerrar resumen" @click="avisoExtraccion = null"><Icono nombre="cerrar"/></button>
        </div>

        <div class="ia-bloque-hojas">
          <div class="ia-subcab">
            <h3 class="ia-sub">Hojas del plano vigente</h3>
            <span v-if="estadoHojas === 'listo' && hojas.length" class="cola-cuenta num">{{ plural(hojas.length, 'hoja', 'hojas') }}</span>
          </div>
          <Bloque :estado="estadoBloqueHojas" :huesos="3"
            vacio-titulo="El plano vigente no tiene hojas registradas"
            vacio-texto="Verifica que el archivo vectorial del plano se haya cargado correctamente."
            error-titulo="No se pudieron leer las hojas del plano." :error-mensaje="mensajeHojas"
            @reintentar="cargarHojas">
            <ul class="ia-hojas" data-ia-hojas>
              <li v-for="h in hojas" :key="h.pagina" class="ia-hoja-li">
                <label class="ia-hoja" :class="{ 'es-sel': estaSeleccionada(h.pagina) }">
                  <input type="checkbox"
                    :checked="estaSeleccionada(h.pagina)"
                    :disabled="ocupado || (!estaSeleccionada(h.pagina) && seleccionadas.length >= 10)"
                    :data-ia-pagina="h.pagina"
                    @change="alternarPagina(h.pagina)">
                  <span class="ia-hoja-info">
                    <span class="ia-hoja-cab">
                      <b class="num">p. {{ h.pagina }}</b>
                      <span class="ia-hoja-cod num">{{ txt(h.hoja) || 'sin código' }}</span>
                    </span>
                    <span v-if="tituloHoja(h)" class="ia-hoja-tit" :title="tituloHoja(h)">{{ tituloHoja(h) }}</span>
                  </span>
                  <span class="ia-hoja-est">
                    <span class="est" :class="insigniaHoja(h).clase">
                      <Icono :nombre="insigniaHoja(h).icono"/>{{ insigniaHoja(h).texto }}
                    </span>
                  </span>
                </label>
                <button v-if="h.elementos_ia > 0" type="button" class="btn btn-sec ia-hoja-ver" @click="verHojaEnPanel(h.pagina)">Ver</button>
              </li>
            </ul>
          </Bloque>
        </div>

        <details class="ia-modob" data-ia-modob>
          <summary><Icono nombre="subir"/>Modo B: subir propuesta.json manual</summary>
          <div class="ia-modob-cuerpo">
            <p class="ayuda">Úsalo cuando generes <code>propuesta.json</code> fuera de la API (por ejemplo, con Claude Code o revisión manual). Los valores igualmente pasan por el anclaje del servidor.</p>
            <div class="ia-modob-campos">
              <label class="campo">
                <span>Hoja (página) del plano</span>
                <select v-model.number="paginaManual" :disabled="ocupado || !hojas.length" data-ia-pagina-manual>
                  <option v-for="h in hojas" :key="h.pagina" :value="h.pagina">
                    p. {{ h.pagina }} · {{ txt(h.hoja) || 'sin código' }}<template v-if="tituloHoja(h)"> · {{ tituloHoja(h).slice(0, 48) }}</template>
                  </option>
                </select>
              </label>
              <label class="campo">
                <span>Archivo .json (opcional)</span>
                <input ref="archivoJson" type="file" accept=".json,application/json" :disabled="ocupado" data-ia-archivo-manual @change="alElegirArchivoJson">
              </label>
            </div>
            <label class="campo">
              <span>Contenido de propuesta.json<template v-if="nombreArchivoManual"> · {{ nombreArchivoManual }}</template></span>
              <textarea v-model="textoPropuesta" class="campo-i dato-ta" rows="5" :disabled="ocupado" placeholder='{"version": 1, "pagina": 14, "hoja": "E-14", "elementos": [...]}' data-ia-texto-manual></textarea>
            </label>
            <div v-if="errorManual" class="dlg-error" role="alert" data-ia-error-manual><Icono nombre="alerta"/><span>{{ errorManual }}</span></div>
            <div class="acc-botones">
              <button type="button" class="btn btn-sec" data-ia-importar-manual :disabled="ocupado || !textoPropuesta.trim() || !paginaManual" :aria-busy="subiendoManual ? 'true' : null" @click="importarPropuestaManual">
                <Icono nombre="subir"/>{{ subiendoManual ? 'Importando propuesta…' : 'Importar propuesta manual' }}
              </button>
            </div>
          </div>
        </details>

        <div ref="panelRevision" class="ia-revision" data-ia-revision>
          <div class="ia-rev-cab">
            <div>
              <h3 class="ia-sub">Revisión y confirmación de elementos IA</h3>
              <p v-if="estadoEl === 'listo'" class="ayuda num">
                {{ plural(elementosVisibles.length, 'elemento visible', 'elementos visibles') }} ·
                {{ plural(confirmablesVisibles.length, 'confirmable por lote', 'confirmables por lote') }}
              </p>
            </div>
            <div class="ia-rev-ctl">
              <label class="ia-filtro">
                <span class="sr">Filtrar por hoja</span>
                <select v-model="filtroPagina" class="campo-i" :disabled="estadoEl !== 'listo' || !elementos.length" data-ia-filtro-pagina>
                  <option value="todas">Todas las hojas ({{ elementos.length }})</option>
                  <option v-for="p in paginasConElementos" :key="p.pagina" :value="String(p.pagina)">
                    Pág. {{ p.pagina }}{{ p.hoja ? ' · ' + p.hoja : '' }} ({{ p.total }})
                  </option>
                </select>
              </label>
              <button type="button" class="btn btn-pri" data-ia-confirmar-lote :disabled="!puedeConfirmarLote" :aria-busy="confirmando ? 'true' : null" @click="confirmarLote">
                <Icono nombre="check"/>{{ textoBotonConfirmar }}
              </button>
            </div>
          </div>

          <p class="ed-aviso ia-aviso-regla" data-ia-nota-mesa>
            <Icono nombre="info"/>
            <span>
              «Confirmar lote anclado» confirma únicamente los campos con evidencia anclada (<b>literal</b>, <b>partes</b> o <b>conversión</b>) y sin dudas abiertas.
              Los campos con evidencia <b>zona</b> o con <b>duda</b> permanecen pendientes para confirmación individual en la
              <a class="enlace" :href="hrefMesa" data-ia-ir-mesa>Mesa de Dudas</a>.
            </span>
          </p>

          <div v-if="errorConfirmacion" class="dlg-error ia-msg" role="alert" data-ia-error-confirmar><Icono nombre="alerta"/><span>{{ errorConfirmacion }}</span></div>
          <div v-if="avisoConfirmacion" class="aviso aviso-ok ia-msg" role="status" data-ia-ok-confirmar>
            <p><Icono nombre="check"/>{{ avisoConfirmacion }}</p>
            <button type="button" class="btn btn-sec panel-x" aria-label="Cerrar aviso" @click="avisoConfirmacion = ''"><Icono nombre="cerrar"/></button>
          </div>

          <Bloque :estado="estadoBloqueEl" :huesos="3"
            vacio-titulo="Todavía no hay elementos leídos por IA en el plano vigente"
            vacio-texto="Selecciona una o más hojas arriba y pulsa «Extraer hojas con IA», o importa un propuesta.json desde el Modo B manual."
            error-titulo="No se pudieron leer los elementos extraídos por IA." :error-mensaje="mensajeEl"
            @reintentar="cargarElementos">
            <div class="ia-rev-grid">
              <div class="ia-rev-lista">
                <div v-for="g in gruposVisibles" :key="g.pagina" class="ia-grupo">
                  <h4 class="ia-grupo-tit num">Página {{ g.pagina }}<template v-if="txt(g.hoja)"> · hoja {{ g.hoja }}</template> ({{ plural(g.elementos.length, 'elemento', 'elementos') }})</h4>
                  <ul class="ia-el-lista">
                    <li v-for="el in g.elementos" :key="el.uid" class="ia-el" :class="{ 'es-activo': elementoActivo && elementoActivo.uid === el.uid }" :data-ia-uid="el.uid">
                      <div class="ia-el-cab">
                        <label v-if="el.confirmable_lote" class="ia-el-check" :title="'Incluir ' + el.id_elemento + ' en el lote'">
                          <input type="checkbox" :checked="estaUidSeleccionado(el.uid)" :disabled="ocupado" @change="alternarUid(el.uid)">
                          <span class="sr">Seleccionar {{ el.id_elemento }}</span>
                        </label>
                        <button type="button" class="ia-el-sel" @click="inspeccionar(el)">
                          <span class="ia-el-id num">{{ el.id_elemento }}</span>
                          <span class="etq">{{ el.tipo_elemento }}</span>
                          <span class="ia-el-meta">
                            <span>{{ txt(el.nivel_rango) || 'nivel pendiente' }}</span>
                            <template v-if="txt(el.ejes)"> · <span class="num">{{ el.ejes }}</span></template>
                            <template v-if="txt(el.lector)"> · <span class="num">{{ el.lector }}</span></template>
                          </span>
                        </button>
                        <span class="est" :class="estadoElemento(el).clase">
                          <Icono :nombre="estadoElemento(el).icono"/>{{ estadoElemento(el).texto }}
                        </span>
                      </div>

                      <p v-if="el.identidad_pendiente && el.identidad_pendiente.length" class="ayuda ia-id-pend">
                        Identidad por confirmar con el lote: <span class="num">{{ el.identidad_pendiente.join(', ') }}</span>
                      </p>

                      <div class="conf-tabla-cont ia-campos-cont">
                        <table class="conf-tabla ia-campos-tabla">
                          <caption class="sr">Campos extraídos por IA para {{ el.id_elemento }}</caption>
                          <thead>
                            <tr>
                              <th scope="col">Campo</th>
                              <th scope="col">Valor</th>
                              <th scope="col">Evidencia</th>
                              <th scope="col">Estado</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr v-for="c in (el.campos || [])" :key="el.uid + '|' + c.campo" :data-ia-campo="c.campo">
                              <th scope="row" class="num">{{ c.campo }}</th>
                              <td class="num">
                                <Pendiente v-if="txt(c.valor) === null"/>
                                <template v-else>{{ c.valor }}</template>
                              </td>
                              <td>
                                <span class="est ia-ev" :class="evidenciaMeta(c.evidencia).clase" :data-evidencia="c.evidencia || ''">
                                  <Icono :nombre="evidenciaMeta(c.evidencia).icono"/>{{ evidenciaMeta(c.evidencia).texto }}
                                </span>
                              </td>
                              <td>
                                <span v-if="c.estado === 'confirmado'" class="est est-ok"><Icono nombre="check"/>confirmado</span>
                                <span v-else class="est" :class="c.confirmable_lote ? 'est-cola' : 'est-dudas'">
                                  <Icono :nombre="c.confirmable_lote ? 'reloj' : 'alerta'"/>{{ c.confirmable_lote ? 'pendiente' : 'pendiente · Mesa' }}
                                </span>
                                <span v-if="c.estado !== 'confirmado' && !c.confirmable_lote && c.motivo_no_confirmable" class="ia-motivo">{{ c.motivo_no_confirmable }}</span>
                              </td>
                            </tr>
                          </tbody>
                        </table>
                      </div>
                    </li>
                  </ul>
                </div>
              </div>

              <aside class="ia-previa" aria-label="Vista previa de la hoja del plano" data-ia-previa>
                <div class="ia-previa-cab">
                  <div>
                    <h4 class="ia-sub">Vista previa del plano</h4>
                    <p v-if="elementoActivo" class="ayuda num">
                      {{ elementoActivo.id_elemento }} · pág. {{ elementoActivo.pagina }}<template v-if="txt(elementoActivo.hoja_plano_origen)"> · hoja {{ elementoActivo.hoja_plano_origen }}</template>
                    </p>
                  </div>
                  <button v-if="elementoActivo && elementoActivo.pagina" type="button" class="btn btn-sec" data-ia-abrir-visor @click="verVisorPlano = true">
                    <Icono nombre="plano"/>Abrir plano
                  </button>
                </div>

                <div v-if="previaEstado === 'cargando'" class="cargando" aria-busy="true" aria-live="polite" data-ia-previa-cargando>
                  <p class="ayuda">Cargando hoja {{ previaPagina }} del plano…</p>
                  <span class="hueso" style="--i:0"></span>
                  <span class="hueso" style="--i:1"></span>
                </div>
                <div v-else-if="previaEstado === 'error'" class="error" role="alert" data-ia-previa-error>
                  <Icono nombre="alerta"/>
                  <div>
                    <p class="error-t">No se pudo cargar la hoja.</p>
                    <p>{{ previaError }}</p>
                    <button type="button" class="btn btn-sec" @click="cargarPrevia(previaPagina)">Reintentar</button>
                  </div>
                </div>
                <div v-else-if="previaUrl" class="conf-img ia-previa-marco" data-ia-previa-img>
                  <img :src="previaUrl" :alt="'Vista previa de la página ' + previaPagina + ' del plano vigente'">
                </div>
                <p v-else class="ayuda">Selecciona un elemento de la lista para ver la hoja correspondiente del plano vigente.</p>
              </aside>
            </div>
          </Bloque>
        </div>

        <VisorPlano v-if="verVisorPlano && elementoActivo && elementoActivo.pagina"
          :obra-id="obra.id"
          :pagina="elementoActivo.pagina"
          :detalle="detalleVisor"
          :etiqueta="etiquetaVisor"
          nota="Hoja del elemento extraído con lectura asistida por IA."
          @cerrar="verVisorPlano = false"/>
      </section>`
  };
})();
