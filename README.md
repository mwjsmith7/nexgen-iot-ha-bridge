# NexGen IoT — Home Assistant Integration

A HACS custom integration that connects your [NexGen IoT](https://nexgen-iot.co.za) devices directly to Home Assistant via the cloud API — no MQTT broker required. NexGen IoT is a South African service.

## Features

- **Relay switches** — control gate/door relays and power outputs (one per relay)
- **Trigger buttons** — momentary pulse for gate openers
- **Door sensors** — open/closed binary sensor on devices with a door contact
- **Temperature and humidity sensors** — on devices with a temperature/humidity sensor

State changes arrive live over the NexGen IoT cloud connection. The integration also refreshes every 5 minutes, or every 30 seconds while the live connection is down.

## Installation

### HACS (recommended)

1. Open HACS and search for **NexGen IoT**
2. Install it, then restart Home Assistant

If NexGen IoT does not show up in the search yet, add it as a custom repository: HACS → ⋮ → **Custom repositories**, add `https://github.com/mwjsmith7/nexgen-iot-ha-bridge` with type **Integration**, then search again.

### Manual

Copy `custom_components/nexgen_iot/` into your HA `config/custom_components/` directory and restart.

## Setup

1. Go to **Settings → Devices & Services → Add Integration** and search for **NexGen IoT**
2. Leave the API URL as default (or enter your self-hosted HTTPS URL)
3. Note the link code shown on screen
4. Visit [https://portal.nexgen-iot.co.za/ha-link](https://portal.nexgen-iot.co.za/ha-link) and enter the code
5. Click **Submit** in Home Assistant — your devices will appear automatically

Each NexGen IoT account can be added once. If the link is later removed or expires, Home Assistant asks you to link the same account again.

## Entities

Entities are created from what each device has enabled in the NexGen IoT app:

| Device setting | Entities created |
|---|---|
| Relay 1 (always) | Relay 1 switch, Trigger 1 button |
| Relay 2 enabled | Relay 2 switch, Trigger 2 button |
| Door status enabled | Door binary sensor (open/closed) |
| Temperature/humidity enabled | Temperature and Humidity sensors |

## Requirements

- Home Assistant 2024.1.0 or newer
- Active NexGen IoT account at [nexgen-iot.co.za](https://nexgen-iot.co.za)

## Support

- Documentation: [github.com/mwjsmith7/nexgen-iot-ha-bridge](https://github.com/mwjsmith7/nexgen-iot-ha-bridge)
- Issues: [GitHub Issues](https://github.com/mwjsmith7/nexgen-iot-ha-bridge/issues)
