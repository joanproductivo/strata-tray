"""First-run setup (also from the menu): Strata Terminal, the models, the address and the API key."""
import os, shutil, tkinter as tk
from tkinter import ttk, filedialog, messagebox

import engine
import settings as S
import system
from i18n import T


def find_strata():
    """strata.cmd on the PATH or in the usual per-user folder ("" if not found: Browse...)."""
    found = shutil.which("strata.cmd")
    if found:
        return found
    p = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Strata", "terminal", "current", "bin", "strata.cmd")
    return p if os.path.exists(p) else ""


def run(root, on_done):
    s = S.load()
    w = tk.Toplevel(root)
    w.title(system.NAME + " - " + T("setup_title"))
    f = tk.Frame(w)
    f.pack(fill="both", expand=True, padx=14, pady=12)
    tk.Label(f, text=T("setup_intro"), justify="left", wraplength=560).grid(row=0, column=0, columnspan=3, sticky="w")

    v_cmd = tk.StringVar(value=s.get("strata_cmd") or find_strata())
    v_dir = tk.StringVar(value=s.get("launch_dir"))
    tk.Label(f, text=T("w_strata")).grid(row=1, column=0, sticky="w", pady=(10, 2))
    ttk.Entry(f, textvariable=v_cmd, width=58).grid(row=2, column=0, columnspan=2, sticky="we")
    ttk.Button(f, text=T("browse"), command=lambda: v_cmd.set(filedialog.askopenfilename(
        parent=w, filetypes=[("strata.cmd", "strata.cmd")]) or v_cmd.get())).grid(row=2, column=2, padx=4)

    tk.Label(f, text=T("w_configs")).grid(row=3, column=0, sticky="w", pady=(10, 2))
    ttk.Entry(f, textvariable=v_dir, width=58).grid(row=4, column=0, columnspan=2, sticky="we")
    ttk.Button(f, text=T("browse"), command=lambda: (v_dir.set(filedialog.askdirectory(
        parent=w) or v_dir.get()), reload())).grid(row=4, column=2, padx=4)

    tk.Label(f, text=T("w_models")).grid(row=5, column=0, sticky="w", pady=(10, 2))
    box = tk.Canvas(f, height=170, highlightthickness=1, highlightbackground="#bbb")
    bar = ttk.Scrollbar(f, orient="vertical", command=box.yview)
    box.configure(yscrollcommand=bar.set)
    box.grid(row=6, column=0, columnspan=2, sticky="we", padx=(0, 16))
    bar.grid(row=6, column=1, sticky="nse")
    rows = tk.Frame(box)
    box.create_window(0, 0, window=rows, anchor="nw")
    rows.bind("<Configure>", lambda e: box.configure(scrollregion=box.bbox("all")))
    ttk.Button(f, text=T("reload"), command=lambda: reload()).grid(row=6, column=2, padx=4, sticky="n")
    note = tk.Label(f, text="", fg="#a33", justify="left", wraplength=560)
    note.grid(row=7, column=0, columnspan=3, sticky="w")
    found, picks = {}, {}                       # {model: {context: path}}, {model: (chosen, name)}

    def reload():
        typed = {m: (on.get(), name.get()) for m, (on, name) in picks.items()}        # not saved yet: kept
        for child in rows.winfo_children():
            child.destroy()
        found.clear()
        picks.clear()
        found.update(S.list_models(v_dir.get()))
        for i, (model, configs) in enumerate(found.items()):
            on, text = typed.get(model, (model in s["models"] or not s["models"], S.name_of(s, model)))
            chosen, name = picks[model] = tk.BooleanVar(value=on), tk.StringVar(value=text)
            ttk.Checkbutton(rows, text=model, variable=chosen).grid(row=i, column=0, sticky="w", padx=4)
            tk.Label(rows, text=", ".join(S.context_label(c) for c in sorted(configs, key=lambda c: c or 0)),
                     fg="#777").grid(row=i, column=1, sticky="w", padx=8)
            ttk.Entry(rows, textvariable=name, width=30).grid(row=i, column=2, sticky="w", padx=4, pady=1)
        note.config(text="" if found else T("w_no_configs"))

    addresses = system.address_options()
    v_listen = tk.StringVar(value=next((lab for lab, ip in addresses if ip == s["listen"]), s["listen"]))
    tk.Label(f, text=T("f_listen")).grid(row=8, column=0, sticky="w", pady=(10, 2))
    ttk.Combobox(f, textvariable=v_listen, values=[lab for lab, _ip in addresses], width=34).grid(row=8, column=1,
                                                                                                sticky="w")
    tk.Label(f, text=T("f_listen_help"), fg="#777", justify="left", wraplength=560).grid(row=9, column=0, columnspan=3,
                                                                                         sticky="w")
    v_port = tk.StringVar(value=str(s["port"]))
    tk.Label(f, text=T("f_port")).grid(row=10, column=0, sticky="w", pady=2)
    ttk.Entry(f, textvariable=v_port, width=8).grid(row=10, column=1, sticky="w")
    v_proxy = tk.BooleanVar(value=bool(s.get("proxy")))
    v_pport = tk.StringVar(value=str(s["proxy_port"]))
    ttk.Checkbutton(f, text=T("f_proxy"), variable=v_proxy).grid(row=11, column=0, sticky="w")
    ttk.Entry(f, textvariable=v_pport, width=8).grid(row=11, column=1, sticky="w")
    tk.Label(f, text=T("f_proxy_help"), fg="#777", justify="left", wraplength=560).grid(row=12, column=0, columnspan=3,
                                                                                        sticky="w")
    has_key = bool(S.read_key(s))
    v_key = tk.StringVar(value="keep" if has_key else "config")
    tk.Label(f, text=T("w_key")).grid(row=13, column=0, sticky="w", pady=(10, 2))
    if has_key:
        ttk.Radiobutton(f, text=T("w_key_keep"), variable=v_key, value="keep").grid(row=14, column=0, columnspan=3,
                                                                                     sticky="w")
    ttk.Radiobutton(f, text=T("w_key_config"), variable=v_key, value="config").grid(row=15, column=0, columnspan=3,
                                                                                     sticky="w")
    ttk.Radiobutton(f, text=T("w_key_new"), variable=v_key, value="new").grid(row=16, column=0, columnspan=3,
                                                                               sticky="w")

    def save():
        cmd = v_cmd.get().strip()
        chosen = [m for m, (on, _name) in picks.items() if on.get()]
        names = dict(s["names"], **{m: name.get().strip() for m, (_on, name) in picks.items()})
        names = {m: n for m, n in names.items() if n and n != m}
        listen = v_listen.get().split()[0] if v_listen.get().strip() else "127.0.0.1"
        try:
            port, pport = int(v_port.get()), int(v_pport.get())
        except ValueError as e:
            return messagebox.showerror(system.NAME, T("bad_number", err=e), parent=w)
        if not os.path.exists(cmd):
            return messagebox.showerror(system.NAME, T("no_strata"), parent=w)
        if not chosen:
            return messagebox.showerror(system.NAME, T("w_none_chosen" if found else "w_no_configs"), parent=w)
        same = S.bad_names(chosen, names)
        if same:
            return messagebox.showerror(system.NAME, T("w_bad_names", names=", ".join(same)), parent=w)
        new = dict(S.load())
        new.update({"strata_cmd": cmd, "launch_dir": v_dir.get().strip(), "models": chosen, "names": names,
                    "listen": listen, "port": port, "proxy": bool(v_proxy.get()), "proxy_port": pport})
        if new.get("active") not in chosen:
            new["active"] = chosen[0]
        if not new.get("context"):
            new["context"] = S.resolve(new)[1]
        bad = S.validate(new)
        if bad:
            return messagebox.showerror(system.NAME, T("bad_values", keys=", ".join(bad)), parent=w)
        if not S.is_local(listen) and not messagebox.askyesno(system.NAME, T("listen_open", listen=listen), parent=w):
            return
        for p in (port, pport if new["proxy"] else None):
            others = [c for _pid, c in engine.listeners(p)] if p else []
            others = [c for c in others if not engine.is_strata(c, cmd) and system.PROXY_PY not in c]
            if others:
                if not messagebox.askyesno(system.NAME, T("port_busy", port=p, who=", ".join(
                        engine.program_name(c) for c in others)) + "\n\n" + T("w_continue"), parent=w):
                    return
        before = S.read_key(s)
        key = S.choose_key(v_key.get(), before, [S.config_key(p) for m in chosen for p in found[m].values()], listen)
        try:
            old = S.load()
            S.write_key(new, key)
            S.save(new)
        except OSError as e:
            return messagebox.showerror(system.NAME, T("not_saved", err=e), parent=w)
        w.destroy()
        on_done(old, key != before)
        messagebox.showinfo(system.NAME, T("w_done", url=system.client_url(new)))

    b = tk.Frame(f)
    b.grid(row=17, column=0, columnspan=3, sticky="e", pady=12)
    ttk.Button(b, text=T("save"), command=save).pack(side="left", padx=4)
    ttk.Button(b, text=T("cancel"), command=w.destroy).pack(side="left")
    reload()
