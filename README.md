# Padrino HEN — PS5 Jailbreak 14.00–14.10

Servidor HEN todo-en-uno para PlayStation 4/5 en firmware **14.00–14.10**.
Un solo archivo Python, cero dependencias externas: sirve la página de
exploit por HTTPS, resuelve el DNS de la consola, envía el bootstrapper
automáticamente y muestra todo en una TUI estilo CyberDeck.

---

## Requisitos

- **Python 3.8+** (probado en 3.15) — [python.org](https://www.python.org/downloads/)
- **Windows / Linux / macOS** (en Windows los puertos 443 y 53 requieren **ejecutar como Administrador**)
- La PC y la PS5 en la **misma red local** (o puertos reenviados)
- ⚠️ **Desactiva cualquier VPN** (Mullvad, etc.) antes de arrancar: cambia tu
  IP local y la consola no te encontrará. Si no puedes, pasa `--ip` a mano.

---

## Qué descargar

Descarga todo el repositorio completo (no sirve un archivo suelto):

```bash
git clone https://github.com/B4ckd0orl/padrino-jailbreak-14.00-14.10.git
cd padrino-jailbreak-14.00-14.10
```

…o desde GitHub: **Code → Download ZIP**, descomprime y entra a la carpeta.

### Estructura mínima (no borres nada)

| Archivo / carpeta | Para qué sirve |
|---|---|
| `PadrinoHEN.py` | **El programa.** Servidor + TUI en un solo archivo |
| `host.py` | Motor HTTP/TLS interno (lo importa PadrinoHEN) |
| `scripts/fakedns.py` | DNS falso que apunta `manuals.playstation.net` a tu PC |
| `document/en/ps5/` | Página del exploit + payloads que la PS5 descarga |
| `artifacts/aniketoshen-1400/bootstrapper.elf` | Payload que se envía a la consola (auto-push por TCP 9021) |
| `certs/localhost.pem` | Certificado TLS (se regenera solo si falta) |
| `dump/`, `logs/`, `config/` | Se crean solos al arrancar |

---

## Cómo ejecutar

### 1. Arranca el servidor

```bash
# Windows (Admin):
python PadrinoHEN.py

# Linux / macOS:
sudo python3 PadrinoHEN.py
```

El script **detecta tu IP automáticamente** y la muestra al arrancar —
no hay que configurar nada. Anota esa IP, es la que pondrás en la PS5.

Verás la **TUI CyberDeck** con el pipeline HEN, telemetría y el panel de
eventos en vivo. Para el modo clásico de una línea por evento:

```bash
python PadrinoHEN.py --no-tui
```

### 2. Configura la PS5 (una sola vez)

1. **Settings → Network → Settings → Set Up Internet Connection**
2. Selecciona tu red → **Options → Advanced Settings**
3. **DNS Settings: Manual** → Primary DNS: la IP que el script muestra
   en pantalla al arrancar (ej. `192.168.1.50` — *la tuya será distinta*)
   → Secondary: en blanco
4. Guarda y abre el **User's Guide** desde la tarjeta *Guide & Tips*
5. Mantén la página abierta **~20–30 segundos** → HEN aparece en el Home
   - Si falla: cierra y reabre User's Guide una vez más

### 3. Comprueba en la TUI

| Panel / evento | Qué esperar |
|---|---|
| **CONSOLAS** | Aparece la fila de la PS5 con `page loaded` nada más abrir la guía |
| **Pág** | Sube con cada carga de la página |
| Pill **EXPLOIT** → **VERDICT** | El exploit corrió; `1` = éxito |
| **HEN PUSH** → `ENVIADO` | bootstrapper enviado por TCP 9021 |
| ★ junto a la consola | **Debug Settings desbloqueado** (verifyOk + rootFinal) |

---

## Teclas de la TUI

| Tecla | Acción |
|---|---|
| `Q` | Salir |
| `V` | Verbose (muestra beacons crudos y peticiones HTTP) |
| `P` | Pausar/redibujar |
| `I` | Guía rápida de la PS5 |
| `?` | Ayuda |

## Opciones de línea de comandos

| Flag | Efecto |
|---|---|
| `--ip X.X.X.X` | Opcional: fuerza una IP concreta. **Solo hace falta si tienes VPN** o varias tarjetas de red |
| `--port 443` | Puerto HTTPS |
| `--dns-port 53` | Puerto DNS |
| `--no-dns` | No arranca el DNS falso (usa DNS manual externo) |
| `--no-autosend` | No envía el bootstrapper; lo mandas tú por TCP 9021 |
| `--bootstrapper RUTA` | Usa otro `.elf` |
| `--verbose` | Arranca con verbose activo |
| `--no-tui` | Modo texto clásico (pipes, CI, logs) |

---

## Solución de problemas

| Síntoma | Causa / arreglo |
|---|---|
| Cero eventos, la PS5 no conecta | **VPN activa** → desactívala o usa `--ip` con tu IP de LAN real |
| `ERROR: cannot bind HTTPS port` | Puertos privilegiados → ejecuta como **Administrador** (Windows) o `sudo` |
| `DNS failed on port 53` | Otro programa usa el 53 → ciértalo o usa `--dns-port 5353` + DNS manual en la PS5 |
| La página no carga en la PS5 | Revisa que Primary DNS apunte **a la IP de la PC**, no a un router |
| Certificado TLS | Borra `certs/` y vuelve a arrancar (se regenera solo) |

---

## Avisos legales

- Solo para **hardware que te pertenezca** y fines de investigación/educación.
- Este repositorio **no incluye** firmware, dumps, claves de Sony ni código
  de Sony. Los payloads incluidos son de terceros (ver NOTICE abajo).
- Sin garantías: el uso es bajo tu responsabilidad.

### Terceros (NOTICE)

| Componente | Origen |
|---|---|
| `scripts/fakedns.py` | FakeDNS por **Crypt0s** |
| Fragmentos de IPv6 en fakedns | **ka-lite / Django** (licencia BSD/Apache) |
| `bootstrapper.elf` + payloads | **AniketosHEN**, **elfldr** y probes de la comunidad PS5 |
| Diseño de la TUI CyberDeck | derivado de **padrino.py** |

---

## Licencia

Distribuido bajo **[GPL-3.0](LICENSE)**. Si modificas o redistribuyes,
debes conservar los créditos y publicar el código fuente bajo la misma
licencia. Los componentes de terceros mantienen sus propias licencias.
