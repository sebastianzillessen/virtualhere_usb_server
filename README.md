# VirtualHere USB Server for Home Assistant

A Home Assistant app that shares USB devices plugged into your Home Assistant machine, so you
can use them on a Mac, Windows or Linux computer with the
[VirtualHere client](https://www.virtualhere.com/usb_client_software).

This is a fork of [timemaster5/virtualhere_usb_server](https://github.com/timemaster5/virtualhere_usb_server)
that adds a settings page: tick the connected devices to share and turn EasyFind on or off.

## Install

Needs Home Assistant OS or Supervised on a 64-bit Raspberry Pi or PC.

1. Go to **Settings > Apps > App Store**.
2. Open the three-dot menu, then **Repositories**.
3. Add the address of this GitHub repository.
4. Install **VirtualHere USB Server** and start it.
5. Press **Open web UI**, tick your device and press **Save**.

HACS and the Marketplace cannot install apps, so use the App Store.

More in [DOCS.md](virtualhere_usb_server/DOCS.md). The app downloads the server program from
virtualhere.com; its free version shares one device at a time.
