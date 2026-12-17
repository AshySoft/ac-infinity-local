# AC Infinity Local

A Home Assistant integration that controls an AC Infinity UIS Controller 69 Pro over WiFi without the vendor's cloud.

The controller keeps a TCP connection open to a server whose address it is given when it is paired. This integration is that server, and it also pairs the controller from Home Assistant's own forms. Each fan port gets an on and off switch and a fan level from 0 to 10, readable and writable.

It has run with one controller, on firmware 3.2.56. The design is in `dev/doc/spec.md`.

## What it needs

- A Home Assistant machine and a controller on the same home network. The controller joins 2.4 GHz WiFi.
- An address for the Home Assistant machine that stays the same, because the controller remembers it.
- A Bluetooth adapter or Bluetooth proxy that Home Assistant can use, within reach of the controller. Only pairing uses it.

The Home Assistant machine does not need a WiFi adapter.

## What it costs

- The AC Infinity phone app and cloud stop working for the controller.
- The controller receives no firmware updates.
- Any device on your home network can connect to the port the integration listens on.

## Install

1. Copy `custom_components/ac_infinity_local` into the `custom_components` directory of your Home Assistant configuration and restart Home Assistant.
2. Add the AC Infinity Local integration and name the fan ports to manage. It listens on port 6665, which a firewall on the machine has to let through.
3. Choose to pair the controller. Hold the controller's Port button for 5 seconds, until its Bluetooth symbol flashes, and submit the form. The controller leaves its WiFi network when you do this and returns when it is paired.
4. Enter the name and password of your WiFi network. The form suggests the address of the Home Assistant machine. The password is sent to the controller and Home Assistant does not keep it.

A paired controller keeps trying its server while Home Assistant is down and reconnects without help. To pair it again, after a new WiFi password or a new address for the Home Assistant machine, choose Reconfigure on the integration's entry.

`deploy/install.sh DIRECTORY` updates an installation that runs as a systemd service from `~/apps/home-assistant`. It checks the configuration and restores the previous version if the check fails.

## Tests

`pytest` runs them from a virtual environment with the `dev` dependency group installed. The deploy test needs `rsync`.

## License

MIT, see `LICENSE`.
