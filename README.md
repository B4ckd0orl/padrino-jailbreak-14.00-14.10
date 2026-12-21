<div align="center">

# 🎩 PADRINO HEN

### Servidor HEN todo-en-uno para PlayStation 5 — un solo archivo Python, cero dependencias, TUI en vivo estilo CyberDeck.

![PS5 FW](https://img.shields.io/badge/PS5-FW%2014.00–14.10-38bdf8?style=for-the-badge&labelColor=0d1117)
![Estado](https://img.shields.io/badge/Estado-estable-3fb950?style=for-the-badge&labelColor=0d1117)
![Python](https://img.shields.io/badge/Python-3.8%2B-38bdf8?style=for-the-badge&labelColor=0d1117)
![Licencia](https://img.shields.io/badge/Licencia-GPL--3.0-a78bfa?style=for-the-badge&labelColor=0d1117)
![Deps](https://img.shields.io/badge/Sin%20dependencias-externas-3fb950?style=for-the-badge&labelColor=0d1117)
![Plataforma](https://img.shields.io/badge/Win·Linux·macOS-suportado-58a6ff?style=for-the-badge&labelColor=0d1117)

</div>

---

## 1️⃣ ¿Qué es esto?

Padrino HEN es un **servidor local** que convierte tu PC en el host del jailbreak de la PS5. No necesitas otra computadora, ni servicios en la nube, ni instalar nada raro: **un archivo Python y ya**.

| | |
|---|---|
| 🔐 **Servidor HTTPS** | Sirve la página del exploit con certificado TLS propio. La PS5 la abre desde su User's Guide como si fuera la web oficial de Sony. |
| 🌐 **DNS falso integrado** | Redirige `manuals.playstation.net` hacia tu PC. Solo cambias el DNS en la consola y listo — sin tocar el router. |
| 🚀 **Envío automático** | En cuanto el exploit reporta éxito, manda el bootstrapper a la consola por TCP 9021 sin que hagas nada. |
| 📊 **TUI CyberDeck** | Panel en vivo con pipeline HEN, telemetría por consola, eventos HTTP/DNS/beacons y estado de Debug Settings (★). |
| 🧩 **Zero-dependencies** | Usa solo la librería estándar de Python. `pip install` no existe aquí: clonas, ejecutas, funciona. |
| 🖥️ **Multiplataforma** | Windows, Linux y macOS. En Windows solo recuerda lanzarlo como Administrador por los puertos 443 y 53. |

---

## 2️⃣ Requisitos previos

- 🐍 **Python 3.8 o superior** — descárgalo de [python.org](https://www.python.org/downloads/). En el instalador de Windows marca la casilla **«Add Python to PATH»**. Verifica con `python --version`.
- 📡 **Misma red local** — la PC y la PS5 conectadas al **mismo router** (WiFi o cable). También puedes reenviar puertos si estás remoto, pero para empezar: misma LAN.

> [!WARNING]
> ⚠️ **Desactiva cualquier VPN antes de arrancar** (Mullvad, NordVPN, etc.). La VPN cambia tu IP local y la PS5 apuntará a una dirección a la que nunca llegará — es la causa #1 de «no pasa nada». Si no puedes apagarla, pasa tu IP real con `--ip` a mano.

---

## 3️⃣ Descarga

Necesitas **el repositorio completo** — un archivo suelto no funciona porque la página del exploit y los payloads viven en las carpetas.

**Opción A — git:**

```bash
git clone https://github.com/B4ckd0orl/padrino-jailbreak-14.00-14.10.git
cd padrino-jailbreak-14.00-14.10
```

**Opción B — ZIP:** en la página del repo → **Code ▾ → Download ZIP**, descomprime y entra a la carpeta con la terminal.

### Estructura — no borres nada

```
padrino-jailbreak-14.00-14.10/
├── PadrinoHEN.py          # ⭐ EL PROGRAMA — servidor + TUI
├── host.py                # motor HTTP/TLS interno (lo importa)
├── README.md              # esta guía
├── LICENSE                # GPL-3.0
├── scripts/
│   └── fakedns.py         # DNS falso (por Crypt0s)
├── document/en/ps5/       # página del exploit + payloads JS/ELF
├── artifacts/aniketoshen-1400/
│   └── bootstrapper.elf   # payload que se envía a la consola
└── certs/                 # certificado TLS (se regenera solo)
```

`dump/`, `logs/` y `config/` **se crean solos** al primer arranque — no hace falta que existan antes.

---

## 4️⃣ Cómo ejecutarlo

### Paso 1 — Arranca el servidor con tu IP

Abre la terminal **como Administrador** (Windows) dentro de la carpeta del proyecto:

```powershell
# Windows (Admin)
python PadrinoHEN.py
```

```bash
# Linux / macOS
sudo python3 PadrinoHEN.py
```

> [!TIP]
> 💡 El script **detecta tu IP automáticamente** y la muestra al arrancar — no hay que configurar nada. Anota esa IP, es la que pondrás en la PS5.
>
> ¿No sabes tu IP? Ejecuta sin `--ip` y la detecta sola (funciona bien **sin VPN**).

### Paso 2 — Configura el DNS de la PS5 (solo la primera vez)

En la consola: **Settings → Network → Settings → Set Up Internet Connection** → tu red → **Options → Advanced Settings**:

- **DNS Settings: Manual**
- Primary DNS: la IP que el script muestra en pantalla al arrancar (ej. `192.168.1.50` — *la tuya será distinta*)
- Secondary DNS: déjalo en blanco
- Guarda los cambios

### Paso 3 — Abre el User's Guide en la PS5

Ve a la tarjeta **Guide & Tips** y abre el **User's Guide**. La consola cargará la página de exploit desde tu PC. **Mantenla abierta ~20–30 segundos.**

Si el HEN no aparece: cierra y reabre el User's Guide **una vez más**.

### Paso 4 — Mira la TUI — todo llega en vivo

Nada más abrir la guía verás la fila de la consola, el pill **PAGE** y el contador **Pág** subir. Después llegan **EXPLOIT** → **VERDICT** → **HEN PUSH**.

> [!NOTE]
> ℹ️ **¿Prefieres el modo clásico?** (una línea por evento, útil para grabar logs o piping): agrega `--no-tui`
>
> ```bash
> python PadrinoHEN.py --no-tui
> ```

---

## 5️⃣ Cómo saber que funciona

Todo se confirma desde la propia TUI — sin adivinar:

- [x] **CONSOLAS** — aparece la fila de la PS5 con estado `page loaded` apenas abres la guía
- [x] **Pág** — el contador sube con cada carga de la página
- [x] Pill **EXPLOIT** → **VERDICT** — el exploit corrió; un `1` verde significa éxito
- [x] **HEN PUSH** → estado `ENVIADO` — bootstrapper entregado por TCP 9021
- [x] **HTTP_ERR** en rojo — si ves un 404, algo de rutas se rompió (repórtalo)
- [x] ⭐ **Estrella ★ junto a la consola** — ¡**Debug Settings DESBLOQUEADO**! (verifyOk + rootFinal vistos)

> [!IMPORTANT]
> 🎉 Con la ★ visible, entra a **Settings → Debug Settings** en la PS5 y verás el menú completo. Ese es el resultado final.

---

## 6️⃣ Teclas de la TUI

| Tecla | Acción |
|---|---|
| `Q` | Salir |
| `V` | Verbose — beacons crudos + HTTP |
| `P` | Pausar el redibujado |
| `I` | Guía rápida de la PS5 |
| `?` | Ayuda / atajos |

### Opciones de línea de comandos

| Flag | Qué hace |
|---|---|
| `--ip X.X.X.X` | Opcional: fuerza una IP concreta. **Solo hace falta si tienes VPN** o varias tarjetas de red |
| `--port 443` | Puerto del servidor HTTPS |
| `--dns-port 53` | Puerto del DNS falso |
| `--no-dns` | No arranca el DNS — usa DNS externo/manual |
| `--no-autosend` | No envía el bootstrapper; lo mandas tú por TCP 9021 |
| `--bootstrapper RUTA` | Usa otro archivo `.elf` |
| `--verbose` | Arranca con verbose activado |
| `--no-tui` | Modo texto clásico (logs, pipes, CI) |

---

## 7️⃣ Solución de problemas

| Síntoma | Causa probable | Arreglo |
|---|---|---|
| Cero eventos, la PS5 no conecta | **VPN activa** — IP local cambiada | Desactiva la VPN o pasa `--ip` con tu IP de LAN real |
| `cannot bind HTTPS port 443` | Puerto privilegiado | Ejecuta como **Administrador** (Windows) o `sudo` |
| `DNS failed on port 53` | Otro programa usa el 53 | Ciértalo, o usa `--dns-port 5353` y pon ese puerto a mano en la PS5 |
| La página no carga en la PS5 | DNS mal apuntado | Primary DNS debe ser la **IP de la PC**, no la del router |
| Aviso de certificado TLS | Cert viejo o corrupto | Borra la carpeta `certs/` y vuelve a arrancar (se regenera sola) |
| Empuja pero no aparece HEN | La guía se cerró pronto | Reabre el User's Guide y déjalo **20–30 s** abierto |

---

## 8️⃣ Avisos legales

> [!WARNING]
> ⚖️ Solo para **hardware que te pertenezca**, fines de investigación y educación. Sin garantías: el uso es bajo tu responsabilidad.

> [!NOTE]
> 🧾 Este repositorio **no incluye** firmware de Sony, dumps, claves ni código de Sony. Los payloads son de terceros:

| Componente | Origen |
|---|---|
| `scripts/fakedns.py` | FakeDNS por **Crypt0s** |
| Fragmentos de IPv6 en fakedns | **ka-lite / Django** (BSD/Apache) |
| `bootstrapper.elf` + payloads | **AniketosHEN**, **elfldr** y probes de la comunidad PS5 |
| Diseño de la TUI CyberDeck | derivado de **padrino.py** |

### 📜 Licencia — GPL-3.0

Puedes usar, modificar y compartir este proyecto, pero con dos obligaciones:

- **Conservar los créditos** — no se puede borrar la autoría ni el NOTICE de terceros.
- **Publicar el código fuente** de tus modificaciones bajo la **misma licencia GPL-3.0**.

Los componentes de terceros (fakedns, payloads) **mantienen sus propias licencias** — las suyas mandan sobre las tuyas.

Ver texto completo en [`LICENSE`](LICENSE).

---

<div align="center">

**🎩 PADRINO HEN**

*PS5 Jailbreak 14.00–14.10 · Servidor HEN local · GPL-3.0*

</div>
