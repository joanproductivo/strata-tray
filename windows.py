"""The Status and Settings windows."""
import os, tkinter as tk
from tkinter import ttk, messagebox

import engine
import fixes
import settings as S
import system
from i18n import T

# ---- status ----------------------------------------------------------------------------------------------------


def status_window(app):
    if app.status_win and app.status_win.winfo_exists():
        app.status_win.lift()
        return
    w = app.status_win = tk.Toplevel(app.root)
    w.title(system.NAME + " - " + T("status_title"))
    w.geometry("860x700")
    txt = tk.Text(w, wrap="word", font=("Consolas", 9), bg="#111418", fg="#dde3ea", borderwidth=0)
    txt.pack(fill="both", expand=True, padx=8, pady=8)
    bar = tk.Frame(w)
    bar.pack(fill="x", padx=8, pady=(0, 8))
    ttk.Button(bar, text=T("refresh"), command=lambda: paint(app, txt, buttons)).pack(side="left")
    buttons = {}
    for name in fixes.NAMES:
        buttons[name] = ttk.Button(bar)
        buttons[name].pack(side="left", padx=(6, 0))
    ttk.Button(bar, text=T("close"), command=w.destroy).pack(side="right")
    paint(app, txt, buttons)


def fix(app, txt, buttons, name, on):
    """The button of a fix: applies it (after asking) or removes it."""
    cmd = S.load().get("strata_cmd") or ""
    if on and not messagebox.askyesno(system.NAME, T("fix_confirm", path=fixes.target(cmd, name))):
        return
    try:
        done = fixes.turn(name, on)
        text = T("fix_done") if done else T("fix_nothing", state=T("fix_" + fixes.status(cmd, name)))
    except (OSError, ValueError) as e:
        text = T("not_saved", err=e)
    messagebox.showinfo(system.NAME, text)
    paint(app, txt, buttons)


def paint(app, txt, buttons):
    s = app.s = S.load()
    L = ["%-10s %s %s, Strata %s" % (T("h_version"), system.NAME, S.VERSION,
                                     S.strata_version(s.get("strata_cmd") or ""))]
    L.append("%-10s %s   %s" % (T("h_state"), T("state_" + app.state).upper(), app.detail))
    L.append("%-10s %s" % (T("h_model"), app.serving_what()))
    L.append("%-10s %s" % (T("h_clients"), system.client_url(s)))
    L.append("%-10s http://%s:%s/v1   %s" % (T("h_engine"), s["listen"], s["port"],
                                             T("proxy_on", port=s["proxy_port"]) if s.get("proxy") else T("proxy_off")))
    L.append("")
    path, ctx = S.resolve(s)
    rows = engine.check_config(s, path)
    L.append(T("h_config", path=path))
    if rows is None:
        L.append("  " + (T("config_new") if ctx and not os.path.exists(path) else T("no_config", path=path)))
    elif not rows:
        L.append("  " + T("config_untouched"))
    for k, have, want, ok in rows or []:
        L.append("  %s %s = %s%s" % ("OK  " if ok else "NEXT", k, have, "" if ok else "  ->  %s" % want))
    cfg = S.read_config(path)
    if cfg:
        mib = S.ram_budget(cfg)
        ignored = mib and str(cfg.get("arch") or "").startswith("qwen4") and \
            fixes.status(s.get("strata_cmd") or "", "ram_budget") == "missing"
        L.append("  %s: %s%s" % (T("fix_name_ram_budget"), mib + " MiB" if mib else T("strata_default"),
                                 T("ram_ignored") if ignored else ""))
    L.append("")
    L.append(T("h_fixes"))
    for name, button in buttons.items():
        st, chosen = fixes.status(s.get("strata_cmd") or "", name), name in s["fixes"]
        on = st != "applied" and not chosen     # the button applies it, or removes it (and it is not put back again)
        L.append("  %s: %s%s" % (T("fix_name_" + name), T("fix_" + st),
                                 T("fix_by_hand") if st == "applied" and not chosen else ""))
        L.append("    " + T("fix_why_" + name))
        button.config(text=T("fix_apply" if on else "fix_revert", name=T("fix_name_" + name)),
                      command=lambda n=name, o=on: fix(app, txt, buttons, n, o))
        button.state(["!disabled"] if chosen or st in ("applied", "missing") else ["disabled"])
    others = engine.gpu_others()
    L.append("")
    L.append("%s %s" % (T("h_gpu_others"), ", ".join(others) if others else T("nothing")))
    m = engine.metrics(s)
    L.append("")
    if not m:
        L.append(T("engine_silent"))
    else:
        e, h, t, live = (m.get(k) or {} for k in ("engine", "hardware", "totals", "live"))
        L.append(T("h_engine_now"))
        L.append("  %-18s %s" % (T("m_context"), e.get("max_context")))
        L.append("  %-18s %s" % (T("m_images"), T("yes") if str(e.get("images")) in ("1", "True") else T("no")))
        L.append("  %-18s %s" % (T("m_state"), live.get("state")))
        if h.get("gpu_mem_total"):
            gib = 2 ** 30
            L.append("  %-18s %.2f / %.2f GiB" % ("VRAM", h.get("gpu_mem_used", 0) / gib, h["gpu_mem_total"] / gib))
        if h.get("ram_total"):
            L.append("  %-18s %.2f / %.2f GiB" % ("RAM", h.get("ram_used", 0) / 2 ** 30, h["ram_total"] / 2 ** 30))
        L.append("  %-18s %s" % (T("m_requests"), t.get("requests")))
        L.append("  %-18s %s / %s" % (T("m_prompt_reused"), t.get("prompt_tokens"), t.get("reused")))
        if t.get("decode_ms"):
            L.append("  %-18s %.1f tok/s" % (T("m_decode"), t.get("output_tokens", 0) / (t["decode_ms"] / 1000.0)))
    txt.config(state="normal")
    txt.delete("1.0", "end")
    txt.insert("1.0", "\n".join(L))
    txt.config(state="disabled")


# ---- settings --------------------------------------------------------------------------------------------------
def _choice(options, value):
    """The label of `value` in [(label, value)], or str(value) for a value typed by hand."""
    return next((lab for lab, v in options if v == value), "" if value is None else str(value))


def _parse(options, text, kind):
    """None for the "Strata default" label or an empty field; else the option's value, or the number typed."""
    text = text.strip()
    for lab, v in options:
        if text == lab:
            return v
    if not text:
        return None
    return kind(text.replace(",", "."))


def settings_window(app):
    s = app.s = S.load()
    w = tk.Toplevel(app.root)
    w.title(system.NAME + " - " + T("settings_title"))
    f = tk.Frame(w)
    f.pack(fill="both", expand=True, padx=12, pady=12)
    D = T("strata_default")
    fields, row = {}, [0]

    def line(label, key, options=None, help_text="", editable=True):
        tk.Label(f, text=label, anchor="w").grid(row=row[0], column=0, sticky="w", pady=3)
        v = tk.StringVar(value=_choice(options or [], s.get(key)))
        if options:
            ttk.Combobox(f, textvariable=v, values=[lab for lab, _ in options], width=30,
                         state="normal" if editable else "readonly").grid(row=row[0], column=1, sticky="w")
        else:
            ttk.Entry(f, textvariable=v, width=32).grid(row=row[0], column=1, sticky="w")
        fields[key] = (v, options or [])
        row[0] += 1
        if help_text:
            tk.Label(f, text=help_text, anchor="w", fg="#777", wraplength=520, justify="left").grid(
                row=row[0], column=0, columnspan=2, sticky="w")
            row[0] += 1

    def check(label, key):
        v = tk.BooleanVar(value=bool(s.get(key)))
        ttk.Checkbutton(f, text=label, variable=v).grid(row=row[0], column=0, columnspan=2, sticky="w", pady=2)
        fields[key] = (v, None)
        row[0] += 1

    line(T("f_listen"), "listen", system.address_options(), T("f_listen_help"))
    line(T("f_port"), "port")
    check(T("f_proxy"), "proxy")
    line(T("f_proxy_port"), "proxy_port", help_text=T("f_proxy_help"))
    line(T("f_budget"), "reasoning_budget", [(D, None), (T("no_limit"), 0), ("1024", 1024), ("2048", 2048),
                                               ("4096", 4096), ("8192", 8192), ("16384", 16384)], T("f_budget_help"))
    line(T("f_effort"), "effort", [(D, None)] + [(e, e) for e in S.EFFORTS], T("f_effort_help"), editable=False)
    line(T("f_temperature"), "temperature", [(D, None)])
    line(T("f_top_p"), "top_p", [(D, None)])
    line(T("f_top_k"), "top_k", [(D, None)], T("f_sampling_help"))
    line(T("f_unload"), "idle_unload_s", [(D, None), (T("never"), 0), ("5 min", 300), ("15 min", 900),
                                           ("30 min", 1800), ("1 h", 3600)], T("f_unload_help"))
    line(T("f_loop"), "loop_recovery", [(D, None)] + [(T("off") if v is False else v, v) for v in S.LOOP_RECOVERY],
         T("f_loop_help"), editable=False)
    line(T("f_retries"), "retries", [("1", 1), ("3", 3), ("6", 6)])
    line(T("f_keepalive"), "keepalive_min", [(T("off"), 0), ("30 min", 30), ("60 min", 60)], T("f_keepalive_help"))
    line(T("f_language"), "language", [(T("auto"), None), ("English", "en"), ("Español", "es")], editable=False)
    check(T("f_fix_cjk"), "fix_cjk")
    check(T("autostart_engine"), "autostart_engine")

    def save():
        new = dict(S.load())
        try:
            for key, (v, options) in fields.items():
                if options is None:
                    new[key] = bool(v.get())
                elif key == "listen":
                    new[key] = _parse(options, v.get(), str) or "127.0.0.1"
                elif key in ("port", "proxy_port", "retries", "keepalive_min", "reasoning_budget", "top_k",
                             "idle_unload_s"):
                    val = _parse(options, v.get(), float)
                    new[key] = int(val) if isinstance(val, float) and val == int(val) else val
                elif key in ("temperature", "top_p"):
                    new[key] = _parse(options, v.get(), float)
                else:
                    new[key] = _parse(options, v.get(), str)
        except (ValueError, OverflowError) as e:
            messagebox.showerror(system.NAME, T("bad_number", err=e))
            return
        bad = S.validate(new)
        if bad:
            messagebox.showerror(system.NAME, T("bad_values", keys=", ".join(bad)))
            return
        make = not S.read_key(new) and not S.is_local(new["listen"])
        if make and not messagebox.askyesno(system.NAME, T("make_key", listen=new["listen"])):
            return
        try:
            old = S.load()
            if make:
                S.write_key(new, S.new_key())
            S.save(new)
        except OSError as e:
            return messagebox.showerror(system.NAME, T("not_saved", err=e))
        app.after_setup(old, make)
        w.destroy()
        app.note(T("saved"))

    b = tk.Frame(f)
    b.grid(row=row[0], column=0, columnspan=2, sticky="e", pady=12)
    ttk.Button(b, text=T("save"), command=save).pack(side="left", padx=4)
    ttk.Button(b, text=T("cancel"), command=w.destroy).pack(side="left")
