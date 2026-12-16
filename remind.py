#!/usr/bin/env python3
"""remind-everywhere: reminders you can't miss. No dependencies (Python 3.9+ stdlib), no AI at run time.

At the due time it fires every channel you configured (a pop-up in front of every window on your Mac,
email, any shell command) and keeps nagging until you press Done. A scheduler (launchd) runs `remind tick`
every few minutes; see install.sh. Config: ~/.config/remind-everywhere/config.json (or $REMIND_CONFIG)."""
import base64, fcntl, json, os, re, shlex, subprocess, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from string import Template

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

HOME = os.path.expanduser("~")
SELF = os.path.realpath(__file__)
CONFIG_PATH = os.environ.get("REMIND_CONFIG") or os.path.join(HOME, ".config/remind-everywhere/config.json")
DEFAULTS = {
    "timezone": None,                      # e.g. "Europe/London"; None = this Mac's local time zone
    "data_dir": os.path.join(HOME, "Library/Application Support/remind-everywhere"),
    "log_file": os.path.join(HOME, "Library/Logs/remind-everywhere.log"),
    "path_extra": [],                      # extra PATH entries for commands (launchd has a tiny PATH)
    "default_channels": ["popup"],
    "popup_give_up_secs": 3600,
    "channels": {"popup": {"type": "macos_popup"}},
    "server": None,
}

_cfg = None
def cfg():
    global _cfg
    if _cfg is None:
        c = json.loads(json.dumps(DEFAULTS))
        if os.path.exists(CONFIG_PATH):
            try: c.update(json.load(open(CONFIG_PATH)))
            except ValueError as e: sys.exit(f"remind: config {CONFIG_PATH} is not valid JSON: {e}")
        for k in ("data_dir", "log_file"): c[k] = os.path.expanduser(c[k])
        _cfg = c
    return _cfg

def tz():
    name = cfg().get("timezone")
    if name:
        if ZoneInfo is None: sys.exit("remind: time zones need Python 3.9+")
        return ZoneInfo(name)
    return datetime.now().astimezone().tzinfo

def now(): return datetime.now(tz())
def data_file(): return os.path.join(cfg()["data_dir"], "reminders.json")
def log(m):
    p = cfg()["log_file"]; os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a") as f: f.write(f"{now():%Y-%m-%d %H:%M:%S} {m}\n")
def fmt(dt): return dt.astimezone(tz()).strftime("%-d %b %Y, %-I:%M %p %Z")

# ---------- storage ----------
class Store:
    def __enter__(self):
        os.makedirs(cfg()["data_dir"], exist_ok=True)
        self.lk = open(data_file() + ".lock", "w"); fcntl.flock(self.lk, fcntl.LOCK_EX)
        try: self.items = json.load(open(data_file()))
        except Exception: self.items = []
        return self
    def save(self):
        tmp = data_file() + ".tmp"
        with open(tmp, "w") as f: json.dump(self.items, f, indent=1)
        os.replace(tmp, data_file())
    def __exit__(self, *a): fcntl.flock(self.lk, fcntl.LOCK_UN); self.lk.close()
    def get(self, rid):
        for r in self.items:
            if r["id"] == rid: return r
        sys.exit(f"remind: no reminder {rid}")

# ---------- time ----------
def parse_delta(s):
    m = re.fullmatch(r"(\d+)\s*(m|min|h|hr|d|day|days|w)", s.strip().lower())
    if not m: raise ValueError(f"bad duration '{s}' (use 30m, 2h, 1d, 1w)")
    n, u = int(m.group(1)), m.group(2)
    return (timedelta(minutes=n) if u.startswith("m") else timedelta(hours=n) if u.startswith("h")
            else timedelta(weeks=n) if u == "w" else timedelta(days=n))

WHEN_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d %I:%M %p", "%Y-%m-%d %I:%M%p", "%d %b %Y %H:%M",
                "%d %b %Y %I:%M %p", "%d %b %Y %I:%M%p", "%d %b %Y %I %p")
def parse_when(s):
    s = s.strip()
    m = re.fullmatch(r"in\s+(.+)", s, re.I)
    if m: return now() + parse_delta(m.group(1))
    for f in WHEN_FORMATS:
        try: return datetime.strptime(s, f).replace(tzinfo=tz())
        except ValueError: pass
    raise ValueError(f"cannot read time '{s}'. Use '2027-01-12 10:00', '12 Jan 2027 10:00 am' or 'in 2h'")

# ---------- helpers ----------
def run(cmd, secs=60, inp=None, shell=False):
    extra = [os.path.expanduser(p) for p in cfg().get("path_extra", [])]
    env = dict(os.environ, PATH=":".join(extra + ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]))
    argv = ["/bin/sh", "-c", cmd] if shell else cmd
    try:
        p = subprocess.run(["/usr/bin/perl", "-e", f"alarm {int(secs)}; exec @ARGV"] + argv,
                           capture_output=True, text=True, input=inp, env=env)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e: return 1, str(e)

def osa_str(s): return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

def reminder_text(r, test=False):
    t = f"{'TEST ' if test else 'Reminder: '}{r['title']}"
    if r.get("body"): t += f"\n{r['body']}"
    if r.get("link"): t += f"\n{r['link']}"
    t += "\n\n(This is only a test of remind-everywhere.)" if test else f"\n\nMark done: remind done {r['id']}"
    return t

def render_command(template, r, test=False):
    """Fill {title} {body} {link} {id} {text} {subject} into a shell command, each value shell-quoted."""
    vals = {"title": r["title"], "body": r.get("body", ""), "link": r.get("link", ""), "id": r["id"],
            "text": reminder_text(r, test), "subject": ("TEST reminder: " if test else "Reminder: ") + r["title"]}
    return re.sub(r"\{(title|body|link|id|text|subject)\}", lambda m: shlex.quote(vals[m.group(1)]), template)

# ---------- channels ----------
def send_macos_popup(name, ch, r, test):
    run(["osascript", "-e", f'display notification {osa_str((r.get("body") or r["title"])[:200])} '
         f'with title {osa_str(("TEST: " if test else "") + r["title"])} sound name "Glass"'], 20)
    if not popup_running(r["id"]):
        subprocess.Popen([sys.executable, SELF, "_popup", r["id"]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, env=os.environ.copy())
    return True

def popup_running(rid):
    rc, out = run(["/usr/bin/pgrep", "-f", f"_popup {re.escape(rid)}$"], 10)
    return rc == 0 and out.strip() != ""

def send_command(name, ch, r, test):
    cmd = render_command(ch["command"], r, test)
    rc, out = run(cmd, ch.get("timeout", 90), shell=True)
    log(f"{name} rc={rc} {out[:120]!r}")
    return rc == 0

def gmail_token(ch):
    t = json.load(open(os.path.expanduser(ch["token_file"])))
    k = json.load(open(os.path.expanduser(ch["client_file"]))); k = k.get("installed") or k.get("web") or k
    if t.get("access_token") and t.get("expiry_date", 0) / 1000 > datetime.now().timestamp() + 60: return t["access_token"]
    data = urllib.parse.urlencode({"client_id": k["client_id"], "client_secret": k["client_secret"],
                                   "refresh_token": t["refresh_token"], "grant_type": "refresh_token"}).encode()
    resp = json.load(urllib.request.urlopen(urllib.request.Request(k.get("token_uri", "https://oauth2.googleapis.com/token"), data), timeout=30))
    return resp["access_token"]   # never written back or printed

def gmail(ch, path, payload=None, method=None):
    req = urllib.request.Request("https://gmail.googleapis.com/gmail/v1/users/me/" + path,
          data=json.dumps(payload).encode() if payload is not None else None, method=method,
          headers={"Authorization": "Bearer " + gmail_token(ch), "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))

def send_email_gmail(name, ch, r, test):
    try:
        body = ("This is only a test of remind-everywhere.\n\n" if test else "") + r["title"] + "\n"
        if r.get("body"): body += "\n" + r["body"] + "\n"
        if r.get("link"): body += "\n" + r["link"] + "\n"
        if not test: body += f"\nOn your Mac: remind done {r['id']}   or   remind snooze {r['id']} 1d\n"
        m = MIMEText(body, "plain", "utf-8"); m["To"] = ch["to"]; m["From"] = ch.get("from", ch["to"])
        m["Subject"] = ("TEST reminder: " if test else "Reminder: ") + r["title"]
        res = gmail(ch, "messages/send", {"raw": base64.urlsafe_b64encode(m.as_bytes()).decode()})
        log(f"{name} sent id={res.get('id')}"); r["last_email_id"] = res.get("id"); r["last_email_channel"] = name
        return True
    except Exception as e:
        log(f"{name} failed: {e}"); return False

SENDERS = {"macos_popup": send_macos_popup, "command": send_command, "email_gmail": send_email_gmail}

# ---------- optional server leg ----------
def server_vars(r):
    d = datetime.fromisoformat(r["when"]).astimezone(tz())
    text = json.dumps({"text": reminder_text(r)}).replace("'", "''")   # safe inside a YAML '...' string
    return {"id": r["id"], "minute": d.minute, "hour": d.hour, "day": d.day, "month": d.month,
            "tz": cfg().get("timezone") or "UTC", "text_json": text}

def server_apply(r):
    s = cfg().get("server")
    if not s: return False, "no server section in config"
    v = server_vars(r)
    body = Template(open(os.path.expanduser(s["template_file"])).read()).safe_substitute(v)
    rc, out = run(Template(s["apply_command"]).safe_substitute(v), 60, body, shell=True)
    log(f"server apply {r['id']} rc={rc} {out[:150]}"); return rc == 0, out

def server_delete(rid):
    s = cfg().get("server")
    if not s: return True
    rc, out = run(Template(s["delete_command"]).safe_substitute({"id": rid}), 60, shell=True)
    log(f"server delete {rid} rc={rc} {out[:100]}"); return rc == 0

# ---------- core ----------
def day_count(r, name):
    c = r.setdefault("counts", {}).get(name, {}); today = now().strftime("%Y-%m-%d")
    return c.get("n", 0) if c.get("day") == today else 0
def bump(r, name):
    r.setdefault("counts", {})[name] = {"day": now().strftime("%Y-%m-%d"), "n": day_count(r, name) + 1}

def fire(r, test=False):
    """Fire all channels of one reminder. Returns a list of result strings."""
    res = []; n = r.get("fired", 0); channels = cfg()["channels"]
    skip = (cfg().get("server") or {}).get("replaces_first_of") if (r.get("server") and n == 0 and not test) else None
    for name in r.get("channels") or cfg()["default_channels"]:
        ch = channels.get(name)
        if not ch: res.append(f"{name}-NOT-CONFIGURED"); continue
        if name == skip: res.append(f"{name}(server)"); continue
        cap = ch.get("max_per_day")
        if cap is not None and not test and day_count(r, name) >= cap: res.append(f"{name}(capped)"); continue
        send = SENDERS.get(ch.get("type"))
        if not send: res.append(f"{name}-BAD-TYPE"); continue
        if send(name, ch, r, test):
            if ch.get("type") != "macos_popup": bump(r, name)
            res.append(name)
        else: res.append(f"{name}-FAILED")
    r["fired"] = n + 1; r["last_fired"] = now().isoformat()
    return res

def due_now(r, at=None):
    """Pure nag logic. Returns 'fire', 'finish' (one-shot already fired) or None."""
    at = at or now()
    if r["state"] != "pending" or at < datetime.fromisoformat(r["when"]): return None
    last = r.get("last_fired")
    if not last: return "fire"
    if not r.get("nag_secs"): return "finish"
    if (at - datetime.fromisoformat(last)).total_seconds() < r["nag_secs"]: return None
    return "fire"

def tick():
    with Store() as s:
        for r in s.items:
            act = due_now(r)
            if act == "finish": r["state"] = "done"
            elif act == "fire": log(f"fire {r['id']} {r['title']!r}: {fire(r)}")
        s.save()

def cmd_add(a):
    args = a[:]; opts = {"body": "", "link": "", "nag": "", "channels": ""}; server = False; pos = []
    while args:
        x = args.pop(0)
        if x in ("--body", "--link", "--nag", "--channels"):
            if not args: sys.exit(f"remind: {x} needs a value")
            opts[x[2:]] = args.pop(0)
        elif x == "--server": server = True
        else: pos.append(x)
    if len(pos) != 2: sys.exit('usage: remind add "<when>" "<title>" [--body ..] [--link ..] [--nag 2h] [--channels a,b] [--server]')
    try:
        when = parse_when(pos[0]); nag = int(parse_delta(opts["nag"]).total_seconds()) if opts["nag"] else 0
    except ValueError as e: sys.exit(f"remind: {e}")
    chans = [c.strip() for c in opts["channels"].split(",") if c.strip()] or list(cfg()["default_channels"])
    for c in chans:
        if c not in cfg()["channels"]: sys.exit(f"remind: channel '{c}' is not in your config (have: {', '.join(cfg()['channels'])})")
    if server and not cfg().get("server"): sys.exit("remind: --server needs a \"server\" section in your config")
    r = {"id": "", "when": when.isoformat(), "title": pos[1], "body": opts["body"], "link": opts["link"],
         "channels": chans, "nag_secs": nag, "state": "pending", "server": server, "created": now().isoformat()}
    with Store() as s:
        n = 1
        while any(x["id"] == f"r{n}" for x in s.items): n += 1
        r["id"] = f"r{n}"
        if server:
            ok, out = server_apply(r)
            if not ok: sys.exit(f"remind: could not create the server job: {out}")
        s.items.append(r); s.save()
    print(f"added {r['id']}: {r['title']} at {fmt(when)}" + (" (+ server leg)" if server else ""))

def cmd_list(a):
    with Store() as s:
        for r in s.items:
            if r["state"] == "done" and "--all" not in a: continue
            nag = r.get("nag_secs") or 0
            print(f"{r['id']:4} {r['state']:8} {fmt(datetime.fromisoformat(r['when'])):28} {r['title']}"
                  + (f"  nag {nag // 3600}h" if nag >= 3600 else f"  nag {nag // 60}m" if nag else "") + ("  [server]" if r.get("server") else ""))

def mark_done(rid):
    with Store() as s:
        r = s.get(rid); r["state"] = "done"; s.save(); srv = r.get("server")
    if srv: server_delete(rid)
    log(f"done {rid}")

def snooze(rid, delta):
    with Store() as s:
        r = s.get(rid); r["when"] = (now() + delta).isoformat(); r["last_fired"] = None; r["fired"] = 0
        r["state"] = "pending"; s.save(); rr = dict(r)
    if rr.get("server"): server_apply(rr)
    log(f"snooze {rid} to {rr['when']}"); return rr["when"]

def popup(rid):
    with Store() as s: r = dict(s.get(rid))
    if r["state"] != "pending": return
    buttons = ["Done", "Snooze 1 day", "Open link"] if r.get("link") else ["Done", "Snooze 1 day", "Snooze 1 hour"]
    msg = (r.get("body") or "") + f"\n\nDue {fmt(datetime.fromisoformat(r['when']))}"
    secs = int(cfg()["popup_give_up_secs"])
    script = f'''tell application "System Events"
 activate
 set res to display alert {osa_str(r['title'])} message {osa_str(msg)} as critical buttons {{{", ".join(osa_str(b) for b in buttons)}}} default button "Done" giving up after {secs}
 return (button returned of res) & "|" & (gave up of res)
end tell'''
    rc, out = run(["osascript", "-e", script], secs + 100)
    btn = out.split("|")[0] if rc == 0 else ""
    log(f"popup {rid} -> {btn!r} ({out[:80]})")
    if btn == "Done": mark_done(rid)
    elif btn == "Snooze 1 day": snooze(rid, timedelta(days=1))
    elif btn == "Snooze 1 hour": snooze(rid, timedelta(hours=1))
    elif btn == "Open link":
        run(["open", r["link"]], 15); popup(rid)   # re-ask so Done is still possible

def cmd_test(a):
    r = {"id": "test", "title": "Reminder tool test", "body": "If you can see this, the channel works.", "link": "",
         "channels": list(a or cfg()["default_channels"]), "server": False, "when": now().isoformat()}
    if "popup" in r["channels"]:
        # a test pop-up has no stored reminder, so show a plain alert instead of the Done/Snooze one
        run(["osascript", "-e", f'display alert {osa_str("TEST: Reminder tool test")} message {osa_str(r["body"])} as critical giving up after 60'], 90)
        r["channels"].remove("popup")
    res = fire(r, test=True); print("fired:", ", ".join(res) or "(popup only)")
    if r.get("last_email_id"): print("test email id:", r["last_email_id"], "(remind trash-email <id> to bin it)")

def cmd_trash(a):
    if not a: sys.exit("usage: remind trash-email <message id> [channel name]")
    name = a[1] if len(a) > 1 else next((n for n, c in cfg()["channels"].items() if c.get("type") == "email_gmail"), None)
    if not name: sys.exit("remind: no email_gmail channel configured")
    gmail(cfg()["channels"][name], f"messages/{a[0]}/trash", {}, "POST"); print("trashed", a[0])

HELP = """  remind add "<when>" "<title>" [--body ..] [--link ..] [--nag 2h] [--channels a,b] [--server]
        when: '2027-01-12 10:00' | '12 Jan 2027 10:00 am' | 'in 3h'   (time zone from your config)
        --server also schedules the optional server leg (works if your Mac is off)
  remind list [--all]     remind done <id>     remind snooze <id> 1d
  remind test [channel..] fires a TEST on your default (or named) channels
  remind trash-email <id> moves a sent email to Trash (needs gmail.modify scope)
  remind tick             what the scheduler runs every few minutes
  remind config           shows where the config file is"""

def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__ + "\n\n" + HELP); return
    c = a[0]
    try:
        if c == "add": cmd_add(a[1:])
        elif c == "list": cmd_list(a[1:])
        elif c == "done" and len(a) > 1: mark_done(a[1]); print("done", a[1])
        elif c == "snooze" and len(a) > 2: print("snoozed until", fmt(datetime.fromisoformat(snooze(a[1], parse_delta(a[2])))))
        elif c == "tick": tick()
        elif c == "test": cmd_test(a[1:])
        elif c == "trash-email": cmd_trash(a[1:])
        elif c == "config": print(CONFIG_PATH, "(exists)" if os.path.exists(CONFIG_PATH) else "(missing: copy examples/config.example.json)")
        elif c == "_popup" and len(a) > 1: popup(a[1])
        else: sys.exit("remind: unknown command or missing argument; run `remind help`")
    except ValueError as e: sys.exit(f"remind: {e}")

if __name__ == "__main__": main()
