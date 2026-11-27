#!/usr/bin/env python3
"""
Prueba de la lógica de simulación (necesita un navegador: pip install playwright && playwright install chromium).

    python3 tools/test_simulation.py

Qué comprueba, abriendo index.html con file:// y sin internet:
  1. Coherencia: para TODOS los pares de equipos de varias redes y de las actividades integradas,
     el resultado de la simulación (modo simple y avanzado) coincide con diagnose().
  2. Atribución: la falla se le marca al equipo que está mal, no al que origina el ping
     (caso del PC con IP fija en otra red que la del router WiFi).
  3. Actividades de fallas físicas (cable dañado, adaptador WiFi, contraseña): empiezan fallando, el diagnóstico
     dice la causa correcta, se resuelven con el arreglo indicado y después la simulación funciona.
  4. Cables (Cat 5 a 7, UTP/STP, fibra): velocidad real, alcance, puertos de fibra, interferencia, actividades de cableado
     y la ventana de propiedades del cable (doble clic).
  5. WiFi (WiFi 4/5/6, 2,4 y 5 GHz, distancia y señal), actividades de WiFi y la ventana del enlace.
  6. Puertos (cantidad, asignación, mover cables), routers en cascada (modo router con NAT y modo punto de acceso),
     canales WiFi y antena direccional, con sus actividades.
  7. Sin errores de JavaScript.
Sale con código distinto de 0 si algo falla.
"""
import json, pathlib, sys
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
FAST = """() => { window.animateFor = (ms, token, fn) => new Promise(r => { if (token !== trafficRunToken) return r(false); try { fn(1) } catch (e) {} r(true); });
  window.__red = []; const o = window.pulseDevice; window.pulseDevice = function (d, c, ms, t) { if (c === '#f43f5e') window.__red.push(d.name); return o(d, c, ms, t); }; }"""
WIFI_LAN = """([ip, gw]) => { state.devices = []; state.connections = []; state.nextDeviceId = 1;
  const r = createDevice('router', 300, 80); r.name = 'Router_WiFi_1'; const pc = createDevice('pc', 100, 300); pc.name = 'PC_Alumno_3';
  const nb = createDevice('laptop', 500, 250); nb.name = 'Notebook_2';
  state.connections.push({ from: r.id, to: pc.id, type: 'ethernet' }, { from: r.id, to: nb.id, type: 'wifi' });
  nb.connectedWifiSsid = r.wifiSsid; nb.wifiAuthenticated = true; pc.ipMode = 'static'; pc.ip = ip; pc.gateway = gw; reevaluateNetworkState(); }"""
RUN = """async ([s, d, proto]) => { window.__red.length = 0;
  document.getElementById('traffic-source').value = s; document.getElementById('traffic-destination').value = d; document.getElementById('traffic-protocol').value = proto;
  await startTrafficSimulation(); const S = state.devices.find(x => x.id === s), D = state.devices.find(x => x.id === d);
  return { ok: document.getElementById('traffic-status').textContent.startsWith('COMPLETADO'), diag: diagnose(S, D), red: window.__red.slice() }; }"""

problems = []
def check(cond, msg):
    if not cond: problems.append(msg)

def pairs(pg, label, mode):
    pg.evaluate("renderDevices(); renderCables(); updateTrafficSelectors(); document.getElementById('traffic-mode').value = %s; applySimMode(false)" % json.dumps(mode))
    devs = pg.evaluate("state.devices.map(d => [d.id, d.name])"); n = 0
    for s, sn in devs:
        for d, dn in devs:
            if s == d: continue
            r = pg.evaluate(RUN, [s, d, 'ICMP']); n += 1
            check(r['ok'] == (r['diag'] is None), f"[{mode}] {label}: {sn} -> {dn}: simulación={'OK' if r['ok'] else 'FALLA'} pero diagnose={'OK' if r['diag'] is None else 'FALLA'}")
    return n

with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(offline=True, locale='es', viewport={'width': 1440, 'height': 900}); pg = ctx.new_page()
    errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto('file://' + str(ROOT / 'index.html')); pg.wait_for_timeout(800); pg.evaluate(FAST)
    total = 0
    for mode in ('advanced', 'simple'):
        for label, code in (('demo', 'loadDemoTopology()'), ('dos redes', 'loadDemoTwoNetworks()')):
            pg.evaluate(code); total += pairs(pg, label, mode)
        for ip, gw in (('192.168.1.11', '192.168.1.1'), ('192.168.0.11', '0.0.0.0'), ('192.168.0.11', '192.168.0.1')):
            pg.evaluate(WIFI_LAN, [ip, gw]); total += pairs(pg, f'router WiFi + PC {ip} gw {gw}', mode)
        for i in range(pg.evaluate("ACTIVITIES.length")):
            res = pg.evaluate("""async ([i, mode, RUN]) => { const ps = ACTIVITIES[i].build(); renderDevices(); renderCables(); updateTrafficSelectors();
                document.getElementById('traffic-mode').value = mode; applySimMode(false); const v = document.getElementById('traffic-vpn'); if (v) v.checked = (i >= 12 && i <= 17);
                const out = []; for (const [s, d] of ps) out.push([s.id, d.id]); return out; }""", [i, mode, RUN])
            for s, d in res:
                r = pg.evaluate("""async ([s, d]) => { window.__red.length = 0; document.getElementById('traffic-source').value = s; document.getElementById('traffic-destination').value = d; document.getElementById('traffic-protocol').value = 'ICMP';
                    await startTrafficSimulation(); return document.getElementById('traffic-status').textContent.startsWith('COMPLETADO'); }""", [s, d])
                total += 1
            pg.evaluate("{ const v = document.getElementById('traffic-vpn'); if (v) v.checked = false; }")
        # Atribución de la falla (caso del usuario)
        pg.evaluate(WIFI_LAN, ['192.168.0.11', '0.0.0.0']); pg.evaluate("renderDevices(); renderCables(); updateTrafficSelectors(); document.getElementById('traffic-mode').value = %s; applySimMode(false)" % json.dumps(mode))
        ids = pg.evaluate("Object.fromEntries(state.devices.map(d => [d.name, d.id]))")
        for src, dst in (('Notebook_2', 'PC_Alumno_3'), ('PC_Alumno_3', 'Notebook_2'), ('Router_WiFi_1', 'PC_Alumno_3'), ('PC_Alumno_3', 'Router_WiFi_1')):
            r = pg.evaluate(RUN, [ids[src], ids[dst], 'ICMP'])
            check(not r['ok'], f"[{mode}] {src} -> {dst} debería fallar (PC fuera de la red del router)")
            check(r['red'] == ['PC_Alumno_3'], f"[{mode}] {src} -> {dst}: la falla debe marcarse en PC_Alumno_3, no en {r['red']}")
        for src, dst in (('Notebook_2', 'Router_WiFi_1'), ('Router_WiFi_1', 'Notebook_2')):
            r = pg.evaluate(RUN, [ids[src], ids[dst], 'ICMP']); check(r['ok'], f"[{mode}] {src} -> {dst} debe funcionar: el WiFi no tiene nada mal")
        # el cable/equipo avisa aunque el enlace físico esté bien
        check(pg.evaluate("!!lanMismatch(state.devices.find(d => d.name === 'PC_Alumno_3'))"), 'lanMismatch debe detectar el PC fuera de la red del router')
        check(pg.evaluate("!lanMismatch(state.devices.find(d => d.name === 'Notebook_2'))"), 'lanMismatch no debe marcar la notebook (está bien)')

    # ---- Actividades de fallas físicas: cada una debe empezar fallando, mostrar el diagnóstico correcto y poder resolverse ----
    NB = "state.devices.find(d => d.name === 'Notebook_2')"; PCA = "state.devices.find(d => d.name === 'PC_Alumno_3')"
    FIX_CABLE = "{ const c = state.connections.find(c => c.broken); setCableBroken(c.from, c.to, false); }"
    FIX_WIFI = "setWifiAdapter(%s.id, true)" % NB
    FIX_IP = "{ const pc = %s; pc.ipMode = 'dhcp'; reevaluateNetworkState(); }" % PCA
    FIX_PASS = "{ const nb = %s, r = state.devices.find(d => d.type === 'router'); window.prompt = () => r.wifiPass; connectWifi(nb.id, r.wifiSsid); }" % NB
    ACT_STEPS = {
        18: [('dañado', FIX_CABLE)],
        19: [('no es de la red de', FIX_IP)],
        20: [('adaptador WiFi apagado', FIX_WIFI)],
        21: [('no está conectado a ninguna red WiFi', FIX_PASS)],
        22: [('dañado', FIX_CABLE)],
        23: [('adaptador WiFi apagado', FIX_WIFI), ('dañado', FIX_CABLE), ('no es de la red de', FIX_IP)],
    }
    check(pg.evaluate("ACTIVITIES.length") >= 24, 'faltan las actividades nuevas (se esperaban al menos 24)')
    for mode in ('advanced', 'simple'):
        for idx, steps in ACT_STEPS.items():
            goals = pg.evaluate("i => { window.dialogs = 0; const g = ACTIVITIES[i].build(); renderDevices(); renderCables(); updateTrafficSelectors(); document.getElementById('traffic-mode').value = '%s'; applySimMode(false); window.__g = g; return g.map(([a, b]) => [a.id, b.id]); }" % mode, idx)
            for n, (expected, fix) in enumerate(steps):
                msg = pg.evaluate("window.__g.map(([a, b]) => diagnose(a, b)).find(Boolean) || null")
                check(msg is not None and expected in msg, f"[{mode}] actividad {idx + 1}, paso {n + 1}: el diagnóstico debía contener «{expected}» y fue: {msg}")
                r = pg.evaluate(RUN, [goals[0][0], goals[0][1], 'ICMP'])
                check(not r['ok'], f"[{mode}] actividad {idx + 1}, paso {n + 1}: la simulación debía fallar antes de arreglar")
                pg.evaluate(fix)
            msg = pg.evaluate("window.__g.map(([a, b]) => diagnose(a, b)).find(Boolean) || null")
            check(msg is None, f"[{mode}] actividad {idx + 1}: tras los arreglos todavía falla: {msg}")
            r = pg.evaluate(RUN, [goals[0][0], goals[0][1], 'ICMP'])
            check(r['ok'], f"[{mode}] actividad {idx + 1}: tras los arreglos la simulación debía funcionar")
        # un cable dañado se marca en rojo en sus dos extremos y el resto de la red sigue andando
        pg.evaluate("ACTIVITIES[18].build(); renderDevices(); renderCables(); updateTrafficSelectors();")
        ids = pg.evaluate("Object.fromEntries(state.devices.map(d => [d.name, d.id]))")
        r = pg.evaluate(RUN, [ids['PC_A1'], ids['PC_A2'], 'ICMP']); check(sorted(r['red']) == sorted(['PC_A2', 'Switch_A']), f"[{mode}] cable dañado: deben marcarse sus dos extremos y fue {r['red']}")
        r = pg.evaluate(RUN, [ids['PC_A1'], ids['PC_B1'], 'ICMP']); check(r['ok'], f"[{mode}] un cable dañado en PC_A2 no debe afectar a PC_A1 -> PC_B1")

    # ---- Cables: tipo, velocidad, alcance y puertos ----
    for mode in ('advanced', 'simple'):
        pg.evaluate("loadDemoTwoNetworks(); renderDevices(); renderCables(); updateTrafficSelectors(); document.getElementById('traffic-mode').value = '%s'; applySimMode(false)" % mode)
        def link(a, b, cable):
            return pg.evaluate("""([a, b, cable]) => { const A = state.devices.find(d => d.name === a), B = state.devices.find(d => d.name === b); const c = connBetween(A.id, B.id);
                c.cable = cable; const li = linkInfo(c); return { speed: li.speed, reason: li.reason, limit: li.limit }; }""", [a, b, cable])
        CASES = [  # (extremo A, extremo B, cable, velocidad esperada, motivo de caída)
            ('PC_A1', 'Switch_A', {'type': 'cat5', 'length': 10}, 100, None),
            ('PC_A1', 'Switch_A', {'type': 'cat5e', 'length': 10}, 1000, None),
            ('PC_A1', 'Switch_A', {'type': 'cat6', 'length': 30}, 1000, None),      # 10G del cable, pero el puerto del PC es de 1G
            ('PC_A1', 'Switch_A', {'type': 'cat6', 'length': 150}, 0, 'tooLong'),
            ('PC_A1', 'Switch_A', {'type': 'fiberSM', 'length': 10}, 0, 'noFiberPort'),  # el PC no tiene puerto de fibra
            ('PC_A1', 'Switch_A', {'type': 'cat6', 'length': 25, 'interference': True}, 10, None),
            ('PC_A1', 'Switch_A', {'type': 'cat6', 'length': 25, 'interference': True, 'shield': 'stp'}, 1000, None),
            ('PC_A1', 'Switch_A', {'type': 'cat7', 'length': 25, 'interference': True}, 1000, None),
            ('Router_Central', 'Switch_A', {'type': 'cat6a', 'length': 80}, 1000, None),   # cobre: los puertos son de 1G
            ('Router_Central', 'Switch_A', {'type': 'fiberMM', 'length': 250}, 10000, None),
            ('Router_Central', 'Switch_A', {'type': 'fiberMM', 'length': 350}, 0, 'tooLong'),
            ('Router_Central', 'Switch_A', {'type': 'fiberSM', 'length': 5000}, 10000, None),
        ]
        for ea, eb, cable, speed, reason in CASES:
            r = link(ea, eb, cable)
            check(r['speed'] == speed and r['reason'] == reason, f"[{mode}] cable {cable} entre {ea} y {eb}: esperado {speed} Mbps/{reason} y fue {r}")
        pg.evaluate("loadDemoTwoNetworks(); renderDevices(); renderCables();")
    # un cable demasiado largo corta el camino; con fibra vuelve a funcionar
    pg.evaluate("loadDemoTwoNetworks(); renderDevices(); renderCables(); updateTrafficSelectors(); document.getElementById('traffic-mode').value = 'advanced'; applySimMode(false)")
    ids = pg.evaluate("Object.fromEntries(state.devices.map(d => [d.name, d.id]))")
    pg.evaluate("([a, b]) => { connBetween(a, b).cable = { type: 'cat6', length: 150 }; reevaluateNetworkState(); }", [ids['Router_Central'], ids['Switch_B']])
    r = pg.evaluate(RUN, [ids['PC_A1'], ids['PC_B1'], 'ICMP']); check(not r['ok'] and 'Router_Central' in r['red'] and 'Switch_B' in r['red'], f"cable de 150 m: debe fallar y marcar sus dos extremos ({r})")
    pg.evaluate("([a, b]) => { connBetween(a, b).cable = { type: 'fiberSM', length: 150 }; reevaluateNetworkState(); }", [ids['Router_Central'], ids['Switch_B']])
    r = pg.evaluate(RUN, [ids['PC_A1'], ids['PC_B1'], 'ICMP']); check(r['ok'], 'con fibra el enlace de 150 m debe funcionar')
    # actividades de cableado: empiezan fallando, el mensaje dice la causa y se resuelven con el arreglo indicado
    SW = lambda a, b, cab: "{ const n = window.__n; connBetween(n.%s.id, n.%s.id).cable = %s; reevaluateNetworkState(); }" % (a, b, cab)
    CAB_STEPS = {
        24: [('Cat 5', SW('swA', 'a1', "{ type: 'cat5e', length: 10 }"))],
        25: [('mide 150 m', SW('r', 'swB', "{ type: 'fiberSM', length: 150 }"))],
        26: [('interferencia', SW('swA', 'a2', "{ type: 'cat6', length: 25, interference: true, shield: 'stp' }"))],
        27: [('mide 150 m', SW('r', 'swB', "{ type: 'fiberSM', length: 150 }")), ('interferencia', SW('swB', 'b1', "{ type: 'cat6', length: 25, interference: true, shield: 'stp' }")), ('Cat 5', SW('swA', 'a1', "{ type: 'cat5e', length: 10 }"))],
    }
    for mode in ('advanced', 'simple'):
        for idx, steps in CAB_STEPS.items():
            pg.evaluate("i => { const g = ACTIVITIES[i].build(); const ids = Object.fromEntries(state.devices.map(d => [d.name, d]));"
                        " window.__n = { r: ids.Router_Central, swA: ids.Switch_A, swB: ids.Switch_B, a1: ids.PC_A1, a2: ids.PC_A2, b1: ids.PC_B1 };"
                        " renderDevices(); renderCables(); updateTrafficSelectors(); document.getElementById('traffic-mode').value = '%s'; applySimMode(false);"
                        " window.__g = g.map(([a, b, s]) => [a.id, b.id, s]); }" % mode, idx)
            for n, (expected, fix) in enumerate(steps):
                f = pg.evaluate("(() => { const f = failureFor(window.__g); return f ? f.m : null; })()")
                check(f is not None and expected in f, f"[{mode}] actividad {idx + 1}, paso {n + 1}: el mensaje debía contener «{expected}» y fue: {f}")
                pg.evaluate(fix)
            f = pg.evaluate("(() => { const f = failureFor(window.__g); return f ? f.m : null; })()")
            check(f is None, f"[{mode}] actividad {idx + 1}: tras los arreglos todavía falla: {f}")
            r = pg.evaluate(RUN, [pg.evaluate("window.__g[0][0]"), pg.evaluate("window.__g[0][1]"), 'ICMP']); check(r['ok'], f"[{mode}] actividad {idx + 1}: la simulación debía funcionar tras los arreglos")
    # interfaz: el doble clic abre la ventana del cable, un clic simple no borra
    pg.evaluate("loadDemoTwoNetworks(); renderDevices(); renderCables();")
    n0 = pg.evaluate("state.connections.length")
    pg.evaluate("setToolMode('select')")
    pg.dispatch_event('#network-svg g:has(line[stroke]) >> nth=0', 'click')
    check(pg.evaluate("state.connections.length") == n0, 'un clic simple sobre un cable no debe eliminarlo')
    pg.dispatch_event('#network-svg g:has(line[stroke]) >> nth=0', 'dblclick')
    check(pg.evaluate("!!document.getElementById('cable-modal')"), 'el doble clic sobre el cable debe abrir la ventana de propiedades')
    pg.evaluate("document.getElementById('tour-card') && (document.getElementById('tour-card').style.display = 'none'); typeof endTour === 'function' && endTour(true)")
    pg.select_option('#cb-type', 'cat6a'); pg.fill('#cb-len', '40'); pg.click("#cable-modal button:has-text('Aplicar')", force=True)
    check(pg.evaluate("!document.getElementById('cable-modal') && state.connections.some(c => c.cable && c.cable.type === 'cat6a' && c.cable.length === 40)"), 'Aplicar debe guardar el tipo y la longitud del cable')
    # cable nuevo elegido en la barra: la fibra solo entre equipos con puerto de fibra
    pg.evaluate("state.devices = []; state.connections = []; state.nextDeviceId = 1; const s1 = createDevice('switch', 200, 200), s2 = createDevice('switch', 500, 200), pc = createDevice('pc', 350, 400); window.__t = { s1: s1.id, s2: s2.id, pc: pc.id }; renderDevices(); renderCables();")
    pg.select_option('#cable-type-select', 'fiberSM')
    check(pg.evaluate("state.activeTool === 'cable' && state.newCableType === 'fiberSM'"), 'al elegir un tipo de cable se debe activar la herramienta Conectar Cable')
    pg.evaluate("handleCableClick(window.__t.s1); handleCableClick(window.__t.pc)")
    check(pg.evaluate("state.connections.length") == 0, 'la fibra no debe poder conectar un switch con un PC (sin puerto de fibra)')
    pg.select_option('#cable-type-select', 'fiberSM')
    pg.evaluate("handleCableClick(window.__t.s1); handleCableClick(window.__t.s2)")
    check(pg.evaluate("state.connections.length === 1 && state.connections[0].cable && state.connections[0].cable.type === 'fiberSM'"), 'la fibra debe poder conectar dos switches y quedar guardada en el cable')
    pg.select_option('#cable-type-select', 'cat5e')
    # WiFi: aunque el ISP o el router de varias redes se hayan creado ANTES, los teléfonos se conectan al router WiFi (no al ISP)
    pg.evaluate("""() => { state.devices = []; state.connections = []; state.nextDeviceId = 1;
        const isp = createDevice('cloud', 600, 100), lr = createDevice('lrouter', 300, 300), r = createDevice('router', 300, 100);
        state.connections.push({ from: r.id, to: isp.id, type: 'ethernet' });
        const ph = [createDevice('phone', 100, 300), createDevice('phone', 150, 400), createDevice('phone', 200, 500)];
        window.prompt = () => r.wifiPass; reevaluateNetworkState(); window.__w = { r: r.id, ph: ph.map(p => p.id), ssid: r.wifiSsid }; }""")
    pg.evaluate("() => { for (const id of window.__w.ph) connectWifi(id, window.__w.ssid); }")
    wl = pg.evaluate("state.connections.filter(c => c.type === 'wifi').map(c => [c.from, c.to])")
    check(len(wl) == 3 and all(b == pg.evaluate("window.__w.r") for _, b in wl), f"los 3 teléfonos deben conectarse al router WiFi aunque otros equipos se hayan creado antes: {wl}")
    # fibra: el router WiFi solo puede usarla hacia Internet
    pg.evaluate("state.devices = []; state.connections = []; state.nextDeviceId = 1; const a = createDevice('router', 200, 200), i = createDevice('cloud', 500, 200), s = createDevice('switch', 800, 200); window.__f = { r: a.id, i: i.id, s: s.id }; renderDevices(); renderCables();")
    pg.select_option('#cable-type-select', 'fiberSM')
    check(pg.evaluate("document.body.classList.contains('fiber-mode')"), 'al elegir fibra se deben atenuar los equipos sin puerto de fibra')
    pg.evaluate("handleCableClick(window.__f.r); handleCableClick(window.__f.s)")
    check(pg.evaluate("state.connections.length") == 0, 'la fibra no debe unir un router WiFi con un switch')
    pg.select_option('#cable-type-select', 'fiberSM')
    pg.evaluate("handleCableClick(window.__f.r); handleCableClick(window.__f.i)")
    check(pg.evaluate("state.connections.length === 1 && linkInfo(state.connections[0]).speed === 1000"), 'la fibra debe poder unir el router WiFi con Internet (ISP), a 1 Gbps')
    pg.select_option('#cable-type-select', 'cat5e')
    # ---- WiFi: estándar, banda, distancia y señal ----
    pg.evaluate("buildWifiRange({ std: 'n', band: '2.4', dist: 10 }); renderDevices(); renderCables();")
    def wcalc(std, band, dist, client='laptop'):
        return pg.evaluate("""([std, band, dist, client]) => { const r = state.devices.find(d => d.type === 'router'), c = state.devices.find(d => d.name === 'Notebook_2');
            c.type = client; r.wifiStandard = std; r.wifiBand = band; c.x = r.x + Math.round(dist * PX_PER_M); c.y = r.y; const li = linkInfo(connBetween(r.id, c.id));
            return { signal: li.signal, speed: li.speed, down: li.down }; }""", [std, band, dist, client])
    WCASES = [('n', '2.4', 10, 'laptop', 'excellent', 150), ('n', '2.4', 30, 'laptop', 'good', 105), ('n', '2.4', 40, 'laptop', 'weak', 53), ('n', '2.4', 50, 'laptop', 'none', 0),
              ('ac', '5', 10, 'laptop', 'excellent', 866), ('ac', '5', 30, 'laptop', 'none', 0), ('ax', '5', 20, 'laptop', 'good', 840), ('ax', '2.4', 20, 'laptop', 'excellent', 574), ('ax', '2.4', 35, 'laptop', 'good', 402),
              ('ax', '5', 10, 'tv', 'excellent', 300)]  # la TV solo entiende WiFi 4: 300 Mbps en 5 GHz
    for std, band, dist, client, sig, speed in WCASES:
        r = wcalc(std, band, dist, client)
        check(r['signal'] == sig and r['speed'] == speed, f"WiFi {std} {band} GHz a {dist} m ({client}): esperado {sig}/{speed} Mbps y fue {r}")
    # actividades de WiFi: empiezan fallando, el mensaje dice la causa y se resuelven
    MOVE = "{ const nb = state.devices.find(d => d.name === 'Notebook_2'), r = state.devices.find(d => d.type === 'router'); nb.x = r.x + 300; reevaluateNetworkState(); renderCables(); }"
    RADIO = lambda f, v: "{ const r = state.devices.find(d => d.type === 'router'); setWifiRadio(r.id, '%s', '%s'); }" % (f, v)
    WIFI_STEPS = {28: [('a 52 m', MOVE)], 29: [('a 35 m', RADIO('wifiBand', '2.4'))], 30: [('150 Mbps', RADIO('wifiStandard', 'ax'))], 31: [('a 52 m', MOVE), ('105 Mbps', RADIO('wifiStandard', 'ax'))]}
    for mode in ('advanced', 'simple'):
        for idx, steps in WIFI_STEPS.items():
            pg.evaluate("i => { const g = ACTIVITIES[i].build(); renderDevices(); renderCables(); updateTrafficSelectors(); document.getElementById('traffic-mode').value = '%s'; applySimMode(false); window.__g = g.map(([a, b, s]) => [a.id, b.id, s]); }" % mode, idx)
            for n, (expected, fix) in enumerate(steps):
                f = pg.evaluate("(() => { const f = failureFor(window.__g); return f ? f.m : null; })()")
                check(f is not None and expected in f, f"[{mode}] actividad {idx + 1}, paso {n + 1}: el mensaje debía contener «{expected}» y fue: {f}")
                r = pg.evaluate(RUN, [pg.evaluate("window.__g[0][0]"), pg.evaluate("window.__g[0][1]"), 'ICMP'])
                if n == 0 and idx in (28, 29, 31): check(not r['ok'] and 'Notebook_2' in r['red'], f"[{mode}] actividad {idx + 1}: sin señal la simulación debe fallar marcando la notebook ({r})")
                pg.evaluate(fix)
            f = pg.evaluate("(() => { const f = failureFor(window.__g); return f ? f.m : null; })()")
            check(f is None, f"[{mode}] actividad {idx + 1}: tras los arreglos todavía falla: {f}")
            r = pg.evaluate(RUN, [pg.evaluate("window.__g[0][0]"), pg.evaluate("window.__g[0][1]"), 'ICMP']); check(r['ok'], f"[{mode}] actividad {idx + 1}: la simulación debía funcionar tras los arreglos")
    # al soltar un equipo fuera de alcance se pierde el DHCP (169.254.x.x) y al volver se recupera
    pg.evaluate("buildWifiRange({ dist: 10 })")
    ip1 = pg.evaluate("state.devices.find(d => d.name === 'Notebook_2').ip")
    pg.evaluate("state.devices.find(d => d.name === 'Notebook_2').x += 600; reevaluateNetworkState();")
    ip2 = pg.evaluate("state.devices.find(d => d.name === 'Notebook_2').ip")
    pg.evaluate("state.devices.find(d => d.name === 'Notebook_2').x -= 600; reevaluateNetworkState();")
    ip3 = pg.evaluate("state.devices.find(d => d.name === 'Notebook_2').ip")
    check(ip1.startswith('192.168.') and ip2.startswith('169.254.') and ip3 == ip1, f"el DHCP debe perderse fuera de alcance y recuperarse al volver ({ip1} / {ip2} / {ip3})")
    # interfaz: doble clic sobre el enlace WiFi abre su ventana y Aplicar cambia el estándar del router
    pg.evaluate("buildWifiRange({ dist: 12 }); renderDevices(); renderCables(); document.getElementById('tour-card')?.classList.add('hidden'); document.getElementById('tour-card') && (document.getElementById('tour-card').style.display = 'none'); typeof endTour === 'function' && endTour(true);")
    pg.dispatch_event('#network-svg g:has(line[stroke-dasharray="6 6"]) >> nth=0', 'dblclick')
    check(pg.evaluate("!!document.getElementById('wf-summary')"), 'el doble clic sobre el enlace WiFi debe abrir su ventana')
    pg.select_option('#wf-std', 'ax'); pg.click("#cable-modal button:has-text('Aplicar')", force=True)
    check(pg.evaluate("state.devices.find(d => d.type === 'router').wifiStandard === 'ax' && !document.getElementById('cable-modal')"), 'Aplicar debe guardar el estándar WiFi del router')
    # ---- Puertos, routers en cascada (modo router y modo punto de acceso), canales y antena ----
    def act(i, mode='advanced'):
        pg.evaluate("i => { const g = ACTIVITIES[i].build(); renderDevices(); renderCables(); updateTrafficSelectors(); document.getElementById('traffic-mode').value = '%s'; applySimMode(false); window.__g = g.map(([a, b, s]) => [a.id, b.id, s]); }" % mode, i=idx_ if False else i) if False else pg.evaluate("i => { const g = ACTIVITIES[i].build(); renderDevices(); renderCables(); updateTrafficSelectors(); document.getElementById('traffic-mode').value = '%s'; applySimMode(false); window.__g = g.map(([a, b, s]) => [a.id, b.id, s]); }" % mode, i)
    def fail_msg():
        return pg.evaluate("(() => { const f = failureFor(window.__g); return f ? f.m : null; })()")
    def goal_ok(proto='ICMP'):
        return pg.evaluate(RUN, [pg.evaluate("window.__g[0][0]"), pg.evaluate("window.__g[0][1]"), proto])
    D = lambda name: "state.devices.find(d => d.name === '%s')" % name
    for mode in ('advanced', 'simple'):
        # 33: pocos puertos
        act(32, mode)
        pg.evaluate("setToolMode('cable'); handleCableClick(%s.id); handleCableClick(%s.id)" % (D('PC_5'), D('Switch_Aula')))
        check(pg.evaluate("state.connections.length") == 4, f"[{mode}] un switch de 4 puertos lleno no debe aceptar un quinto cable")
        pg.evaluate("setPortCount(%s.id, 8)" % D('Switch_Aula'))
        pg.evaluate("setToolMode('cable'); handleCableClick(%s.id); handleCableClick(%s.id)" % (D('PC_5'), D('Switch_Aula')))
        check(pg.evaluate("state.connections.length") == 5, f"[{mode}] con 8 puertos el quinto cable debe conectarse")
        check(fail_msg() is None and goal_ok()['ok'], f"[{mode}] actividad 33: tras agrandar el switch y conectar la PC debe funcionar ({fail_msg()})")
        # 34: segundo router como punto de acceso (DHCP apagado) o en modo router (WAN)
        for fix, label in (("%s.dhcpEnabled = false; reevaluateNetworkState();" % D('Router_Aula'), 'DHCP apagado'), ("{ const b = %s, c = state.connections.find(c => (c.from === b.id || c.to === b.id) && c.type !== 'wifi' && !(c.from === b.id ? c.to : c.from === b.id) ); }" % D('Router_Aula'), None)):
            if label is None: continue
            act(33, mode); m = fail_msg()
            check(m is not None and 'Router_Aula' in m, f"[{mode}] actividad 34: debe fallar por el segundo router ({m})")
            check(not goal_ok()['ok'], f"[{mode}] actividad 34: la simulación debe fallar al principio")
            pg.evaluate(fix)
            check(pg.evaluate("isBridge(%s)" % D('Router_Aula')), f"[{mode}] un router sin DHCP y sin cable en el WAN debe ser punto de acceso")
            check(pg.evaluate("%s.ip.startsWith('192.168.1.')" % D('Notebook_2')), f"[{mode}] en modo punto de acceso la notebook recibe la IP del router principal")
            check(fail_msg() is None and goal_ok()['ok'], f"[{mode}] actividad 34 ({label}): debe funcionar ({fail_msg()})")
        # 34 alternativa: pasar el segundo router a modo router moviendo su cable al WAN
        MOVE_B_WAN = "{ const b = %s, a = %s, c = connBetween(a.id, b.id); moveCablePort(b.id, c.from, c.to, 0); }" % (D('Router_Aula'), D('Router_Principal'))
        act(33, mode); pg.evaluate(MOVE_B_WAN)
        check(pg.evaluate("!isBridge(%s) && %s.wanIp.startsWith('192.168.1.')" % (D('Router_Aula'), D('Router_Aula'))), f"[{mode}] el router en modo router recibe su IP WAN del router de arriba")
        check(fail_msg() is None and goal_ok()['ok'], f"[{mode}] actividad 34 (modo router): debe funcionar ({fail_msg()})")
        # NAT: desde la red principal no se entra a la red del segundo router, pero sí se sale
        r1 = pg.evaluate(RUN, [pg.evaluate("%s.id" % D('PC_Principal')), pg.evaluate("%s.id" % D('PC_Aula')), 'ICMP'])
        r2 = pg.evaluate(RUN, [pg.evaluate("%s.id" % D('PC_Aula')), pg.evaluate("%s.id" % D('PC_Principal')), 'ICMP'])
        check(not r1['ok'] and r2['ok'], f"[{mode}] NAT en cascada: de afuera hacia adentro debe fallar y de adentro hacia afuera funcionar ({r1['ok']}/{r2['ok']})")
        # 35: el ISP en un puerto LAN
        act(34, mode); m = fail_msg()
        check(m is not None and 'WAN' in m and not goal_ok()['ok'], f"[{mode}] actividad 35: debe fallar por el WAN ({m})")
        pg.evaluate("{ const r = %s, i = state.devices.find(d => d.type === 'cloud'), c = connBetween(r.id, i.id); moveCablePort(r.id, c.from, c.to, 0); }" % D('Router_Aula'))
        check(fail_msg() is None and goal_ok()['ok'], f"[{mode}] actividad 35: con el ISP en el WAN debe funcionar ({fail_msg()})")
        # 36: segundo router en modo router
        act(35, mode); m = fail_msg()
        check(m is not None and 'WAN' in m, f"[{mode}] actividad 36: debe fallar por el WAN ({m})")
        pg.evaluate(MOVE_B_WAN)
        check(fail_msg() is None and goal_ok()['ok'], f"[{mode}] actividad 36: moviendo el cable al WAN debe funcionar ({fail_msg()})")
        # 37: canal saturado
        act(36, mode); m = fail_msg()
        check(m is not None and 'canal 6' in m, f"[{mode}] actividad 37: debe quejarse del canal compartido ({m})")
        pg.evaluate("setWifiRadio(%s.id, 'wifiChannel', 1)" % D('Router_WiFi_1'))
        check(fail_msg() is None and goal_ok()['ok'], f"[{mode}] actividad 37: cambiando de canal debe funcionar ({fail_msg()})")
        # 38: edificios a 400 m: fibra monomodo o antena direccional
        for cab in ("{ type: 'fiberSM', length: 400 }", "{ type: 'antenna', length: 400 }"):
            act(37, mode); m = fail_msg()
            check(m is not None and '400 m' in m, f"[{mode}] actividad 38: debe fallar por la longitud ({m})")
            pg.evaluate("{ const n = %s; }" % "0")
            pg.evaluate("{ const r = state.devices.find(d => d.type === 'lrouter'), s = state.devices.find(d => d.name === 'Switch_B'); connBetween(r.id, s.id).cable = %s; reevaluateNetworkState(); }" % cab)
            check(fail_msg() is None and goal_ok()['ok'], f"[{mode}] actividad 38 ({cab}): debe funcionar ({fail_msg()})")
    # puertos: asignación, mover cables, no reducir con cables, un solo puerto en los equipos finales
    pg.evaluate("loadDemoTopology(); reevaluateNetworkState();")
    bad = pg.evaluate("""() => { const out = []; for (const d of state.devices) { const seen = new Set(); for (const c of state.connections) { if (c.type === 'wifi' || !(c.from === d.id || c.to === d.id)) continue;
        const pn = connPort(c, d.id); if (!Number.isInteger(pn)) out.push(d.name + ': sin puerto'); else if (seen.has(pn) && d.type !== 'cloud') out.push(d.name + ': puerto repetido ' + pn); seen.add(pn); } } return out; }""")
    check(not bad, f"los cables de la demo deben tener un puerto cada uno y sin repetir: {bad}")
    check(pg.evaluate("(() => { const r = state.devices.find(d => d.type === 'router'), c = routerWanConn(r); return !!c && state.devices.find(d => d.id === (c.from === r.id ? c.to : c.from)).type === 'cloud'; })()"), 'el ISP debe quedar en el puerto WAN del router')
    pg.evaluate("loadDemoTwoNetworks(); reevaluateNetworkState();")
    sw = pg.evaluate("state.devices.find(d => d.name === 'Switch_A').id"); hi = pg.evaluate("Math.max(...[...usedPorts(state.devices.find(d => d.id === %d)).keys()])" % sw)
    pg.evaluate("setPortCount(%d, 4)" % sw)
    check(pg.evaluate("state.devices.find(d => d.id === %d).portCount" % sw) >= hi, 'no se puede reducir la cantidad de puertos por debajo del puerto más alto en uso')
    pg.evaluate("{ const a = state.devices.find(d => d.name === 'PC_A1'), b = state.devices.find(d => d.name === 'PC_A2'); setToolMode('cable'); handleCableClick(a.id); handleCableClick(b.id); }")
    check(pg.evaluate("state.connections.filter(c => c.type !== 'wifi' && ((state.devices.find(d => d.id === c.from).name === 'PC_A1') || (state.devices.find(d => d.id === c.to).name === 'PC_A1'))).length") == 1, 'un PC solo tiene un puerto: un segundo cable no debe conectarse')
    # antena direccional: solo entre equipos de red
    pg.evaluate("state.devices = []; state.connections = []; state.nextDeviceId = 1; const s1 = createDevice('switch', 200, 200), s2 = createDevice('switch', 700, 200), pc = createDevice('pc', 450, 400); window.__t = { s1: s1.id, s2: s2.id, pc: pc.id }; renderDevices(); renderCables();")
    pg.select_option('#cable-type-select', 'antenna')
    pg.evaluate("handleCableClick(window.__t.s1); handleCableClick(window.__t.pc)")
    check(pg.evaluate("state.connections.length") == 0, 'la antena direccional no debe unir un switch con un PC')
    pg.select_option('#cable-type-select', 'antenna')
    pg.evaluate("handleCableClick(window.__t.s1); handleCableClick(window.__t.s2)")
    check(pg.evaluate("state.connections.length === 1 && state.connections[0].cable.type === 'antenna' && linkInfo(state.connections[0]).speed === 500"), 'la antena debe unir dos switches a 500 Mbps')
    pg.select_option('#cable-type-select', 'cat5e')
    # la pestaña Puertos se dibuja en routers y switches
    pg.evaluate("loadDemoTopology(); renderDevices(); document.getElementById('tour-card')?.classList.add('hidden'); document.getElementById('tour-card') && (document.getElementById('tour-card').style.display = 'none'); typeof endTour === 'function' && endTour(true);")
    for t_ in ('router', 'switch'):
        pg.evaluate("openDeviceModal(state.devices.find(d => d.type === '%s').id)" % t_)
        tabs = pg.evaluate("[...document.querySelectorAll('#modal-tabs button')].map(b => b.textContent.trim())")
        check('Puertos' in tabs, f"el modal de {t_} debe tener la pestaña Puertos ({tabs})")
        pg.evaluate("document.getElementById('tour-card') && (document.getElementById('tour-card').style.display = 'none')")
        pg.evaluate("() => { const dev = state.devices.find(d => d.type === '%s'); const i = [...document.querySelectorAll('#modal-tabs button')].findIndex(b => b.textContent.trim() === 'Puertos'); document.querySelectorAll('#modal-tabs button')[i].click(); }" % t_)
        check(pg.evaluate("!!document.querySelector('#modal-body table')"), f"la pestaña Puertos de {t_} debe mostrar la tabla de puertos")
        pg.evaluate("document.getElementById('modal-backdrop').classList.add('hidden')")
    check(not errs, 'errores de JavaScript: ' + '; '.join(errs[:3]))
    b.close()

if problems:
    print(f'FALLARON {len(problems)} comprobaciones:'); [print('  -', m) for m in problems[:40]]; sys.exit(1)
print(f'OK: {total} simulaciones coherentes con diagnose(), falla bien atribuida, sin errores de JavaScript.')
