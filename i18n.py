"""Texts in English and Spanish. The language is the "language" setting, or the Windows display language."""
import ctypes

import settings as S

EN = {
    # engine
    "bad_values": "These settings are out of range: {keys}",
    "no_config": "There is no Strata run config at {path}. Set the model up once with `strata launch`.",
    "config_updated": "Strata run config updated: {keys}",
    "busy": "Another start, stop or model switch has been running for too long",
    "no_strata": "strata.cmd (Strata Terminal) was not found. Open Setup and choose it.",
    "no_key": "There is no API key and the server would listen beyond this PC. Open Setup and make a key.",
    "make_key": "{listen} can be reached from other computers, and there is no API key. Make one now?",
    "bad_key": "The API key cannot have commas and cannot be \"none\": Strata reads those differently.",
    "port_busy": "Port {port} is in use by {who}, which is not a Strata server. Close it or choose another port.",
    "cancelled": "Start cancelled",
    "key_unreadable": "The API key file cannot be read: {path} ({err})",
    "not_saved": "Could not save: {err}",
    "stop_failed": "Could not stop: {msg}",
    "port_other": "port {port} is in use by another program",
    "other_key": " (started with another API key)",
    "key_restart": "The API key changed. Restart the model: until then Strata only accepts the old one.",
    "listen_open": "{listen} can be reached from other computers. Clients will need the API key. Continue?",
    "attempt": "attempt {n} of {of}: loading the model",
    "attempt_failed": "attempt {n} did not start",
    "ready_in": "ready in {s:.0f} s",
    "not_started": "It did not start in {n} attempts. {hint}",
    "already_loaded": "already loaded",
    # tray
    "state_stopped": "stopped", "state_loading": "loading", "state_serving": "serving", "state_idle": "idle",
    "state_failed": "failed", "state_switching": "switching model",
    "proxy_relaunched": "The proxy on port {port} was not answering: started again.",
    "switch_by_app": "an app asked for another model",
    "unloaded": "model unloaded (the next request loads it)",
    "gpu_others": "Also using the graphics card: {names}. Closing them leaves more room for the model.",
    "preparing": "preparing",
    "serving_at": "Serving at {url} ({msg})",
    "start_failed": "Did not start: {msg}",
    "stopping": "stopping",
    "stopped_note": "Stopped. The graphics card memory is free.",
    "model_next_start": "Model: {name}. It will be used at the next Start.",
    "switching_to": "switching to {name}",
    "waiting_network": "waiting for the network address",
    "no_address": "The address {ip} did not appear in 3 minutes (VPN not connected?). Press Start when it is.",
    "copied": "{what} copied",
    "no_log": "No engine log yet",
    "start": "Start", "stop": "Stop", "restart": "Restart", "model": "Model", "no_models": "(none: open Setup)",
    "autostart_engine": "Start the model when the tray opens",
    "open_at_login": "Open Strata Tray at login",
    "status_menu": "Status...", "settings_menu": "Settings...", "setup_menu": "Setup...",
    "copy_url": "Copy the URL", "copy_key": "Copy the API key", "key": "API key",
    "open_log": "Open the engine log", "open_data": "Open the app's data folder",
    "quit": "Quit (leaves Strata as it is)",
    "shortcuts_done": "Shortcuts updated.", "shortcuts_failed": "Could not update the shortcuts.",
    "already_open": "Strata Tray is already open.\n\nLook for its icon next to the clock (press ^ if it is hidden).",
    # status window
    "status_title": "status", "refresh": "Refresh", "close": "Close",
    "fix_apply": "Apply the Qwen4 fix", "fix_revert": "Remove the Qwen4 fix",
    "fix_confirm": "This changes a file of Strata:\n{path}\n\nA copy is kept next to it (.strata-tray.orig). "
                   "Restart the model afterwards. Strata updates replace the file: apply it again after updating.\n\n"
                   "Apply it?",
    "fix_done": "Done. Restart the model to use it.",
    "fix_nothing": "Nothing was changed (state: {state}).",
    "h_state": "STATE", "h_profile": "MODEL", "h_clients": "CLIENTS", "h_engine": "ENGINE",
    "proxy_on": "(proxy on port {port})", "proxy_off": "(no proxy)",
    "h_config": "STRATA RUN CONFIG  {path}",
    "config_untouched": "the app does not change it (every fine-tuning setting is 'Strata default')",
    "h_fix": "QWEN4 REASONING WRAP-UP FIX (optional)",
    "fix_applied": "applied", "fix_missing": "not applied (can be applied)",
    "fix_not_needed": "not needed: this Strata version has its own",
    "fix_unknown": "unknown: this Strata version changed that code; nothing will be touched",
    "fix_absent": "Strata's server.py was not found",
    "fix_why": "With a thinking budget, Qwen4 conversations are read again in full after a cut. See README.",
    "h_gpu_others": "OTHER PROGRAMS ON THE GRAPHICS CARD:", "nothing": "none",
    "engine_silent": "ENGINE: not answering (stopped, or still loading)",
    "h_engine_now": "ENGINE", "m_context": "max context", "m_state": "state now", "m_requests": "requests",
    "m_prompt_reused": "prompt / reused", "m_decode": "decode",
    # settings
    "settings_title": "settings", "strata_default": "Strata default",
    "f_listen": "Listen on",
    "f_listen_help": "127.0.0.1 = this PC only. A VPN address (Tailscale) = your devices. 0.0.0.0 = every network "
                     "this PC is on: only with an API key, and never on a public network.",
    "f_port": "Port", "f_proxy": "Proxy for clients (recommended for agents)", "f_proxy_port": "Proxy port",
    "f_proxy_help": "Clients then use the proxy port. It keeps Strata reusing the conversation it already read, "
                    "lists every model in /v1/models and loads the one a request names.",
    "f_budget": "Thinking budget (tokens)", "no_limit": "No limit",
    "f_budget_help": "Strata stops the thinking there and lets the model answer. A request can send its own.",
    "f_effort": "Reasoning effort (Qwen4 family)",
    "f_effort_help": "For requests that do not ask for one. Only written for Qwen4-family models.",
    "f_temperature": "Temperature", "f_top_p": "top_p", "f_top_k": "top_k",
    "f_sampling_help": ("For requests that do not send their own. Empty = Strata default. "
                        "top_k 1-64, top_p over 0, up to 1."),
    "f_unload": "Unload the model after", "never": "Never",
    "f_unload_help": "Unloading frees the graphics card; the next request waits for the model to load again.",
    "f_loop": "If the thinking repeats itself", "off": "Off",
    "f_loop_help": "stop = end the answer; recover = redo it.",
    "f_retries": "Start attempts", "f_keepalive": "Keep-alive request",
    "f_keepalive_help": "A one-token request every so often, so an idle server never goes cold. It takes the place "
                        "of the conversation in memory: the next turn is read again.",
    "f_language": "Language (after restarting the tray)", "auto": "Automatic",
    "f_fix_cjk": "Fix Chinese/Japanese/Korean words leaking into other languages (proxy; costs a re-read)",
    "bad_number": "A number is not valid: {err}",
    "saved": "Saved. Model settings apply at the next start.",
    "save": "Save", "cancel": "Cancel",
    # setup
    "setup_title": "setup",
    "setup_intro": "Strata Tray starts and stops models that Strata Terminal already has set up. Set each model "
                   "up once with `strata launch` (it downloads and tunes it); it then appears in the list below.",
    "w_strata": "Strata Terminal (strata.cmd):", "browse": "Browse...",
    "w_configs": "Folder of Strata's run configs:", "w_models": "Models for the menu:", "reload": "Reload",
    "w_no_configs": "No run configs found. Set a model up with `strata launch` and press Reload.",
    "this_pc": "this PC only", "all_networks": "every network",
    "w_key": "API key:", "w_key_keep": "Keep the current key",
    "w_key_config": "Use the key Strata already has for these models (clients keep working)",
    "w_key_new": "Make a new key (clients need the new one: Copy the API key)",
    "w_done": "Ready. Clients use:\n{url}\n\nPress Start in the tray menu.",
    "w_continue": "Save anyway?",
}

ES = {
    "bad_values": "Estos ajustes están fuera de rango: {keys}",
    "no_config": "No hay configuración de Strata en {path}. Prepara el modelo una vez con `strata launch`.",
    "config_updated": "Configuración de Strata actualizada: {keys}",
    "busy": "Otro arranque, parada o cambio de modelo lleva demasiado rato",
    "no_strata": "No se encuentra strata.cmd (Strata Terminal). Abre Configurar y elígelo.",
    "no_key": "No hay clave API y el servidor escucharía fuera de este PC. Abre Configurar y crea una clave.",
    "make_key": "{listen} es accesible desde otros equipos y no hay clave API. ¿Crear una ahora?",
    "bad_key": "La clave API no puede llevar comas ni ser \"none\": Strata las interpreta de otra forma.",
    "port_busy": "El puerto {port} lo usa {who}, que no es un servidor de Strata. Ciérralo o elige otro puerto.",
    "cancelled": "Arranque cancelado",
    "key_unreadable": "No se puede leer el fichero de la clave API: {path} ({err})",
    "not_saved": "No se pudo guardar: {err}",
    "stop_failed": "No se pudo parar: {msg}",
    "port_other": "el puerto {port} lo usa otro programa",
    "other_key": " (arrancado con otra clave API)",
    "key_restart": "La clave API ha cambiado. Reinicia el modelo: hasta entonces Strata solo acepta la anterior.",
    "listen_open": "{listen} es accesible desde otros equipos. Los clientes necesitarán la clave API. ¿Seguir?",
    "attempt": "intento {n} de {of}: cargando el modelo",
    "attempt_failed": "el intento {n} no arrancó",
    "ready_in": "listo en {s:.0f} s",
    "not_started": "No arrancó en {n} intentos. {hint}",
    "already_loaded": "ya estaba cargado",
    "state_stopped": "parado", "state_loading": "cargando", "state_serving": "sirviendo", "state_idle": "en espera",
    "state_failed": "fallo", "state_switching": "cambiando de modelo",
    "proxy_relaunched": "El proxy del puerto {port} no contestaba: arrancado de nuevo.",
    "switch_by_app": "una app ha pedido otro modelo",
    "unloaded": "modelo descargado (la próxima petición lo carga)",
    "gpu_others": "También usan la tarjeta gráfica: {names}. Cerrarlos deja más sitio al modelo.",
    "preparing": "preparando",
    "serving_at": "Sirviendo en {url} ({msg})",
    "start_failed": "No arrancó: {msg}",
    "stopping": "parando",
    "stopped_note": "Parado. La memoria de la tarjeta gráfica queda libre.",
    "model_next_start": "Modelo: {name}. Se usará al pulsar Arrancar.",
    "switching_to": "cambiando a {name}",
    "waiting_network": "esperando a la dirección de red",
    "no_address": "La dirección {ip} no apareció en 3 minutos (¿VPN sin conectar?). Pulsa Arrancar cuando esté.",
    "copied": "{what} copiada",
    "no_log": "Todavía no hay log del motor",
    "start": "Arrancar", "stop": "Parar", "restart": "Reiniciar", "model": "Modelo",
    "no_models": "(ninguno: abre Configurar)",
    "autostart_engine": "Arrancar el modelo al abrir la bandeja",
    "open_at_login": "Abrir Strata Tray al iniciar sesión",
    "status_menu": "Estado...", "settings_menu": "Ajustes...", "setup_menu": "Configurar...",
    "copy_url": "Copiar la URL", "copy_key": "Copiar la clave API", "key": "Clave API",
    "open_log": "Abrir el log del motor", "open_data": "Abrir la carpeta de datos de la app",
    "quit": "Salir (deja Strata como esté)",
    "shortcuts_done": "Accesos directos actualizados.", "shortcuts_failed": "No se pudieron cambiar los accesos.",
    "already_open": "Strata Tray ya está abierta.\n\nBusca su icono junto al reloj (pulsa ^ si no se ve).",
    "status_title": "estado", "refresh": "Refrescar", "close": "Cerrar",
    "fix_apply": "Aplicar el arreglo de Qwen4", "fix_revert": "Quitar el arreglo de Qwen4",
    "fix_confirm": "Esto cambia un fichero de Strata:\n{path}\n\nSe guarda una copia al lado (.strata-tray.orig). "
                   "Después reinicia el modelo. Las actualizaciones de Strata sustituyen el fichero: vuelve a "
                   "aplicarlo después de actualizar.\n\n¿Aplicarlo?",
    "fix_done": "Hecho. Reinicia el modelo para usarlo.",
    "fix_nothing": "No se cambió nada (estado: {state}).",
    "h_state": "ESTADO", "h_profile": "MODELO", "h_clients": "CLIENTES", "h_engine": "MOTOR",
    "proxy_on": "(proxy en el puerto {port})", "proxy_off": "(sin proxy)",
    "h_config": "CONFIGURACIÓN DE STRATA  {path}",
    "config_untouched": "la app no la cambia (todos los ajustes finos están en 'Lo de Strata')",
    "h_fix": "ARREGLO DEL CIERRE DEL RAZONAMIENTO DE QWEN4 (opcional)",
    "fix_applied": "aplicado", "fix_missing": "sin aplicar (se puede aplicar)",
    "fix_not_needed": "no hace falta: esta versión de Strata trae el suyo",
    "fix_unknown": "desconocido: esta versión de Strata cambió ese código; no se toca nada",
    "fix_absent": "no se encuentra el server.py de Strata",
    "fix_why": "Con tope de pensamiento, las conversaciones de Qwen4 se releen enteras tras un corte. Ver README.",
    "h_gpu_others": "OTROS PROGRAMAS EN LA TARJETA GRÁFICA:", "nothing": "ninguno",
    "engine_silent": "MOTOR: no contesta (parado, o cargando todavía)",
    "h_engine_now": "MOTOR", "m_context": "contexto máximo", "m_state": "estado ahora", "m_requests": "peticiones",
    "m_prompt_reused": "prompt / reutilizado", "m_decode": "generación",
    "settings_title": "ajustes", "strata_default": "Lo de Strata",
    "f_listen": "Escuchar en",
    "f_listen_help": "127.0.0.1 = solo este PC. Una dirección de VPN (Tailscale) = tus dispositivos. 0.0.0.0 = todas "
                     "las redes de este PC: solo con clave API, y nunca en una red pública.",
    "f_port": "Puerto", "f_proxy": "Proxy para los clientes (recomendado para agentes)",
    "f_proxy_port": "Puerto del proxy",
    "f_proxy_help": "Los clientes usan entonces el puerto del proxy. Hace que Strata reutilice la conversación que ya "
                    "leyó, lista todos los modelos en /v1/models y carga el que pida una petición.",
    "f_budget": "Tope del pensamiento (tokens)", "no_limit": "Sin tope",
    "f_budget_help": "Strata corta ahí el pensamiento y deja responder al modelo. Una petición puede mandar el suyo.",
    "f_effort": "Esfuerzo de razonamiento (familia Qwen4)",
    "f_effort_help": "Para las peticiones que no piden uno. Solo se escribe en modelos de la familia Qwen4.",
    "f_temperature": "Temperatura", "f_top_p": "top_p", "f_top_k": "top_k",
    "f_sampling_help": ("Para las peticiones que no mandan los suyos. Vacío = lo de Strata. "
                        "top_k 1-64, top_p más de 0, hasta 1."),
    "f_unload": "Descargar el modelo tras", "never": "Nunca",
    "f_unload_help": "Descargarlo libera la tarjeta; la petición siguiente espera a que se cargue otra vez.",
    "f_loop": "Si el pensamiento se repite", "off": "No",
    "f_loop_help": "stop = terminar la respuesta; recover = rehacerla.",
    "f_retries": "Intentos de arranque", "f_keepalive": "Petición para mantenerlo vivo",
    "f_keepalive_help": "Una petición de un token cada cierto tiempo, para que el servidor no se enfríe. Ocupa el "
                        "lugar de la conversación en memoria: el turno siguiente se relee.",
    "f_language": "Idioma (al reiniciar la bandeja)", "auto": "Automático",
    "f_fix_cjk": "Corregir palabras chinas/japonesas/coreanas coladas en otros idiomas (proxy; cuesta una relectura)",
    "bad_number": "Hay un número no válido: {err}",
    "saved": "Guardado. Los ajustes del modelo valen desde el próximo arranque.",
    "save": "Guardar", "cancel": "Cancelar",
    "setup_title": "configurar",
    "setup_intro": "Strata Tray arranca y para modelos que Strata Terminal ya tiene preparados. Prepara cada modelo "
                   "una vez con `strata launch` (lo descarga y lo ajusta); después aparece en la lista de abajo.",
    "w_strata": "Strata Terminal (strata.cmd):", "browse": "Examinar...",
    "w_configs": "Carpeta de configuraciones de Strata:", "w_models": "Modelos del menú:", "reload": "Recargar",
    "w_no_configs": "No hay configuraciones. Prepara un modelo con `strata launch` y pulsa Recargar.",
    "this_pc": "solo este PC", "all_networks": "todas las redes",
    "w_key": "Clave API:", "w_key_keep": "Conservar la clave actual",
    "w_key_config": "Usar la clave que Strata ya tiene para estos modelos (los clientes siguen funcionando)",
    "w_key_new": "Crear una clave nueva (los clientes necesitan la nueva: Copiar la clave API)",
    "w_done": "Listo. Los clientes usan:\n{url}\n\nPulsa Arrancar en el menú de la bandeja.",
    "w_continue": "¿Guardar de todos modos?",
}

TEXTS = {"en": EN, "es": ES}
_lang = []


def ui_language():
    try:
        return "es" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x0A else "en"
    except (AttributeError, OSError):
        return "en"


def lang():
    if not _lang:
        _lang.append(S.load().get("language") or ui_language())
    return _lang[0]


def T(key, **kw):
    text = TEXTS.get(lang(), EN).get(key) or EN.get(key, key)
    return text.format(**kw) if kw else text
