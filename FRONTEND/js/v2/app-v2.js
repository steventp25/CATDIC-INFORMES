/* CATDIC Suite v2 — Aplicación principal Vue 3 conectada a FastAPI (F2 + S1–S5 + S6).
   Sin CDN externos, sin datos inventados (Regla de Oro #1). */
(function () {
  'use strict';
  var C = window.CATDIC = window.CATDIC || {};
  var Vue = window.Vue;

  function fmtFecha(f) {
    if (!f) return '—';
    var s = String(f).slice(0, 10);
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
    return m ? (m[3] + '/' + m[2] + '/' + m[1]) : s;
  }

  function pillClase(estado) {
    var e = String(estado || '').toLowerCase();
    if (e.indexOf('duda') >= 0 || e === 'pendiente' || e === 'reuniendo') return 'pill-warn';
    if (e === 'procesada' || e === 'listo' || e === 'aplicada' || e === 'entregado' || e === 'entregada' || e === 'completado') return 'pill-ok';
    if (e === 'error' || e === 'anulado' || e === 'bloqueada') return 'pill-bad';
    if (e === 'en proceso' || e === 'en cola' || e === 'en redacción' || e === 'en revisión') return 'pill-info';
    return '';
  }

  function parseHash() {
    var raw = (location.hash || '#/obras').replace(/^#/, '');
    var parts = raw.split('/').filter(Boolean);
    if (!parts.length || parts[0] === 'obras') return { vista: 'obras', obraId: '', tab: 'progreso' };
    if (parts[0] === 'campo') return { vista: 'campo', obraId: '', tab: 'progreso' };
    if (parts[0] === 'semanal') return { vista: 'semanal', obraId: '', tab: 'progreso' };
    if (parts[0] === 'obra' && parts[1]) {
      return { vista: 'obra', obraId: decodeURIComponent(parts[1]), tab: parts[2] || 'progreso' };
    }
    return { vista: 'obras', obraId: '', tab: 'progreso' };
  }

  var App = {
    data: function () {
      var h = parseHash();
      return {
        dark: localStorage.getItem('catdic_tema') === 'dark',
        sidebarColapsada: false,
        vista: h.vista,
        obraId: h.obraId,
        obraTab: h.tab,
        visitasSub: 'lista',
        informesSub: 'emitidos',
        filtroObras: 'todas',

        // Sesión y datos globales reales de FastAPI
        usuario: null,
        cargando: true,
        errorGlobal: '',
        tablero: { stats: {}, proyectos: [], visitas: [], ordenes: [], planos_vigentes: {} },
        dudas: [],
        semanal: null,
        semanalDesde: '',
        semanalHasta: '',
        semanalNotas: '',

        // Estado persistido por obra (GET /api/suite/proyectos/{id}/estado)
        estadosObra: {},
        planosObra: [],
        informesObra: [],
        generandoInforme: '', // '' | 'stp' | 'levantamiento' | 'ingesta'
        informeSelStp: '',
        informeSelLev: '',
        informePreview: null, // { nombre, url, formato }
        elementosDiseno: [],
        elementosCount: null,
        dudaSelId: null,
        dudaFiltro: '',
        dudaVistaDoc: 'auto', // 'auto' | 'pdf' | 'plano'
        dudaContextoVisita: null,
        dudaArchivoIdx: 0,
        dudaRefs: null,
        dudaPlanoIndice: null,
        dudaPlanoPagina: 1,
        respuestaDuda: '',
        respuestaFechaIso: '',
        respuestaStpSel: '',
        enviandoDuda: false,

        // Gemini IA + Carga manual / Prompt JSON de Diseño
        iaEstado: { configurada: false, modelo: 'gemini-3.5-flash-lite', modelos_disponibles: ['gemini-3.5-flash-lite', 'gemini-3.5-flash', 'gemini-3-flash-preview', 'gemini-3.1-pro-preview'] },
        iaClaveInput: '',
        iaEditandoClave: false,
        iaHojas: [],
        iaPaginasSel: [],
        iaModeloSel: 'gemini-3.5-flash-lite',
        iaElementos: [],
        iaProcesando: false,
        disenoModo: 'prompt', // 'prompt' | 'manual'
        disenoPromptTipo: 'TODO',
        disenoJsonInput: '',
        disenoExcelInput: '',
        disenoFiltro: '',
        disenoGuardando: false,
        disenoManualForm: {
          id_elemento: '',
          tipo_elemento: 'COLUMNA',
          nivel_rango: '',
          ejes: '',
          b_m: '',
          h_m: '',
          fc: '',
          acero_longitudinal: '',
          estribos: ''
        },

        // Visitas en la nube desde CATDIC-CAMPO v3 (Supabase)
        campoPaquetes: [],
        campoPaqSel: null,
        campoPaqDetalle: null,
        campoCargando: false,

        // Visor GPR externo completo (app_proceq_visor.py) y Editor GPR Nube (Supabase)
        visorExterno: { disponible: false, url: 'http://127.0.0.1:8765', version: '' },
        gprVistaModo: 'nube', // 'nube' | 'completo' | 'rapido'
        visorEscaneoSel: '',
        visorVisitaSel: '',
        visorObraCargadaId: '',
        formGprCarpeta: '',
        gprModal: null, // Radargrama GPR desde Supabase Storage (gpr-escaneos)
        gprNubeEscaneos: [],
        gprNubeVisitas: [],
        gprNubeVisitaFiltro: '',
        gprNubeFiltro: '',
        gprNubeCargando: false,
        gprNubeSel: null,
        gprNubeSubModo: 'editar', // 'editar' | 'editado' | 'original'
        gprNubeFicha: null,
        gprNubeMatriz: null,
        gprNubeUsarMatriz: false,
        gprNubeImgOrig: null,
        gprNubeGeo: null,
        gprNubeBarras: [],
        gprNubeBarraSelId: null,
        gprNubeOpts: { er: 7.2, gainDb: 0, tgc: 1.8, noiseFilter: true, paleta: 'proceq', brillo: 100, contraste: 100 },
        gprNubeGuardando: false,
        gprNubeCacheBuster: 0,

        // Modal Bitácora CATDIC-CAMPO (.catdic-visita.json) con previsualización
        modalBitacora: false,
        bitacoraFile: null,
        bitacoraPreview: null,
        bitacoraError: '',
        subiendoBitacora: false,

        // Panel lateral derecho contextual
        panelDer: { abierto: true, tipo: 'pulso', payload: null },

        // Trabajo en vivo (procesar/regenerar visita)
        trabajoActivo: null,
        trabajoEventos: [],
        _timerTrabajo: null,

        // Visor GPR (Proceq)
        gprCatalogo: { disponible: false, proyectos: [], mensaje: '' },
        gprScanActual: null,
        gprGeo: null,
        gprOpts: { er: 7.2, gainDb: 6, tgc: 1.8, noiseFilter: true, paleta: 'proceq' },
        gprMarcas: [],
        gprMarcaSelId: null,
        gprElementoNota: '',

        // Modales y formularios
        cmdAbierto: false,
        cmdFiltro: '',
        modalNuevaObra: false,
        formObra: { nombre: '', tipo_servicio: 'Supervisión STP-MIVED', cliente: '', supervisor: '', no_licencia: '' },
        modalEliminarObra: false,
        confirmarEliminarTexto: '',
        eliminandoObra: false,
        subiendoPlanos: false,
        modalEscl: false,
        formEscl: { elemento: '', nivel: '', fcEquipo: '', fcDiseno: '280', lecturas: '' },
        modalSubirVisita: false,
        formVisita: { numero: '', nivel: '', elementos: '', fecha: '', clase: 'Parcial' },
        modalCorr: false,
        formCorr: { informe: '', que: '', donde: '', pedidoPor: '' },
        formFicha: {},
        formDropboxRuta: '',
        planosForm: { etiqueta_revision: '', fecha_plano: '', notas: '', certifico: true },

        // Inputs rápidos pisos / edificios
        nuevoPisoNombre: '',
        nuevoEdifCodigo: '',
        nuevoEdifNombre: '',

        toastMsg: '',
        _toastTimer: null
      };
    },

    computed: {
      nombreUsuario: function () {
        var u = this.usuario && typeof this.usuario.usuario === 'object' ? this.usuario.usuario : this.usuario;
        if (!u) return '';
        if (typeof u === 'string') return u;
        return u.nombre_visible || u.nombre || u.usuario || '';
      },
      proyectos: function () {
        return (this.tablero.proyectos || []).slice().sort(function (a, b) {
          return String(a.nombre || '').localeCompare(String(b.nombre || ''), 'es');
        });
      },
      proyectosFiltrados: function () {
        var self = this;
        if (this.filtroObras === 'todas') return this.proyectos;
        return this.proyectos.filter(function (p) { return self.tipoDeObra(p) === self.filtroObras; });
      },
      obraActual: function () {
        var id = this.obraId;
        return this.proyectos.find(function (p) { return p.id === id; }) || null;
      },
      estadoActual: function () {
        if (!this.obraActual) return null;
        return this.estadosObra[this.obraActual.id] || null;
      },
      visitasObra: function () {
        if (!this.obraActual) return [];
        var id = this.obraActual.id;
        return (this.tablero.visitas || [])
          .filter(function (v) { return v.proyecto_id === id; })
          .slice()
          .sort(function (a, b) { return String(b.fecha_visita || '').localeCompare(String(a.fecha_visita || '')); });
      },
      dudasObra: function () {
        if (!this.obraActual) return [];
        var id = this.obraActual.id;
        return (this.dudas || []).filter(function (d) { return d.proyecto_id === id; });
      },
      dudasObraFiltradas: function () {
        var q = (this.dudaFiltro || '').trim().toLowerCase();
        if (!q) return this.dudasObra;
        return this.dudasObra.filter(function (d) {
          var txt = [d.pregunta, d.descripcion_pregunta, d.campo_afectado, d.visita_carpeta, d.id_elemento].join(' ').toLowerCase();
          return txt.indexOf(q) >= 0;
        });
      },
      dudaSeleccionada: function () {
        if (!this.dudasObraFiltradas.length) return null;
        var sid = this.dudaSelId;
        return this.dudasObraFiltradas.find(function (d) { return d.id === sid; }) || this.dudasObraFiltradas[0];
      },
      esLevantamiento: function () {
        return this.obraActual ? this.tipoDeObra(this.obraActual) === 'levantamiento' : false;
      },
      pestanasObra: function () {
        if (!this.obraActual) return [];
        var st = this.estadoActual;
        var pct = this.progresoDeObra(this.obraActual);
        var nVis = this.visitasObra.length + (this.campoPaquetes ? this.campoPaquetes.length : 0);
        var nDud = this.dudasObra.length;
        var nInf = this.informesObra.length;
        var visMeta = nVis + (nDud ? ' · ' + nDud + ' duda' : '');
        if (this.esLevantamiento) {
          var nPts = st && st.esclerometria ? (st.esclerometria.puntos || []).length : 0;
          var nGpr = st ? (st.gpr_confirmados || []).length : 0;
          var nNube = this.gprNubeEscaneos ? this.gprNubeEscaneos.length : 0;
          return [
            ['progreso', 'Progreso', pct + '%'],
            ['gpr', 'Visor GPR', nNube ? (nNube + ' esc.') : (nGpr ? (nGpr + ' conf.') : 'Proceq')],
            ['visitas', 'Visitas y Campo', visMeta],
            ['escl', 'Esclerometría', nPts + ' pts'],
            ['informes', 'Informes', String(nInf)],
            ['config', 'Configuración', 'Planos y GPR']
          ];
        }
        var cierreEst = st && st.cierre ? st.cierre.estado : 'Abierto';
        return [
          ['progreso', 'Progreso', pct + '%'],
          ['visitas', 'Visitas', visMeta],
          ['informes', 'Informes', String(nInf)],
          ['cierre', 'Cierre STP', cierreEst],
          ['config', 'Configuración', 'Planos y ficha']
        ];
      },
      esclResumen: function () {
        var st = this.estadoActual;
        if (!st || !st.esclerometria) return { puntos: [], validos: 0, anulados: 0, media: null, menor: null, desv: null, parrafo: '' };
        return C.esclerometria.resumirPuntos(st.esclerometria.puntos || [], st.esclerometria);
      },
      gprMetricas: function () {
        return C.visorGpr.calcularMetricasMarcas(this.gprMarcas, this.gprOpts.er);
      },
      gprMarcaSel: function () {
        var sid = this.gprMarcaSelId;
        return this.gprMarcas.find(function (m) { return m.id === sid; }) || null;
      },
      gprNubeFiltrados: function () {
        var vis = this.gprNubeVisitaFiltro || '';
        var q = (this.gprNubeFiltro || '').trim().toLowerCase();
        return (this.gprNubeEscaneos || []).filter(function (sc) {
          if (vis && sc.visita_nombre !== vis) return false;
          if (!q) return true;
          var el = sc.elemento || {};
          var txt = [sc.scanner_num, sc.visita_nombre, el.codigo, el.tipo, el.nivel, el.ejes_texto].join(' ').toLowerCase();
          return txt.indexOf(q) >= 0;
        });
      },
      gprNubeCalculo: function () {
        var f = this.gprNubeFicha || {};
        var longM = Number(f.length_m);
        if ((!isFinite(longM) || longM <= 0) && this.gprNubeGeo && this.gprNubeGeo.xSpan) {
          longM = this.gprNubeGeo.xSpan;
        }
        return C.visorGpr.calcularBarrasOrdenadas(this.gprNubeBarras, longM);
      },
      visorObraUrl: function () {
        var st = this.estadoActual || {}, o = this.obraActual || {};
        var obra = String(st.gpr_carpeta || o.nombre || '').trim();
        return obra ? this.visorExterno.url + '/?obra=' + encodeURIComponent(obra) : this.visorExterno.url;
      },
      visorIframeUrl: function () {
        var base = this.visorObraUrl;
        if (this.visorEscaneoSel && base.indexOf('?obra=') >= 0) {
          var url = base + '&escaneo=' + encodeURIComponent(this.visorEscaneoSel);
          if (this.visorVisitaSel) {
            url += '&visita=' + encodeURIComponent(this.visorVisitaSel);
          }
          return url;
        }
        return base;
      },
      cierreAutos: function () {
        if (!this.obraActual) return [];
        var vis = this.visitasObra;
        var proc = vis.filter(function (v) { return v.estado === 'Procesada'; }).length;
        var dud = this.dudasObra.length;
        var lic = !!(this.obraActual.no_licencia && String(this.obraActual.no_licencia).trim());
        return [
          { texto: 'Visitas procesadas / total', estado: vis.length && proc === vis.length ? 'Listo' : 'Pendiente', detalle: proc + ' / ' + vis.length },
          { texto: 'Dudas abiertas (debe ser 0)', estado: dud === 0 ? 'Listo' : 'Pendiente', detalle: String(dud) },
          { texto: 'Licencia de construcción registrada', estado: lic ? 'Listo' : 'Pendiente', detalle: lic ? this.obraActual.no_licencia : 'Sin registrar' },
          { texto: 'Informes emitidos', estado: this.informesObra.length ? 'Listo' : 'Pendiente', detalle: String(this.informesObra.length) }
        ];
      },
      comandosFiltrados: function () {
        var self = this;
        var q = (this.cmdFiltro || '').trim().toLowerCase();
        var lista = [
          { k: 'Inicio', t: 'Presentación de las Obras', fn: function () { self.irGlobal('obras'); } },
          { k: 'Campo', t: 'Cola de visitas y entradas CATDIC Campo v3', fn: function () { self.irGlobal('campo'); } },
          { k: 'Semanal', t: 'Abrir Reporte Semanal (fechas reales BD)', fn: function () { self.irGlobal('semanal'); } },
          { k: 'Dropbox', t: 'Sincronizar carpetas de Dropbox ahora', fn: function () { self.sincronizarDropbox(); } },
          { k: 'Cola', t: 'Procesar cola de visitas pendientes', fn: function () { self.procesarCola(); } },
          { k: 'Obra', t: 'Crear nueva obra', fn: function () { self.modalNuevaObra = true; } },
          { k: 'Tema', t: self.dark ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro técnico', fn: function () { self.toggleDark(); } }
        ];
        this.proyectos.forEach(function (p) {
          lista.push({ k: 'Obra', t: 'Abrir ' + p.nombre, fn: function () { self.abrirObra(p.id, 'progreso'); } });
          if (self.tipoDeObra(p) === 'levantamiento') {
            lista.push({ k: 'Visor GPR', t: 'Visor GPR Proceq · ' + p.nombre, fn: function () { self.abrirObra(p.id, 'gpr'); } });
          }
        });
        return lista.filter(function (c) { return !q || (c.k + ' ' + c.t).toLowerCase().indexOf(q) >= 0; });
      }
    },

    created: function () {
      var self = this;
      document.documentElement.classList.toggle('dark', this.dark);
      window.addEventListener('hashchange', function () { self.aplicarHash(); });
      window.addEventListener('keydown', function (e) {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
          e.preventDefault();
          self.abrirCmd();
        } else if (e.key === 'Escape') {
          self.cmdAbierto = false;
          self.modalNuevaObra = false;
          self.modalEliminarObra = false;
          self.modalEscl = false;
          self.modalSubirVisita = false;
          self.modalCorr = false;
          self.gprModal = null;
        }
      });
      this.iniciar();
    },

    methods: {
      fmtFecha: fmtFecha,
      pillClase: pillClase,
      fmtNum: function (v, dec) {
        if (v == null || v === '' || !isFinite(Number(v))) return '—';
        return Number(v).toFixed(dec == null ? 2 : dec);
      },

      toast: function (msg) {
        var self = this;
        this.toastMsg = msg;
        clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(function () { self.toastMsg = ''; }, 3400);
      },

      toggleDark: function () {
        this.dark = !this.dark;
        localStorage.setItem('catdic_tema', this.dark ? 'dark' : 'light');
        document.documentElement.classList.toggle('dark', this.dark);
      },

      abrirCmd: function () {
        this.cmdFiltro = '';
        this.cmdAbierto = true;
        this.$nextTick(function () {
          var el = document.getElementById('cmdInputV2');
          if (el) el.focus();
        });
      },

      iniciar: function () {
        var self = this;
        this.cargando = true;
        this.errorGlobal = '';
        Promise.all([
          C.api.get('/api/sesion').catch(function () { return null; }),
          C.api.get('/api/dashboard'),
          C.api.get('/api/dudas', { consulta: { resuelta: 'false' } }).catch(function () { return []; })
        ]).then(function (res) {
          self.usuario = res[0];
          self.tablero = res[1] || { stats: {}, proyectos: [], visitas: [], ordenes: [], planos_vigentes: {} };
          self.dudas = Array.isArray(res[2]) ? res[2] : [];
          self.cargando = false;
          // Pre-cargar estados ligeros de cada obra visible
          self.proyectos.forEach(function (p) { self.cargarEstadoObra(p.id, false); });
          if (self.vista === 'obra' && self.obraId) self.cargarDetalleObra(self.obraId);
          if (self.vista === 'semanal') self.cargarSemanal();
        }, function (err) {
          self.cargando = false;
          self.errorGlobal = err.mensaje || 'No se pudo cargar CATDIC Suite.';
        });
      },

      recargarTodo: function () {
        var self = this;
        return Promise.all([
          C.api.get('/api/dashboard'),
          C.api.get('/api/dudas', { consulta: { resuelta: 'false' } }).catch(function () { return []; })
        ]).then(function (res) {
          self.tablero = res[0] || self.tablero;
          self.dudas = Array.isArray(res[1]) ? res[1] : [];
          if (self.obraActual) self.cargarDetalleObra(self.obraActual.id);
        });
      },

      cerrarSesion: function () {
        C.api.del('/api/sesion').finally(function () { location.href = '/entrar.html'; });
      },

      aplicarHash: function () {
        var h = parseHash();
        this.vista = h.vista;
        this.obraId = h.obraId;
        this.obraTab = h.tab;
        if (h.vista === 'obra' && h.obraId) this.cargarDetalleObra(h.obraId);
        if (h.vista === 'semanal') this.cargarSemanal();
      },

      irGlobal: function (v) {
        this.vista = v;
        this.panelDer = { abierto: true, tipo: 'pulso', payload: null };
        location.hash = '#/' + v;
        if (v === 'semanal') this.cargarSemanal();
      },

      abrirObra: function (id, tab) {
        tab = tab || 'progreso';
        this.obraId = id;
        this.vista = 'obra';
        this.obraTab = tab;
        this.visitasSub = 'lista';
        this.informesSub = 'emitidos';
        this.panelDer = { abierto: true, tipo: 'pulso', payload: null };
        location.hash = '#/obra/' + encodeURIComponent(id) + '/' + tab;
        this.cargarDetalleObra(id);
        if (tab === 'gpr') this.cargarCatalogoGpr();
      },

      cambiarTabObra: function (tab) {
        this.obraTab = tab;
        if (this.obraActual) {
          location.hash = '#/obra/' + encodeURIComponent(this.obraActual.id) + '/' + tab;
        }
        if (tab === 'gpr') {
          this.cargarCatalogoGpr();
          if (this.obraActual && !this.gprNubeEscaneos.length) {
            this.cargarGprNube(this.obraActual.id);
          }
          this.$nextTick(function () {
            this.dibujarGpr();
            this.dibujarEditorGprNube();
          }.bind(this));
        }
      },

      tipoDeObra: function (p) {
        var st = this.estadosObra[p.id];
        if (st && st.tipo_obra) return st.tipo_obra;
        var txt = ((p.tipo_servicio || '') + ' ' + (p.nombre || '')).toLowerCase();
        return (txt.indexOf('levantamiento') >= 0 || txt.indexOf('hv-') >= 0 || txt.indexOf('gpr') >= 0) ? 'levantamiento' : 'supervision';
      },

      metricaDeObra: function (p) {
        var st = this.estadosObra[p.id];
        return (st && st.metrica_tipo) || 'torre';
      },

      progresoDeObra: function (p) {
        var st = this.estadosObra[p.id];
        if (st) {
          if (st.metrica_tipo === 'edificios' && st.edificios && st.edificios.length) {
            var sE = st.edificios.reduce(function (a, b) { return a + (Number(b.avance) || 0); }, 0);
            return Math.round(sE / st.edificios.length);
          }
          if (st.metrica_tipo === 'torre' && st.pisos && st.pisos.length) {
            var sP = st.pisos.reduce(function (a, b) { return a + (Number(b.pct) || 0); }, 0);
            return Math.round(sP / st.pisos.length);
          }
        }
        return Number(p.avance_obra) || 0;
      },

      visitasDeProyecto: function (pid) {
        return (this.tablero.visitas || []).filter(function (v) { return v.proyecto_id === pid; }).length;
      },

      dudasDeProyecto: function (pid) {
        return (this.dudas || []).filter(function (d) { return d.proyecto_id === pid; }).length;
      },

      cargarEstadoObra: function (pid, forzar) {
        var self = this;
        if (!forzar && this.estadosObra[pid]) {
          if (this.obraActual && this.obraActual.id === pid) {
            this.formGprCarpeta = String((this.estadosObra[pid] && this.estadosObra[pid].gpr_carpeta) || '');
          }
          return Promise.resolve(this.estadosObra[pid]);
        }
        return C.api.get('/api/suite/proyectos/' + encodeURIComponent(pid) + '/estado').then(function (r) {
          self.estadosObra[pid] = r.estado;
          if (self.obraActual && self.obraActual.id === pid) {
            self.formGprCarpeta = String((r.estado && r.estado.gpr_carpeta) || '');
          }
          return r.estado;
        }).catch(function () { return null; });
      },

      guardarEstadoObra: function (parcial, mensaje) {
        var self = this;
        if (!this.obraActual) return Promise.resolve();
        var pid = this.obraActual.id;
        return C.api.put('/api/suite/proyectos/' + encodeURIComponent(pid) + '/estado', parcial).then(function (r) {
          self.estadosObra[pid] = r.estado;
          if (mensaje) self.toast(mensaje);
        }, function (err) {
          self.toast('Error al guardar: ' + err.mensaje);
        });
      },

      cargarDetalleObra: function (pid) {
        var self = this;
        if (this.visorObraCargadaId !== pid) {
          this.visorEscaneoSel = '';
          this.visorVisitaSel = '';
          this.gprModal = null;
          this.gprNubeEscaneos = [];
          this.gprNubeVisitas = [];
          this.gprNubeVisitaFiltro = '';
          this.gprNubeFiltro = '';
          this.gprNubeSel = null;
          this.gprNubeFicha = null;
          this.gprNubeMatriz = null;
          this.gprNubeBarras = [];
          this.informePreview = null;
          this.informeSelStp = '';
          this.informeSelLev = '';
          this.visorObraCargadaId = pid;
        }
        this.verificarVisorExterno();
        this.cargarGprNube(pid);
        this.cargarEstadoObra(pid, true);
        var p = this.proyectos.find(function (x) { return x.id === pid; });
        if (p) {
          this.formFicha = {
            cliente: p.cliente || '',
            supervisor: p.supervisor || '',
            residente_obra: p.residente_obra || '',
            no_licencia: p.no_licencia || '',
            no_solicitud: p.no_solicitud || '',
            direccion_obra: p.direccion_obra || '',
            provincia: p.provincia || '',
            sector: p.sector || '',
            inicio_obra: p.inicio_obra || '',
            avance_obra: p.avance_obra || 0,
            observaciones: p.observaciones || '',
            version: p.version
          };
          this.formDropboxRuta = p.carpeta_dropbox || '';
        }
        C.api.get('/api/proyectos/' + encodeURIComponent(pid) + '/planos').then(function (r) {
          self.planosObra = (r && r.planos) || [];
        }).catch(function () { self.planosObra = []; });
        C.api.get('/api/proyectos/' + encodeURIComponent(pid) + '/informes').then(function (r) {
          self.informesObra = (r && r.informes) || [];
        }).catch(function () { self.informesObra = []; });
        C.api.get('/api/proyectos/' + encodeURIComponent(pid) + '/elementos').then(function (r) {
          var lista = Array.isArray(r) ? r : (r && Array.isArray(r.elementos) ? r.elementos : []);
          self.elementosDiseno = lista;
          self.elementosCount = lista.length;
        }).catch(function () { self.elementosDiseno = []; self.elementosCount = null; });
        C.api.get('/api/proyectos/' + encodeURIComponent(pid) + '/visor/indice').then(function (idx) {
          self.dudaPlanoIndice = idx || null;
        }).catch(function () { self.dudaPlanoIndice = null; });
        this.cargarCampoNube(pid);
        var ds = this.dudas.filter(function (d) { return d.proyecto_id === pid; });
        this.dudaSelId = ds.length ? ds[0].id : null;
        if (ds.length) this.cargarContextoDuda(ds[0]);
      },

      /* -------- Progreso: Pisos & Edificios -------- */
      agregarPiso: function () {
        var st = this.estadoActual;
        var nom = (this.nuevoPisoNombre || '').trim();
        if (!st || !nom) return;
        var pisos = (st.pisos || []).slice();
        pisos.unshift({ nivel: nom, pct: 0, fund: '—', vert: 'Pend.', losa: 'Pend.', esc: 'Pend.', visual: 'Pend.', dim: 'Pend.', gpr: 'Pend.', escl: 'Pend.', nota: '' });
        this.nuevoPisoNombre = '';
        this.guardarEstadoObra({ pisos: pisos }, 'Nivel ' + nom + ' agregado');
      },

      agregarPlantillaTorre: function () {
        var niveles = ['Techo', 'Nivel 4', 'Nivel 3', 'Nivel 2', 'Nivel 1', 'S-1'];
        var pisos = niveles.map(function (n) {
          return { nivel: n, pct: 0, fund: n === 'S-1' ? 'Pend.' : '—', vert: 'Pend.', losa: 'Pend.', esc: 'Pend.', visual: 'Pend.', dim: 'Pend.', gpr: 'Pend.', escl: 'Pend.', nota: '' };
        });
        this.guardarEstadoObra({ metrica_tipo: 'torre', pisos: pisos }, 'Niveles base creados — edita cada avance según tus visitas reales');
      },

      actualizarPiso: function (pisoEdit) {
        var st = this.estadoActual;
        if (!st) return;
        var pisos = (st.pisos || []).map(function (p) { return p.nivel === pisoEdit.nivel ? Object.assign({}, pisoEdit) : p; });
        this.guardarEstadoObra({ pisos: pisos }, 'Nivel ' + pisoEdit.nivel + ' guardado');
      },

      eliminarPiso: function (nivel) {
        var st = this.estadoActual;
        if (!st) return;
        var pisos = (st.pisos || []).filter(function (p) { return p.nivel !== nivel; });
        this.panelDer = { abierto: true, tipo: 'pulso', payload: null };
        this.guardarEstadoObra({ pisos: pisos }, 'Nivel ' + nivel + ' eliminado');
      },

      agregarEdificio: function () {
        var st = this.estadoActual;
        var cod = (this.nuevoEdifCodigo || '').trim();
        if (!st || !cod) return;
        var eds = (st.edificios || []).slice();
        eds.push({ codigo: cod, nombre: (this.nuevoEdifNombre || '').trim() || cod, avance: 0, pisosListos: '0 niveles', estado: 'En curso', nota: '' });
        this.nuevoEdifCodigo = '';
        this.nuevoEdifNombre = '';
        this.guardarEstadoObra({ edificios: eds }, 'Edificio ' + cod + ' agregado');
      },

      actualizarEdificio: function (edEdit) {
        var st = this.estadoActual;
        if (!st) return;
        var eds = (st.edificios || []).map(function (e) { return e.codigo === edEdit.codigo ? Object.assign({}, edEdit) : e; });
        this.guardarEstadoObra({ edificios: eds }, edEdit.codigo + ' actualizado');
      },

      ciclarAlcanceLev: function (clave) {
        var st = this.estadoActual;
        if (!st) return;
        var ord = ['Pendiente', 'En proceso', 'Listo', 'No aplica'];
        var alc = Object.assign({}, st.alcance_lev || {});
        var cur = alc[clave] || 'Pendiente';
        alc[clave] = ord[(ord.indexOf(cur) + 1) % ord.length];
        this.guardarEstadoObra({ alcance_lev: alc });
      },

      alternarInsumoLev: function (clave) {
        var st = this.estadoActual;
        if (!st) return;
        var ins = (st.insumos_lev || []).map(function (i) {
          return i.clave === clave ? Object.assign({}, i, { ok: !i.ok }) : i;
        });
        this.guardarEstadoObra({ insumos_lev: ins });
      },

      /* -------- Visitas, Bitácoras CATDIC Campo v3 y Trabajos -------- */
      abrirModalBitacora: function () {
        this.bitacoraFile = null;
        this.bitacoraPreview = null;
        this.bitacoraError = '';
        this.modalBitacora = true;
      },

      seleccionarArchivoBitacora: function (ev) {
        var self = this;
        var file = ev.target.files && ev.target.files[0];
        ev.target.value = '';
        if (!file) return;
        this.bitacoraError = '';
        this.bitacoraFile = file;
        var reader = new FileReader();
        reader.onload = function () {
          try {
            var j = JSON.parse(String(reader.result || ''));
            if (!j || typeof j !== 'object' || [1, 2, 3].indexOf(j.version) < 0) {
              self.bitacoraError = 'El archivo no parece una bitácora de CATDIC Campo (version 1, 2 o 3).';
              self.bitacoraPreview = null;
              return;
            }
            var v = j.visita || {};
            var els = Array.isArray(j.elementos) ? j.elementos : [];
            self.bitacoraPreview = {
              archivo: file.name,
              pesoKb: (file.size / 1024).toFixed(1),
              version: j.version,
              modo: v.modo || 'supervision',
              obra: j.obra || (j.proyecto && j.proyecto.nombre) || '—',
              proyectoSuiteId: j.proyecto_suite_id || '',
              fecha: v.fecha || '—',
              nivel: v.nivel || '—',
              clase: v.clase || '—',
              supervisores: v.supervisores || '—',
              ingCampo: v.ing_campo || '—',
              observaciones: v.observaciones_bitacora || '',
              elementos: els.map(function (el, idx) {
                var f0 = Array.isArray(el.fotos) && el.fotos[0] ? el.fotos[0] : null;
                return {
                  idx: idx + 1,
                  tipo: el.tipo || '—',
                  id: el.id || '—',
                  nivel: el.nivel || v.nivel || '—',
                  ejes: el.ejes_texto || (el.ejes ? [el.ejes.letra_1, el.ejes.num_1].filter(Boolean).join('-') : '—'),
                  estado: el.estado || '—',
                  fotosCount: Array.isArray(el.fotos) ? el.fotos.length : 0,
                  thumb: f0 && f0.base64 ? ('data:' + (f0.mime || 'image/jpeg') + ';base64,' + f0.base64) : ''
                };
              })
            };
          } catch (e) {
            self.bitacoraError = 'No se pudo leer el JSON de la bitácora: ' + e.message;
            self.bitacoraPreview = null;
          }
        };
        reader.readAsText(file);
      },

      importarBitacoraConfirmada: function () {
        var self = this;
        if (!this.bitacoraFile || !this.obraActual) return;
        this.subiendoBitacora = true;
        var fd = new FormData();
        fd.append('archivo', this.bitacoraFile);
        C.api.enviarFormulario('/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) + '/paquete-campo', fd).then(function (r) {
          self.subiendoBitacora = false;
          self.modalBitacora = false;
          var res = r.resultado || {};
          self.toast('Bitácora ' + r.archivo + ' importada (' + (res.estado_bandeja || res.estado || res.modo || 'ok') + ')');
          self.recargarTodo();
        }, function (err) {
          self.subiendoBitacora = false;
          self.bitacoraError = err.mensaje || 'Error al importar bitácora.';
        });
      },

      descargarBitacoraEjemplo: function () {
        if (!this.obraActual) return;
        var cvs = document.createElement('canvas');
        cvs.width = 320; cvs.height = 200;
        var ctx = cvs.getContext('2d');
        ctx.fillStyle = '#253129'; ctx.fillRect(0, 0, 320, 200);
        ctx.fillStyle = '#f2b705'; ctx.fillRect(0, 0, 320, 28);
        ctx.fillStyle = '#171917'; ctx.font = 'bold 14px sans-serif'; ctx.fillText('CATDIC CAMPO v3 · FOTO DE PRUEBA', 12, 19);
        ctx.fillStyle = '#eef0ee'; ctx.font = '13px monospace';
        ctx.fillText('Obra: ' + this.obraActual.nombre, 14, 72);
        ctx.fillText('Elemento: Columna C2 · Eje A-1 · Nivel S-2', 14, 102);
        ctx.fillText('Seccion: 0.40 x 0.40 m · Estribos @10/15', 14, 132);
        var b64 = cvs.toDataURL('image/jpeg', 0.85).split(',')[1];
        var hoy = new Date().toISOString().slice(0, 10);
        var paq = {
          formato: 'catdic-paquete-visita',
          version: 3,
          generado_por: 'CATDIC Campo (ejemplo v3)',
          generado_en: new Date().toISOString(),
          obra: this.obraActual.nombre,
          proyecto_suite_id: this.obraActual.id,
          visita: {
            id_cliente: 'ejemplo-' + Date.now(),
            modo: 'supervision',
            nombre: 'Supervision Verticales S-2 (Prueba Campo v3)',
            fecha: hoy,
            clase: 'Parcial',
            nivel: 'S-2',
            supervisores: this.nombreUsuario || 'Ing. Steven Tapia',
            ing_campo: 'Residente de obra',
            fecha_vaciado: '',
            autorizacion: 'Aprobado con observaciones',
            observaciones_bitacora: 'Bitácora de prueba v3 exportada para validar el flujo completo Campo -> Suite -> STP-MIVED.'
          },
          elementos: [
            {
              orden: 1,
              id_elemento_cliente: 'itm_1',
              tipo: 'COLUMNA',
              id: 'C2',
              nivel: 'S-2',
              ejes: { caso: 'cruce_puntual', letra_1: 'A', letra_2: '', num_1: '1', num_2: '' },
              ejes_texto: 'EJE A-1',
              estado: 'Conforme',
              descripcion: 'Acero longitudinal y estribos verificados en sitio.',
              obra: { fila_stp: 'col', textos: { k: '8' }, medidas_acero: { c: 0.40, d: 0.40 } },
              dimensiones: { cara_frontal: 0.40, cara_lateral: 0.40 },
              hallazgos_visuales: [],
              fotos: [{ id_foto: 'ph_1', numero: 1, archivo: 'foto_001.jpg', tomada_en: new Date().toISOString(), hora: '10:15 a. m.', mime: 'image/jpeg', base64: b64 }]
            }
          ]
        };
        var blob = new Blob([JSON.stringify(paq, null, 2)], { type: 'application/json' });
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = this.obraActual.id + '_bitacora_prueba.catdic-visita.json';
        a.click();
        this.toast('Bitácora de ejemplo descargada — ahora ábrela aquí arriba para ver la vista previa');
      },

      enviarFormularioVisita: function () {
        var self = this;
        if (!this.obraActual) return;
        var pdfEl = document.getElementById('vPdfInput');
        var fotosEl = document.getElementById('vFotosInput');
        var fd = new FormData();
        if (pdfEl && pdfEl.files[0]) fd.append('pdf', pdfEl.files[0]);
        if (fotosEl && fotosEl.files.length) {
          for (var i = 0; i < fotosEl.files.length; i++) fd.append('fotos', fotosEl.files[i]);
        }
        fd.append('numero', this.formVisita.numero);
        fd.append('nivel', this.formVisita.nivel);
        fd.append('elementos', this.formVisita.elementos);
        fd.append('fecha', this.formVisita.fecha);
        fd.append('clase', this.formVisita.clase);
        C.api.enviarFormulario('/api/proyectos/' + encodeURIComponent(this.obraActual.id) + '/visitas', fd).then(function () {
          self.modalSubirVisita = false;
          self.toast('Visita registrada correctamente');
          self.recargarTodo();
        }, function (err) {
          self.toast('Error al subir visita: ' + err.mensaje);
        });
      },

      procesarVisita: function (visitaId) {
        var self = this;
        C.api.post('/api/visitas/' + encodeURIComponent(visitaId) + '/procesar', {}).then(function (r) {
          self.toast('Procesamiento iniciado');
          if (r && r.trabajo) self.seguirTrabajo(r.trabajo);
        }, function (err) { self.toast(err.mensaje); });
      },

      regenerarVisita: function (visitaId) {
        var self = this;
        C.api.post('/api/visitas/' + encodeURIComponent(visitaId) + '/regenerar', {}).then(function (r) {
          self.toast('Regenerando STP-MIVED (nueva versión sin sobrescribir)');
          if (r && r.trabajo) self.seguirTrabajo(r.trabajo);
        }, function (err) { self.toast(err.mensaje); });
      },

      procesarCola: function () {
        var self = this;
        var q = this.obraActual ? { proyecto_id: this.obraActual.id } : null;
        C.api.post('/api/visitas/procesar-cola', {}, { consulta: q }).then(function (r) {
          self.toast(r.mensaje || 'Cola procesada');
          if (r && r.trabajo) self.seguirTrabajo(r.trabajo);
        }, function (err) { self.toast(err.mensaje); });
      },

      seguirTrabajo: function (trabajo) {
        var self = this;
        clearInterval(this._timerTrabajo);
        this.trabajoActivo = trabajo;
        this.trabajoEventos = [];
        this.panelDer = { abierto: true, tipo: 'pulso', payload: null };
        var id = trabajo.id;
        this._timerTrabajo = setInterval(function () {
          Promise.all([
            C.api.get('/api/trabajos/' + encodeURIComponent(id)),
            C.api.get('/api/trabajos/' + encodeURIComponent(id) + '/eventos')
          ]).then(function (res) {
            self.trabajoActivo = res[0];
            self.trabajoEventos = Array.isArray(res[1]) ? res[1] : [];
            var est = String(res[0].estado || '').toLowerCase();
            if (est !== 'en_curso' && est !== 'pendiente' && est !== 'ejecutando') {
              clearInterval(self._timerTrabajo);
              self.recargarTodo();
              self.toast('Trabajo terminado: ' + res[0].estado);
            }
          }).catch(function () { clearInterval(self._timerTrabajo); });
        }, 1500);
      },

      /* -------- Dudas con Visor de Documento Real y Tabla Editable -------- */
      seleccionarDuda: function (d) {
        this.dudaSelId = d.id;
        this.respuestaDuda = '';
        this.respuestaFechaIso = '';
        this.respuestaStpSel = '';
        this.dudaArchivoIdx = 0;
        this.dudaVistaDoc = 'auto';
        this.cargarContextoDuda(d);
      },

      cargarContextoDuda: function (d) {
        var self = this;
        if (!d) return;
        this.dudaContextoVisita = null;
        this.dudaRefs = null;
        if (d.visita_id) {
          C.api.get('/api/suite/visitas/' + encodeURIComponent(d.visita_id) + '/contexto').then(function (ctx) {
            self.dudaContextoVisita = ctx;
            var pdfIdx = (ctx.archivos || []).findIndex(function (a) { return a.es_pdf && a.existe; });
            self.dudaArchivoIdx = pdfIdx >= 0 ? pdfIdx : 0;
          }).catch(function () { self.dudaContextoVisita = null; });
        }
        C.api.get('/api/dudas/' + encodeURIComponent(d.id) + '/refs').then(function (r) {
          self.dudaRefs = r && r.refs ? r.refs : null;
          if (self.dudaRefs && self.dudaRefs.plano && self.dudaRefs.plano.pagina) {
            self.dudaPlanoPagina = Number(self.dudaRefs.plano.pagina) || 1;
          }
        }).catch(function () {});
      },

      urlArchivoVisita: function (visitaId, idx) {
        return (window.CATDIC_API_BASE || '') + '/api/suite/visitas/' + encodeURIComponent(visitaId) + '/archivo?idx=' + (idx || 0);
      },

      urlHojaPlano: function (pid, pag) {
        return (window.CATDIC_API_BASE || '') + '/api/proyectos/' + encodeURIComponent(pid) + '/visor/hojas/' + (pag || 1) + '.png?ancho=1200';
      },

      guardarFilaElementoVisita: function (el) {
        var self = this;
        if (!this.dudaContextoVisita) return;
        var vid = this.dudaContextoVisita.visita.id;
        C.api.patch('/api/suite/visitas/' + encodeURIComponent(vid) + '/elementos/' + encodeURIComponent(el.uid), {
          etiqueta_original: el.etiqueta_original,
          id_elemento: el.id_elemento,
          tipo_elemento: el.tipo_elemento,
          nivel: el.nivel,
          ejes: el.ejes
        }).then(function () {
          self.toast('Fila ' + (el.id_elemento || el.etiqueta_original) + ' actualizada en la tabla');
        }, function (err) { self.toast(err.mensaje); });
      },

      guardarFilaElementoDiseno: function (el) {
        var self = this;
        if (!this.obraActual) return;
        C.api.patch('/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) + '/elementos-diseno/' + encodeURIComponent(el.uid), {
          id_elemento: el.id_elemento,
          tipo_elemento: el.tipo_elemento,
          nivel_rango: el.nivel_rango,
          ejes: el.ejes
        }).then(function () {
          self.toast('Elemento de diseño ' + el.id_elemento + ' guardado y confirmado');
        }, function (err) { self.toast(err.mensaje); });
      },

      responderDudaConValor: function (valorTexto, stpLista) {
        var self = this;
        var d = this.dudaSeleccionada;
        var txt = String(valorTexto || '').trim();
        if (!d || !txt) return;
        this.enviandoDuda = true;
        var cuerpo = { respuesta: txt };
        if (stpLista && stpLista.length) cuerpo.stp = stpLista;
        C.api.patch('/api/dudas/' + encodeURIComponent(d.id), cuerpo).then(function () {
          self.enviandoDuda = false;
          self.respuestaDuda = '';
          self.respuestaFechaIso = '';
          self.toast('Duda #' + d.id + ' resuelta y aplicada');
          self.recargarTodo();
        }, function (err) {
          self.enviandoDuda = false;
          self.toast('No se pudo guardar respuesta: ' + err.mensaje);
        });
      },

      responderFechaDuda: function () {
        if (!this.respuestaFechaIso) return;
        var p = this.respuestaFechaIso.split('-');
        if (p.length !== 3) return;
        this.responderDudaConValor(p[2] + '/' + p[1] + '/' + p[0]);
      },

      responderDudaActual: function () {
        this.responderDudaConValor(this.respuestaDuda);
      },

      /* -------- Extracción de Planos con Gemini IA -------- */
      cargarEstadoIA: function (pid) {
        var self = this;
        C.api.get('/api/asistido/estado').then(function (e) {
          self.iaEstado = e || self.iaEstado;
          if (e && e.modelo) self.iaModeloSel = e.modelo;
        }).catch(function () {});
        if (!pid) return;
        C.api.get('/api/proyectos/' + encodeURIComponent(pid) + '/asistido/hojas').then(function (r) {
          self.iaHojas = (r && r.hojas) || [];
        }).catch(function () { self.iaHojas = []; });
        C.api.get('/api/proyectos/' + encodeURIComponent(pid) + '/asistido/elementos').then(function (r) {
          self.iaElementos = (r && r.elementos) || [];
        }).catch(function () { self.iaElementos = []; });
      },

      guardarClaveGemini: function () {
        var self = this;
        var k = (this.iaClaveInput || '').trim();
        if (!k) return;
        C.api.post('/api/suite/ia/clave', { clave: k }).then(function (r) {
          self.iaClaveInput = '';
          self.iaEditandoClave = false;
          if (r && r.estado) {
            self.iaEstado = r.estado;
            if (r.estado.modelo) self.iaModeloSel = r.estado.modelo;
          }
          self.toast('Clave Gemini guardada solo en tu perfil local (~/.gemini/config/)');
        }, function (err) { self.toast(err.mensaje); });
      },

      toggleHojaIA: function (pag) {
        var i = this.iaPaginasSel.indexOf(pag);
        if (i >= 0) this.iaPaginasSel.splice(i, 1);
        else if (this.iaPaginasSel.length < 10) this.iaPaginasSel.push(pag);
      },

      ejecutarExtraccionGemini: function () {
        var self = this;
        if (!this.obraActual || !this.iaPaginasSel.length) {
          this.toast('Marca al menos 1 hoja del plano para extraer con Gemini IA');
          return;
        }
        this.iaProcesando = true;
        this.toast('Enviando ' + this.iaPaginasSel.length + ' hoja(s) a Gemini ' + this.iaModeloSel + '...');
        C.api.post('/api/proyectos/' + encodeURIComponent(this.obraActual.id) + '/asistido/extraer-ia', {
          paginas: this.iaPaginasSel.slice().sort(function (a, b) { return a - b; }),
          modelo: this.iaModeloSel
        }, { tiempo: 185000 }).then(function (r) {
          self.iaProcesando = false;
          var res = (r && r.resumen) || {};
          var imp = res.importadas != null ? res.importadas : self.iaPaginasSel.length;
          var nuevos = res.nuevos != null ? res.nuevos : 0;
          var rech = res.rechazadas != null ? res.rechazadas : 0;
          self.toast('Gemini IA listo: ' + imp + ' hoja(s) importada(s), ' + nuevos + ' elemento(s) nuevo(s)' + (rech ? (' · ' + rech + ' rechazada(s)') : '') + '.');
          self.cargarEstadoIA(self.obraActual.id);
        }, function (err) {
          self.iaProcesando = false;
          self.toast('Error Gemini IA: ' + err.mensaje);
        });
      },

      confirmarLoteIA: function () {
        var self = this;
        if (!this.obraActual) return;
        C.api.post('/api/proyectos/' + encodeURIComponent(this.obraActual.id) + '/asistido/confirmar-lote', {}).then(function (r) {
          self.toast('Lote IA confirmado (' + ((r && r.confirmados) || 0) + ' elementos listos para STP-MIVED)');
          self.cargarDetalleObra(self.obraActual.id);
        }, function (err) { self.toast(err.mensaje); });
      },

      /* -------- Prompt establecido + Pegar JSON + Carga Manual / Excel -------- */
      generarPromptDiseno: function () {
        var obra = (this.obraActual && this.obraActual.nombre) || 'OBRA CATDIC';
        var enfoque = this.disenoPromptTipo || 'TODO';
        var instruccionTipo = enfoque === 'TODO'
          ? 'todos los elementos estructurales visibles (COLUMNA, MURO H.A., VIGA, LOSA, ZAPATA)'
          : ('todos los elementos de tipo ' + enfoque);
        return [
          'Actúa como ingeniero estructural asistente de CATDIC. Lee las tablas y detalles estructurales adjuntos del proyecto "' + obra + '" y extrae ' + instruccionTipo + '.',
          '',
          'REGLAS ESTRICTAS (Regla de Oro CATDIC):',
          '1. NUNCA inventes, estimes ni interpoles valores. Si un dato no aparece legible en el plano, omite esa clave o escribe "pendiente de verificar".',
          '2. Dimensiones geométricas (b_m, h_m, espesor_m, H) SIEMPRE en metros (ej. 0.40, no 40 cm).',
          '3. Resistencia del hormigón (fc) en kg/cm2 (ej. "350 kg/cm2" o "280 kg/cm2").',
          '4. Acero exactamente como figura en plano (ej. "8 Ø 3/4\\"", "Ø 3/8\\" @ 0.10/0.20", "Ø 1/2\\" @ 0.15 A/C").',
          '5. Responde ÚNICAMENTE con un bloque JSON válido (sin texto antes ni después) con este formato exacto:',
          '',
          '{',
          '  "elementos": [',
          '    {',
          '      "id_elemento": "C-1",',
          '      "tipo_elemento": "COLUMNA",',
          '      "nivel_rango": "S-1 @ E-3",',
          '      "ejes": "A-1",',
          '      "hoja": "E-04",',
          '      "datos_diseno": {',
          '        "b_m": 0.40,',
          '        "h_m": 0.60,',
          '        "fc": "350 kg/cm2",',
          '        "acero_longitudinal": "8 Ø 3/4\\"",',
          '        "estribos": "Ø 3/8\\" @ 0.10 / 0.20"',
          '      }',
          '    },',
          '    {',
          '      "id_elemento": "MH-1",',
          '      "tipo_elemento": "MURO H.A.",',
          '      "nivel_rango": "S-4 @ E-1",',
          '      "ejes": "Eje 3",',
          '      "hoja": "E-16",',
          '      "datos_diseno": {',
          '        "espesor_m": 0.25,',
          '        "fc": "350 kg/cm2",',
          '        "acero_vertical": "Ø 1/2\\" @ 0.15 A/C",',
          '        "acero_horizontal": "Ø 3/8\\" @ 0.15 A/C"',
          '      }',
          '    }',
          '  ]',
          '}'
        ].join('\n');
      },

      copiarPromptDiseno: function () {
        var self = this;
        var txt = this.generarPromptDiseno();
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(txt).then(function () {
            self.toast('Prompt CATDIC copiado — pégalo con tu PDF en Claude, Gemini o ChatGPT');
          }, function () {
            window.prompt('Copia este prompt CATDIC:', txt);
          });
        } else {
          window.prompt('Copia este prompt CATDIC:', txt);
        }
      },

      importarDisenoDesdeJson: function () {
        var self = this;
        if (!this.obraActual) return;
        var crudo = (this.disenoJsonInput || '').trim();
        if (!crudo) { this.toast('Pega primero la respuesta JSON de la IA'); return; }
        crudo = crudo.replace(/^```(?:json)?\s*/i, '').replace(/\s*```\s*$/, '').trim();
        var parsed;
        try {
          parsed = JSON.parse(crudo);
        } catch (e) {
          this.toast('JSON inválido: ' + e.message);
          return;
        }
        this.disenoGuardando = true;
        C.api.post('/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) + '/elementos-diseno/manual', {
          origen: 'PROMPT_JSON',
          archivo_origen: 'PROMPT_JSON:carga-usuario',
          propuesta_json: parsed
        }).then(function (r) {
          self.disenoGuardando = false;
          self.disenoJsonInput = '';
          self.toast('Tabla llenada: ' + (r.insertados || 0) + ' nuevo(s), ' + (r.actualizados || 0) + ' actualizado(s)');
          self.cargarDetalleObra(self.obraActual.id);
        }, function (err) {
          self.disenoGuardando = false;
          self.toast(err.mensaje);
        });
      },

      agregarDisenoManual: function () {
        var self = this;
        if (!this.obraActual) return;
        var f = this.disenoManualForm;
        if (!(f.id_elemento || '').trim()) { this.toast('Indica el ID del elemento (ej. C-1, MH-1, V-101)'); return; }
        var datos = {};
        if (String(f.b_m || '').trim()) datos.b_m = f.b_m;
        if (String(f.h_m || '').trim()) datos.h_m = f.h_m;
        if (String(f.fc || '').trim()) datos.fc = f.fc;
        if (String(f.acero_longitudinal || '').trim()) datos.acero_longitudinal = f.acero_longitudinal;
        if (String(f.estribos || '').trim()) datos.estribos = f.estribos;
        this.disenoGuardando = true;
        C.api.post('/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) + '/elementos-diseno/manual', {
          origen: 'MANUAL',
          archivo_origen: 'MANUAL:formulario',
          elementos: [{
            id_elemento: f.id_elemento.trim(),
            tipo_elemento: f.tipo_elemento || 'COLUMNA',
            nivel_rango: (f.nivel_rango || '').trim() || 'pendiente de verificar',
            ejes: (f.ejes || '').trim() || '—',
            hoja_plano_origen: 'Manual',
            datos_diseno: datos
          }]
        }).then(function (r) {
          self.disenoGuardando = false;
          self.disenoManualForm.id_elemento = '';
          self.disenoManualForm.ejes = '';
          self.toast('Elemento guardado en catálogo de diseño (' + (r.insertados ? 'nuevo' : 'actualizado') + ')');
          self.cargarDetalleObra(self.obraActual.id);
        }, function (err) {
          self.disenoGuardando = false;
          self.toast(err.mensaje);
        });
      },

      importarDisenoDesdeExcel: function () {
        var self = this;
        if (!this.obraActual) return;
        var txt = (this.disenoExcelInput || '').trim();
        if (!txt) { this.toast('Pega filas copiadas de Excel (separadas por Tab o punto y coma)'); return; }
        var lineas = txt.split(/\r?\n/).map(function (l) { return l.trim(); }).filter(Boolean);
        var items = [];
        lineas.forEach(function (l, idx) {
          var sep = l.indexOf('\t') >= 0 ? '\t' : (l.indexOf(';') >= 0 ? ';' : ',');
          var c = l.split(sep).map(function (s) { return s.trim(); });
          if (idx === 0 && /^(id|elemento|id_elemento)$/i.test(c[0] || '')) return;
          if (!c[0]) return;
          var datos = {};
          if (c[4]) datos.b_m = c[4];
          if (c[5]) datos.h_m = c[5];
          if (c[6]) datos.fc = c[6];
          if (c[7]) datos.acero_longitudinal = c[7];
          if (c[8]) datos.estribos = c[8];
          items.push({
            id_elemento: c[0],
            tipo_elemento: (c[1] || 'COLUMNA').toUpperCase(),
            nivel_rango: c[2] || 'pendiente de verificar',
            ejes: c[3] || '—',
            hoja_plano_origen: 'Excel',
            datos_diseno: datos
          });
        });
        if (!items.length) { this.toast('No se encontraron filas válidas en el texto pegado'); return; }
        this.disenoGuardando = true;
        C.api.post('/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) + '/elementos-diseno/manual', {
          origen: 'EXCEL',
          archivo_origen: 'EXCEL:pegado-directo',
          elementos: items
        }).then(function (r) {
          self.disenoGuardando = false;
          self.disenoExcelInput = '';
          self.toast('Excel cargado: ' + (r.insertados || 0) + ' nuevo(s), ' + (r.actualizados || 0) + ' actualizado(s)');
          self.cargarDetalleObra(self.obraActual.id);
        }, function (err) {
          self.disenoGuardando = false;
          self.toast(err.mensaje);
        });
      },

      eliminarElementoDisenoConfig: function (uid) {
        var self = this;
        if (!this.obraActual || !uid) return;
        C.api.del('/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) + '/elementos-diseno/' + encodeURIComponent(uid)).then(function () {
          self.toast('Elemento eliminado del catálogo de diseño');
          self.cargarDetalleObra(self.obraActual.id);
        }, function (err) { self.toast(err.mensaje); });
      },

      elementosDisenoFiltrados: function () {
        var q = (this.disenoFiltro || '').trim().toLowerCase();
        var lista = this.elementosDiseno || [];
        if (!q) return lista.slice(0, 25);
        return lista.filter(function (e) {
          return (e.id_elemento || '').toLowerCase().indexOf(q) >= 0 ||
            (e.tipo_elemento || '').toLowerCase().indexOf(q) >= 0 ||
            (e.nivel_rango || '').toLowerCase().indexOf(q) >= 0 ||
            (e.ejes || '').toLowerCase().indexOf(q) >= 0;
        }).slice(0, 40);
      },

      /* -------- Visitas CATDIC-CAMPO (Supabase en vivo) -------- */
      cargarCampoNube: function (pid) {
        var self = this;
        if (!pid) return;
        this.campoPaquetes = [];
        this.campoPaqSel = null;
        this.campoPaqDetalle = null;
        C.api.get('/api/suite/proyectos/' + encodeURIComponent(pid) + '/campo-nube').then(function (r) {
          self.campoPaquetes = (r && r.paquetes) || [];
          if (self.campoPaquetes.length) {
            if (!self.visitasObra.length) self.visitasSub = 'campo';
            self.seleccionarPaqueteCampo(self.campoPaquetes[0]);
          }
        }).catch(function () { self.campoPaquetes = []; });
      },

      seleccionarPaqueteCampo: function (paq) {
        var self = this;
        if (!this.obraActual || !paq) return;
        this.campoPaqSel = paq;
        this.campoPaqDetalle = null;
        this.campoCargando = true;
        C.api.get('/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) + '/campo-nube/' + encodeURIComponent(paq.id)).then(function (r) {
          self.campoCargando = false;
          self.campoPaqDetalle = r || null;
        }, function (err) {
          self.campoCargando = false;
          self.toast(err.mensaje);
        });
      },

      urlArchivoCampoNube: function (path, bucket, bust) {
        if (!this.obraActual || !path) return '';
        var u = '/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) +
          '/campo-nube/archivo?bucket=' + encodeURIComponent(bucket || 'campo-imagenes') +
          '&path=' + encodeURIComponent(path);
        if (bust && this.gprNubeCacheBuster) u += '&_v=' + this.gprNubeCacheBuster;
        return u;
      },

      urlVisorEscaneo: function (num) {
        var base = this.visorObraUrl;
        if (!num || base.indexOf('?obra=') < 0) return '';
        var url = base + '&escaneo=' + encodeURIComponent(String(num).trim());
        var visita = this.campoPaqDetalle && this.campoPaqDetalle.paquete && this.campoPaqDetalle.paquete.nombre_visita;
        if (visita && String(visita).trim()) {
          url += '&visita=' + encodeURIComponent(String(visita).trim());
        }
        return url;
      },

      abrirEscaneoEnVisor: function (num) {
        if (!num) return;
        this.gprModal = null;
        this.visorEscaneoSel = String(num).trim();
        var visita = this.campoPaqDetalle && this.campoPaqDetalle.paquete && this.campoPaqDetalle.paquete.nombre_visita;
        this.visorVisitaSel = visita ? String(visita).trim() : '';
        this.gprVistaModo = 'completo';
        this.cambiarTabObra('gpr');
      },

      abrirModalRadargrama: function (el) {
        var self = this;
        if (!el || !el.gpr || !el.gpr.radargrama_img_path || !this.obraActual) return;
        var g = el.gpr;
        var visita = (this.campoPaqDetalle && this.campoPaqDetalle.paquete && this.campoPaqDetalle.paquete.nombre_visita) || '';
        this.gprModal = {
          scanner_num: el.scanner_num || g.scanner_num || '',
          codigo: el.codigo || '',
          tipo: el.tipo || '',
          nivel: el.nivel || '',
          ejes_texto: el.ejes_texto || '',
          visita: visita,
          gpr: g,
          modo: g.tiene_editado ? 'editado' : 'original',
          ficha: null,
          cargandoFicha: !!g.ruta_ficha,
          errorImg: false
        };
        if (g.ruta_ficha) {
          var scanId = g.id;
          C.api.get('/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) + '/campo-nube/archivo', {
            consulta: { bucket: 'gpr-escaneos', path: g.ruta_ficha }
          }).then(function (j) {
            if (self.gprModal && self.gprModal.gpr && self.gprModal.gpr.id === scanId) {
              self.gprModal.ficha = j || null;
              self.gprModal.cargandoFicha = false;
            }
          }).catch(function () {
            if (self.gprModal && self.gprModal.gpr && self.gprModal.gpr.id === scanId) {
              self.gprModal.cargandoFicha = false;
            }
          });
        }
      },

      rutaImagenModalGpr: function () {
        if (!this.gprModal || !this.gprModal.gpr) return '';
        var g = this.gprModal.gpr;
        if (this.gprModal.modo === 'editado' && g.ruta_editado) return g.ruta_editado;
        return g.ruta_original || g.radargrama_img_path || '';
      },

      guardarGprCarpeta: function () {
        var val = String(this.formGprCarpeta || '').trim();
        this.visorEscaneoSel = '';
        this.visorVisitaSel = '';
        this.guardarEstadoObra({ gpr_carpeta: val }, val ? ('Visor GPR vinculado a «' + val + '»') : 'Nombre GPR restablecido al nombre de la obra');
      },

      resumenElementoCampo: function (el) {
        var partes = [];
        if (el.mediciones) partes.push(el.mediciones);
        var dims = el.dimensiones_json || {};
        Object.keys(dims).forEach(function (k) {
          if (dims[k] !== null && dims[k] !== '') partes.push(k + ': ' + dims[k] + ' m');
        });
        var arm = el.armado_obra_json || {};
        Object.keys(arm).forEach(function (k) {
          if (arm[k] !== null && arm[k] !== '' && typeof arm[k] !== 'object') partes.push(k + ': ' + arm[k]);
        });
        if (Array.isArray(el.hallazgos_visuales) && el.hallazgos_visuales.length) {
          partes.push('Hallazgos: ' + el.hallazgos_visuales.join(', '));
        }
        if (el.descripcion) partes.push(el.descripcion);
        return partes.join(' · ') || 'Sin notas adicionales';
      },

      resumenDatosDiseno: function (el) {
        var d = (el && el.datos_diseno) || {};
        if (typeof d === 'string') { try { d = JSON.parse(d); } catch (_) { d = {}; } }
        var keys = Object.keys(d).filter(function (k) { return d[k] !== null && d[k] !== '' && d[k] !== 'pendiente de verificar'; });
        if (!keys.length) return 'Sin medidas confirmadas';
        return keys.slice(0, 4).map(function (k) { return k + ': ' + d[k]; }).join(' · ');
      },

      /* -------- Visor GPR Proceq (Local + Editor Nube Supabase) -------- */
      verificarVisorExterno: function () {
        var self = this;
        return C.api.get('/api/suite/gpr/visor-estado').then(function (r) {
          self.visorExterno = r || { disponible: false, url: 'http://127.0.0.1:8765', version: '' };
          if (!self.visorExterno.disponible && self.gprVistaModo === 'completo') {
            self.gprVistaModo = 'nube';
          }
          return self.visorExterno;
        }).catch(function () {
          self.visorExterno = { disponible: false, url: 'http://127.0.0.1:8765', version: '' };
          if (self.gprVistaModo === 'completo') self.gprVistaModo = 'nube';
          return self.visorExterno;
        });
      },

      cargarGprNube: function (pid, scanIdObjetivo) {
        var self = this;
        if (!pid) return Promise.resolve();
        this.gprNubeCargando = true;
        return C.api.get('/api/suite/proyectos/' + encodeURIComponent(pid) + '/gpr-nube').then(function (r) {
          self.gprNubeCargando = false;
          self.gprNubeEscaneos = (r && r.escaneos) || [];
          self.gprNubeVisitas = (r && r.visitas) || [];
          if (!self.gprNubeEscaneos.length) {
            self.gprNubeSel = null;
            return;
          }
          var obj = null;
          if (scanIdObjetivo) {
            obj = self.gprNubeEscaneos.find(function (x) { return x.id === scanIdObjetivo; }) || null;
          }
          if (!obj && self.gprNubeSel) {
            obj = self.gprNubeEscaneos.find(function (x) { return x.id === self.gprNubeSel.id; }) || null;
          }
          if (!obj) obj = self.gprNubeEscaneos[0];
          if (obj && (!self.gprNubeSel || self.gprNubeSel.id !== obj.id || scanIdObjetivo)) {
            self.seleccionarEscaneoGprNube(obj);
          }
        }).catch(function () {
          self.gprNubeCargando = false;
          self.gprNubeEscaneos = [];
          self.gprNubeVisitas = [];
        });
      },

      seleccionarEscaneoGprNube: function (sc) {
        var self = this;
        if (!sc || !this.obraActual) return;
        var pid = this.obraActual.id;
        var scanId = sc.id;
        this.gprNubeSel = sc;
        this.gprNubeSubModo = 'editar';
        this.gprNubeFicha = null;
        this.gprNubeMatriz = null;
        this.gprNubeUsarMatriz = false;
        this.gprNubeImgOrig = null;
        this.gprNubeGeo = null;
        this.gprNubeBarras = [];
        this.gprNubeBarraSelId = null;
        this.gprNubeOpts = { er: 7.2, gainDb: 0, tgc: 1.8, noiseFilter: true, paleta: 'proceq', brillo: 100, contraste: 100 };

        // 1. Cargar imagen original.png (mismo origen vía proxy autenticado -> sin taint en Canvas)
        if (sc.ruta_original) {
          var img = new Image();
          img.onload = function () {
            if (self.gprNubeSel && self.gprNubeSel.id === scanId) {
              self.gprNubeImgOrig = img;
              self.$nextTick(self.dibujarEditorGprNube);
            }
          };
          img.src = this.urlArchivoCampoNube(sc.ruta_original, 'gpr-escaneos', true);
        }

        // 2. Cargar ficha.json
        if (sc.ruta_ficha) {
          C.api.get('/api/suite/proyectos/' + encodeURIComponent(pid) + '/campo-nube/archivo', {
            consulta: { bucket: 'gpr-escaneos', path: sc.ruta_ficha }
          }).then(function (f) {
            if (!self.gprNubeSel || self.gprNubeSel.id !== scanId || !f) return;
            self.gprNubeFicha = f;
            if (isFinite(Number(f.er)) && Number(f.er) > 1) self.gprNubeOpts.er = Number(Number(f.er).toFixed(2));
            if (isFinite(Number(f.gain))) self.gprNubeOpts.gainDb = Number(Number(f.gain).toFixed(1));
            if (isFinite(Number(f.tgc))) self.gprNubeOpts.tgc = Number(Number(f.tgc).toFixed(2));
            self.$nextTick(self.dibujarEditorGprNube);
          }).catch(function () {});
        }

        // 3. Cargar edicion.json previa si existe (barras ya marcadas en web o Dropbox)
        if (sc.ruta_edicion) {
          C.api.get('/api/suite/proyectos/' + encodeURIComponent(pid) + '/campo-nube/archivo', {
            consulta: { bucket: 'gpr-escaneos', path: sc.ruta_edicion }
          }).then(function (ed) {
            if (!self.gprNubeSel || self.gprNubeSel.id !== scanId || !ed) return;
            if (Array.isArray(ed.barras)) {
              self.gprNubeBarras = ed.barras.map(function (b, idx) {
                return {
                  id: b.id || ('bar_' + (idx + 1) + '_' + Date.now()),
                  x_m: Number(b.x_m) || 0,
                  z_cm: Number(b.z_cm) || 0,
                  manual: b.manual !== false,
                  nota: b.nota || ''
                };
              });
            }
            if (ed.params && typeof ed.params === 'object') {
              if (isFinite(Number(ed.params.er)) && Number(ed.params.er) > 1) self.gprNubeOpts.er = Number(ed.params.er);
              if (isFinite(Number(ed.params.gain_db))) self.gprNubeOpts.gainDb = Number(ed.params.gain_db);
              if (isFinite(Number(ed.params.tgc_db_ns))) self.gprNubeOpts.tgc = Number(ed.params.tgc_db_ns);
              if (ed.params.brillo != null) self.gprNubeOpts.brillo = Number(ed.params.brillo);
              if (ed.params.contraste != null) self.gprNubeOpts.contraste = Number(ed.params.contraste);
            }
            self.$nextTick(self.dibujarEditorGprNube);
          }).catch(function () {});
        }

        // 4. Cargar matriz.npz si está publicada en Supabase (habilita εr/Gain/TGC en tiempo real)
        C.api.get('/api/suite/proyectos/' + encodeURIComponent(pid) + '/gpr-nube/' + encodeURIComponent(scanId) + '/matriz').then(function (m) {
          if (!self.gprNubeSel || self.gprNubeSel.id !== scanId) return;
          if (m && m.disponible && Array.isArray(m.matriz)) {
            self.gprNubeMatriz = m;
            self.gprNubeUsarMatriz = true;
            self.$nextTick(self.dibujarEditorGprNube);
          }
        }).catch(function () {});

        this.$nextTick(this.dibujarEditorGprNube);
      },

      dibujarEditorGprNube: function () {
        var canvas = document.getElementById('gprNubeCanvasV2');
        if (!canvas || !this.gprNubeSel) return;
        this.gprNubeGeo = C.visorGpr.renderEditorNube(canvas, {
          imgOriginal: this.gprNubeImgOrig,
          matrizScan: this.gprNubeMatriz,
          usarMatriz: this.gprNubeUsarMatriz,
          ficha: this.gprNubeFicha,
          profundidadMaxCm: this.gprNubeSel.profundidad_max_cm,
          opts: this.gprNubeOpts,
          barras: this.gprNubeBarras,
          barraSelId: this.gprNubeBarraSelId
        });
      },

      clicEditorGprNube: function (ev) {
        if (!this.gprNubeGeo || !this.gprNubeSel) return;
        var canvas = ev.currentTarget;
        var rect = canvas.getBoundingClientRect();
        var cx = (ev.clientX - rect.left) * (canvas.width / rect.width);
        var cy = (ev.clientY - rect.top) * (canvas.height / rect.height);
        var g = this.gprNubeGeo;
        if (cx < g.RX || cx > g.RX + g.RW || cy < g.RY || cy > g.RY + g.RH) return;

        // Comprobar si hizo clic sobre una barra ya marcada (seleccionar)
        for (var i = 0; i < this.gprNubeBarras.length; i++) {
          var b = this.gprNubeBarras[i];
          var bx = g.RX + ((b.x_m - g.xMin) / g.xSpan) * g.RW;
          var by = g.RY + (b.z_cm / g.zMaxCm) * g.RH;
          if (Math.hypot(cx - bx, cy - by) < 22) {
            this.gprNubeBarraSelId = b.id;
            this.dibujarEditorGprNube();
            return;
          }
        }
        // Nueva marca de barra en coordenadas físicas exactas (x_m, z_cm)
        var xM = g.xMin + ((cx - g.RX) / g.RW) * g.xSpan;
        var zCm = ((cy - g.RY) / g.RH) * g.zMaxCm;
        var nuevo = {
          id: 'bar_' + Date.now() + '_' + Math.random().toString(36).slice(2, 5),
          x_m: Math.round(xM * 10000) / 10000,
          z_cm: Math.round(zCm * 10) / 10,
          manual: true,
          nota: ''
        };
        this.gprNubeBarras.push(nuevo);
        this.gprNubeBarraSelId = nuevo.id;
        this.dibujarEditorGprNube();
      },

      quitarBarraGprNube: function (id) {
        this.gprNubeBarras = this.gprNubeBarras.filter(function (b) { return b.id !== id; });
        if (this.gprNubeBarraSelId === id) this.gprNubeBarraSelId = null;
        this.dibujarEditorGprNube();
      },

      limpiarBarrasGprNube: function () {
        this.gprNubeBarras = [];
        this.gprNubeBarraSelId = null;
        this.dibujarEditorGprNube();
      },

      guardarEdicionGprNube: function () {
        var self = this;
        if (!this.obraActual || !this.gprNubeSel || this.gprNubeGuardando) return;
        var exp = C.visorGpr.exportarEditadoProceqPng({
          imgOriginal: this.gprNubeImgOrig,
          matrizScan: this.gprNubeMatriz,
          usarMatriz: this.gprNubeUsarMatriz,
          ficha: this.gprNubeFicha,
          profundidadMaxCm: this.gprNubeSel.profundidad_max_cm,
          opts: this.gprNubeOpts,
          barras: this.gprNubeBarras
        });
        if (!exp || !exp.dataUrl) {
          this.toast('Espera a que cargue la imagen del radargrama antes de guardar.');
          return;
        }
        var pid = this.obraActual.id;
        var sc = this.gprNubeSel;
        this.gprNubeGuardando = true;
        C.api.post('/api/suite/proyectos/' + encodeURIComponent(pid) + '/gpr-nube/' + encodeURIComponent(sc.id) + '/edicion', {
          png_base64: exp.dataUrl,
          barras: exp.barras,
          resumen: exp.resumen,
          params: {
            er: this.gprNubeOpts.er,
            gain_db: this.gprNubeOpts.gainDb,
            tgc_db_ns: this.gprNubeOpts.tgc,
            noise: this.gprNubeOpts.noiseFilter,
            paleta: this.gprNubeOpts.paleta,
            brillo: this.gprNubeOpts.brillo,
            contraste: this.gprNubeOpts.contraste,
            modo_render: (this.gprNubeMatriz && this.gprNubeUsarMatriz) ? 'matriz' : 'imagen'
          }
        }).then(function (r) {
          self.gprNubeGuardando = false;
          self.gprNubeCacheBuster = Date.now();
          sc.tiene_editado = true;
          sc.ruta_editado = r.ruta_editado || (sc.ruta_base + '/editado.png');
          sc.radargrama_img_path = sc.ruta_editado;
          self.gprNubeSubModo = 'editado';
          self.toast('Edición GPR #' + sc.scanner_num + ' guardada en Supabase (ya se incluye en el PDF)');
          if (self.campoPaqSel) self.seleccionarPaqueteCampo(self.campoPaqSel);
        }, function (err) {
          self.gprNubeGuardando = false;
          self.toast(err.mensaje || 'No se pudo guardar la edición GPR.');
        });
      },

      editarDesdeModalGpr: function () {
        if (!this.gprModal || !this.gprModal.gpr || !this.obraActual) return;
        var scanId = this.gprModal.gpr.id;
        this.gprModal = null;
        this.gprVistaModo = 'nube';
        this.cambiarTabObra('gpr');
        var existente = (this.gprNubeEscaneos || []).find(function (x) { return x.id === scanId; });
        if (existente) {
          this.seleccionarEscaneoGprNube(existente);
        } else {
          this.cargarGprNube(this.obraActual.id, scanId);
        }
      },

      cargarCatalogoGpr: function () {
        var self = this;
        C.api.get('/api/suite/gpr/catalogo').then(function (r) {
          self.gprCatalogo = r || { disponible: false, proyectos: [], mensaje: '' };
        }).catch(function () {});
        this.verificarVisorExterno();
      },

      abrirScanServidor: function (rel) {
        var self = this;
        C.api.get('/api/suite/gpr/scan', { consulta: { rel: rel } }).then(function (scan) {
          self.gprScanActual = scan;
          self.gprMarcas = [];
          self.gprMarcaSelId = null;
          self.$nextTick(self.dibujarGpr);
          self.toast('Escaneo GPR cargado: ' + scan.id);
        }, function (err) { self.toast(err.mensaje); });
      },

      abrirCsvGprLocal: function (ev) {
        var self = this;
        var file = ev.target.files && ev.target.files[0];
        ev.target.value = '';
        if (!file) return;
        var reader = new FileReader();
        reader.onload = function () {
          try {
            var parsed = C.visorGpr.parseProceqCsvText(String(reader.result || ''));
            parsed.id = file.name.replace(/\.csv$/i, '');
            self.gprScanActual = parsed;
            self.gprMarcas = [];
            self.gprMarcaSelId = null;
            self.$nextTick(self.dibujarGpr);
            self.toast('CSV Proceq abierto: ' + parsed.id);
          } catch (e) {
            self.toast(e.message || 'No se pudo leer el archivo CSV Proceq');
          }
        };
        reader.readAsText(file);
      },

      dibujarGpr: function () {
        var canvas = document.getElementById('gprCanvasV2');
        if (!canvas || !this.gprScanActual) return;
        this.gprGeo = C.visorGpr.renderCanvas(canvas, this.gprScanActual, this.gprOpts, this.gprMarcas, this.gprMarcaSelId);
      },

      clicGprCanvas: function (ev) {
        if (!this.gprGeo || !this.gprScanActual) return;
        var canvas = ev.currentTarget;
        var rect = canvas.getBoundingClientRect();
        var cx = (ev.clientX - rect.left) * (canvas.width / rect.width);
        var cy = (ev.clientY - rect.top) * (canvas.height / rect.height);
        var g = this.gprGeo;
        if (cx < g.padL || cx > g.padL + g.plotW || cy < g.padT || cy > g.padT + g.plotH) return;

        // Comprobar si clicó una marca existente
        var er = this.gprOpts.er;
        for (var i = 0; i < this.gprMarcas.length; i++) {
          var m = this.gprMarcas[i];
          var mx = g.padL + ((m.xM - g.xMin) / g.xSpan) * g.plotW;
          var my = g.padT + (C.visorGpr.tNsToZCm(m.tNs, er) / g.zMaxCm) * g.plotH;
          if (Math.hypot(cx - mx, cy - my) < 14) {
            this.gprMarcaSelId = m.id;
            this.panelDer = { abierto: true, tipo: 'gpr_marca', payload: null };
            this.dibujarGpr();
            return;
          }
        }
        // Si no, crear marca nueva de varilla en ese punto exacto
        var xM = g.xMin + ((cx - g.padL) / g.plotW) * g.xSpan;
        var tNs = ((cy - g.padT) / g.plotH) * g.tMax;
        var id = 'B' + (this.gprMarcas.length + 1);
        this.gprMarcas.push({ id: id, xM: xM, tNs: tNs, diamEst: 'Ø 1/2" (#4)', nota: '' });
        this.gprMarcaSelId = id;
        this.panelDer = { abierto: true, tipo: 'gpr_marca', payload: null };
        this.dibujarGpr();
      },

      eliminarMarcaGpr: function (id) {
        this.gprMarcas = this.gprMarcas.filter(function (m) { return m.id !== id; });
        this.gprMarcaSelId = this.gprMarcas.length ? this.gprMarcas[0].id : null;
        this.dibujarGpr();
      },

      exportarLaminaGpr: function () {
        var canvas = document.getElementById('gprCanvasV2');
        if (!canvas || !this.gprScanActual) return;
        var a = document.createElement('a');
        a.download = (this.gprScanActual.id || 'gpr_scan') + '_lamina_5_3.png';
        a.href = canvas.toDataURL('image/png');
        a.click();
        this.toast('Lámina PNG descargada para sección 5.3');
      },

      confirmarScanGprEnFicha: function () {
        var st = this.estadoActual;
        if (!st || !this.gprScanActual) return;
        var met = this.gprMetricas;
        var lista = (st.gpr_confirmados || []).slice();
        lista.unshift({
          scan_id: this.gprScanActual.id,
          elemento: (this.gprElementoNota || '').trim() || this.gprScanActual.id,
          er: this.gprOpts.er,
          barras: met.count,
          recubrimiento_cm: met.recMedioCm ? Number(met.recMedioCm.toFixed(1)) : null,
          separacion_cm: met.sepMediaCm ? Number(met.sepMediaCm.toFixed(1)) : null,
          fecha: new Date().toISOString().slice(0, 10)
        });
        this.guardarEstadoObra({ gpr_confirmados: lista }, 'Lectura GPR guardada en Ficha 5.3 Estructural');
      },

      /* -------- Esclerometría -------- */
      guardarNuevoPuntoEscl: function () {
        var st = this.estadoActual;
        if (!st) return;
        var lect = String(this.formEscl.lecturas || '').split(/[\s,;]+/).map(Number).filter(Number.isFinite);
        if (!lect.length) { this.toast('Ingresa las lecturas Q separadas por coma'); return; }
        var escl = Object.assign({ criterio: 'sin-descarte', unidad: 'kg/cm²', desviacion: 'muestral', puntos: [] }, st.esclerometria || {});
        var pts = (escl.puntos || []).slice();
        pts.unshift({
          id: 'es-' + Date.now(),
          elemento: (this.formEscl.elemento || '').trim() || 'Elemento',
          nivel: (this.formEscl.nivel || '').trim() || '—',
          fecha: new Date().toISOString().slice(0, 10),
          fcEquipo: Number(this.formEscl.fcEquipo) || null,
          fcDiseno: Number(this.formEscl.fcDiseno) || null,
          lecturas: lect
        });
        escl.puntos = pts;
        this.modalEscl = false;
        this.formEscl = { elemento: '', nivel: '', fcEquipo: '', fcDiseno: '280', lecturas: '' };
        this.guardarEstadoObra({ esclerometria: escl }, 'Punto de esclerometría guardado');
      },

      cambiarCriterioEscl: function (criterio) {
        var st = this.estadoActual;
        if (!st) return;
        var escl = Object.assign({}, st.esclerometria || {}, { criterio: criterio });
        this.guardarEstadoObra({ esclerometria: escl });
      },

      eliminarPuntoEscl: function (id) {
        var st = this.estadoActual;
        if (!st || !st.esclerometria) return;
        var escl = Object.assign({}, st.esclerometria, {
          puntos: (st.esclerometria.puntos || []).filter(function (p) { return p.id !== id; })
        });
        this.guardarEstadoObra({ esclerometria: escl }, 'Punto eliminado');
      },

      /* -------- Cierre STP y Correcciones -------- */
      alternarCheckCierre: function (id) {
        var st = this.estadoActual;
        if (!st || !st.cierre) return;
        var c = JSON.parse(JSON.stringify(st.cierre));
        c.checklist.forEach(function (i) { if (i.id === id) i.estado = i.estado === 'Listo' ? 'Pendiente' : 'Listo'; });
        this.guardarEstadoObra({ cierre: c });
      },

      ciclarSeccionCierre: function (id) {
        var st = this.estadoActual;
        if (!st || !st.cierre) return;
        var ord = ['Pendiente', 'En revisión', 'Listo'];
        var c = JSON.parse(JSON.stringify(st.cierre));
        c.secciones.forEach(function (s) {
          if (s.id === id) s.estado = ord[(ord.indexOf(s.estado) + 1) % ord.length];
        });
        this.guardarEstadoObra({ cierre: c });
      },

      cambiarEstadoCierre: function (val) {
        var st = this.estadoActual;
        if (!st || !st.cierre) return;
        var c = Object.assign({}, st.cierre, { estado: val });
        this.guardarEstadoObra({ cierre: c }, 'Estado de cierre actualizado');
      },

      guardarNuevaCorreccion: function () {
        var st = this.estadoActual;
        if (!st || !(this.formCorr.que || '').trim()) return;
        var corr = (st.correcciones || []).slice();
        corr.unshift({
          id: 'cor-' + Date.now(),
          informe: (this.formCorr.informe || '').trim() || 'Informe de obra',
          que: this.formCorr.que.trim(),
          donde: (this.formCorr.donde || '').trim(),
          pedidoPor: (this.formCorr.pedidoPor || '').trim() || this.nombreUsuario || 'Ingeniero',
          fecha: new Date().toISOString().slice(0, 10),
          estado: 'Pendiente'
        });
        this.modalCorr = false;
        this.formCorr = { informe: '', que: '', donde: '', pedidoPor: '' };
        this.guardarEstadoObra({ correcciones: corr }, 'Corrección registrada');
      },

      marcarCorreccionAplicada: function (id) {
        var st = this.estadoActual;
        if (!st) return;
        var corr = (st.correcciones || []).map(function (c) {
          return c.id === id ? Object.assign({}, c, { estado: 'Aplicada' }) : c;
        });
        this.guardarEstadoObra({ correcciones: corr }, 'Corrección marcada como aplicada');
      },

      /* -------- Configuración: Planos, Ficha, Dropbox, Nueva obra -------- */
      subirPlanosObra: function () {
        var self = this;
        if (!this.obraActual || this.subiendoPlanos) return;
        var vec = document.getElementById('planoVecInput');
        var sel = document.getElementById('planoSelInput');
        if (!vec || !vec.files[0] || !sel || !sel.files[0]) {
          this.toast('Selecciona ambos PDFs: vectorial y sellado');
          return;
        }
        var fd = new FormData();
        fd.append('vectorial', vec.files[0]);
        fd.append('sellado', sel.files[0]);
        fd.append('certifico', this.planosForm.certifico ? 'true' : 'false');
        fd.append('etiqueta_revision', '');
        fd.append('fecha_plano', this.planosForm.fecha_plano);
        fd.append('notas', this.planosForm.notas);
        this.subiendoPlanos = true;
        this.toast('Subiendo planos PDF (archivos grandes pueden tardar 1-2 min)...');
        C.api.enviarFormulario('/api/proyectos/' + encodeURIComponent(this.obraActual.id) + '/planos', fd, { tiempo: 300000 }).then(function () {
          self.subiendoPlanos = false;
          self.toast('Planos cargados y certificados');
          if (vec) vec.value = '';
          if (sel) sel.value = '';
          self.cargarDetalleObra(self.obraActual.id);
        }, function (err) {
          self.subiendoPlanos = false;
          self.toast(err.mensaje);
        });
      },

      extraerDisenoPlano: function () {
        var self = this;
        if (!this.obraActual) return;
        this.toast('Extrayendo tablas del plano...');
        C.api.post('/api/proyectos/' + encodeURIComponent(this.obraActual.id) + '/extraer-diseno', {}).then(function () {
          self.toast('Extracción completada — revisa los elementos');
          self.cargarDetalleObra(self.obraActual.id);
        }, function (err) { self.toast(err.mensaje); });
      },

      guardarFichaProyecto: function () {
        var self = this;
        if (!this.obraActual) return;
        C.api.patch('/api/proyectos/' + encodeURIComponent(this.obraActual.id), this.formFicha).then(function () {
          self.toast('Ficha de obra guardada');
          self.recargarTodo();
        }, function (err) { self.toast(err.mensaje); });
      },

      conectarDropboxObra: function () {
        var self = this;
        if (!this.obraActual || !this.formDropboxRuta.trim()) return;
        C.api.post('/api/proyectos/' + encodeURIComponent(this.obraActual.id) + '/dropbox', { carpeta_visitas: this.formDropboxRuta.trim() }).then(function () {
          self.toast('Carpeta Dropbox conectada y sincronizada');
          self.recargarTodo();
        }, function (err) { self.toast(err.mensaje); });
      },

      sincronizarDropbox: function () {
        var self = this;
        this.toast('Sincronizando Dropbox...');
        C.api.post('/api/dropbox/sync', {}).then(function () {
          self.toast('Dropbox sincronizado');
          self.recargarTodo();
        }, function (err) { self.toast(err.mensaje); });
      },

      crearNuevaObra: function () {
        var self = this;
        if (!(this.formObra.nombre || '').trim()) return;
        var srv = this.formObra.tipo_servicio || 'Supervisión STP-MIVED';
        var tipo = /levantamiento|hv-/i.test(srv) ? 'Levantamiento' : 'Supervisión';
        C.api.post('/api/proyectos', {
          nombre: this.formObra.nombre.trim(),
          tipo: tipo,
          cliente: (this.formObra.cliente || '').trim(),
          supervisor: (this.formObra.supervisor || '').trim(),
          no_licencia: (this.formObra.no_licencia || '').trim()
        }).then(function (r) {
          self.modalNuevaObra = false;
          self.formObra = { nombre: '', tipo_servicio: 'Supervisión STP-MIVED', cliente: '', supervisor: '', no_licencia: '' };
          self.toast('Obra creada');
          self.recargarTodo().then(function () {
            if (r && r.proyecto && r.proyecto.id) self.abrirObra(r.proyecto.id, 'progreso');
          });
        }, function (err) { self.toast(err.mensaje); });
      },

      abrirModalEliminarObra: function () {
        if (!this.obraActual) return;
        this.confirmarEliminarTexto = '';
        this.modalEliminarObra = true;
      },

      confirmarEliminarObra: function () {
        var self = this;
        if (!this.obraActual || this.eliminandoObra) return;
        var nombre = String(this.obraActual.nombre || '').trim();
        if (String(this.confirmarEliminarTexto || '').trim().toLowerCase() !== nombre.toLowerCase()) {
          this.toast('Escribe el nombre exacto de la obra para confirmar');
          return;
        }
        var pid = this.obraActual.id;
        this.eliminandoObra = true;
        C.api.del('/api/proyectos/' + encodeURIComponent(pid)).then(function () {
          self.eliminandoObra = false;
          self.modalEliminarObra = false;
          self.confirmarEliminarTexto = '';
          delete self.estadosObra[pid];
          self.toast('Obra eliminada: ' + nombre);
          self.irGlobal('obras');
          self.recargarTodo();
        }, function (err) {
          self.eliminandoObra = false;
          self.toast(err.mensaje);
        });
      },

      /* -------- Reporte Semanal real -------- */
      cargarSemanal: function () {
        var self = this;
        var q = {};
        if (this.semanalDesde) q.desde = this.semanalDesde;
        if (this.semanalHasta) q.hasta = this.semanalHasta;
        C.api.get('/api/suite/semanal', { consulta: q }).then(function (r) {
          self.semanal = r;
          self.semanalDesde = r.desde;
          self.semanalHasta = r.hasta;
        }, function (err) { self.toast(err.mensaje); });
      },

      imprimirPagina: function () { window.print(); },

      urlInforme: function (ruta) {
        return (window.CATDIC_API_BASE || '') + '/api/informes/archivo?ruta=' + encodeURIComponent(ruta || '');
      },

      urlInformeItem: function (inf) {
        if (!inf) return '';
        if (inf.informe_nube_id && this.obraActual) {
          return (window.CATDIC_API_BASE || '') +
            '/api/suite/proyectos/' + encodeURIComponent(this.obraActual.id) +
            '/informes-nube/' + encodeURIComponent(inf.informe_nube_id) + '/pdf';
        }
        if (inf.ruta) return this.urlInforme(inf.ruta);
        return '';
      },

      previsualizarInforme: function (inf) {
        var url = this.urlInformeItem(inf);
        if (!url) { this.toast('Este PDF no está disponible para vista previa'); return; }
        this.informePreview = {
          nombre: inf.nombre || inf.archivo || 'Informe PDF',
          formato: inf.formato || inf.tipo || 'PDF',
          url: url
        };
      },

      generarInformeLevantamiento: function (paqueteIdOpcional) {
        var self = this;
        if (!this.obraActual || this.generandoInforme) return;
        var pid = this.obraActual.id;
        var elegido = paqueteIdOpcional || this.informeSelLev || '';
        var payload = elegido ? { paquete_ids: [elegido] } : {};
        this.generandoInforme = 'levantamiento';
        this.toast('Generando PDF de Levantamiento...');
        C.api.post('/api/suite/proyectos/' + encodeURIComponent(pid) + '/informes/levantamiento', payload).then(function (r) {
          self.generandoInforme = '';
          var inf = r && r.informe;
          var res = (r && r.resumen) || {};
          self.toast('Informe de Levantamiento generado (' + (res.paginas || '?') + ' págs.)');
          return C.api.get('/api/proyectos/' + encodeURIComponent(pid) + '/informes').then(function (lr) {
            self.informesObra = (lr && lr.informes) || [];
            self.obraTab = 'informes';
            self.informesSub = 'emitidos';
            if (inf && inf.id) {
              self.informePreview = {
                nombre: inf.nombre || 'Informe Levantamiento.pdf',
                formato: inf.tipo_informe || 'LEVANTAMIENTO-HV',
                url: (window.CATDIC_API_BASE || '') + '/api/suite/proyectos/' + encodeURIComponent(pid) + '/informes-nube/' + encodeURIComponent(inf.id) + '/pdf'
              };
            }
          });
        }, function (err) {
          self.generandoInforme = '';
          self.toast(err.mensaje || 'Error generando informe de levantamiento');
        });
      },

      generarInformeStp: function (paqueteIdOpcional, visitaIdOpcional) {
        var self = this;
        if (!this.obraActual || this.generandoInforme) return;
        var pid = this.obraActual.id;
        var payload = {};
        if (paqueteIdOpcional) {
          payload.paquete_v3_id = paqueteIdOpcional;
        } else if (visitaIdOpcional) {
          payload.visita_id = visitaIdOpcional;
        } else if (this.informeSelStp) {
          if (this.informeSelStp.indexOf('paq:') === 0) payload.paquete_v3_id = this.informeSelStp.slice(4);
          else if (this.informeSelStp.indexOf('vis:') === 0) payload.visita_id = this.informeSelStp.slice(4);
        }
        this.generandoInforme = 'stp';
        this.toast('Generando PDF de Supervisión STP-MIVED...');
        C.api.post('/api/suite/proyectos/' + encodeURIComponent(pid) + '/informes/stp', payload).then(function (r) {
          self.generandoInforme = '';
          var inf = r && r.informe;
          var res = (r && r.resumen) || {};
          self.toast('Informe STP-MIVED generado (' + (res.paginas || '?') + ' págs.)');
          return C.api.get('/api/proyectos/' + encodeURIComponent(pid) + '/informes').then(function (lr) {
            self.informesObra = (lr && lr.informes) || [];
            self.obraTab = 'informes';
            self.informesSub = 'emitidos';
            if (inf && inf.id) {
              self.informePreview = {
                nombre: inf.nombre || 'Informe STP-MIVED.pdf',
                formato: inf.tipo_informe || 'STP-MIVED',
                url: (window.CATDIC_API_BASE || '') + '/api/suite/proyectos/' + encodeURIComponent(pid) + '/informes-nube/' + encodeURIComponent(inf.id) + '/pdf'
              };
            }
          });
        }, function (err) {
          self.generandoInforme = '';
          self.toast(err.mensaje || 'Error generando informe STP-MIVED');
        });
      },

      ingestarCampoNubeAStp: function (paqueteId) {
        var self = this;
        if (!this.obraActual || !paqueteId || this.generandoInforme) return;
        var pid = this.obraActual.id;
        this.generandoInforme = 'ingesta';
        this.toast('Descargando fotos e ingestando visita a Cola STP...');
        C.api.post('/api/suite/proyectos/' + encodeURIComponent(pid) + '/campo-nube/' + encodeURIComponent(paqueteId) + '/ingestar-stp', {}).then(function (r) {
          self.generandoInforme = '';
          self.toast('Visita ingestada en Cola STP y Mesa de Dudas');
          self.recargarTodo().then(function () {
            self.visitasSub = 'lista';
          });
        }, function (err) {
          self.generandoInforme = '';
          self.toast(err.mensaje || 'Error ingestando visita de Campo Nube');
        });
      }
    },

    template: `
      <div class="app-shell">
        <div v-if="toastMsg" class="toast">{{ toastMsg }}</div>

        <!-- Paleta Ctrl+K -->
        <div v-if="cmdAbierto" class="modal-backdrop top" @click.self="cmdAbierto = false">
          <div class="modal-box cmd-box">
            <div class="modal-header">
              <div class="row" style="flex:1">
                <span class="ct-mono tag-type" style="background:var(--accent);color:var(--accent-ink)">Ctrl K</span>
                <input id="cmdInputV2" v-model="cmdFiltro" placeholder="Ir a obra, Visor GPR, Reporte Semanal, sincronizar Dropbox..." style="border:0;background:transparent;outline:none;flex:1" />
              </div>
              <button class="btn btn-sm" @click="cmdAbierto = false">Esc</button>
            </div>
            <div class="cmd-list">
              <button v-for="(c, idx) in comandosFiltrados" :key="idx" class="cmd-item" @click="cmdAbierto = false; c.fn()">
                <span style="font-weight:500">{{ c.t }}</span>
                <span class="pill ct-mono">{{ c.k }}</span>
              </button>
              <div v-if="!comandosFiltrados.length" class="muted" style="padding:14px;text-align:center">Sin resultados</div>
            </div>
          </div>
        </div>

        <!-- Modal Nueva Obra -->
        <div v-if="modalNuevaObra" class="modal-backdrop" @click.self="modalNuevaObra = false">
          <div class="modal-box">
            <div class="modal-header">
              <span class="ct-display" style="font-size:17px">Nueva Obra</span>
              <button class="btn btn-sm" @click="modalNuevaObra = false">Cerrar</button>
            </div>
            <div class="modal-body stack-sm">
              <label class="stack-sm"><span class="muted">Nombre de la obra *</span><input v-model="formObra.nombre" class="input" placeholder="Ej. Torre P16 o Terra Living" @keyup.enter="crearNuevaObra" /></label>
              <label class="stack-sm">
                <span class="muted">Servicio</span>
                <select v-model="formObra.tipo_servicio" class="input">
                  <option>Supervisión STP-MIVED</option>
                  <option>Levantamiento HV-LEVEST</option>
                  <option>Levantamiento y Evaluación HV-LEVEVAL</option>
                  <option>Informe Técnico HV-INFTEC</option>
                </select>
              </label>
              <details class="card-subtle" style="padding:10px 12px">
                <summary class="muted" style="cursor:pointer;font-size:12px;font-weight:600">+ Datos adicionales (opcional — se pueden llenar después en Configuración)</summary>
                <div class="grid-2" style="margin-top:10px">
                  <label class="stack-sm"><span class="muted">Licencia VUC / Ref.</span><input v-model="formObra.no_licencia" class="input ct-mono" /></label>
                  <label class="stack-sm"><span class="muted">Cliente</span><input v-model="formObra.cliente" class="input" /></label>
                  <label class="stack-sm"><span class="muted">Supervisor</span><input v-model="formObra.supervisor" class="input" /></label>
                </div>
              </details>
              <div class="row" style="justify-content:flex-end;margin-top:8px">
                <button class="btn" @click="modalNuevaObra = false">Cancelar</button>
                <button class="btn btn-yellow" @click="crearNuevaObra">Crear obra</button>
              </div>
            </div>
          </div>
        </div>

        <!-- Modal Confirmar Eliminar Obra -->
        <div v-if="modalEliminarObra && obraActual" class="modal-backdrop" @click.self="modalEliminarObra = false">
          <div class="modal-box">
            <div class="modal-header">
              <span class="ct-display c-bad" style="font-size:17px">Eliminar obra</span>
              <button class="btn btn-sm" @click="modalEliminarObra = false">Cerrar</button>
            </div>
            <div class="modal-body stack-sm">
              <div class="banner-err">
                Esta acción eliminará permanentemente <strong>{{ obraActual.nombre }}</strong> junto con sus planos, visitas, dudas y elementos registrados. No se puede deshacer.
              </div>
              <label class="stack-sm">
                <span class="muted">Escribe <strong>{{ obraActual.nombre }}</strong> para confirmar:</span>
                <input v-model="confirmarEliminarTexto" class="input" :placeholder="obraActual.nombre" @keyup.enter="confirmarEliminarObra" />
              </label>
              <div class="row" style="justify-content:flex-end;margin-top:8px">
                <button class="btn" @click="modalEliminarObra = false">Cancelar</button>
                <button class="btn btn-danger" :disabled="eliminandoObra || confirmarEliminarTexto.trim().toLowerCase() !== String(obraActual.nombre || '').trim().toLowerCase()" @click="confirmarEliminarObra">
                  {{ eliminandoObra ? 'Eliminando...' : 'Eliminar definitivamente' }}
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- Modal Nuevo Punto Esclerometría -->
        <div v-if="modalEscl" class="modal-backdrop" @click.self="modalEscl = false">
          <div class="modal-box">
            <div class="modal-header">
              <span class="ct-display" style="font-size:17px">Nuevo Punto de Esclerometría</span>
              <button class="btn btn-sm" @click="modalEscl = false">Cerrar</button>
            </div>
            <div class="modal-body stack-sm">
              <div class="grid-2">
                <label class="stack-sm"><span class="muted">Elemento</span><input v-model="formEscl.elemento" class="input" placeholder="Ej. Columna C4" /></label>
                <label class="stack-sm"><span class="muted">Nivel / Bloque</span><input v-model="formEscl.nivel" class="input" placeholder="Ej. Nivel 2" /></label>
                <label class="stack-sm"><span class="muted">f'c equipo (kg/cm²)</span><input v-model="formEscl.fcEquipo" type="number" class="input ct-mono" /></label>
                <label class="stack-sm"><span class="muted">f'c diseño (kg/cm²)</span><input v-model="formEscl.fcDiseno" type="number" class="input ct-mono" /></label>
              </div>
              <label class="stack-sm">
                <span class="muted">10 lecturas de rebote Q (separadas por coma)</span>
                <input v-model="formEscl.lecturas" class="input ct-mono" placeholder="45, 46, 44, 47, 45, 46, 45, 44, 46, 45" />
              </label>
              <div class="row" style="justify-content:flex-end;margin-top:8px">
                <button class="btn" @click="modalEscl = false">Cancelar</button>
                <button class="btn btn-yellow" @click="guardarNuevoPuntoEscl">Calcular y guardar</button>
              </div>
            </div>
          </div>
        </div>

        <!-- Modal Bitácora CATDIC-CAMPO (.catdic-visita.json) -->
        <div v-if="modalBitacora" class="modal-backdrop" @click.self="modalBitacora = false">
          <div class="modal-box" style="max-width:740px">
            <div class="modal-header">
              <span class="ct-display" style="font-size:17px">Subir Bitácora de Obra · CATDIC Campo (.json)</span>
              <button class="btn btn-sm" @click="modalBitacora = false">Cerrar</button>
            </div>
            <div class="modal-body stack-sm">
              <div class="card-subtle row-between">
                <div style="font-size:12px">
                  <strong>Flujo CATDIC Campo → CATDIC Suite:</strong> exporta el archivo <code>.catdic-visita.json</code> desde tu celular/tablet en CATDIC Campo (v1, v2 o v3) y ábrelo aquí para previsualizar fotos, elementos y observaciones antes de importarlo.
                </div>
                <button class="btn btn-sm" @click="descargarBitacoraEjemplo">Descargar ejemplo v3</button>
              </div>

              <div class="row">
                <label class="btn btn-yellow" style="cursor:pointer">
                  Elegir archivo .catdic-visita.json
                  <input type="file" accept=".json" style="display:none" @change="seleccionarArchivoBitacora" />
                </label>
                <span v-if="bitacoraFile" class="ct-mono muted" style="font-size:12px">{{ bitacoraFile.name }}</span>
              </div>

              <div v-if="bitacoraError" class="banner-err">{{ bitacoraError }}</div>

              <div v-if="bitacoraPreview" class="stack-sm">
                <div class="grid-4" style="font-size:12px">
                  <div class="card-subtle"><div class="muted">Versión / Modo</div><strong class="ct-mono">v{{ bitacoraPreview.version }} · {{ bitacoraPreview.modo }}</strong></div>
                  <div class="card-subtle"><div class="muted">Fecha / Clase</div><strong class="ct-mono">{{ fmtFecha(bitacoraPreview.fecha) }} · {{ bitacoraPreview.clase }}</strong></div>
                  <div class="card-subtle"><div class="muted">Nivel</div><strong class="ct-mono">{{ bitacoraPreview.nivel }}</strong></div>
                  <div class="card-subtle"><div class="muted">Elementos</div><strong class="ct-mono">{{ bitacoraPreview.elementos.length }} ({{ bitacoraPreview.pesoKb }} KB)</strong></div>
                </div>
                <div class="card-subtle" style="font-size:12px">
                  <div><strong>Obra:</strong> {{ bitacoraPreview.obra }} · <strong>Supervisor:</strong> {{ bitacoraPreview.supervisores }} · <strong>Residente:</strong> {{ bitacoraPreview.ingCampo }}</div>
                  <div v-if="bitacoraPreview.observaciones" class="muted" style="margin-top:4px">{{ bitacoraPreview.observaciones }}</div>
                </div>
                <div class="table-wrap" style="max-height:240px;overflow-y:auto">
                  <table>
                    <thead><tr><th>Foto</th><th>Tipo / ID</th><th>Nivel</th><th>Ejes</th><th>Estado</th></tr></thead>
                    <tbody>
                      <tr v-for="el in bitacoraPreview.elementos" :key="el.idx">
                        <td><img v-if="el.thumb" :src="el.thumb" style="width:54px;height:38px;object-fit:cover;border-radius:4px;border:1px solid var(--line)" /><span v-else class="muted">—</span></td>
                        <td><strong>{{ el.tipo }} {{ el.id }}</strong><div class="ct-mono muted" style="font-size:11px">{{ el.fotosCount }} foto(s)</div></td>
                        <td class="ct-mono">{{ el.nivel }}</td>
                        <td class="ct-mono">{{ el.ejes }}</td>
                        <td><span class="pill" :class="pillClase(el.estado)">{{ el.estado }}</span></td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>

              <div class="row" style="justify-content:flex-end;margin-top:8px">
                <button class="btn" @click="modalBitacora = false">Cancelar</button>
                <button class="btn btn-yellow" :disabled="!bitacoraPreview || subiendoBitacora" @click="importarBitacoraConfirmada">
                  {{ subiendoBitacora ? 'Importando...' : 'Importar bitácora a esta obra' }}
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- Modal Subir Visita PDF/Fotos -->
        <div v-if="modalSubirVisita" class="modal-backdrop" @click.self="modalSubirVisita = false">
          <div class="modal-box">
            <div class="modal-header">
              <span class="ct-display" style="font-size:17px">Subir Visita (PDF / Fotos)</span>
              <button class="btn btn-sm" @click="modalSubirVisita = false">Cerrar</button>
            </div>
            <div class="modal-body stack-sm">
              <div class="grid-2">
                <label class="stack-sm"><span class="muted">Número de visita</span><input v-model="formVisita.numero" class="input ct-mono" placeholder="Ej. 15" /></label>
                <label class="stack-sm"><span class="muted">Fecha (DD/MM/AAAA)</span><input v-model="formVisita.fecha" class="input ct-mono" placeholder="09/12/2026" /></label>
                <label class="stack-sm"><span class="muted">Nivel</span><input v-model="formVisita.nivel" class="input" placeholder="Ej. Nivel 3" /></label>
                <label class="stack-sm">
                  <span class="muted">Clase</span>
                  <select v-model="formVisita.clase" class="input"><option>Parcial</option><option>Completivo</option></select>
                </label>
              </div>
              <label class="stack-sm"><span class="muted">Elementos inspeccionados</span><input v-model="formVisita.elementos" class="input" placeholder="Ej. Columnas C1-C4 y losa" /></label>
              <label class="stack-sm"><span class="muted">PDF de la visita</span><input id="vPdfInput" type="file" accept=".pdf" class="input" /></label>
              <label class="stack-sm"><span class="muted">Fotos (opcional)</span><input id="vFotosInput" type="file" accept="image/*" multiple class="input" /></label>
              <div class="row" style="justify-content:flex-end;margin-top:8px">
                <button class="btn" @click="modalSubirVisita = false">Cancelar</button>
                <button class="btn btn-yellow" @click="enviarFormularioVisita">Subir visita</button>
              </div>
            </div>
          </div>
        </div>

        <!-- Modal Radargrama GPR desde Supabase (gpr-escaneos) -->
        <div v-if="gprModal" class="modal-backdrop" @click.self="gprModal = null">
          <div class="modal-box" style="max-width:960px">
            <div class="modal-header">
              <div>
                <div class="row" style="gap:8px;flex-wrap:wrap">
                  <span class="ct-display" style="font-size:18px">Radargrama GPR #{{ gprModal.scanner_num }}</span>
                  <span class="pill ct-mono" :class="gprModal.modo === 'editado' ? 'pill-ok' : 'pill-info'">
                    {{ gprModal.modo === 'editado' ? 'Editado' : 'Original' }}
                  </span>
                  <span v-if="gprModal.codigo || gprModal.tipo" class="pill ct-mono">{{ [gprModal.tipo, gprModal.codigo].filter(Boolean).join(' · ') }}</span>
                </div>
                <div class="ct-mono muted" style="font-size:11.5px;margin-top:3px">
                  {{ [gprModal.visita, gprModal.nivel, gprModal.ejes_texto ? ('Ejes: ' + gprModal.ejes_texto) : ''].filter(Boolean).join(' · ') }}
                </div>
              </div>
              <div class="row" style="gap:6px">
                <template v-if="gprModal.gpr && gprModal.gpr.tiene_editado">
                  <button class="btn btn-sm" :class="{ 'btn-yellow': gprModal.modo === 'editado' }" @click="gprModal.modo = 'editado'; gprModal.errorImg = false">Editado</button>
                  <button class="btn btn-sm" :class="{ 'btn-yellow': gprModal.modo === 'original' }" @click="gprModal.modo = 'original'; gprModal.errorImg = false">Original</button>
                </template>
                <button class="btn btn-sm" @click="gprModal = null">Cerrar</button>
              </div>
            </div>
            <div class="modal-body stack-sm">
              <div style="text-align:center;background:#0f1412;border:1px solid var(--line);border-radius:8px;padding:8px;min-height:220px;display:flex;align-items:center;justify-content:center">
                <img v-if="!gprModal.errorImg" :key="rutaImagenModalGpr() + '_' + gprNubeCacheBuster" :src="urlArchivoCampoNube(rutaImagenModalGpr(), 'gpr-escaneos', true)" :alt="'Radargrama GPR #' + gprModal.scanner_num" style="max-width:100%;max-height:62vh;object-fit:contain;border-radius:4px;display:block" @error="gprModal.errorImg = true" />
                <div v-else class="muted" style="padding:24px;font-size:13px">No se pudo cargar la imagen <code>{{ rutaImagenModalGpr() }}</code> desde Supabase Storage.</div>
              </div>

              <div v-if="gprModal.ficha" class="card-subtle" style="font-size:12px">
                <div class="grid-4" style="gap:8px">
                  <div v-if="gprModal.ficha.proyecto_gpr"><span class="muted">Proyecto GPR:</span><div class="ct-mono"><strong>{{ gprModal.ficha.proyecto_gpr }}</strong></div></div>
                  <div v-if="gprModal.ficha.created"><span class="muted">Fecha escaneo:</span><div class="ct-mono">{{ fmtFecha(gprModal.ficha.created) }}</div></div>
                  <div v-if="gprModal.ficha.length_m != null"><span class="muted">Longitud:</span><div class="ct-mono">{{ fmtNum(gprModal.ficha.length_m, 2) }} m</div></div>
                  <div v-if="gprModal.gpr.profundidad_max_cm != null || gprModal.ficha.max_depth_m != null"><span class="muted">Profundidad máx.:</span><div class="ct-mono">{{ gprModal.gpr.profundidad_max_cm != null ? (fmtNum(gprModal.gpr.profundidad_max_cm, 1) + ' cm') : (fmtNum(Number(gprModal.ficha.max_depth_m) * 100, 1) + ' cm') }}</div></div>
                  <div v-if="gprModal.ficha.er != null"><span class="muted">εr:</span><div class="ct-mono">{{ fmtNum(gprModal.ficha.er, 2) }}</div></div>
                  <div v-if="gprModal.ficha.gain != null"><span class="muted">Ganancia:</span><div class="ct-mono">{{ fmtNum(gprModal.ficha.gain, 1) }} dB</div></div>
                  <div v-if="gprModal.ficha.tgc != null"><span class="muted">TGC:</span><div class="ct-mono">{{ fmtNum(gprModal.ficha.tgc, 2) }} dB/ns</div></div>
                  <div v-if="gprModal.ficha.sensor"><span class="muted">Equipo:</span><div class="ct-mono">{{ gprModal.ficha.sensor }}</div></div>
                </div>
                <div v-if="gprModal.ficha.edicion && (gprModal.ficha.edicion.autor || gprModal.ficha.edicion.guardado)" class="ct-mono muted" style="margin-top:8px;padding-top:6px;border-top:1px solid var(--line);font-size:11px">
                  Edición: {{ gprModal.ficha.edicion.autor || '—' }}<span v-if="gprModal.ficha.edicion.guardado"> · {{ gprModal.ficha.edicion.guardado }}</span>
                </div>
              </div>
              <div v-else-if="gprModal.cargandoFicha" class="ct-mono muted" style="font-size:11.5px">Cargando ficha técnica del escaneo…</div>
              <div v-if="gprModal.gpr && gprModal.gpr.notas_tecnicas" class="card-subtle" style="font-size:12px">
                <strong>Notas técnicas:</strong> {{ gprModal.gpr.notas_tecnicas }}
              </div>

              <div class="row-between" style="margin-top:4px;flex-wrap:wrap;gap:8px">
                <div class="row" style="gap:6px">
                  <a :href="urlArchivoCampoNube(rutaImagenModalGpr(), 'gpr-escaneos', true)" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Abrir imagen ↗</a>
                  <button v-if="esLevantamiento" class="btn btn-sm btn-yellow" @click="editarDesdeModalGpr">Editar barras en Visor GPR</button>
                </div>
                <div class="row" style="gap:6px">
                  <button v-if="visorExterno.disponible && urlVisorEscaneo(gprModal.scanner_num) && esLevantamiento" class="btn btn-sm btn-subtle" @click="abrirEscaneoEnVisor(gprModal.scanner_num)">Visor local (PC)</button>
                  <a v-if="visorExterno.disponible && urlVisorEscaneo(gprModal.scanner_num)" :href="urlVisorEscaneo(gprModal.scanner_num)" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Visor PC ↗</a>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- Modal Nueva Corrección -->
        <div v-if="modalCorr" class="modal-backdrop" @click.self="modalCorr = false">
          <div class="modal-box">
            <div class="modal-header">
              <span class="ct-display" style="font-size:17px">Registrar Corrección de Informe</span>
              <button class="btn btn-sm" @click="modalCorr = false">Cerrar</button>
            </div>
            <div class="modal-body stack-sm">
              <label class="stack-sm"><span class="muted">Informe</span><input v-model="formCorr.informe" class="input" placeholder="Ej. STP-MIVED_V12_v1.pdf" /></label>
              <label class="stack-sm"><span class="muted">Qué se corrige *</span><textarea v-model="formCorr.que" rows="2" class="input"></textarea></label>
              <div class="grid-2">
                <label class="stack-sm"><span class="muted">Dónde (página / elemento)</span><input v-model="formCorr.donde" class="input" /></label>
                <label class="stack-sm"><span class="muted">Pedido por</span><input v-model="formCorr.pedidoPor" class="input" /></label>
              </div>
              <div class="row" style="justify-content:flex-end;margin-top:8px">
                <button class="btn" @click="modalCorr = false">Cancelar</button>
                <button class="btn btn-yellow" @click="guardarNuevaCorreccion">Guardar</button>
              </div>
            </div>
          </div>
        </div>

        <!-- Barra superior -->
        <header class="topbar">
          <div class="topbar-left">
            <button class="btn btn-icon" title="Mostrar u ocultar barra lateral" @click="sidebarColapsada = !sidebarColapsada">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M3 12h18M3 18h18"/></svg>
            </button>
            <button class="brand-btn" @click="irGlobal('obras')">
              <img class="brand-logo" src="img/logo-catdic.jpg" alt="CATDIC" />
              <div>
                <div class="ct-display brand-title">CATDIC Suite</div>
                <div class="brand-sub">Supervisión STP · Levantamientos · Visor GPR · Campo v3</div>
              </div>
            </button>
          </div>
          <div class="topbar-right">
            <button class="btn btn-subtle btn-sm" @click="abrirCmd">Buscar / Acción <span class="ct-mono muted">Ctrl K</span></button>
            <button class="btn btn-subtle btn-sm" @click="toggleDark">{{ dark ? 'Modo claro' : 'Modo oscuro' }}</button>
            <button v-if="!panelDer.abierto" class="btn btn-sm" @click="panelDer.abierto = true">Panel</button>
            <span v-if="nombreUsuario" class="pill ct-mono">{{ nombreUsuario }}</span>
          </div>
        </header>

        <!-- Cuerpo 3 columnas: Barra Izquierda + Contenido + Barra Derecha -->
        <div class="workspace">
          <!-- Barra Lateral Izquierda -->
          <aside v-if="!sidebarColapsada" class="sidebar-left">
            <div class="stack-sm">
              <nav class="nav-group">
                <button class="nav-item" :class="{ active: vista === 'obras' }" @click="irGlobal('obras')">
                  <span>Presentación de Obras</span>
                  <span class="ct-mono">{{ proyectos.length }}</span>
                </button>
                <button class="nav-item" :class="{ active: vista === 'campo' }" @click="irGlobal('campo')">
                  <span>Cola y Campo v3</span>
                  <span class="ct-mono">{{ (tablero.visitas || []).length }}</span>
                </button>
                <button class="nav-item" :class="{ active: vista === 'semanal' }" @click="irGlobal('semanal')">
                  <span>Reporte Semanal</span>
                  <span class="ct-mono">PDF</span>
                </button>
              </nav>

              <div class="nav-label">Tus Obras</div>
              <div class="nav-group">
                <button v-for="p in proyectos" :key="p.id" class="obra-nav-item" :class="{ active: vista === 'obra' && obraId === p.id }" @click="abrirObra(p.id, 'progreso')">
                  <div class="obra-nav-top">
                    <span>{{ p.nombre }}</span>
                    <span class="ct-mono">{{ progresoDeObra(p) }}%</span>
                  </div>
                  <div class="obra-nav-sub">
                    <span class="ct-mono" :class="{ 'c-info': tipoDeObra(p) === 'levantamiento' }">
                      {{ tipoDeObra(p) === 'levantamiento' ? 'LEV · GPR' : (metricaDeObra(p) === 'edificios' ? 'SUP · Edif.' : 'SUP · Pisos') }}
                    </span>
                    <span v-if="dudasDeProyecto(p.id)" class="ct-mono c-warn" style="font-weight:700">{{ dudasDeProyecto(p.id) }} duda</span>
                    <span v-else class="c-ok">OK</span>
                  </div>
                </button>
              </div>
            </div>

            <div class="side-footer">
              <div class="ct-mono c-ok">● API CATDIC Conectada</div>
              <div class="row-between" style="margin-top:4px">
                <button class="btn btn-sm btn-subtle" @click="recargarTodo">Refrescar</button>
                <button class="btn btn-sm" @click="cerrarSesion">Salir</button>
              </div>
            </div>
          </aside>

          <!-- Área Principal -->
          <main class="main-area">
            <div v-if="errorGlobal" class="banner-err stack-sm">
              <div>{{ errorGlobal }}</div>
              <div><button class="btn btn-sm" @click="iniciar">Reintentar</button></div>
            </div>

            <div v-else-if="cargando" class="card muted">Cargando datos de CATDIC Suite...</div>

            <!-- 1. PRESENTACIÓN DE LAS OBRAS (PRIMERA PÁGINA) -->
            <div v-else-if="vista === 'obras'" class="fade-in stack">
              <div class="page-head">
                <div>
                  <div class="kicker ct-mono">CATDIC Suite · Portafolio en vivo</div>
                  <h1 class="ct-display page-title">Presentación de las Obras</h1>
                </div>
                <div class="row">
                  <button class="btn" :class="{ 'btn-yellow': filtroObras === 'todas' }" @click="filtroObras = 'todas'">Todas ({{ proyectos.length }})</button>
                  <button class="btn" :class="{ 'btn-yellow': filtroObras === 'supervision' }" @click="filtroObras = 'supervision'">Supervisión</button>
                  <button class="btn" :class="{ 'btn-yellow': filtroObras === 'levantamiento' }" @click="filtroObras = 'levantamiento'">Levantamiento + GPR</button>
                  <button class="btn btn-yellow" @click="modalNuevaObra = true">+ Nueva obra</button>
                </div>
              </div>

              <div class="grid-4">
                <div class="card"><div class="kpi-label">Obras activas</div><div class="ct-display kpi-val">{{ proyectos.length }}</div></div>
                <div class="card"><div class="kpi-label">Visitas en cola</div><div class="ct-display kpi-val c-info">{{ tablero.stats.visitas_en_cola || 0 }}</div></div>
                <div class="card"><div class="kpi-label">Dudas abiertas</div><div class="ct-display kpi-val" :class="dudas.length ? 'c-warn' : 'c-ok'">{{ dudas.length }}</div></div>
                <div class="card"><div class="kpi-label">Órdenes abiertas</div><div class="ct-display kpi-val">{{ tablero.stats.ordenes_abiertas || 0 }}</div></div>
              </div>

              <div v-if="proyectosFiltrados.length" class="grid-3">
                <article v-for="p in proyectosFiltrados" :key="p.id" class="card card-clickable stack" style="justify-content:space-between">
                  <div class="stack-sm">
                    <div class="row">
                      <span class="tag-type ct-mono" :style="tipoDeObra(p) === 'levantamiento' ? 'background:var(--info-soft);color:var(--info)' : 'background:var(--accent-soft);color:var(--ink)'">
                        {{ tipoDeObra(p) === 'levantamiento' ? 'LEVANTAMIENTO + GPR' : 'SUPERVISIÓN STP' }}
                      </span>
                      <span class="ct-mono muted" style="font-size:11.5px">{{ metricaDeObra(p) === 'edificios' ? 'Por edificios' : 'Por pisos' }}</span>
                    </div>
                    <div>
                      <h2 class="ct-display" style="font-size:21px;margin:2px 0 0;line-height:1.15">{{ p.nombre }}</h2>
                      <div class="muted" style="font-size:12px;margin-top:2px">{{ p.cliente || 'Cliente sin registrar' }} {{ p.no_licencia ? '· ' + p.no_licencia : '' }}</div>
                    </div>

                    <div class="stack-sm" style="gap:5px;margin-top:6px">
                      <div class="row-between" style="font-size:12px">
                        <span class="muted">{{ metricaDeObra(p) === 'edificios' ? 'Avance por edificios' : 'Avance por pisos' }}</span>
                        <span class="ct-mono" style="font-weight:700">{{ progresoDeObra(p) }}%</span>
                      </div>
                      <div class="progress-track">
                        <div class="progress-fill" :style="{ width: progresoDeObra(p) + '%', background: progresoDeObra(p) >= 80 ? 'var(--ok)' : 'var(--accent)' }"></div>
                      </div>
                    </div>

                    <div class="divider" style="margin-top:8px"></div>
                    <div class="grid-3" style="gap:8px;font-size:12px">
                      <div><div class="muted">Visitas</div><div class="ct-mono" style="font-weight:700">{{ visitasDeProyecto(p.id) }}</div></div>
                      <div><div class="muted">Plano</div><div class="ct-mono" style="font-weight:700">{{ (tablero.planos_vigentes && tablero.planos_vigentes[p.id]) ? 'Vigente' : 'Sin plano' }}</div></div>
                      <div><div class="muted">Dudas</div><div class="ct-mono" :class="dudasDeProyecto(p.id) ? 'c-warn' : 'c-ok'" style="font-weight:700">{{ dudasDeProyecto(p.id) }}</div></div>
                    </div>
                  </div>

                  <div class="row" style="padding-top:10px;border-top:1px solid var(--line)">
                    <button class="btn btn-yellow" style="flex:1" @click="abrirObra(p.id, 'progreso')">Abrir obra</button>
                    <button v-if="tipoDeObra(p) === 'levantamiento'" class="btn btn-subtle" @click="abrirObra(p.id, 'gpr')">Visor GPR</button>
                    <button v-else class="btn btn-subtle" @click="abrirObra(p.id, 'visitas')">Visitas</button>
                  </div>
                </article>
              </div>
              <div v-else class="card muted" style="text-align:center;padding:30px">No hay obras en este filtro.</div>
            </div>

            <!-- 2. COLA GLOBAL Y ENTRADAS CAMPO -->
            <div v-else-if="vista === 'campo'" class="fade-in stack">
              <div class="page-head">
                <div>
                  <h1 class="ct-display page-title">Cola de Visitas y Entradas CATDIC Campo</h1>
                  <div class="muted">Todas las visitas sincronizadas o recibidas desde CATDIC Campo v1/v2/v3.</div>
                </div>
                <div class="row">
                  <button class="btn" @click="sincronizarDropbox">Sincronizar Dropbox</button>
                  <button class="btn btn-yellow" @click="procesarCola">Procesar cola</button>
                </div>
              </div>
              <div class="stack-sm">
                <div v-for="v in (tablero.visitas || []).slice().reverse()" :key="v.id" class="card card-clickable row-between" @click="abrirObra(v.proyecto_id, 'visitas')">
                  <div>
                    <div class="ct-mono muted" style="font-size:11.5px">{{ v.proyecto_id }} · Visita {{ v.numero || '—' }} · {{ fmtFecha(v.fecha_visita) }}</div>
                    <div style="font-weight:600;margin-top:2px">{{ v.nombre_carpeta || 'Visita registrada' }}</div>
                  </div>
                  <span class="pill" :class="pillClase(v.estado)">{{ v.estado }}</span>
                </div>
                <div v-if="!(tablero.visitas || []).length" class="card muted" style="text-align:center">No hay visitas registradas todavía.</div>
              </div>
            </div>

            <!-- 3. REPORTE SEMANAL REAL -->
            <div v-else-if="vista === 'semanal'" class="fade-in stack">
              <div class="page-head no-print">
                <div>
                  <h1 class="ct-display page-title">Reporte Semanal</h1>
                  <div class="muted">Generado únicamente con fechas reales registradas en la base de datos.</div>
                </div>
                <div class="row">
                  <input type="date" v-model="semanalDesde" class="input" style="width:auto" />
                  <input type="date" v-model="semanalHasta" class="input" style="width:auto" />
                  <button class="btn" @click="cargarSemanal">Consultar</button>
                  <button class="btn btn-yellow" @click="imprimirPagina">Imprimir / PDF</button>
                </div>
              </div>

              <article v-if="semanal" class="card stack" style="padding:22px">
                <div class="row-between" style="border-bottom:2px solid var(--line);padding-bottom:12px">
                  <div>
                    <h2 class="ct-display" style="font-size:22px;margin:0">Reporte Semanal de Ingeniería</h2>
                    <div class="ct-mono muted" style="font-size:12px">Del {{ fmtFecha(semanal.desde) }} al {{ fmtFecha(semanal.hasta) }}</div>
                  </div>
                  <span v-if="nombreUsuario" class="ct-mono muted">{{ nombreUsuario }}</span>
                </div>

                <div class="grid-4">
                  <div class="card-subtle"><div class="ct-display kpi-val">{{ semanal.resumen.obras_visibles }}</div><div class="kpi-label">Obras visibles</div></div>
                  <div class="card-subtle"><div class="ct-display kpi-val">{{ semanal.resumen.obras_con_movimiento }}</div><div class="kpi-label">Con visitas esta semana</div></div>
                  <div class="card-subtle"><div class="ct-display kpi-val c-info">{{ semanal.resumen.visitas_semana }}</div><div class="kpi-label">Visitas en el rango</div></div>
                  <div class="card-subtle"><div class="ct-display kpi-val" :class="semanal.resumen.dudas_abiertas_total ? 'c-warn' : 'c-ok'">{{ semanal.resumen.dudas_abiertas_total }}</div><div class="kpi-label">Dudas abiertas</div></div>
                </div>

                <div class="stack-sm">
                  <h3 class="ct-display" style="font-size:16px;margin:4px 0">Detalle por Obra</h3>
                  <div v-for="ob in semanal.obras" :key="ob.id" class="card-subtle stack-sm" style="gap:4px">
                    <div class="row-between">
                      <strong>{{ ob.nombre }}</strong>
                      <span class="ct-mono" style="font-size:12px">{{ ob.visitas_semana.length }} visita(s) en semana · {{ ob.dudas_abiertas }} duda(s) abierta(s)</span>
                    </div>
                    <div v-for="vs in ob.visitas_semana" :key="vs.id" class="ct-mono muted" style="font-size:12px">
                      • {{ fmtFecha(vs.fecha_visita) }} — Visita {{ vs.numero || '' }} {{ vs.nombre_carpeta || '' }} [{{ vs.estado }}]
                    </div>
                    <div v-if="!ob.visitas_semana.length" class="muted" style="font-size:12px">Sin visitas registradas en estas fechas (total acumulado: {{ ob.total_visitas_obra }}).</div>
                  </div>
                </div>

                <div class="stack-sm">
                  <label class="kicker">Notas para la próxima semana</label>
                  <textarea v-model="semanalNotas" rows="3" class="input" placeholder="Anota prioridades de campo o entrega antes de imprimir..."></textarea>
                </div>
              </article>
            </div>

            <!-- 4. VISTA DE OBRA INDIVIDUAL -->
            <div v-else-if="vista === 'obra' && obraActual" class="fade-in">
              <div class="page-head">
                <div>
                  <div class="row muted" style="font-size:12px">
                    <button @click="irGlobal('obras')" style="text-decoration:underline">Obras</button>
                    <span>/</span>
                    <span class="ct-mono">{{ obraActual.tipo_servicio || 'Obra CATDIC' }}</span>
                    <span v-if="obraActual.no_licencia" class="ct-mono">· {{ obraActual.no_licencia }}</span>
                  </div>
                  <h1 class="ct-display page-title">{{ obraActual.nombre }}</h1>
                </div>
                <div class="row">
                  <button v-if="esLevantamiento" class="btn" @click="cambiarTabObra('gpr')">Visor GPR</button>
                  <button class="btn btn-yellow" @click="abrirCmd">+ Acción rápida <span class="ct-mono" style="opacity:0.8">Ctrl K</span></button>
                </div>
              </div>

              <!-- Pestañas ordenadas por prioridad real (Planos en Configuración; Dudas dentro de Visitas) -->
              <nav class="tabs">
                <button v-for="t in pestanasObra" :key="t[0]" class="tab-btn" :class="{ active: obraTab === t[0] }" @click="cambiarTabObra(t[0])">
                  <span>{{ t[1] }}</span>
                  <span class="tab-meta ct-mono">{{ t[2] }}</span>
                </button>
              </nav>

              <!-- TAB: PROGRESO -->
              <div v-if="obraTab === 'progreso' && estadoActual" class="fade-in stack">
                <div class="card row-between">
                  <div>
                    <div class="muted" style="font-size:12px">Progreso de la obra ({{ estadoActual.metrica_tipo === 'edificios' ? 'Por edificios / bloques' : 'Por pisos · Torre' }})</div>
                    <div class="row" style="align-items:baseline;gap:12px;margin-top:2px">
                      <span class="ct-display" style="font-size:32px;line-height:1">{{ progresoDeObra(obraActual) }}%</span>
                      <span class="muted">{{ visitasObra.length }} visita(s) · {{ dudasObra.length }} duda(s) abierta(s)</span>
                    </div>
                  </div>
                  <button class="btn btn-subtle" @click="cambiarTabObra('config')">Cambiar métrica</button>
                </div>

                <!-- Bloque especial Levantamiento (5.1 - 5.4 e Insumos) -->
                <div v-if="esLevantamiento" class="grid-2">
                  <div class="card stack-sm">
                    <div class="row-between">
                      <span class="ct-display" style="font-size:16px">Alcance Levantamiento (clic para avanzar)</span>
                      <button class="btn btn-yellow btn-sm" @click="cambiarTabObra('gpr')">Abrir Visor GPR</button>
                    </div>
                    <div class="grid-4" style="gap:8px">
                      <button v-for="sec in [['visual','5.1 Visual'],['dimensional','5.2 Dim.'],['estructural','5.3 GPR'],['esclerometria','5.4 Escl.']]" :key="sec[0]" class="card-subtle" style="text-align:center" @click="ciclarAlcanceLev(sec[0])">
                        <div style="font-weight:600;font-size:12px">{{ sec[1] }}</div>
                        <div class="ct-mono" :class="(estadoActual.alcance_lev && estadoActual.alcance_lev[sec[0]] === 'Listo') ? 'c-ok' : 'c-warn'" style="font-size:11px;margin-top:3px;font-weight:700">
                          {{ (estadoActual.alcance_lev && estadoActual.alcance_lev[sec[0]]) || 'Pendiente' }}
                        </div>
                      </button>
                    </div>
                  </div>
                  <div class="card stack-sm">
                    <span class="ct-display" style="font-size:16px">Insumos del Bloque (clic para marcar)</span>
                    <div class="grid-2" style="gap:6px;font-size:12px">
                      <button v-for="ins in (estadoActual.insumos_lev || [])" :key="ins.clave" class="card-subtle row-between" style="padding:7px 10px;text-align:left" @click="alternarInsumoLev(ins.clave)">
                        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ ins.nombre }}</span>
                        <span class="ct-mono" :class="ins.ok ? 'c-ok' : 'c-warn'" style="font-weight:700">{{ ins.ok ? 'OK' : 'Falta' }}</span>
                      </button>
                    </div>
                  </div>
                </div>

                <!-- Métrica POR PISOS (Torre) -->
                <div v-if="estadoActual.metrica_tipo !== 'edificios'" class="stack-sm">
                  <div class="table-wrap">
                    <div class="table-head-bar">
                      <strong>Matriz de avance por pisos (clic en una fila para editar en la barra lateral derecha)</strong>
                      <div class="row">
                        <input v-model="nuevoPisoNombre" class="input" style="width:140px;padding:4px 8px" placeholder="Nuevo nivel..." @keyup.enter="agregarPiso" />
                        <button class="btn btn-yellow btn-sm" @click="agregarPiso">+ Nivel</button>
                      </div>
                    </div>
                    <table v-if="(estadoActual.pisos || []).length">
                      <thead>
                        <tr>
                          <th>Nivel</th>
                          <th v-if="!esLevantamiento">Fund.</th>
                          <th v-if="!esLevantamiento">Verticales</th>
                          <th v-if="!esLevantamiento">Losas</th>
                          <th v-if="!esLevantamiento">Escaleras</th>
                          <th v-if="esLevantamiento">5.1 Visual</th>
                          <th v-if="esLevantamiento">5.2 Dim.</th>
                          <th v-if="esLevantamiento">5.3 GPR</th>
                          <th v-if="esLevantamiento">5.4 Escl.</th>
                          <th style="text-align:right">Avance</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="p in estadoActual.pisos" :key="p.nivel" class="row-click" @click="panelDer = { abierto: true, tipo: 'piso', payload: Object.assign({}, p) }">
                          <td class="ct-mono" style="font-weight:700">{{ p.nivel }}</td>
                          <template v-if="!esLevantamiento">
                            <td class="ct-mono">{{ p.fund }}</td><td class="ct-mono">{{ p.vert }}</td><td class="ct-mono">{{ p.losa }}</td><td class="ct-mono">{{ p.esc }}</td>
                          </template>
                          <template v-else>
                            <td class="ct-mono">{{ p.visual }}</td><td class="ct-mono">{{ p.dim }}</td><td class="ct-mono">{{ p.gpr }}</td><td class="ct-mono">{{ p.escl }}</td>
                          </template>
                          <td style="text-align:right">
                            <div class="row" style="justify-content:flex-end;flex-wrap:nowrap">
                              <div class="progress-track" style="width:76px"><div class="progress-fill" :style="{ width: (p.pct || 0) + '%', background: p.pct >= 100 ? 'var(--ok)' : 'var(--accent)' }"></div></div>
                              <span class="ct-mono" style="width:36px;text-align:right;font-weight:700">{{ p.pct || 0 }}%</span>
                            </div>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                    <div v-else style="padding:26px;text-align:center" class="stack-sm">
                      <div class="muted">Todavía no has definido los pisos de esta obra (nunca inventamos niveles).</div>
                      <div><button class="btn btn-yellow" @click="agregarPlantillaTorre">Crear estructura base (S-1 a Techo)</button></div>
                    </div>
                  </div>
                </div>

                <!-- Métrica POR EDIFICIOS / BLOQUES -->
                <div v-else class="stack-sm">
                  <div class="card row-between">
                    <strong>Edificios / Bloques del proyecto</strong>
                    <div class="row">
                      <input v-model="nuevoEdifCodigo" class="input" style="width:130px" placeholder="Ej. Edificio H2" />
                      <input v-model="nuevoEdifNombre" class="input" style="width:180px" placeholder="Descripción..." />
                      <button class="btn btn-yellow btn-sm" @click="agregarEdificio">+ Edificio</button>
                    </div>
                  </div>
                  <div v-if="(estadoActual.edificios || []).length" class="grid-2">
                    <div v-for="ed in estadoActual.edificios" :key="ed.codigo" class="card card-clickable stack-sm" @click="panelDer = { abierto: true, tipo: 'edificio', payload: Object.assign({}, ed) }">
                      <div class="row-between">
                        <div>
                          <div class="ct-display" style="font-size:20px">{{ ed.codigo }}</div>
                          <div class="muted" style="font-size:12px">{{ ed.nombre }}</div>
                        </div>
                        <span class="ct-mono" style="font-weight:700;font-size:15px">{{ ed.avance || 0 }}%</span>
                      </div>
                      <div class="progress-track"><div class="progress-fill" :style="{ width: (ed.avance || 0) + '%', background: ed.avance >= 100 ? 'var(--ok)' : 'var(--accent)' }"></div></div>
                      <div class="row-between ct-mono muted" style="font-size:12px"><span>{{ ed.pisosListos }}</span><span>{{ ed.estado }}</span></div>
                    </div>
                  </div>
                  <div v-else class="card muted" style="text-align:center;padding:24px">Agrega el primer edificio o bloque arriba (ej. H2, H5).</div>
                </div>
              </div>

              <!-- TAB: VISOR GPR (EDITOR EN LA NUBE SUPABASE + VISOR LOCAL PC + CSV RÁPIDO) -->
              <div v-if="obraTab === 'gpr'" class="fade-in stack">
                <div class="card row-between" style="flex-wrap:wrap;gap:8px">
                  <div class="row" style="flex-wrap:wrap;gap:6px">
                    <span class="tag-type ct-mono" style="background:var(--accent);color:var(--accent-ink)">VISOR GPR · PROCEQ</span>
                    <button class="btn btn-sm" :class="gprVistaModo === 'nube' ? 'btn-yellow' : 'btn-subtle'" @click="gprVistaModo = 'nube'; $nextTick(dibujarEditorGprNube)">
                      Editor Nube ({{ gprNubeEscaneos.length }})
                    </button>
                    <button v-if="visorExterno.disponible" class="btn btn-sm" :class="gprVistaModo === 'completo' ? 'btn-yellow' : 'btn-subtle'" @click="gprVistaModo = 'completo'">
                      Visor Local (PC)
                    </button>
                    <button class="btn btn-sm" :class="gprVistaModo === 'rapido' ? 'btn-yellow' : 'btn-subtle'" @click="gprVistaModo = 'rapido'; $nextTick(dibujarGpr)">
                      Abrir CSV local
                    </button>
                  </div>
                  <div class="row" style="gap:6px">
                    <span v-if="visorEscaneoSel && gprVistaModo === 'completo'" class="pill ct-mono pill-ok">Escaneo #{{ visorEscaneoSel }}<template v-if="visorVisitaSel"> · {{ visorVisitaSel }}</template> <button style="margin-left:4px;font-weight:700" title="Ver toda la obra" @click="visorEscaneoSel = ''; visorVisitaSel = ''">×</button></span>
                    <a v-if="visorExterno.disponible && gprVistaModo === 'completo'" :href="visorIframeUrl" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Abrir visor PC ↗</a>
                    <button class="btn btn-sm btn-subtle" @click="obraActual && cargarGprNube(obraActual.id); cargarCatalogoGpr()">↻ Actualizar</button>
                  </div>
                </div>

                <!-- MODO 0 (PRINCIPAL EN RENDER): EDITOR GPR EN LA NUBE (SUPABASE) -->
                <div v-if="gprVistaModo === 'nube'" class="stack">
                  <div v-if="gprNubeCargando && !gprNubeEscaneos.length" class="card muted" style="padding:28px;text-align:center">Cargando radargramas de la obra desde Supabase…</div>

                  <div v-else-if="gprNubeEscaneos.length" style="display:grid;grid-template-columns:280px minmax(0,1fr);gap:14px;align-items:start">
                    <!-- Lista izquierda: visitas + buscador + escaneos -->
                    <div class="card stack-sm" style="padding:12px">
                      <input v-model="gprNubeFiltro" class="input" placeholder="Buscar # escáner, código, tipo..." />
                      <div v-if="gprNubeVisitas.length > 1" class="row" style="flex-wrap:wrap;gap:4px">
                        <button class="pill ct-mono" style="cursor:pointer;border:0" :style="!gprNubeVisitaFiltro ? 'background:var(--accent);color:var(--accent-ink)' : ''" @click="gprNubeVisitaFiltro = ''">Todas ({{ gprNubeEscaneos.length }})</button>
                        <button v-for="vs in gprNubeVisitas" :key="vs.nombre" class="pill ct-mono" style="cursor:pointer;border:0" :style="gprNubeVisitaFiltro === vs.nombre ? 'background:var(--accent);color:var(--accent-ink)' : ''" @click="gprNubeVisitaFiltro = vs.nombre">{{ vs.nombre }} ({{ vs.total }})</button>
                      </div>
                      <div class="stack-sm" style="max-height:680px;overflow-y:auto;padding-right:2px;gap:6px">
                        <button v-for="sc in gprNubeFiltrados" :key="sc.id" class="card-subtle card-clickable" style="text-align:left;padding:9px 10px" :style="gprNubeSel && gprNubeSel.id === sc.id ? 'border-color:var(--accent);background:var(--accent-soft)' : ''" @click="seleccionarEscaneoGprNube(sc)">
                          <div class="row-between">
                            <strong class="ct-mono">#{{ sc.scanner_num }}</strong>
                            <span class="pill ct-mono" :class="sc.tiene_editado ? 'pill-ok' : ''" style="font-size:10px">{{ sc.tiene_editado ? 'Editado' : 'Original' }}</span>
                          </div>
                          <div style="font-size:11.5px;margin-top:3px;font-weight:500" v-if="sc.elemento">
                            {{ [sc.elemento.tipo, sc.elemento.codigo].filter(Boolean).join(' · ') }}
                            <span v-if="sc.elemento.nivel" class="muted"> · {{ sc.elemento.nivel }}</span>
                          </div>
                          <div class="ct-mono muted" style="font-size:10.5px;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{{ sc.visita_nombre }}</div>
                        </button>
                        <div v-if="!gprNubeFiltrados.length" class="muted" style="padding:14px;text-align:center;font-size:12px">Sin coincidencias.</div>
                      </div>
                    </div>

                    <!-- Editor interactivo derecha -->
                    <div v-if="gprNubeSel" class="stack">
                      <div class="card row-between" style="flex-wrap:wrap;gap:8px">
                        <div>
                          <div class="row" style="gap:6px;flex-wrap:wrap">
                            <strong class="ct-display" style="font-size:18px">GPR #{{ gprNubeSel.scanner_num }}</strong>
                            <span v-if="gprNubeSel.elemento" class="pill ct-mono">{{ [gprNubeSel.elemento.tipo, gprNubeSel.elemento.codigo].filter(Boolean).join(' · ') }}</span>
                            <span class="pill ct-mono" :class="gprNubeSel.tiene_editado ? 'pill-ok' : 'pill-info'">{{ gprNubeSel.tiene_editado ? 'Tiene edición' : 'Solo original' }}</span>
                            <span v-if="gprNubeMatriz" class="pill ct-mono pill-ok" title="Matriz .npz cargada: εr, Ganancia y TGC recalculan la señal real">Matriz activa</span>
                          </div>
                          <div class="ct-mono muted" style="font-size:11.5px;margin-top:2px">
                            {{ gprNubeSel.visita_nombre }}<template v-if="gprNubeSel.elemento && gprNubeSel.elemento.ejes_texto"> · Ejes: {{ gprNubeSel.elemento.ejes_texto }}</template><template v-if="gprNubeFicha && gprNubeFicha.proyecto_gpr"> · {{ gprNubeFicha.proyecto_gpr }}</template>
                          </div>
                        </div>
                        <div class="row" style="gap:6px;flex-wrap:wrap">
                          <button class="btn btn-sm" :class="gprNubeSubModo === 'editar' ? 'btn-yellow' : 'btn-subtle'" @click="gprNubeSubModo = 'editar'; $nextTick(dibujarEditorGprNube)">Editor interactivo</button>
                          <button v-if="gprNubeSel.tiene_editado" class="btn btn-sm" :class="gprNubeSubModo === 'editado' ? 'btn-yellow' : 'btn-subtle'" @click="gprNubeSubModo = 'editado'">Ver editado guardado</button>
                          <button class="btn btn-sm" :class="gprNubeSubModo === 'original' ? 'btn-yellow' : 'btn-subtle'" @click="gprNubeSubModo = 'original'">Ver original</button>
                        </div>
                      </div>

                      <!-- Sub-vista: Editor interactivo sobre Canvas 1600x960 -->
                      <div v-if="gprNubeSubModo === 'editar'" class="stack">
                        <div class="grid-4">
                          <div class="card"><div class="kpi-label">Barras marcadas</div><div class="ct-display kpi-val">{{ gprNubeCalculo.resumen.n }}</div></div>
                          <div class="card"><div class="kpi-label">Separación media ΔX</div><div class="ct-display kpi-val">{{ gprNubeCalculo.resumen.dx_mean != null ? (fmtNum(gprNubeCalculo.resumen.dx_mean, 1) + ' cm') : '—' }}</div></div>
                          <div class="card"><div class="kpi-label">Recubrimiento medio Z</div><div class="ct-display kpi-val c-ok">{{ gprNubeCalculo.resumen.z_mean != null ? (fmtNum(gprNubeCalculo.resumen.z_mean, 1) + ' cm') : '—' }}</div></div>
                          <div class="card"><div class="kpi-label">Longitud escaneo</div><div class="ct-display kpi-val">{{ gprNubeCalculo.resumen.longitud_m != null ? (fmtNum(gprNubeCalculo.resumen.longitud_m, 2) + ' m') : '—' }}</div></div>
                        </div>

                        <div class="card stack-sm">
                          <div class="row-between" style="flex-wrap:wrap;gap:6px;font-size:12px">
                            <span class="muted">Haz <strong>clic</strong> sobre cada hipérbola para marcar una barra (<strong>#1, #2…</strong>). Clic sobre un círculo para seleccionarlo.</span>
                            <div class="row" style="gap:6px">
                              <button v-if="gprNubeBarras.length" class="btn btn-sm btn-subtle" @click="limpiarBarrasGprNube">Limpiar marcas</button>
                              <button class="btn btn-yellow btn-sm" :disabled="gprNubeGuardando || (!gprNubeImgOrig && !gprNubeMatriz)" @click="guardarEdicionGprNube">
                                {{ gprNubeGuardando ? 'Guardando en Supabase…' : 'Guardar edición en Supabase' }}
                              </button>
                            </div>
                          </div>

                          <div style="background:#080b0a;border-radius:8px;overflow:hidden;border:1px solid var(--line)">
                            <canvas id="gprNubeCanvasV2" width="1600" height="960" style="width:100%;height:auto;display:block;cursor:crosshair" @click="clicEditorGprNube"></canvas>
                          </div>

                          <!-- Controles: si hay matriz.npz -> εr/Gain/TGC/Filtro real; si solo imagen -> Brillo/Contraste -->
                          <div v-if="gprNubeMatriz" class="stack-sm" style="padding-top:8px;border-top:1px solid var(--line);font-size:12px">
                            <div class="row-between">
                              <label class="row"><input type="checkbox" v-model="gprNubeUsarMatriz" @change="dibujarEditorGprNube" /> <strong>Recalcular desde matriz real (.npz)</strong></label>
                              <span class="ct-mono muted">{{ gprNubeMatriz.trazas_original }} trazas · {{ gprNubeMatriz.filas_original }} muestras</span>
                            </div>
                            <div v-if="gprNubeUsarMatriz" class="grid-4">
                              <label class="stack-sm" style="gap:3px">
                                <div class="row-between"><span>εr</span><strong class="ct-mono">{{ fmtNum(gprNubeOpts.er, 2) }}</strong></div>
                                <input type="range" min="2.0" max="12.0" step="0.1" v-model.number="gprNubeOpts.er" @input="dibujarEditorGprNube" />
                              </label>
                              <label class="stack-sm" style="gap:3px">
                                <div class="row-between"><span>Ganancia</span><strong class="ct-mono">{{ fmtNum(gprNubeOpts.gainDb, 1) }} dB</strong></div>
                                <input type="range" min="-6" max="24" step="0.5" v-model.number="gprNubeOpts.gainDb" @input="dibujarEditorGprNube" />
                              </label>
                              <label class="stack-sm" style="gap:3px">
                                <div class="row-between"><span>TGC</span><strong class="ct-mono">{{ fmtNum(gprNubeOpts.tgc, 2) }}</strong></div>
                                <input type="range" min="0" max="4" step="0.1" v-model.number="gprNubeOpts.tgc" @input="dibujarEditorGprNube" />
                              </label>
                              <div class="row" style="gap:8px;align-items:center">
                                <label class="row"><input type="checkbox" v-model="gprNubeOpts.noiseFilter" @change="dibujarEditorGprNube" /> Filtro fondo</label>
                                <select class="input ct-mono" style="width:auto;padding:4px 8px" v-model="gprNubeOpts.paleta" @change="dibujarEditorGprNube">
                                  <option value="proceq">Proceq</option>
                                  <option value="ambar">Ámbar</option>
                                </select>
                              </div>
                            </div>
                          </div>

                          <div v-if="!gprNubeMatriz || !gprNubeUsarMatriz" class="grid-3" style="padding-top:8px;border-top:1px solid var(--line);font-size:12px;align-items:center">
                            <label class="stack-sm" style="gap:3px">
                              <div class="row-between"><span>Brillo imagen</span><strong class="ct-mono">{{ gprNubeOpts.brillo }}%</strong></div>
                              <input type="range" min="60" max="160" step="5" v-model.number="gprNubeOpts.brillo" @input="dibujarEditorGprNube" />
                            </label>
                            <label class="stack-sm" style="gap:3px">
                              <div class="row-between"><span>Contraste imagen</span><strong class="ct-mono">{{ gprNubeOpts.contraste }}%</strong></div>
                              <input type="range" min="60" max="180" step="5" v-model.number="gprNubeOpts.contraste" @input="dibujarEditorGprNube" />
                            </label>
                            <div class="row" style="justify-content:flex-end;gap:6px">
                              <button class="btn btn-sm btn-subtle" @click="gprNubeOpts.brillo = 100; gprNubeOpts.contraste = 100; dibujarEditorGprNube()">Restablecer</button>
                              <span v-if="!gprNubeMatriz" class="muted" style="font-size:11px" title="Al subir matriz.npz se activan εr, Ganancia y TGC reales">Sin matriz .npz (marcaje sobre original)</span>
                            </div>
                          </div>
                        </div>

                        <!-- Tabla editable de barras marcadas (sin diámetro automático) -->
                        <div class="table-wrap">
                          <div class="table-head-bar">
                            <strong>Barras marcadas ({{ gprNubeCalculo.barras.length }})</strong>
                            <span class="muted" style="font-size:11.5px">Al guardar se genera <code>editado.png</code> con círculos y esta tabla impresa (original intacto)</span>
                          </div>
                          <table>
                            <thead><tr><th>Barra</th><th>Pos. X (m)</th><th>Sep. ΔX (cm)</th><th>Recub. Z (cm)</th><th></th></tr></thead>
                            <tbody>
                              <tr v-for="b in gprNubeCalculo.barras" :key="b.id" :style="gprNubeBarraSelId === b.id ? 'background:var(--accent-soft)' : ''" @click="gprNubeBarraSelId = b.id; dibujarEditorGprNube()">
                                <td class="ct-mono"><strong>#{{ b.num }}</strong></td>
                                <td class="ct-mono">{{ b.x_m.toFixed(3) }}</td>
                                <td class="ct-mono">{{ b.dx_cm != null ? (b.dx_cm.toFixed(1) + ' cm') : '—' }}</td>
                                <td class="ct-mono">{{ b.z_cm.toFixed(1) }} cm</td>
                                <td style="text-align:right"><button class="btn btn-sm btn-danger" @click.stop="quitarBarraGprNube(b.id)">Quitar</button></td>
                              </tr>
                              <tr v-if="!gprNubeCalculo.barras.length"><td colspan="5" class="muted" style="text-align:center;padding:16px">Haz clic en el radargrama arriba para marcar la primera barra.</td></tr>
                            </tbody>
                          </table>
                        </div>
                      </div>

                      <!-- Sub-vista: Imagen editada guardada en Supabase -->
                      <div v-else-if="gprNubeSubModo === 'editado' && gprNubeSel.ruta_editado" class="card stack-sm">
                        <div class="row-between">
                          <strong>Radargrama editado guardado en Supabase</strong>
                          <a :href="urlArchivoCampoNube(gprNubeSel.ruta_editado, 'gpr-escaneos', true)" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Abrir imagen ↗</a>
                        </div>
                        <img :key="gprNubeSel.ruta_editado + '_' + gprNubeCacheBuster" :src="urlArchivoCampoNube(gprNubeSel.ruta_editado, 'gpr-escaneos', true)" style="width:100%;max-height:72vh;object-fit:contain;border-radius:8px;border:1px solid var(--line);background:#fff" />
                      </div>

                      <!-- Sub-vista: Imagen original guardada en Supabase -->
                      <div v-else class="card stack-sm">
                        <div class="row-between">
                          <strong>Radargrama original (intacto)</strong>
                          <a :href="urlArchivoCampoNube(gprNubeSel.ruta_original, 'gpr-escaneos', true)" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Abrir imagen ↗</a>
                        </div>
                        <img :key="gprNubeSel.ruta_original" :src="urlArchivoCampoNube(gprNubeSel.ruta_original, 'gpr-escaneos', true)" style="width:100%;max-height:72vh;object-fit:contain;border-radius:8px;border:1px solid var(--line);background:#080b0a" />
                      </div>
                    </div>
                  </div>

                  <div v-else class="card stack-sm" style="padding:28px;text-align:center">
                    <div style="font-weight:600;font-size:14px">Todavía no hay escaneos GPR subidos a la nube para esta obra</div>
                    <div class="muted" style="max-width:520px;margin:0 auto">Sube los radargramas con <code>gpr\subir_nube.py --subir</code> o cambia a <strong>Abrir CSV local</strong> arriba para inspeccionar un archivo Proceq de tu computadora.</div>
                  </div>
                </div>

                <!-- MODO 1: VISOR GPR COMPLETO DE STEVEN (app_proceq_visor.py embebido cuando corre en PC local) -->
                <div v-else-if="gprVistaModo === 'completo'" class="stack-sm">
                  <div v-if="visorExterno.disponible" class="card" style="padding:0;overflow:hidden">
                    <iframe :src="visorIframeUrl" style="width:100%;height:780px;border:0;display:block;background:#0f1419" title="Visor GPR Proceq CATDIC"></iframe>
                  </div>
                  <div v-else class="card stack-sm" style="padding:28px;text-align:center">
                    <div style="font-weight:600;font-size:14px">El Visor GPR local ({{ visorExterno.url }}) no está activo en esta computadora</div>
                    <div class="muted" style="max-width:560px;margin:0 auto">Usa el botón <strong>Editor Nube</strong> arriba para editar directamente desde internet, o inicia <code>ABRIR_VISOR_PROCEQ.bat</code> en tu PC.</div>
                  </div>
                </div>

                <!-- MODO 2: VISOR RÁPIDO CSV LOCAL -->
                <div v-else class="stack">
                <div class="card row-between">
                  <div class="row">
                    <label class="btn btn-yellow btn-sm" style="cursor:pointer">
                      Abrir archivo .csv Proceq
                      <input type="file" accept=".csv" style="display:none" @change="abrirCsvGprLocal" />
                    </label>
                    <select v-if="gprCatalogo.disponible && gprCatalogo.proyectos.length" class="input ct-mono" style="width:auto" @change="$event.target.value && abrirScanServidor($event.target.value)">
                      <option value="">Elegir escaneo en CATDIC_GPR_RAIZ...</option>
                      <optgroup v-for="gp in gprCatalogo.proyectos" :key="gp.name" :label="gp.name">
                        <option v-for="sc in gp.scans" :key="sc.rel" :value="sc.rel">{{ sc.id }} ({{ sc.size_kb }} KB)</option>
                      </optgroup>
                    </select>
                  </div>
                  <div class="row" v-if="gprScanActual">
                    <button class="btn btn-sm" @click="exportarLaminaGpr">Exportar lámina PNG</button>
                    <button class="btn btn-yellow btn-sm" @click="confirmarScanGprEnFicha">Guardar en Ficha 5.3</button>
                  </div>
                </div>

                <div v-if="gprScanActual" class="stack">
                  <div class="grid-4">
                    <div class="card"><div class="kpi-label">Escaneo activo</div><div class="ct-mono" style="font-weight:700;font-size:12px;margin-top:4px;word-break:break-all">{{ gprScanActual.id }}</div></div>
                    <div class="card"><div class="kpi-label">Recubrimiento medio</div><div class="ct-display kpi-val c-ok">{{ gprMetricas.recMedioCm ? gprMetricas.recMedioCm.toFixed(1) + ' cm' : '—' }}</div></div>
                    <div class="card"><div class="kpi-label">Separación media (@)</div><div class="ct-display kpi-val">{{ gprMetricas.sepMediaCm ? '@ ' + gprMetricas.sepMediaCm.toFixed(1) + ' cm' : '—' }}</div></div>
                    <div class="card"><div class="kpi-label">Barras marcadas</div><div class="ct-display kpi-val">{{ gprMarcas.length }}</div></div>
                  </div>

                  <div class="card stack-sm">
                    <div class="row-between" style="font-size:12px">
                      <span class="muted">Haz clic sobre cada hipérbola en el radargrama para marcar varillas (<strong>B1, B2…</strong>) o clic en una marca para inspeccionarla a la derecha.</span>
                      <input v-model="gprElementoNota" class="input" style="width:220px;padding:4px 8px" placeholder="Elemento (ej. Columna C4 · N2)" />
                    </div>
                    <canvas id="gprCanvasV2" width="880" height="340" class="gpr-canvas" @click="clicGprCanvas"></canvas>

                    <div class="grid-4" style="padding-top:10px;border-top:1px solid var(--line);font-size:12px">
                      <label class="stack-sm" style="gap:4px">
                        <div class="row-between"><span>Constante εr</span><strong class="ct-mono">{{ gprOpts.er.toFixed(1) }}</strong></div>
                        <input type="range" min="4.0" max="12.0" step="0.1" v-model.number="gprOpts.er" @input="dibujarGpr" />
                      </label>
                      <label class="stack-sm" style="gap:4px">
                        <div class="row-between"><span>Ganancia (gain_db)</span><strong class="ct-mono">{{ gprOpts.gainDb }} dB</strong></div>
                        <input type="range" min="-6" max="24" step="1" v-model.number="gprOpts.gainDb" @input="dibujarGpr" />
                      </label>
                      <label class="stack-sm" style="gap:4px">
                        <div class="row-between"><span>TGC profundidad</span><strong class="ct-mono">{{ gprOpts.tgc.toFixed(1) }}</strong></div>
                        <input type="range" min="0" max="4" step="0.2" v-model.number="gprOpts.tgc" @input="dibujarGpr" />
                      </label>
                      <div class="row">
                        <label class="row"><input type="checkbox" v-model="gprOpts.noiseFilter" @change="dibujarGpr" /> Filtro fondo</label>
                        <select class="input ct-mono" style="width:auto;padding:4px 8px" v-model="gprOpts.paleta" @change="dibujarGpr">
                          <option value="proceq">LUT Proceq</option>
                          <option value="ambar">Escala Ámbar</option>
                        </select>
                      </div>
                    </div>
                  </div>
                </div>

                <div v-else class="card stack-sm" style="padding:28px;text-align:center">
                  <div style="font-weight:600;font-size:14px">Abre cualquier CSV exportado del Proceq GP8000 / GP8800</div>
                  <div class="muted" style="max-width:520px;margin:0 auto">{{ gprCatalogo.mensaje || 'Usa el botón amarillo arriba para cargar un archivo .csv local o selecciona uno de tu carpeta CATDIC_GPR_RAIZ.' }}</div>
                </div>

                <div v-if="estadoActual && (estadoActual.gpr_confirmados || []).length" class="table-wrap">
                  <div class="table-head-bar"><strong>Lecturas GPR confirmadas en Ficha 5.3 Estructural</strong></div>
                  <table>
                    <thead><tr><th>Elemento</th><th>Escaneo</th><th>εr</th><th>Barras</th><th>Recubrimiento</th><th>Separación @</th><th>Fecha</th></tr></thead>
                    <tbody>
                      <tr v-for="(g, i) in estadoActual.gpr_confirmados" :key="i">
                        <td><strong>{{ g.elemento }}</strong></td>
                        <td class="ct-mono muted">{{ g.scan_id }}</td>
                        <td class="ct-mono">{{ g.er }}</td>
                        <td class="ct-mono">{{ g.barras }}</td>
                        <td class="ct-mono">{{ g.recubrimiento_cm ? g.recubrimiento_cm + ' cm' : '—' }}</td>
                        <td class="ct-mono">{{ g.separacion_cm ? '@ ' + g.separacion_cm + ' cm' : '—' }}</td>
                        <td class="ct-mono muted">{{ fmtFecha(g.fecha) }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                </div>
              </div>

              <!-- TAB: VISITAS (CON CATDIC CAMPO EN VIVO + SUB-PESTAÑA DUDAS ADENTRO) -->
              <div v-if="obraTab === 'visitas'" class="fade-in stack">
                <div class="row-between" style="padding-bottom:10px;border-bottom:1px solid var(--line)">
                  <div class="row">
                    <button class="tab-btn" :class="{ active: visitasSub === 'campo' }" @click="visitasSub = 'campo'">
                      CATDIC Campo (Nube) <span class="pill ct-mono" :class="campoPaquetes.length ? 'pill-ok' : ''">{{ campoPaquetes.length }}</span>
                    </button>
                    <button class="tab-btn" :class="{ active: visitasSub === 'lista' }" @click="visitasSub = 'lista'">
                      Visitas STP <span class="tab-meta ct-mono">{{ visitasObra.length }}</span>
                    </button>
                    <button class="tab-btn" :class="{ active: visitasSub === 'dudas' }" @click="visitasSub = 'dudas'">
                      Dudas <span class="pill ct-mono" :class="dudasObra.length ? 'pill-warn' : ''">{{ dudasObra.length }}</span>
                    </button>
                  </div>
                  <div class="row">
                    <button class="btn btn-sm btn-subtle" @click="cargarCampoNube(obraActual.id)">↻ Sincronizar Campo</button>
                    <button class="btn btn-yellow" @click="abrirModalBitacora">+ Subir Bitácora (.json)</button>
                    <button class="btn" @click="modalSubirVisita = true">+ Subir PDF / fotos</button>
                  </div>
                </div>

                <!-- Sub-pestaña CATDIC Campo (Supabase en vivo) -->
                <div v-if="visitasSub === 'campo'" class="stack-sm">
                  <div v-if="campoPaquetes.length" style="display:grid;grid-template-columns:320px minmax(0,1fr);gap:14px;align-items:start">
                    <div class="stack-sm" style="max-height:760px;overflow-y:auto;padding-right:4px">
                      <button v-for="paq in campoPaquetes" :key="paq.id" class="card card-clickable" style="text-align:left;padding:12px" :style="campoPaqSel && campoPaqSel.id === paq.id ? 'border-color:var(--accent);background:var(--accent-soft)' : ''" @click="seleccionarPaqueteCampo(paq)">
                        <div class="row-between">
                          <span class="pill ct-mono" :class="paq.modo === 'supervision' ? 'pill-ok' : 'pill-info'">{{ paq.modo || 'campo' }}</span>
                          <span class="ct-mono muted" style="font-size:11px">v{{ paq.version_paquete }} · {{ fmtFecha(paq.fecha_visita) }}</span>
                        </div>
                        <div style="font-weight:700;margin-top:6px">{{ paq.nombre_visita || paq.id_cliente }}</div>
                        <div class="ct-mono muted" style="font-size:11.5px;margin-top:4px">{{ paq.total_elementos || 0 }} elem. · {{ paq.total_fotos || 0 }} fotos{{ paq.planta_marcada ? ' · Planta ✓' : '' }}</div>
                      </button>
                    </div>

                    <div v-if="campoCargando" class="card muted" style="padding:28px;text-align:center">Cargando visita, planta marcada y fotos desde Supabase…</div>
                    <div v-else-if="campoPaqDetalle" class="stack">
                      <div class="card row-between">
                        <div>
                          <div class="row">
                            <span class="pill ct-mono pill-ok">{{ campoPaqDetalle.paquete.modo }}</span>
                            <span class="ct-mono muted">v{{ campoPaqDetalle.paquete.version_paquete }} · {{ fmtFecha(campoPaqDetalle.paquete.fecha_visita) }}</span>
                          </div>
                          <h3 class="ct-display" style="margin:6px 0 0;font-size:20px">{{ campoPaqDetalle.paquete.nombre_visita }}</h3>
                        </div>
                        <div class="stack-sm" style="align-items:flex-end;gap:6px">
                          <div class="ct-mono muted" style="font-size:12px;text-align:right">
                            <div><strong>{{ campoPaqDetalle.elementos.length }}</strong> elementos · <strong>{{ campoPaqDetalle.paquete.total_fotos }}</strong> fotos</div>
                            <div>{{ campoPaqDetalle.ruta_puntos.length }} punto(s) en planta</div>
                          </div>
                          <div class="row" style="gap:6px;flex-wrap:wrap;justify-content:flex-end">
                            <button v-if="campoPaqDetalle.paquete.modo === 'supervision'" class="btn btn-yellow btn-sm" :disabled="!!generandoInforme" @click="generarInformeStp(campoPaqDetalle.paquete.id)">
                              {{ generandoInforme === 'stp' ? 'Generando STP...' : 'Generar STP (PDF)' }}
                            </button>
                            <button v-if="campoPaqDetalle.paquete.modo === 'supervision'" class="btn btn-subtle btn-sm" :disabled="!!generandoInforme" @click="ingestarCampoNubeAStp(campoPaqDetalle.paquete.id)" title="Importar esta visita a Visitas STP y Mesa de Dudas">
                              {{ generandoInforme === 'ingesta' ? 'Ingestando...' : 'Enviar a Cola STP' }}
                            </button>
                            <button v-if="campoPaqDetalle.paquete.modo !== 'supervision'" class="btn btn-yellow btn-sm" :disabled="!!generandoInforme" @click="generarInformeLevantamiento(campoPaqDetalle.paquete.id)">
                              {{ generandoInforme === 'levantamiento' ? 'Generando PDF...' : 'Generar Levantamiento (PDF)' }}
                            </button>
                          </div>
                        </div>
                      </div>

                      <!-- Planta marcada -->
                      <div v-for="pl in campoPaqDetalle.plantas" :key="pl.id" class="card stack-sm">
                        <div class="row-between">
                          <strong class="ct-display" style="font-size:15px">Planta con Ruta Marcada · {{ pl.nombre || pl.nivel || 'Planta' }}</strong>
                          <a :href="urlArchivoCampoNube(pl.storage_path_marcada || pl.storage_path_original)" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Abrir planta completa ↗</a>
                        </div>
                        <img :src="urlArchivoCampoNube(pl.storage_path_marcada || pl.storage_path_original)" style="width:100%;max-height:520px;object-fit:contain;border-radius:8px;border:1px solid var(--line);background:#fff" />
                      </div>

                      <!-- Tabla de elementos y fotos de campo -->
                      <div class="card stack-sm">
                        <strong class="ct-display" style="font-size:15px">Elementos levantados en campo ({{ campoPaqDetalle.elementos.length }})</strong>
                        <div class="stack-sm" style="max-height:600px;overflow-y:auto">
                          <div v-for="el in campoPaqDetalle.elementos" :key="el.id" class="card-subtle stack-sm" style="padding:10px">
                            <div class="row-between">
                              <div class="row">
                                <span class="pill ct-mono">#{{ el.orden }}</span>
                                <strong class="ct-mono">{{ el.codigo || 'Sin código' }}</strong>
                                <span v-if="el.tipo" class="pill">{{ el.tipo }}</span>
                                <span v-if="el.nivel" class="ct-mono muted">{{ el.nivel }}</span>
                                <span v-if="el.ejes_texto" class="ct-mono muted">Ejes: {{ el.ejes_texto }}</span>
                              </div>
                              <div v-if="el.scanner_num" class="row" style="gap:4px">
                                <button v-if="el.gpr && el.gpr.radargrama_img_path" class="pill ct-mono" style="background:var(--accent);color:var(--accent-ink);cursor:pointer;border:0" :title="el.gpr.tiene_editado ? 'Ver radargrama GPR (editado / original)' : 'Ver radargrama GPR'" @click="abrirModalRadargrama(el)">GPR #{{ el.scanner_num }}{{ el.gpr.tiene_editado ? ' · edit.' : '' }}</button>
                                <button v-else-if="visorExterno.disponible && urlVisorEscaneo(el.scanner_num) && esLevantamiento" class="pill ct-mono" style="background:var(--accent);color:var(--accent-ink);cursor:pointer;border:0" title="Abrir este escaneo en Visor GPR" @click="abrirEscaneoEnVisor(el.scanner_num)">GPR #{{ el.scanner_num }}</button>
                                <a v-if="visorExterno.disponible && urlVisorEscaneo(el.scanner_num)" :href="urlVisorEscaneo(el.scanner_num)" target="_blank" rel="noopener" class="pill ct-mono" :style="(!(el.gpr && el.gpr.radargrama_img_path) && !esLevantamiento) ? 'background:var(--accent);color:var(--accent-ink)' : ''" title="Abrir escaneo en el Visor GPR local en pestaña nueva">{{ ((el.gpr && el.gpr.radargrama_img_path) || esLevantamiento) ? 'Visor ↗' : ('GPR #' + el.scanner_num + ' ↗') }}</a>
                                <span v-if="!(el.gpr && el.gpr.radargrama_img_path) && !(visorExterno.disponible && urlVisorEscaneo(el.scanner_num))" class="pill ct-mono muted" title="Escaneo GPR aún no publicado en la nube">GPR #{{ el.scanner_num }}</span>
                              </div>
                            </div>
                            <div style="font-size:12px">{{ resumenElementoCampo(el) }}</div>
                            <div v-if="el.fotos && el.fotos.length" class="row" style="flex-wrap:wrap;gap:8px;margin-top:4px">
                              <a v-for="ft in el.fotos" :key="ft.id" :href="urlArchivoCampoNube(ft.storage_path)" target="_blank" rel="noopener" style="display:block;border:1px solid var(--line);border-radius:6px;overflow:hidden;width:110px">
                                <img :src="urlArchivoCampoNube(ft.storage_path)" :alt="ft.nombre_archivo" style="width:110px;height:82px;object-fit:cover;display:block" loading="lazy" />
                                <div class="ct-mono muted" style="font-size:10px;padding:2px 4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Foto {{ ft.numero_global || ft.orden_en_elemento }}</div>
                              </a>
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                  <div v-else class="card muted" style="text-align:center;padding:28px">
                    Aún no hay visitas enviadas desde CATDIC Campo en Supabase para <code>{{ obraActual.id }}</code>. En CATDIC Campo configura <code>proyecto_suite_id = {{ obraActual.id }}</code> y guarda/envía tu visita.
                  </div>
                </div>

                <!-- Sub-pestaña Lista de Visitas STP -->
                <div v-else-if="visitasSub === 'lista'" class="stack-sm">
                  <div v-for="v in visitasObra" :key="v.id" class="card card-clickable row-between" @click="panelDer = { abierto: true, tipo: 'visita', payload: v }">
                    <div class="stack-sm" style="gap:4px">
                      <div class="row">
                        <strong class="ct-mono">Visita {{ v.numero || '—' }}</strong>
                        <span class="ct-mono muted" style="font-size:12px">{{ fmtFecha(v.fecha_visita) }}</span>
                        <span class="pill" :class="pillClase(v.estado)">{{ v.estado }}</span>
                      </div>
                      <div style="font-weight:600">{{ v.nombre_carpeta || 'Visita de obra' }}</div>
                    </div>
                    <div class="row" @click.stop>
                      <button v-if="v.estado === 'Con dudas'" class="btn btn-yellow btn-sm" @click="visitasSub = 'dudas'; dudaFiltro = v.nombre_carpeta || ''">Resolver dudas</button>
                      <button v-else-if="v.estado === 'Procesada'" class="btn btn-subtle btn-sm" @click="regenerarVisita(v.id)">Regenerar STP v+</button>
                      <button v-else class="btn btn-yellow btn-sm" @click="procesarVisita(v.id)">Procesar y generar PDF</button>
                    </div>
                  </div>
                  <div v-if="!visitasObra.length" class="card muted" style="text-align:center;padding:28px">
                    No hay visitas aún. Sube una bitácora <code>.catdic-visita.json</code> desde CATDIC Campo o un PDF de visita arriba.
                  </div>
                </div>

                <!-- Sub-pestaña Dudas: VISOR DE DOCUMENTO REAL + TABLA EDITABLE EN VIVO -->
                <div v-else class="stack-sm">
                  <div class="row-between">
                    <input v-model="dudaFiltro" class="input" style="max-width:360px" placeholder="Filtrar dudas por visita, campo o texto..." />
                    <span class="ct-mono muted" style="font-size:12px">{{ dudasObraFiltradas.length }} de {{ dudasObra.length }} duda(s) abierta(s)</span>
                  </div>
                  <div v-if="dudasObraFiltradas.length" style="display:grid;grid-template-columns:320px minmax(0,1fr);gap:14px;align-items:start">
                    <!-- Lista izquierda -->
                    <div class="stack-sm" style="max-height:760px;overflow-y:auto;padding-right:4px">
                      <button v-for="d in dudasObraFiltradas" :key="d.id" class="card card-clickable" style="text-align:left;padding:12px" :style="dudaSeleccionada && dudaSeleccionada.id === d.id ? 'border-color:var(--accent);background:var(--accent-soft)' : ''" @click="seleccionarDuda(d)">
                        <div class="row-between">
                          <span class="pill ct-mono" :class="d.categoria === 'DUDA_BLOQUEANTE' ? 'pill-warn' : 'pill-info'">{{ d.categoria === 'DUDA_BLOQUEANTE' ? 'Bloqueante' : 'Hallazgo' }}</span>
                          <span class="ct-mono muted" style="font-size:11px">{{ d.campo_afectado || 'General' }}</span>
                        </div>
                        <div style="font-weight:600;font-size:12.5px;margin-top:6px">{{ d.pregunta || d.descripcion_pregunta || 'Duda sin texto' }}</div>
                        <div v-if="d.visita_carpeta" class="ct-mono muted" style="font-size:11px;margin-top:4px">{{ d.visita_carpeta }}</div>
                      </button>
                    </div>

                    <!-- Panel derecho: Documento abierto + control exacto + tabla editable -->
                    <div v-if="dudaSeleccionada" class="stack">
                      <!-- 1. Enunciado + Control exacto de resolución -->
                      <div class="card stack-sm">
                        <div class="row-between" style="border-bottom:1px solid var(--line);padding-bottom:8px">
                          <div>
                            <div class="ct-display" style="font-size:18px">{{ dudaSeleccionada.visita_carpeta || dudaSeleccionada.campo_afectado || 'Duda de obra' }}</div>
                            <div class="ct-mono muted" style="font-size:11.5px">Duda #{{ dudaSeleccionada.id }} · Campo: <strong>{{ dudaSeleccionada.campo_afectado }}</strong> · {{ dudaSeleccionada.categoria }}</div>
                          </div>
                          <div class="row">
                            <button class="btn btn-sm" :class="{ 'btn-yellow': dudaVistaDoc !== 'plano' }" @click="dudaVistaDoc = 'pdf'">Documento visita</button>
                            <button class="btn btn-sm" :class="{ 'btn-yellow': dudaVistaDoc === 'plano' }" @click="dudaVistaDoc = 'plano'">Plano estructural</button>
                          </div>
                        </div>

                        <div style="font-size:14px;font-weight:500">{{ dudaSeleccionada.pregunta || dudaSeleccionada.descripcion_pregunta }}</div>

                        <!-- Control inteligente según el tipo exacto de duda -->
                        <div v-if="dudaSeleccionada.categoria === 'HALLAZGO_INTERNO'" class="row">
                          <button class="btn btn-yellow" :disabled="enviandoDuda" @click="responderDudaConValor('Revisado')">Marcar hallazgo como revisado</button>
                        </div>

                        <div v-else-if="dudaSeleccionada.campo_afectado === 'fecha_visita'" class="row">
                          <label class="muted" style="font-size:12px">Fecha real del documento:</label>
                          <input type="date" v-model="respuestaFechaIso" class="input" style="width:auto" />
                          <button class="btn btn-yellow" :disabled="enviandoDuda || !respuestaFechaIso" @click="responderFechaDuda">Aplicar fecha</button>
                        </div>

                        <div v-else-if="dudaSeleccionada.campo_afectado === 'clase'" class="row">
                          <span class="muted" style="font-size:12px">Elige la clase de esta visita:</span>
                          <button class="btn btn-yellow" :disabled="enviandoDuda" @click="responderDudaConValor('Parcial')">Parcial</button>
                          <button class="btn btn-yellow" :disabled="enviandoDuda" @click="responderDudaConValor('Completivo')">Completivo</button>
                        </div>

                        <div v-else-if="dudaSeleccionada.campo_afectado === 'estado'" class="stack-sm">
                          <div v-if="dudaContextoVisita && dudaContextoVisita.stp_candidatos && dudaContextoVisita.stp_candidatos.length" class="row">
                            <select v-model="respuestaStpSel" class="input ct-mono" style="max-width:340px">
                              <option value="">Selecciona el STP correspondiente...</option>
                              <option v-for="(g, gi) in dudaContextoVisita.stp_candidatos" :key="gi" :value="JSON.stringify(g)">{{ g.join(' + ') }}</option>
                            </select>
                            <button class="btn btn-yellow" :disabled="enviandoDuda || (dudaContextoVisita.stp_candidatos.length > 1 && !respuestaStpSel)" @click="responderDudaConValor('corresponde', respuestaStpSel ? JSON.parse(respuestaStpSel) : null)">Sí corresponde (Procesada)</button>
                          </div>
                          <div>
                            <button class="btn btn-subtle" :disabled="enviandoDuda" @click="responderDudaConValor('no corresponde')">No corresponde (dejar Sin procesar)</button>
                          </div>
                        </div>

                        <div v-else-if="dudaSeleccionada.campo_afectado === 'archivos_json'" class="card-subtle row-between">
                          <span style="font-size:12px">Falta el PDF en la carpeta de esta visita. Puedes subirlo ahora mismo o sincronizar Dropbox:</span>
                          <button class="btn btn-yellow btn-sm" @click="modalSubirVisita = true">+ Subir PDF</button>
                        </div>

                        <div v-else class="stack-sm">
                          <div v-if="dudaSeleccionada.campo_confirmable" class="card-subtle ct-mono" style="font-size:12px">
                            Elemento: <strong>{{ dudaSeleccionada.campo_confirmable.id_elemento }}</strong> · Campo: <strong>{{ dudaSeleccionada.campo_confirmable.campo }}</strong> · Valor actual: <strong>{{ dudaSeleccionada.campo_confirmable.valor || 'pendiente' }}</strong>
                          </div>
                          <div class="row">
                            <input v-model="respuestaDuda" class="input" style="flex:1" placeholder="Escribe el valor exacto confirmado del documento..." @keyup.enter="responderDudaActual" />
                            <button class="btn btn-yellow" :disabled="enviandoDuda || !respuestaDuda.trim()" @click="responderDudaActual">Confirmar</button>
                          </div>
                        </div>
                      </div>

                      <!-- 2. VISOR DEL DOCUMENTO REAL EMBEBIDO (PDF de la visita O Hoja PNG del plano) -->
                      <div class="card stack-sm" v-if="dudaVistaDoc !== 'plano' && dudaContextoVisita && dudaContextoVisita.archivos && dudaContextoVisita.archivos.length">
                        <div class="row-between">
                          <div class="row">
                            <strong class="ct-display" style="font-size:15px">Documento de la Visita</strong>
                            <button v-for="ar in dudaContextoVisita.archivos" :key="ar.idx" class="btn btn-sm" :class="{ 'btn-yellow': dudaArchivoIdx === ar.idx }" @click="dudaArchivoIdx = ar.idx">{{ ar.nombre }}</button>
                          </div>
                          <a v-if="dudaContextoVisita.archivos[dudaArchivoIdx] && dudaContextoVisita.archivos[dudaArchivoIdx].existe" :href="urlArchivoVisita(dudaContextoVisita.visita.id, dudaArchivoIdx)" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Abrir en pestaña ↗</a>
                        </div>
                        <div v-if="dudaContextoVisita.archivos[dudaArchivoIdx] && dudaContextoVisita.archivos[dudaArchivoIdx].existe">
                          <iframe v-if="dudaContextoVisita.archivos[dudaArchivoIdx].es_pdf" :src="urlArchivoVisita(dudaContextoVisita.visita.id, dudaArchivoIdx)" style="width:100%;height:480px;border:1px solid var(--line);border-radius:8px;background:#fff"></iframe>
                          <img v-else :src="urlArchivoVisita(dudaContextoVisita.visita.id, dudaArchivoIdx)" style="max-width:100%;max-height:480px;border-radius:8px;border:1px solid var(--line)" />
                        </div>
                        <div v-else class="card-subtle muted" style="font-size:12px">
                          Archivo registrado en la BD pero no accesible localmente en: <code>{{ dudaContextoVisita.archivos[dudaArchivoIdx] && dudaContextoVisita.archivos[dudaArchivoIdx].ruta }}</code>
                        </div>
                      </div>

                      <div class="card stack-sm" v-else-if="dudaPlanoIndice && dudaPlanoIndice.total_paginas">
                        <div class="row-between">
                          <strong class="ct-display" style="font-size:15px">Plano Estructural · Hoja {{ dudaPlanoPagina }} / {{ dudaPlanoIndice.total_paginas }}</strong>
                          <div class="row">
                            <button class="btn btn-sm" :disabled="dudaPlanoPagina <= 1" @click="dudaPlanoPagina--">← Hoja</button>
                            <button class="btn btn-sm" :disabled="dudaPlanoPagina >= dudaPlanoIndice.total_paginas" @click="dudaPlanoPagina++">Hoja →</button>
                            <a :href="urlHojaPlano(obraActual.id, dudaPlanoPagina)" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Abrir hoja ↗</a>
                          </div>
                        </div>
                        <img :src="urlHojaPlano(obraActual.id, dudaPlanoPagina)" style="width:100%;max-height:500px;object-fit:contain;border-radius:8px;border:1px solid var(--line);background:#fff" />
                      </div>

                      <!-- 3. TABLA EDITABLE EN VIVO (elementos_visita o elementos_diseno) -->
                      <div v-if="dudaContextoVisita && dudaContextoVisita.elementos && dudaContextoVisita.elementos.length" class="table-wrap">
                        <div class="table-head-bar">
                          <strong>Tabla editable de elementos de esta visita ({{ dudaContextoVisita.elementos.length }} filas)</strong>
                          <span class="muted">Edita directo en las celdas y pulsa Guardar</span>
                        </div>
                        <table>
                          <thead><tr><th>Etiqueta</th><th>ID Elemento</th><th>Tipo</th><th>Nivel</th><th>Ejes</th><th></th></tr></thead>
                          <tbody>
                            <tr v-for="el in dudaContextoVisita.elementos" :key="el.uid">
                              <td><input v-model="el.etiqueta_original" class="input" style="padding:4px 6px" /></td>
                              <td><input v-model="el.id_elemento" class="input ct-mono" style="padding:4px 6px" /></td>
                              <td><input v-model="el.tipo_elemento" class="input" style="padding:4px 6px" /></td>
                              <td><input v-model="el.nivel" class="input ct-mono" style="padding:4px 6px;width:82px" /></td>
                              <td><input v-model="el.ejes" class="input ct-mono" style="padding:4px 6px" /></td>
                              <td><button class="btn btn-yellow btn-sm" @click="guardarFilaElementoVisita(el)">Guardar</button></td>
                            </tr>
                          </tbody>
                        </table>
                      </div>

                      <div v-else-if="elementosDiseno.length" class="table-wrap">
                        <div class="table-head-bar">
                          <strong>Tabla editable de elementos de diseño del plano (mostrando primeros 20 de {{ elementosDiseno.length }})</strong>
                        </div>
                        <table>
                          <thead><tr><th>ID</th><th>Tipo</th><th>Nivel / Rango</th><th>Ejes</th><th></th></tr></thead>
                          <tbody>
                            <tr v-for="el in elementosDiseno.slice(0, 20)" :key="el.uid">
                              <td><input v-model="el.id_elemento" class="input ct-mono" style="padding:4px 6px;width:85px" /></td>
                              <td><input v-model="el.tipo_elemento" class="input" style="padding:4px 6px" /></td>
                              <td><input v-model="el.nivel_rango" class="input ct-mono" style="padding:4px 6px" /></td>
                              <td><input v-model="el.ejes" class="input ct-mono" style="padding:4px 6px" /></td>
                              <td><button class="btn btn-yellow btn-sm" @click="guardarFilaElementoDiseno(el)">Guardar</button></td>
                            </tr>
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                  <div v-else class="card muted" style="text-align:center;padding:28px">No hay dudas abiertas con ese filtro.</div>
                </div>
              </div>

              <!-- TAB: ESCLEROMETRÍA -->
              <div v-if="obraTab === 'escl' && estadoActual" class="fade-in stack">
                <div class="card row-between">
                  <div class="row">
                    <strong>Motor Esclerometría</strong>
                    <select class="input ct-mono" style="width:auto" :value="(estadoActual.esclerometria && estadoActual.esclerometria.criterio) || 'sin-descarte'" @change="cambiarCriterioEscl($event.target.value)">
                      <option value="sin-descarte">Sin descarte (decisión Steven)</option>
                      <option value="astm-c805">ASTM C805 (±6, máx 2 descartes)</option>
                      <option value="silverschmidt">SilverSchmidt (quita menor y mayor)</option>
                    </select>
                  </div>
                  <button class="btn btn-yellow" @click="modalEscl = true">+ Agregar punto</button>
                </div>

                <div class="grid-4">
                  <div class="card"><div class="kpi-label">Puntos válidos</div><div class="ct-display kpi-val">{{ esclResumen.validos }}</div></div>
                  <div class="card"><div class="kpi-label">f'c promedio</div><div class="ct-display kpi-val">{{ esclResumen.media !== null ? Math.round(esclResumen.media) : '—' }} <span style="font-size:12px">kg/cm²</span></div></div>
                  <div class="card"><div class="kpi-label">Desv. muestral</div><div class="ct-display kpi-val">{{ esclResumen.desv !== null ? '±' + esclResumen.desv.toFixed(1) : '—' }}</div></div>
                  <div class="card"><div class="kpi-label">Resistencia menor</div><div class="ct-display kpi-val">{{ esclResumen.menor !== null ? Math.round(esclResumen.menor) : '—' }} <span style="font-size:12px">kg/cm²</span></div></div>
                </div>

                <div class="table-wrap">
                  <table>
                    <thead><tr><th>Elemento</th><th>Nivel</th><th>Q medio</th><th>f'c equipo</th><th>f'c diseño</th><th>Cumple</th><th></th></tr></thead>
                    <tbody>
                      <tr v-for="p in esclResumen.puntos" :key="p.id">
                        <td><strong>{{ p.elemento }}</strong></td>
                        <td class="ct-mono muted">{{ p.nivel }}</td>
                        <td class="ct-mono">{{ p.res.qMedio !== null ? p.res.qMedio.toFixed(1) : '—' }} ({{ p.res.n }})</td>
                        <td class="ct-mono"><strong>{{ p.fcEquipo || '—' }}</strong></td>
                        <td class="ct-mono muted">{{ p.fcDiseno || '—' }}</td>
                        <td class="ct-mono" :class="p.res.cumple === 'Sí' ? 'c-ok' : 'c-warn'" style="font-weight:700">{{ p.res.cumple }}</td>
                        <td style="text-align:right"><button class="btn btn-sm btn-danger" @click="eliminarPuntoEscl(p.id)">Quitar</button></td>
                      </tr>
                      <tr v-if="!esclResumen.puntos.length"><td colspan="7" class="muted" style="text-align:center;padding:22px">Sin puntos de esclerometría registrados.</td></tr>
                    </tbody>
                  </table>
                </div>

                <div v-if="esclResumen.parrafo" class="card-subtle">
                  <div class="kicker" style="margin-bottom:4px">Párrafo sugerido Sección 5.4</div>
                  <div>{{ esclResumen.parrafo }}</div>
                </div>
              </div>

              <!-- TAB: INFORMES (CON CORRECCIONES Y REHACER) -->
              <div v-if="obraTab === 'informes'" class="fade-in stack">
                <div class="row-between" style="border-bottom:1px solid var(--line);padding-bottom:10px">
                  <div class="row">
                    <button class="tab-btn" :class="{ active: informesSub === 'emitidos' }" @click="informesSub = 'emitidos'">Emitidos <span class="tab-meta ct-mono">{{ informesObra.length }}</span></button>
                    <button class="tab-btn" :class="{ active: informesSub === 'correcciones' }" @click="informesSub = 'correcciones'">Correcciones <span class="tab-meta ct-mono">{{ (estadoActual && estadoActual.correcciones ? estadoActual.correcciones.length : 0) }}</span></button>
                  </div>
                  <button v-if="informesSub === 'correcciones'" class="btn btn-yellow btn-sm" @click="modalCorr = true">+ Registrar corrección</button>
                </div>

                <div v-if="informesSub === 'emitidos'" class="stack">
                  <!-- Barra generadora de informes PDF (Supervisión STP + Levantamiento) -->
                  <div class="card grid-2" style="gap:14px">
                    <div class="stack-sm">
                      <div class="kicker">Supervisión STP-MIVED (PDF)</div>
                      <div class="muted" style="font-size:12px">Genera informe formato STP-MIVED desde una visita de Campo Nube o Visita STP y guárdalo en Supabase.</div>
                      <div class="row" style="gap:8px;flex-wrap:wrap">
                        <select v-model="informeSelStp" class="input" style="flex:1;min-width:170px">
                          <option value="">Última visita de supervisión disponible</option>
                          <option v-for="p in campoPaquetes.filter(function (x) { return x.modo === 'supervision'; })" :key="'p-' + p.id" :value="'paq:' + p.id">
                            [Campo Nube] {{ p.nombre_visita }} ({{ fmtFecha(p.fecha_visita) }})
                          </option>
                          <option v-for="v in visitasObra" :key="'v-' + v.id" :value="'vis:' + v.id">
                            [Visita #{{ v.numero || '—' }}] {{ v.nombre_carpeta }}
                          </option>
                        </select>
                        <button class="btn btn-yellow" :disabled="!!generandoInforme" @click="generarInformeStp()">
                          {{ generandoInforme === 'stp' ? 'Generando STP...' : 'Generar STP (PDF)' }}
                        </button>
                      </div>
                    </div>

                    <div class="stack-sm">
                      <div class="kicker">Levantamiento Estructural HV (PDF)</div>
                      <div class="muted" style="font-size:12px">Incluye portada, ficha técnica, planta marcada, elementos, fotos de obra y datos GPR/esclerometría.</div>
                      <div class="row" style="gap:8px;flex-wrap:wrap">
                        <select v-model="informeSelLev" class="input" style="flex:1;min-width:170px">
                          <option value="">Todas las visitas de levantamiento ({{ campoPaquetes.filter(function (x) { return x.modo !== 'supervision'; }).length }})</option>
                          <option v-for="p in campoPaquetes.filter(function (x) { return x.modo !== 'supervision'; })" :key="'l-' + p.id" :value="p.id">
                            {{ p.nombre_visita }} ({{ p.modo }} · {{ p.total_elementos }} elem.)
                          </option>
                        </select>
                        <button class="btn btn-yellow" :disabled="!!generandoInforme" @click="generarInformeLevantamiento()">
                          {{ generandoInforme === 'levantamiento' ? 'Generando PDF...' : 'Generar Levantamiento (PDF)' }}
                        </button>
                      </div>
                    </div>
                  </div>

                  <!-- Vista previa PDF embebida -->
                  <div v-if="informePreview" class="card stack-sm">
                    <div class="row-between">
                      <div class="row">
                        <span class="pill ct-mono pill-ok">{{ informePreview.formato }}</span>
                        <strong>{{ informePreview.nombre }}</strong>
                      </div>
                      <div class="row" style="gap:6px">
                        <a :href="informePreview.url" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Abrir en pestaña ↗</a>
                        <button class="btn btn-sm" @click="informePreview = null">Cerrar vista</button>
                      </div>
                    </div>
                    <iframe :src="informePreview.url" style="width:100%;height:72vh;border:1px solid var(--line);border-radius:8px;background:#fff"></iframe>
                  </div>

                  <!-- Listado de informes emitidos -->
                  <div class="stack-sm">
                    <div v-for="(inf, i) in informesObra" :key="inf.informe_nube_id || inf.ruta || i" class="card row-between">
                      <div class="stack-sm" style="gap:4px">
                        <div class="row" style="flex-wrap:wrap;gap:6px">
                          <span class="pill ct-mono" :class="inf.con_dudas ? 'pill-warn' : 'pill-ok'">{{ inf.formato || inf.tipo || 'STP-MIVED' }}</span>
                          <span class="pill ct-mono">v{{ inf.version || 1 }}</span>
                          <span v-if="inf.storage_path_pdf" class="pill ct-mono" style="background:var(--info-soft);color:var(--info)">Nube ✓</span>
                          <span v-if="inf.estado && inf.estado !== 'Generado'" class="pill pill-warn">{{ inf.estado }}</span>
                          <strong style="font-size:14px">{{ inf.nombre || inf.archivo || 'Informe PDF' }}</strong>
                        </div>
                        <div class="ct-mono muted" style="font-size:12px">{{ fmtFecha(inf.fecha) }}<span v-if="inf.bytes"> · {{ Math.max(1, Math.round(inf.bytes / 1024)) }} KB</span></div>
                      </div>
                      <div class="row" style="gap:6px">
                        <button v-if="urlInformeItem(inf) && inf.existe !== false" class="btn btn-sm btn-yellow" @click="previsualizarInforme(inf)">Ver aquí</button>
                        <a v-if="urlInformeItem(inf) && inf.existe !== false" :href="urlInformeItem(inf)" target="_blank" rel="noopener" class="btn btn-sm btn-subtle">Abrir PDF ↗</a>
                        <span v-else class="pill pill-bad">Sin archivo</span>
                      </div>
                    </div>
                    <div v-if="!informesObra.length" class="card muted" style="text-align:center;padding:26px">Aún no se han generado PDFs en esta obra. Usa los botones de arriba para emitir un informe STP-MIVED o de Levantamiento.</div>
                  </div>
                </div>

                <div v-else class="stack-sm">
                  <div v-for="c in (estadoActual && estadoActual.correcciones) || []" :key="c.id" class="card row-between">
                    <div class="stack-sm" style="gap:3px">
                      <div class="row"><strong>{{ c.informe }}</strong><span class="pill" :class="pillClase(c.estado)">{{ c.estado }}</span></div>
                      <div>{{ c.que }}</div>
                      <div class="ct-mono muted" style="font-size:11.5px">{{ c.donde }} · {{ c.pedidoPor }} · {{ fmtFecha(c.fecha) }}</div>
                    </div>
                    <button v-if="c.estado === 'Pendiente'" class="btn btn-yellow btn-sm" @click="marcarCorreccionAplicada(c.id)">Marcar aplicada</button>
                  </div>
                  <div v-if="!(estadoActual && estadoActual.correcciones && estadoActual.correcciones.length)" class="card muted" style="text-align:center;padding:24px">No hay correcciones registradas.</div>
                </div>
              </div>

              <!-- TAB: CIERRE STP -->
              <div v-if="obraTab === 'cierre' && estadoActual && estadoActual.cierre" class="fade-in stack">
                <div class="card row-between">
                  <div>
                    <div class="muted" style="font-size:12px">Cierre de Obra STP (formato oficial MIVED · firmas siempre en blanco)</div>
                    <div class="row" style="margin-top:4px">
                      <select class="input" style="width:auto;font-weight:600" :value="estadoActual.cierre.estado" @change="cambiarEstadoCierre($event.target.value)">
                        <option>Abierto</option><option>Reuniendo</option><option>En redacción</option><option>En revisión</option><option>Entregado</option>
                      </select>
                    </div>
                  </div>
                </div>

                <div class="card stack-sm">
                  <span class="ct-display" style="font-size:16px">Verificaciones automáticas (en vivo desde la BD)</span>
                  <div class="grid-2">
                    <div v-for="a in cierreAutos" :key="a.texto" class="card-subtle row-between">
                      <div><div>{{ a.texto }}</div><div class="ct-mono muted" style="font-size:11.5px">{{ a.detalle }}</div></div>
                      <span class="pill" :class="pillClase(a.estado)">{{ a.estado }}</span>
                    </div>
                  </div>
                </div>

                <div class="grid-2">
                  <div class="card stack-sm">
                    <span class="ct-display" style="font-size:16px">Checklist Oficial STP (clic para marcar)</span>
                    <button v-for="item in estadoActual.cierre.checklist" :key="item.id" class="card-subtle row-between" style="text-align:left;width:100%" @click="alternarCheckCierre(item.id)">
                      <span style="flex:1">{{ item.texto }}</span>
                      <span class="pill" :class="pillClase(item.estado)">{{ item.estado }}</span>
                    </button>
                  </div>
                  <div class="card stack-sm">
                    <span class="ct-display" style="font-size:16px">Secciones del Informe de Cierre</span>
                    <button v-for="s in estadoActual.cierre.secciones" :key="s.id" class="card-subtle row-between" style="text-align:left;width:100%" @click="ciclarSeccionCierre(s.id)">
                      <strong>{{ s.titulo }}</strong>
                      <span class="pill" :class="pillClase(s.estado)">{{ s.estado }}</span>
                    </button>
                  </div>
                </div>
              </div>

              <!-- TAB: CONFIGURACIÓN (PLANOS VIVEN AQUÍ) -->
              <div v-if="obraTab === 'config' && estadoActual" class="fade-in grid-2">
                <!-- Planos estructurales -->
                <section class="card stack-sm">
                  <div class="row-between">
                    <span class="ct-display" style="font-size:16px">Planos Estructurales</span>
                    <span class="pill ct-mono">{{ planosObra.length }} versión(es) · {{ elementosCount !== null ? elementosCount + ' elem.' : '—' }}</span>
                  </div>
                  <div v-for="pl in planosObra.slice(0, 2)" :key="pl.id" class="card-subtle row-between">
                    <div>
                      <div style="font-weight:600">Rev. {{ pl.revision || 1 }}{{ pl.etiqueta_revision ? (' · ' + pl.etiqueta_revision) : '' }} — {{ pl.vectorial_archivo || 'PDF estructural' }}</div>
                      <div class="ct-mono muted" style="font-size:11.5px">{{ pl.vectorial_paginas || '—' }} págs.{{ pl.fecha_plano ? (' · ' + fmtFecha(pl.fecha_plano)) : '' }}</div>
                    </div>
                    <span class="pill ct-mono" :class="pl.estado === 'vigente' ? 'pill-ok' : ''">{{ pl.estado || 'vigente' }}</span>
                  </div>
                  <div class="divider"></div>
                  <div class="grid-2">
                    <label class="stack-sm"><span class="muted">PDF Vectorial</span><input id="planoVecInput" type="file" accept=".pdf" class="input" /></label>
                    <label class="stack-sm"><span class="muted">PDF Sellado</span><input id="planoSelInput" type="file" accept=".pdf" class="input" /></label>
                  </div>
                  <label class="stack-sm" style="max-width:220px"><span class="muted">Fecha plano (opcional)</span><input v-model="planosForm.fecha_plano" class="input ct-mono" placeholder="DD/MM/AAAA" /></label>
                  <div class="row">
                    <button class="btn btn-yellow" :disabled="subiendoPlanos" @click="subirPlanosObra">{{ subiendoPlanos ? 'Subiendo planos...' : 'Subir planos' }}</button>
                  </div>

                  <div class="divider"></div>
                  <!-- LLENADO DE TABLAS DE DISEÑO (2 MODOS: PROMPT+JSON, MANUAL/EXCEL) -->
                  <div class="row-between">
                    <span class="ct-display" style="font-size:15px">Llenar Tablas de Diseño</span>
                    <div class="row" style="gap:4px">
                      <button class="btn btn-sm" :class="disenoModo === 'prompt' ? 'btn-yellow' : 'btn-subtle'" @click="disenoModo = 'prompt'">Prompt + JSON</button>
                      <button class="btn btn-sm" :class="disenoModo === 'manual' ? 'btn-yellow' : 'btn-subtle'" @click="disenoModo = 'manual'">A mano / Excel</button>
                    </div>
                  </div>

                  <!-- MODO 1: PROMPT YA ESTABLECIDO + PEGAR JSON ($0, sin esperas) -->
                  <div v-if="disenoModo === 'prompt'" class="card-subtle stack-sm" style="font-size:12px">
                    <div class="muted">1. Copia el prompt establecido y pégalo con tu PDF en Claude, Gemini o ChatGPT. 2. Pega el JSON resultante abajo:</div>
                    <div class="row">
                      <select v-model="disenoPromptTipo" class="input" style="width:auto">
                        <option value="TODO">Todo el plano (Columnas, Muros, Vigas, Losas, Zapatas)</option>
                        <option value="COLUMNA">Solo Columnas</option>
                        <option value="MURO H.A.">Solo Muros H.A.</option>
                        <option value="VIGA">Solo Vigas</option>
                        <option value="LOSA">Solo Losas</option>
                        <option value="ZAPATA">Solo Zapatas</option>
                      </select>
                      <button class="btn btn-yellow btn-sm" @click="copiarPromptDiseno">Copiar Prompt CATDIC</button>
                    </div>
                    <textarea v-model="disenoJsonInput" class="input ct-mono" rows="5" placeholder='Pega aquí el JSON devuelto por tu IA (ej. {"elementos": [{"id_elemento": "C-1", "tipo_elemento": "COLUMNA", ...}]})'></textarea>
                    <div class="row-between">
                      <span class="muted">Se guarda confirmado al instante para cruzar con campo y generar STP-MIVED.</span>
                      <button class="btn btn-yellow btn-sm" :disabled="disenoGuardando || !disenoJsonInput.trim()" @click="importarDisenoDesdeJson">
                        {{ disenoGuardando ? 'Guardando...' : 'Llenar tabla desde JSON' }}
                      </button>
                    </div>
                  </div>

                  <!-- MODO 2: ENTRADA A MANO O PEGAR DESDE EXCEL -->
                  <div v-if="disenoModo === 'manual'" class="card-subtle stack-sm" style="font-size:12px">
                    <div style="font-weight:600">Agregar elemento a mano</div>
                    <div class="grid-3">
                      <input v-model="disenoManualForm.id_elemento" class="input ct-mono" placeholder="ID (ej. C-1, MH-1)" />
                      <select v-model="disenoManualForm.tipo_elemento" class="input">
                        <option value="COLUMNA">COLUMNA</option>
                        <option value="MURO H.A.">MURO H.A.</option>
                        <option value="VIGA">VIGA</option>
                        <option value="LOSA">LOSA</option>
                        <option value="ZAPATA">ZAPATA</option>
                      </select>
                      <input v-model="disenoManualForm.nivel_rango" class="input" placeholder="Nivel (ej. S-1 @ E-3)" />
                      <input v-model="disenoManualForm.ejes" class="input" placeholder="Ejes (ej. A-1)" />
                      <input v-model="disenoManualForm.b_m" class="input ct-mono" placeholder="b / esp. (m) ej. 0.40" />
                      <input v-model="disenoManualForm.h_m" class="input ct-mono" placeholder="h (m) ej. 0.60" />
                      <input v-model="disenoManualForm.fc" class="input ct-mono" placeholder="f'c ej. 350 kg/cm2" />
                      <input v-model="disenoManualForm.acero_longitudinal" class="input" placeholder='Acero ej. 8 Ø 3/4"' />
                      <input v-model="disenoManualForm.estribos" class="input" placeholder='Estribos ej. Ø 3/8" @ 0.10' />
                    </div>
                    <div class="row-between">
                      <span class="muted">O pega varias filas directo desde Excel (Tab / ; / ,):</span>
                      <button class="btn btn-yellow btn-sm" :disabled="disenoGuardando" @click="agregarDisenoManual">+ Agregar elemento</button>
                    </div>
                    <textarea v-model="disenoExcelInput" class="input ct-mono" rows="3" placeholder="ID&#9;Tipo&#9;Nivel&#9;Ejes&#9;b(m)&#9;h(m)&#9;f'c&#9;Acero&#9;Estribos"></textarea>
                    <div class="row" style="justify-content:flex-end">
                      <button class="btn btn-subtle btn-sm" :disabled="disenoGuardando || !disenoExcelInput.trim()" @click="importarDisenoDesdeExcel">Importar filas de Excel</button>
                    </div>
                  </div>

                  <!-- CATÁLOGO ACTUAL DE ELEMENTOS DE DISEÑO -->
                  <div v-if="elementosDiseno && elementosDiseno.length" class="stack-sm" style="margin-top:6px">
                    <div class="row-between">
                      <span class="muted" style="font-size:12px">Catálogo de diseño cargado ({{ elementosDiseno.length }})</span>
                      <input v-model="disenoFiltro" class="input" style="max-width:190px;padding:4px 8px;font-size:12px" placeholder="Filtrar ID, tipo o nivel..." />
                    </div>
                    <div style="max-height:200px;overflow-y:auto;display:flex;flex-direction:column;gap:4px">
                      <div v-for="el in elementosDisenoFiltrados()" :key="el.uid" class="card-subtle row-between" style="padding:6px 8px;font-size:11.5px">
                        <div>
                          <strong class="ct-mono">{{ el.id_elemento }}</strong>
                          <span class="pill ct-mono" style="margin:0 4px">{{ el.tipo_elemento }}</span>
                          <span class="muted">{{ el.nivel_rango }} · {{ el.ejes }}</span>
                          <div class="muted ct-mono" style="font-size:11px">{{ resumenDatosDiseno(el) }}</div>
                        </div>
                        <button class="btn btn-sm btn-subtle" title="Eliminar fila" @click="eliminarElementoDisenoConfig(el.uid)">✕</button>
                      </div>
                    </div>
                  </div>
                </section>

                <!-- Tipo de obra y Métrica de progreso -->
                <section class="card stack-sm">
                  <span class="ct-display" style="font-size:16px">Tipo de Obra y Métrica de Progreso</span>
                  <div class="muted" style="font-size:12px">Tipo de obra (define si activa Visor GPR y Esclerometría o Cierre STP):</div>
                  <div class="grid-2">
                    <button class="card-subtle" style="text-align:left" :style="estadoActual.tipo_obra === 'supervision' ? 'border-color:var(--accent);background:var(--accent-soft)' : ''" @click="guardarEstadoObra({ tipo_obra: 'supervision' }, 'Modo cambiado a Supervisión STP')">
                      <strong>Supervisión STP</strong><div class="muted" style="font-size:11.5px">Visitas · Dudas · Cierre STP</div>
                    </button>
                    <button class="card-subtle" style="text-align:left" :style="estadoActual.tipo_obra === 'levantamiento' ? 'border-color:var(--accent);background:var(--accent-soft)' : ''" @click="guardarEstadoObra({ tipo_obra: 'levantamiento' }, 'Modo cambiado a Levantamiento + Visor GPR')">
                      <strong>Levantamiento + GPR</strong><div class="muted" style="font-size:11.5px">Visor GPR · Esclerometría</div>
                    </button>
                  </div>
                  <div class="muted" style="font-size:12px;margin-top:4px">Métrica de progreso al entrar a la obra:</div>
                  <div class="grid-2">
                    <button class="card-subtle" style="text-align:left" :style="estadoActual.metrica_tipo !== 'edificios' ? 'border-color:var(--accent);background:var(--accent-soft)' : ''" @click="guardarEstadoObra({ metrica_tipo: 'torre' }, 'Métrica cambiada a Por pisos (Torre)')">
                      <strong>Por pisos (Torre)</strong><div class="muted" style="font-size:11.5px">Matriz S-1 … Techo</div>
                    </button>
                    <button class="card-subtle" style="text-align:left" :style="estadoActual.metrica_tipo === 'edificios' ? 'border-color:var(--accent);background:var(--accent-soft)' : ''" @click="guardarEstadoObra({ metrica_tipo: 'edificios' }, 'Métrica cambiada a Por edificios')">
                      <strong>Por edificios / bloques</strong><div class="muted" style="font-size:11.5px">Bloques H2, H5…</div>
                    </button>
                  </div>
                  <div class="divider"></div>
                  <div class="row-between"><span class="muted">proyecto_suite_id (para CATDIC Campo v3)</span><strong class="ct-mono">{{ obraActual.id }}</strong></div>
                  <div class="divider"></div>
                  <div class="stack-sm" style="font-size:12px">
                    <span class="muted">Nombre del proyecto en Visor GPR (si difiere del nombre de la obra, ej. <code>Portofino</code> o <code>Villa A117-118</code>):</span>
                    <div class="row">
                      <input v-model="formGprCarpeta" class="input ct-mono" style="flex:1" :placeholder="obraActual.nombre || 'Nombre en Visor GPR'" @keyup.enter="guardarGprCarpeta" />
                      <button class="btn btn-yellow btn-sm" @click="guardarGprCarpeta">Guardar GPR</button>
                    </div>
                  </div>
                </section>

                <!-- Ficha Técnica y Licencia VUC -->
                <section class="card stack-sm">
                  <span class="ct-display" style="font-size:16px">Ficha Técnica y Licencia VUC</span>
                  <div class="grid-2">
                    <label class="stack-sm"><span class="muted">Cliente</span><input v-model="formFicha.cliente" class="input" /></label>
                    <label class="stack-sm"><span class="muted">Licencia VUC</span><input v-model="formFicha.no_licencia" class="input ct-mono" /></label>
                    <label class="stack-sm"><span class="muted">Supervisor</span><input v-model="formFicha.supervisor" class="input" /></label>
                    <label class="stack-sm"><span class="muted">Residente</span><input v-model="formFicha.residente_obra" class="input" /></label>
                    <label class="stack-sm"><span class="muted">Provincia</span><input v-model="formFicha.provincia" class="input" /></label>
                    <label class="stack-sm"><span class="muted">Sector</span><input v-model="formFicha.sector" class="input" /></label>
                  </div>
                  <label class="stack-sm"><span class="muted">Dirección</span><input v-model="formFicha.direccion_obra" class="input" /></label>
                  <div><button class="btn btn-yellow" @click="guardarFichaProyecto">Guardar ficha</button></div>
                </section>

                <!-- Carpeta Dropbox (:ro) y Zona de Peligro -->
                <section class="card stack-sm">
                  <span class="ct-display" style="font-size:16px">Carpeta Dropbox / Synology (:ro)</span>
                  <div class="muted" style="font-size:12px">Ruta absoluta a <code>LEVANTAMIENTO\\VISITA A OBRA</code> (solo lectura):</div>
                  <input v-model="formDropboxRuta" class="input ct-mono" placeholder="C:\\Users\\...\\LEVANTAMIENTO\\VISITA A OBRA" />
                  <div class="row">
                    <button class="btn btn-yellow" @click="conectarDropboxObra">Conectar y sincronizar</button>
                  </div>
                  <div class="divider" style="margin:10px 0"></div>
                  <span class="ct-display c-bad" style="font-size:14px">Eliminar obra</span>
                  <div class="muted" style="font-size:12px">Elimina esta obra y todos sus datos asociados (solo administradores de obra).</div>
                  <div>
                    <button class="btn btn-danger btn-sm" @click="abrirModalEliminarObra">Eliminar obra</button>
                  </div>
                </section>
              </div>
            </div>
          </main>

          <!-- Barra Lateral Derecha Contextual -->
          <aside v-if="panelDer.abierto" class="sidebar-right">
            <div class="panel-head">
              <span class="ct-display" style="font-size:15px">
                {{ panelDer.tipo === 'piso' ? ('Nivel ' + panelDer.payload.nivel) : panelDer.tipo === 'edificio' ? panelDer.payload.codigo : panelDer.tipo === 'visita' ? ('Visita ' + (panelDer.payload.numero || '')) : panelDer.tipo === 'gpr_marca' ? 'Inspector GPR' : 'Pulso y Acción Rápida' }}
              </span>
              <button class="btn btn-sm" @click="panelDer.abierto = false">Ocultar</button>
            </div>

            <!-- Inspector Piso -->
            <div v-if="panelDer.tipo === 'piso' && panelDer.payload" class="stack-sm">
              <label class="stack-sm">
                <div class="row-between"><span class="muted">Avance del nivel</span><strong class="ct-mono">{{ panelDer.payload.pct }}%</strong></div>
                <input type="range" min="0" max="100" step="5" v-model.number="panelDer.payload.pct" />
              </label>
              <div class="grid-2" v-if="!esLevantamiento">
                <label class="stack-sm"><span class="muted">Verticales</span><input v-model="panelDer.payload.vert" class="input" /></label>
                <label class="stack-sm"><span class="muted">Losas</span><input v-model="panelDer.payload.losa" class="input" /></label>
              </div>
              <div class="grid-2" v-else>
                <label class="stack-sm"><span class="muted">5.3 GPR</span><input v-model="panelDer.payload.gpr" class="input" /></label>
                <label class="stack-sm"><span class="muted">5.4 Escl.</span><input v-model="panelDer.payload.escl" class="input" /></label>
              </div>
              <label class="stack-sm"><span class="muted">Nota técnica</span><textarea v-model="panelDer.payload.nota" rows="2" class="input"></textarea></label>
              <button class="btn btn-yellow btn-center" @click="actualizarPiso(panelDer.payload)">Guardar nivel</button>
              <button class="btn btn-danger btn-center" @click="eliminarPiso(panelDer.payload.nivel)">Eliminar nivel</button>
            </div>

            <!-- Inspector Edificio -->
            <div v-else-if="panelDer.tipo === 'edificio' && panelDer.payload" class="stack-sm">
              <label class="stack-sm"><span class="muted">Nombre</span><input v-model="panelDer.payload.nombre" class="input" /></label>
              <label class="stack-sm">
                <div class="row-between"><span class="muted">Avance</span><strong class="ct-mono">{{ panelDer.payload.avance }}%</strong></div>
                <input type="range" min="0" max="100" step="5" v-model.number="panelDer.payload.avance" />
              </label>
              <label class="stack-sm"><span class="muted">Niveles listos</span><input v-model="panelDer.payload.pisosListos" class="input" /></label>
              <button class="btn btn-yellow btn-center" @click="actualizarEdificio(panelDer.payload)">Guardar edificio</button>
            </div>

            <!-- Inspector Visita -->
            <div v-else-if="panelDer.tipo === 'visita' && panelDer.payload" class="stack-sm">
              <div><span class="pill" :class="pillClase(panelDer.payload.estado)">{{ panelDer.payload.estado }}</span></div>
              <div style="font-weight:700">{{ panelDer.payload.nombre_carpeta || 'Visita de obra' }}</div>
              <div class="card-subtle ct-mono" style="font-size:11.5px">
                <div>Fecha: {{ fmtFecha(panelDer.payload.fecha_visita) }}</div>
                <div>ID: {{ panelDer.payload.id }}</div>
              </div>
              <button v-if="panelDer.payload.estado !== 'Procesada'" class="btn btn-yellow btn-center" @click="procesarVisita(panelDer.payload.id)">Procesar visita</button>
              <button v-else class="btn btn-subtle btn-center" @click="regenerarVisita(panelDer.payload.id)">Regenerar STP v+</button>
            </div>

            <!-- Inspector Marca GPR -->
            <div v-else-if="panelDer.tipo === 'gpr_marca' && gprMarcaSel" class="stack-sm">
              <div class="card-subtle">
                <strong>Barra {{ gprMarcaSel.id }}</strong>
                <div class="ct-mono muted" style="font-size:11.5px;margin-top:2px">X = {{ gprMarcaSel.xM.toFixed(2) }} m · t = {{ gprMarcaSel.tNs.toFixed(2) }} ns</div>
              </div>
              <div class="card-subtle">
                <div class="kpi-label">Profundidad Z (εr = {{ gprOpts.er.toFixed(1) }})</div>
                <div class="ct-display c-ok" style="font-size:22px">{{ (gprMarcaSel.tNs * 29.9792458 / (2 * Math.sqrt(gprOpts.er))).toFixed(1) }} cm</div>
              </div>
              <label class="stack-sm">
                <span class="muted">Diámetro estimado</span>
                <select v-model="gprMarcaSel.diamEst" class="input ct-mono">
                  <option>Ø 3/8" (#3)</option><option>Ø 1/2" (#4)</option><option>Ø 5/8" (#5)</option><option>Ø 3/4" (#6)</option><option>Ø 1" (#8)</option>
                </select>
              </label>
              <label class="stack-sm"><span class="muted">Nota</span><input v-model="gprMarcaSel.nota" class="input" /></label>
              <button class="btn btn-danger btn-center" @click="eliminarMarcaGpr(gprMarcaSel.id)">Eliminar marca</button>
            </div>

            <!-- Pulso y Acción Rápida -->
            <div v-else class="stack-sm">
              <div v-if="trabajoActivo" class="card-subtle stack-sm" style="border-color:var(--accent);background:var(--accent-soft)">
                <div class="row-between"><strong>Trabajo en curso</strong><span class="pill ct-mono">{{ trabajoActivo.estado }}</span></div>
                <div v-for="(ev, idx) in trabajoEventos.slice(-3)" :key="idx" class="ct-mono" style="font-size:11px">• {{ ev.tipo || ev.mensaje }}</div>
              </div>
              <div class="kicker">Atajos rápidos</div>
              <button class="btn btn-subtle btn-block" @click="sincronizarDropbox">Sincronizar Dropbox</button>
              <button class="btn btn-subtle btn-block" @click="procesarCola">Procesar cola pendiente</button>
              <button class="btn btn-subtle btn-block" @click="irGlobal('semanal')">Generar Reporte Semanal</button>
              <button class="btn btn-yellow btn-block" @click="abrirCmd">Paleta rápida (Ctrl + K)</button>
              <div class="divider"></div>
              <div class="ct-mono muted" style="font-size:11.5px">
                <div>Obras visibles: <strong style="color:var(--ink)">{{ proyectos.length }}</strong></div>
                <div>Dudas abiertas: <strong :class="dudas.length ? 'c-warn' : 'c-ok'">{{ dudas.length }}</strong></div>
              </div>
            </div>
          </aside>
        </div>
      </div>
    `
  };

  Vue.createApp(App).mount('#app');
})();
