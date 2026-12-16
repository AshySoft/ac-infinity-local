# AC Infinity Local

A Home Assistant integration that controls an AC Infinity UIS Controller 69 Pro over WiFi without the vendor's cloud.

The controller keeps a TCP connection open to a server of its manufacturer. This project is that server. It runs inside Home Assistant, on a WiFi network of its own that has no connection to the internet, and gives each fan port an on and off switch and a fan level from 0 to 10, readable and writable.

The project is in its design stage, and no code exists yet. The design is in `dev/doc/spec.md`.

## What it costs

- The AC Infinity phone app and cloud stop working for the controller.
- The controller receives no firmware updates.
- Home Assistant needs a WiFi adapter that can host an access point.

## License

MIT, see `LICENSE`.
