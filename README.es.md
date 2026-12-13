# Strata Tray

Una pequeña app de bandeja para Windows que arranca, para y cambia los modelos locales de
[Strata](https://github.com/Niko1221/Strata), y los sirve a otras apps y dispositivos como un endpoint compatible
con OpenAI. Hecha para Qwen4-35B-A3B y modelos que funcionan como él, con un proxy opcional que evita que los
agentes (asistentes de código, herramientas de automatización...) hagan que Strata relea la conversación entera
en cada turno.

*Read in English: [README.md](README.md)*

> Strata Tray es un proyecto independiente. No forma parte de Strata ni lo respaldan sus autores. No incluye
> Strata ni ningún modelo. El instalador solo instala dos paquetes de Python desde PyPI.

## Qué hace

- **Icono en la bandeja** con el estado (gris parado, naranja cargando, verde sirviendo, azul descargado, rojo
  fallo) y un menú: Arrancar, Parar, Reiniciar, Modelo, Contexto, Estado, Ajustes, Copiar la URL, Copiar la clave API.
- **Modelo y contexto, por separado**: el menú Modelo tiene los modelos que elijas en Configurar (de los que hayas
  preparado con `strata launch`), con el nombre que les pongas; el menú Contexto, los tamaños del modelo elegido.
  Cambiar de modelo conserva el contexto, y al revés. Si hay un modelo sirviendo, al elegir otra cosa se para y se
  arranca de nuevo con la misma dirección, puerto y clave; si no, queda elegida para el próximo Arrancar.
- **Contextos nuevos sin volver a preparar el modelo** (familia Qwen4): siempre se ofrecen 64K, 128K y 256K. El que
  ponga "(nuevo)" se crea en el próximo arranque a partir de otro contexto del mismo modelo, con los mismos ajustes
  (formato K/V, RAM...); si no arranca, prepáralo con `strata launch`. Las demás familias solo
  ofrecen los contextos que hayas preparado, porque `strata launch` calcula cantidades de memoria para cada uno. Un
  modelo que no tenga el contexto elegido usa el más cercano que tenga.
- **Parar es parar**: después de Parar ninguna petición arranca el modelo; los clientes reciben un error que lo dice,
  hasta que pulses Arrancar (o abras la app otra vez, también tras reiniciar el PC).
- **Si el modelo se para solo**, la app avisa, guarda lo que dijo (`data\crash-<hora>.log`, los cinco últimos) y lo
  arranca de nuevo. Si pasa dos veces en media hora, la segunda solo avisa, y lo arranca la próxima petición que pida
  ese modelo. (Si solo falla el motor de Strata y su servidor sigue, Strata lo vuelve a cargar por sí mismo con la
  próxima petición: la app te avisa.)
- **Dirección y clave al arrancar**: el servidor escucha donde elijas (este PC, tu red, una dirección de VPN como
  Tailscale) con tu clave API, que se pasan a `strata serve` al arrancar. Para eso no se reescriben ficheros de
  Strata.
- **Proxy opcional** (recomendado para agentes), ver abajo.
- **Ajuste fino opcional** (tope del pensamiento, muestreo, descarga por inactividad...). Cada ajuste vale "Lo de
  Strata" mientras no lo cambies; solo lo que pongas se escribe en la configuración de Strata.

## Requisitos

- Windows 10 u 11.
- [Strata Terminal](https://github.com/Niko1221/Strata) (`strata.cmd`), con al menos un modelo preparado: ejecuta
  `strata launch` una vez por modelo (lo descarga, lo ajusta y lo sirve; ciérralo después).
- Python 3.10 o posterior de [python.org](https://www.python.org/downloads/windows/), marcando "Add python.exe to
  PATH". El Python de Microsoft Store no sirve: guarda una copia privada de AppData, y los accesos y ajustes
  acabarían donde Windows y Strata no miran.

## Instalar

1. Descarga este repositorio (botón verde **Code** → Download ZIP, y descomprímelo) o haz `git clone`, en una
   carpeta tuya, por ejemplo `Documentos\strata-tray` (no bajo `C:\` ni en `Archivos de programa`, donde otros
   usuarios podrían cambiarla).
2. Doble clic en `install.cmd`. Instala para tu usuario los dos paquetes de Python que necesita (`pystray`,
   `pillow`) y añade **Strata Tray** al menú Inicio. `install.cmd -Desktop` añade también un acceso en el escritorio.
3. Abre **Strata Tray** desde el menú Inicio. La primera vez abre **Configurar**:
   - dónde está `strata.cmd` (lo encuentra solo si está en el PATH o en `%LOCALAPPDATA%\Strata`),
   - qué modelos van en el menú, y el nombre con el que los piden los clientes,
   - la dirección donde escuchar y el puerto,
   - si se usa el proxy,
   - la clave API: conservar la que Strata ya tiene para esos modelos (los clientes siguen funcionando) o crear
     una nueva. Una dirección accesible desde otros equipos siempre lleva clave.

Si otros dispositivos no se pueden conectar, puede que el cortafuegos de Windows bloquee Python: en *Permitir que una
aplicación pase por el Firewall de Windows* permite el `pythonw.exe` que ejecuta el proxy (sin proxy, el `python.exe`
que ejecuta Strata), solo para el tipo de red que uses.

**Para actualizarla**: sal desde su icono, sustituye los ficheros (`git pull`, o descomprime la versión nueva encima
de la vieja; `data\` no va en la descarga) y ábrela otra vez. El modelo sigue sirviendo mientras tanto. El proxy de la
versión anterior se sustituye en cuanto no hay peticiones en curso; después, cada conversación se relee entera una
vez. La ventana Estado enseña las versiones.

Para quitarla: sal desde su icono, ejecuta `install.cmd -Uninstall` (quita los accesos) y borra la carpeta. Su
subcarpeta `data\` guarda los ajustes, la clave API y los registros.

## Conectar un cliente

En el menú de la bandeja usa **Copiar la URL** y **Copiar la clave API**. Vale cualquier cliente compatible con
OpenAI:

```
URL base:  http://<dirección>:<puerto>/v1    (el puerto del proxy si el proxy está activo)
Clave API: la copiada (Authorization: Bearer ... o x-api-key)
Modelo:    cualquier nombre; o uno de /v1/models para cambiar a ese modelo (con el contexto elegido en la app)
```

## El proxy

Strata solo reutiliza lo que ya leyó de una conversación si la petición siguiente continúa **exactamente** la
conversación que tiene en memoria. Muchos agentes devuelven los turnos anteriores del asistente cambiados: sin el
razonamiento, o con los argumentos de las herramientas reescritos en otro orden. Entonces Strata relee la
conversación entera en cada turno (a 100K tokens puede ser casi un minuto).

El proxy se pone delante de Strata y:

- recuerda cada respuesta tal como la generó el motor y la repone en el historial antes de pasar la petición (el
  cliente sigue viendo lo que recibió);
- en las respuestas en streaming, manda un aviso de "sigo vivo" si el cliente lleva unos segundos sin recibir nada
  (un prompt largo, una llamada a herramienta larga), para que no corte la conexión; mientras cambia de modelo no
  manda nada;
- avisa a Strata en cuanto el cliente se va, para que la gráfica no trabaje para nadie; y si Strata se para a
  medias, el cliente recibe un error y no una llamada a herramienta que parezca terminada;
- lista los modelos del menú por su nombre en `GET /v1/models` y carga el que pida una petición (espera a las
  peticiones en curso, cambia y sigue). Cualquier otro nombre lo atiende el modelo cargado. La lista, y
  `GET /v1/models/<nombre>`, dicen el contexto de cada modelo, para que los clientes no tengan que suponerlo;
- opcionalmente (desactivado por defecto) corrige palabras chinas, japonesas o coreanas que el modelo cuela en
  texto de otro idioma, preguntando al mismo modelo la palabra buena. Esa petición aparte hace que Strata pierda
  la conversación que tenía en memoria, así que cuesta una relectura.

Solo se trata `/v1/chat/completions` (`/v1/completions` solo para el cambio de modelo); las demás peticiones GET,
POST, DELETE y OPTIONS pasan tal cual. El proxy comprueba él mismo la clave de la app para `/v1/models` y
para todo POST o DELETE; lo demás lo comprueba Strata. Sin clave (solo este PC), las páginas web abiertas en un
navegador no pueden cambiar de modelo. Su registro (`data\proxy.log`) tiene una línea por respuesta de chat
(modelo, tokens, cuánto se reutilizó, segundos hasta empezar y en total, contando un cambio de modelo, y por qué
acabó) y, con la corrección CJK activada, los fragmentos que sustituyó.

## Ajustes

| Ajuste | Lo que escribe en la configuración de Strata |
|---|---|
| Tope del pensamiento | `reasoning_budget_tokens` (0 = sin tope) |
| Esfuerzo de razonamiento (solo familia Qwen4) | `effort`, `thinking`, `ui_thinking_written` |
| Temperatura, top_p, top_k | se mezclan en `sampling` (se conservan las demás claves) |
| Descargar el modelo tras | `idle_unload_s` |
| Si el pensamiento se repite | `reasoning_loop_recovery` |

Valen para todos los modelos del menú. "Lo de Strata" deja la clave como esté. Antes del primer cambio la app guarda
una copia junto a la configuración (`<config>.strata-tray.bak`). Un valor que pongas y luego devuelvas a "Lo de
Strata" se queda como se escribió la última vez: restaura la copia, o vuelve a preparar el modelo con `strata launch`.

Los flags del motor (`--ram-budget-mib`, `--vram-reserve`...) no son ajustes de esta app: dependen de la familia del
modelo y del hardware. Strata aplica la lista `user_args` de la configuración encima de sus propios argumentos, así
que ese es su sitio, por ejemplo `"user_args": ["--vram-reserve", "960"]`. `--ram-budget-mib` necesita el arreglo de
abajo: sin él, Strata deja fuera ese flag con Qwen4.

## Arreglos opcionales para Qwen4 (ventana Estado)

La ventana Estado puede cambiar tu instalación de Strata con cada uno de estos (una línea en los dos primeros):

- **Cierre del pensamiento** (`serve\server.py`). Con tope de pensamiento, cuando Strata corta el pensamiento lo
  cierra con una línea que acaba en `\n</think>\n\n`. La plantilla de chat de Qwen4 escribe los turnos anteriores
  como `<think>...</think>respuesta` sin esos saltos de línea, así que tras cada corte el turno siguiente no coincide
  y se relee toda la conversación. La pull request [#8562](https://github.com/Niko1221/Strata/pull/8562) de Strata
  cambia esa línea para Qwen4; este es el mismo cambio.
- **Límite de RAM** (`strata_control\qwen4_family.py`). El motor de Qwen4 acepta `--ram-budget-mib`, cuánta RAM puede
  fijar para el modelo, pero `strata serve` lo deja fuera al arrancarlo. En un PC con poca RAM (visto con 16 GB) el
  motor puede entonces no arrancar, con "could not pin RAM". El arreglo deja pasar el flag; no hace nada si la
  configuración no lo lleva, por ejemplo `"user_args": ["--ram-budget-mib", "5000"]`. La ventana
  Estado enseña su valor.
- **Reutilizar la conversación** (`serve\server.py`, `serve\qwen4_dialect.py`, `serve\frontend.py`). El motor de Qwen4 solo
  sigue una conversación si el texto nuevo empieza exactamente por los tokens que tiene en memoria. El cliente devuelve
  la última respuesta como texto y Strata la vuelve a trocear. Si el modelo escribió una palabra en otros trozos, o el
  cliente cambió el orden de los argumentos de una herramienta o quitó el pensamiento, no coinciden y se relee toda la
  conversación (cerca de un minuto con 70.000 tokens en una RTX 3080 Ti). Con el arreglo, el servidor repone los tokens
  del motor cuando la respuesta es la misma. Es la pull request [#9262](https://github.com/Niko1221/Strata/pull/9262) de
  Strata, de pkailas (unas 430 líneas, sin incorporar cuando se escribió esto), en `patches\reuse.patch`. Strata escribe
  entonces una línea `qwen4 reuse:` por petición en el registro del motor; si una respuesta volvió cambiada, esa línea
  cita unas pocas palabras de ella.

Para todos:

- la app pregunta antes, guarda una copia (`<fichero>.strata-tray.orig`) y quita el arreglo con un clic;
- si tu versión de Strata ya trae el suyo, o ese código cambió, no hace nada;
- `strata update` trae una versión nueva sin ellos: la app repone los arreglos que aplicaste con ella la próxima vez que
  arranca un modelo, y avisa si no puede. Para que deje de hacerlo, quita el arreglo en la ventana Estado.

También desde una consola: `python fixes.py status`, `python fixes.py apply wrap_up`, `python fixes.py revert
ram_budget` (el tercero es `reuse`). Quitar un arreglo quita esas líneas y nada más.

## Seguridad

- La dirección por defecto es `127.0.0.1` (solo este PC). Las direcciones son IPv4. Para otros dispositivos mejor
  una dirección de VPN (Tailscale) que `0.0.0.0`. La app no arranca un servidor accesible desde otros equipos sin
  clave API.
- La clave se guarda en `data\api-key.txt` y se pasa a Strata en una variable de entorno; no se escribe en los
  registros. Tiene que ser una sola clave sin comas (Strata interpreta las comas y `none` de otra forma).
- **Parar** termina el árbol de procesos que arrancó la app, un `strata launch` del mismo modelo, y un servidor de
  Strata que escuche en el puerto del modelo. Otro programa en ese puerto no se toca: se avisa de cuál es.

## Desarrollo

```
python -m unittest discover -s tests -t .
```

Las pruebas usan una carpeta de datos temporal y ficheros de Strata falsos; no necesitan Strata ni tarjeta gráfica.
`STRATA_TRAY_DATA` elige otra carpeta de datos (las pruebas la usan), y el ajuste `api_key_file` de
`data\settings.json` guarda la clave en otro fichero.

## Licencia

MIT. Strata y los modelos tienen sus propias licencias. `patches\reuse.patch` es código de los colaboradores de Strata,
también MIT: su licencia está al principio del fichero.
