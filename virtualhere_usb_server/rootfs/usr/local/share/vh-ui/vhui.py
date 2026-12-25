#!/usr/bin/env python3
"""Settings page and config writer for the VirtualHere USB Server app.

  vhui.py serve HOST PORT   run the settings page (Home Assistant ingress)
  vhui.py apply INI         write the settings to config.ini; exit 3 = nothing to share
  vhui.py paths INI         sysfs names of the connected devices that config.ini shares
"""
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SYS = Path(os.environ.get("VHUI_SYS", "/sys"))
PROC = Path(os.environ.get("VHUI_PROC", "/proc"))
SETTINGS = Path(os.environ.get("VHUI_SETTINGS", "/data/settings.json"))
RUN = Path(os.environ.get("VHUI_RUN", "/run"))
INGRESS_IP = os.environ.get("VHUI_CLIENT", "172.30.32.2")
PAGE = Path(__file__).with_name("index.html")

DEFAULTS = {"allowed": [], "easyfind": False}
ID_RE = re.compile(r"[0-9a-f]{1,4}/[0-9a-f]{1,4}")


def read(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def short_id(vendor, product):
    """046d + 0a87 -> 46d/a87 (VirtualHere wants no leading zeros)."""
    return f"{int(vendor, 16):x}/{int(product, 16):x}"


# --- USB devices -----------------------------------------------------------

def mounted_block_paths():
    found = []
    for line in read(PROC / "self/mountinfo").splitlines():
        fields = line.split()
        if len(fields) > 2:
            link = SYS / "dev/block" / fields[2]
            if link.exists():
                found.append(os.path.realpath(link) + "/")
    return found


def scan_devices():
    """Connected USB devices, without hubs."""
    mounted = mounted_block_paths()
    devices = []
    base = SYS / "bus/usb/devices"
    try:
        entries = sorted(base.iterdir())
    except OSError:
        return []
    for dev in entries:
        if ":" in dev.name or dev.name.startswith("usb"):
            continue
        vendor, product = read(dev / "idVendor"), read(dev / "idProduct")
        if not vendor or not product or read(dev / "bDeviceClass") == "09":
            continue
        real = os.path.realpath(dev) + "/"
        interfaces = list(dev.glob(f"{dev.name}:*"))
        classes = {read(i / "bInterfaceClass") for i in interfaces}
        nets = [n for i in interfaces for n in i.glob("net/*")]
        serial_port = any(list(i.glob("tty*")) for i in interfaces)

        blocked = warning = ""
        if any(m.startswith(real) for m in mounted):
            blocked = "system_disk"
        elif any(read(n / "operstate") == "up" for n in nets):
            blocked = "network"
        elif "08" in classes:
            warning = "storage"
        elif serial_port:
            warning = "serial"
        elif "e0" in classes:
            warning = "bluetooth"

        devices.append({
            "id": short_id(vendor, product),
            "name": read(dev / "product") or "USB device",
            "maker": read(dev / "manufacturer"),
            "path": dev.name,
            "blocked": blocked,
            "warning": warning,
        })
    return devices


def blocked_ids(devices):
    return {d["id"] for d in devices if d["blocked"]}


# --- settings --------------------------------------------------------------

def load_settings():
    try:
        stored = json.loads(SETTINGS.read_text())
        return validate(stored)
    except (OSError, ValueError):
        return dict(DEFAULTS)


def validate(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid settings.")
    allowed = data.get("allowed", [])
    if not isinstance(allowed, list) or len(allowed) > 100 or not all(
            isinstance(i, str) and ID_RE.fullmatch(i) for i in allowed):
        raise ValueError("Invalid device list.")
    easyfind = data.get("easyfind", False)
    if type(easyfind) is not bool:
        raise ValueError("Invalid EasyFind value.")
    return {"allowed": sorted(set(allowed)), "easyfind": easyfind}


def save_settings(settings):
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2))
    tmp.replace(SETTINGS)


def apply_ini(ini):
    """Merge our keys into config.ini. VirtualHere keeps its licence there too."""
    settings = load_settings()
    blocked = blocked_ids(scan_devices())
    allowed = [i for i in settings["allowed"] if i not in blocked]
    # An empty AllowedDevices would share everything, so do not start at all.
    if not allowed:
        return 3
    ours = {
        "alloweddevices": f"AllowedDevices={','.join(allowed)}",
        "disableeasyfind": f"DisableEasyFind={0 if settings['easyfind'] else 1}",
    }
    lines = [line for line in read(ini).splitlines()
             if line.split("=", 1)[0].strip().lower() not in ours]
    lines += ours.values()
    tmp = ini.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    tmp.chmod(0o600)
    tmp.replace(ini)
    return 0


def shared_paths(ini):
    """Devices VirtualHere was started with; the settings may have changed since."""
    allowed = set()
    for line in read(ini).splitlines():
        name, _, value = line.partition("=")
        if name.strip().lower() == "alloweddevices":
            allowed.update(value.strip().split(","))
    return [d["path"] for d in scan_devices() if d["id"] in allowed]


def state():
    settings = load_settings()
    status = read(RUN / "vh-state") or "starting"
    if (RUN / "vh-restart").exists():
        status = "restarting"
    return {"settings": settings, "devices": scan_devices(), "status": status}


# --- web server ------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body, kind="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def allowed_client(self):
        # Only Home Assistant may connect; it has already checked the login.
        if self.client_address[0].removeprefix("::ffff:") == INGRESS_IP:
            return True
        self.reply(403, {"error": "Open this page from Home Assistant."})
        return False

    def do_GET(self):
        if not self.allowed_client():
            return
        path = "/" + self.path.split("?", 1)[0].strip("/")
        if path == "/":
            self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/state":
            self.reply(200, state())
        else:
            self.reply(404, {"error": "Not found."})

    def do_POST(self):
        if not self.allowed_client():
            return
        if "/" + self.path.strip("/") != "/api/settings":
            return self.reply(404, {"error": "Not found."})
        # A page on another site cannot send this type without a CORS check.
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {"error": "JSON expected."})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 65536:
                raise ValueError("Invalid request.")
            new = validate(json.loads(self.rfile.read(length)))
            if blocked_ids(scan_devices()) & set(new["allowed"]):
                raise ValueError("Home Assistant itself needs one of these devices.")
        except ValueError as err:
            message = "Invalid request." if isinstance(err, json.JSONDecodeError) else str(err)
            return self.reply(400, {"error": message})
        save_settings(new)
        (RUN / "vh-restart").touch()
        self.reply(200, state())


def main(args):
    if args[:1] == ["serve"] and len(args) == 3:
        ThreadingHTTPServer((args[1], int(args[2])), Handler).serve_forever()
    elif args[:1] == ["apply"] and len(args) == 2:
        return apply_ini(Path(args[1]))
    elif args[:1] == ["paths"] and len(args) == 2:
        for path in shared_paths(Path(args[1])):
            print(path)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
