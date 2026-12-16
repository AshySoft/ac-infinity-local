# AC Infinity Local

A Home Assistant integration that controls an AC Infinity UIS Controller 69 Pro over WiFi without the vendor's cloud.

The controller keeps a TCP connection open to a server of its manufacturer. This project is that server. It runs inside Home Assistant, on a WiFi network of its own that has no connection to the internet, and gives each fan port an on and off switch and a fan level from 0 to 10, readable and writable.

The code is built and tested against a simulated controller. It has not yet run against the real one. The design is in `dev/doc/spec.md`.

## What it costs

- The AC Infinity phone app and cloud stop working for the controller.
- The controller receives no firmware updates.
- Home Assistant needs a WiFi adapter that can host an access point.

## Install

1. On the machine that runs Home Assistant, run `network/install.sh` as root. It installs hostapd and dnsmasq, makes the access point's passphrase and installs the systemd units. Start the network with `systemctl enable --now ac-infinity-local-ap.service ac-infinity-local-dhcp.service`.
2. Copy `custom_components/ac_infinity_local` to that machine and run `deploy/install.sh DIRECTORY` there, with the copied directory as its argument. It stops Home Assistant, installs the integration, checks the configuration and starts Home Assistant again. `deploy/install.sh DIRECTORY rehearse` does the same on a copy of the configuration and changes nothing.
3. Join the controller to the `Tent-Controller` network with the AC Infinity phone app. The passphrase is the `wpa_passphrase` line of `/etc/ac-infinity-local/hostapd.conf`.
4. In Home Assistant, add the AC Infinity Local integration and name the fan ports to manage.

## Tests

`pytest` runs them from a virtual environment with the `dev` dependency group installed. The firewall and installer tests need user and mount namespaces.

## License

MIT, see `LICENSE`.
