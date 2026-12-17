# AC Infinity Local

A Home Assistant integration that controls an AC Infinity UIS Controller 69 Pro over WiFi without the vendor's cloud.

The controller keeps a TCP connection open to a server whose address it is given when it is paired. This project is that server, and it includes a program that pairs the controller over Bluetooth and gives it the address of your Home Assistant machine. The integration gives each fan port an on and off switch and a fan level from 0 to 10, readable and writable.

It has run with one controller, on firmware 3.2.56. The design is in `dev/doc/spec.md`.

## What it costs

- The AC Infinity phone app and cloud stop working for the controller.
- The controller receives no firmware updates.
- Pairing needs a Bluetooth adapter within reach of the controller.

## Install

1. Copy `custom_components/ac_infinity_local` to the machine that runs Home Assistant and run `deploy/install.sh DIRECTORY` there, with the copied directory as its argument. It stops Home Assistant, installs the integration, checks the configuration and starts Home Assistant again. `deploy/install.sh DIRECTORY rehearse` does the same on a copy of the configuration and changes nothing.
2. In Home Assistant, add the AC Infinity Local integration and name the fan ports to manage. It listens on port 6665.
3. Hold the controller's Port button for 5 seconds, until its Bluetooth symbol flashes.
4. From this directory, on a machine with Bluetooth, run `python -m pairing --address BLUETOOTH_ADDRESS --name WIFI_NAME --server ADDRESS:6665`, where ADDRESS is the LAN address of the Home Assistant machine. It asks for the WiFi password. It needs the `bleak` package, which Home Assistant's own Python environment has.

A paired controller keeps trying its server while Home Assistant is down and reconnects without help. Pair it again if the address of the Home Assistant machine changes.

## Tests

`pytest` runs them from a virtual environment with the `dev` dependency group installed. The deploy test needs `rsync`.

## License

MIT, see `LICENSE`.
