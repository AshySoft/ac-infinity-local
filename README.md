# AC Infinity Local

A Home Assistant integration that controls the fans and grow lights on an AC Infinity UIS Controller 69 Pro over WiFi without the vendor's cloud.

The controller keeps a TCP connection open to a server whose address it is given when it is paired. This integration is that server, and it also pairs the controller from Home Assistant's own forms. You choose for each port whether it runs a fan or a light, and Home Assistant shows it as one: a fan with a speed or a light with a brightness, each in the controller's 10 levels. A change made at the controller shows up in Home Assistant within about 15 seconds. The temperature and humidity of the controller's probe are sensors on a device of their own, updated whenever the controller sends them.

It is tested with one controller, on firmware 3.2.56, running exhaust fans and an IONBOARD S33 light. This project is not affiliated with AC Infinity.

## What it needs

- Home Assistant 2026.10.4 or later.
- A Home Assistant machine and a controller on the same home network. The controller joins 2.4 GHz WiFi.
- An address for the Home Assistant machine that stays the same, because the controller remembers it.
- An address for the controller that stays the same, because the integration serves that address alone. Reserve it in your router's DHCP settings.
- A Bluetooth adapter or Bluetooth proxy that Home Assistant can use, within reach of the controller. Only pairing uses it.
- For a light, power of its own. The controller only sends it the level. The S33 follows the controller while its knob is at UIS.

The Home Assistant machine does not need a WiFi adapter.

## What it costs

- The AC Infinity phone app and cloud stop working for the controller.
- The controller receives no firmware updates.
- The controller's protocol has no authentication. The integration tells the controller from other devices by its network address alone.

<!-- ha-marketplace:exclude-start -->
## Install

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=AshySoft&repository=ac-infinity-local&category=integration)

On Home Assistant 2026.11 or later, the button above opens this repository in the Marketplace of your Home Assistant, where you can install it.

To install it by hand, copy `custom_components/ac_infinity_local` into the `custom_components` directory of your Home Assistant configuration and restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Set up

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ac_infinity_local)

1. Add the AC Infinity Local integration. Name each port to manage and choose whether it runs a fan or a light. The integration listens on port 6665, which a firewall on the machine has to let through.
2. Choose to pair the controller. Hold the controller's Port button for 5 seconds, until its Bluetooth symbol flashes, and submit the form. The controller leaves its WiFi network when you do this and returns when it is paired.
3. Enter the name and password of your WiFi network. The form suggests the address of the Home Assistant machine. The password is sent to the controller and Home Assistant does not keep it.

A paired controller keeps trying its server while Home Assistant is down and reconnects without help. To pair it again, after a new WiFi password or a new address for the Home Assistant machine, choose Reconfigure on the integration's entry.

The integration remembers the address the controller first connects from and closes connections from any other address. If the controller's address changes, Home Assistant shows a repair notice with the new address. Choose Reconfigure on the integration's entry to enter it.

## Development

`uv run pytest` runs the tests. The deploy test needs `rsync`.

`deploy/install.sh DIRECTORY` updates an installation that runs as a systemd service from `~/apps/home-assistant`. It checks the configuration and restores the previous version if the check fails.

## License

MIT, see `LICENSE`.
