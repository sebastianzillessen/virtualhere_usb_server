"""Run with: python3 -m unittest discover tests"""
import http.client, importlib.util, json, os, tempfile, threading, unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

SRC = Path(__file__).parents[1] / "virtualhere_usb_server/rootfs/usr/local/share/vh-ui/vhui.py"
spec = importlib.util.spec_from_file_location("vhui", SRC)
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)


def put(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def usb(root, name, vid, pid, product="", cls="00", icls="ff", extra=()):
    dev = root / "sys/devices/usb1" / name
    for key, value in {"idVendor": vid, "idProduct": pid, "product": product,
                       "bDeviceClass": cls, f"{name}:1.0/bInterfaceClass": icls}.items():
        put(dev / key, value + "\n")
    for path, value in extra:
        put(dev / f"{name}:1.0" / path, value)
    link = root / "sys/bus/usb/devices" / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(dev)
    return dev


def fake_host(root):
    usb(root, "1-1", "1a40", "0101", "Hub", cls="09")
    usb(root, "1-1.1", "046d", "0a87", "Headset", icls="01")
    usb(root, "1-1.2", "10c4", "ea60", "Sonoff Zigbee <b>", extra=[("ttyUSB0/x", "")])
    disk = usb(root, "1-1.3", "152d", "0578", "SSD", icls="08", extra=[("host0/block/sda/sda8/x", "")])
    usb(root, "1-1.4", "0424", "ec00", "LAN", extra=[("net/eth0/operstate", "up\n")])
    usb(root, "1-1.5", "0781", "5567", "Stick", icls="08")
    block = root / "sys/dev/block/8:8"
    block.parent.mkdir(parents=True)
    block.symlink_to(disk / "1-1.3:1.0/host0/block/sda/sda8")
    put(root / "proc/self/mountinfo", "1 2 8:8 / /config rw - ext4 /dev/sda8 rw\n")
    (root / "run").mkdir()


class Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        fake_host(root)
        ui.SYS, ui.PROC, ui.RUN = root / "sys", root / "proc", root / "run"
        ui.SETTINGS, ui.INGRESS_IP = root / "settings.json", "127.0.0.1"
        self.ini = root / "config.ini"

    def test_scan(self):
        found = {d["id"]: (d["blocked"], d["warning"]) for d in ui.scan_devices()}
        self.assertEqual(found, {"46d/a87": ("", ""), "10c4/ea60": ("", "serial"),
                                 "152d/578": ("system_disk", ""), "424/ec00": ("network", ""),
                                 "781/5567": ("", "storage")})

    def test_nothing_ticked_does_not_start(self):
        self.assertEqual(ui.apply_ini(self.ini), 3)
        ui.save_settings({"allowed": ["152d/578"], "easyfind": False})
        self.assertEqual(ui.apply_ini(self.ini), 3)
        self.assertFalse(self.ini.exists())

    def test_ini_keeps_licence(self):
        self.ini.write_text("License=abc,1,x==\nalloweddevices=1/2\nDisableEasyFind=0\n")
        ui.save_settings({"allowed": ["46d/a87", "781/5567"], "easyfind": False})
        for _ in range(2):
            self.assertEqual(ui.apply_ini(self.ini), 0)
        self.assertEqual(self.ini.read_text(),
                         "License=abc,1,x==\nAllowedDevices=46d/a87,781/5567\nDisableEasyFind=1\n")

    def test_paths_follow_the_ini(self):
        ui.save_settings({"allowed": ["46d/a87"], "easyfind": False})
        ui.apply_ini(self.ini)
        ui.save_settings({"allowed": ["781/5567"], "easyfind": False})
        self.assertEqual(ui.shared_paths(self.ini), ["1-1.1"])
        usb(self.root, "1-1.6", "046d", "0a87", "Plugged in later")
        self.assertEqual(ui.shared_paths(self.ini), ["1-1.1", "1-1.6"])

    def request(self, method, path, body=None, kind="application/json"):
        server = ThreadingHTTPServer(("127.0.0.1", 0), ui.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            conn = http.client.HTTPConnection(*server.server_address)
            conn.request(method, path, body, {"Content-Type": kind} if body else {})
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            server.shutdown(); server.server_close()

    def test_http(self):
        good = json.dumps({"allowed": ["46d/a87"], "easyfind": True})
        self.assertEqual(self.request("POST", "/api/settings", good)[0], 200)
        self.assertTrue((self.root / "run/vh-restart").exists())
        self.assertEqual(ui.load_settings(), {"allowed": ["46d/a87"], "easyfind": True})
        for bad in ('{"allowed":["1/2\\nLicense=x"]}', '{"allowed":["152d/578"]}', "[]", "{", '{"easyfind":1}'):
            self.assertEqual(self.request("POST", "/api/settings", bad)[0], 400, bad)
        self.assertEqual(self.request("POST", "/api/settings", good, "text/plain")[0], 415)
        self.assertEqual(self.request("GET", "/")[0], 200)
        self.assertEqual(self.request("GET", "/../vhui.py")[0], 404)
        ui.INGRESS_IP = "172.30.32.2"
        self.assertEqual(self.request("GET", "/api/state")[0], 403)


if __name__ == "__main__":
    unittest.main()
