<p align="center"><img src="images/logo.jpg" alt="HA Honda EV connection logo" width="600"></p>

# Honda EV for Home Assistant

An unofficial Home Assistant integration for Honda EVs on Honda's connected
services, built and tested on the Honda Prologue. (Its internal ID is still
`honda_prologue` so existing installs keep working.) It shows battery, range and
charging status, and can start or stop cabin climate, lock and unlock,
and flash the lights.

> **Built with AI:** This integration was written by Claude, an AI model made by
> Anthropic, at the request of the repository owner. The code was tested against
> a simulated Honda service before release, but it has not been reviewed line by
> line by a human developer. Use it at your own risk, and please open an issue if
> something doesn't work.

> **Credit:** This integration is built on the work of
> **[Logue](https://github.com/mcspencehouse/logue-app)** by
> [mcspencehouse](https://github.com/mcspencehouse), an unofficial Honda EV
> companion app released under the MIT License. The Honda sign-in, MQTT
> status and remote-command logic were ported from Logue and adapted for
> Home Assistant. Thank you!

> **Not affiliated with Honda.** This uses Honda's private cloud services,
> the same way the official app does. It may stop working if Honda changes
> them. Use at your own risk.

## Install (Marketplace / HACS)

1. In Home Assistant open **Marketplace** → ⋮ → **Custom repositories**.
2. Add `https://github.com/spazyeti24/HA-Honda-EV-connection` as an **Integration**.
3. Install **Honda EV** and restart Home Assistant.
4. **Settings → Devices & services → Add integration → Honda EV**, then
   sign in with your HondaLink email, password and vehicle PIN.

## What you get

| Entity | What it does |
| --- | --- |
| Battery, Range | State of charge and estimated range |
| Charging status, Plugged in, Charging | Charging state |
| Charge target, Charge complete | Target level and estimated finish time |
| Odometer, Tire pressure ×4 | Vehicle data |
| Climate, Climate running | Cabin climate status |
| **Refresh** button | Ask the car for fresh data right now |
| Start climate / Stop climate buttons | Precondition the cabin |
| Climate temperature | Temperature (°F) used by Start climate |
| Lock / Unlock / Flash lights buttons | Remote commands (Sound horn is disabled by default) |
| **Update interval** | How often to check the car, in minutes. **0 = manual only** |
| Charge target level (disabled by default) | Change the car's charge limit |

There is also an action, `honda_prologue.start_climate`, with an optional
`temperature`, for use in automations.

## Dashboard card

The integration includes its own dashboard card. Nothing extra to install:
it loads automatically once the integration is set up.

1. Edit a dashboard and choose **Add card**.
2. Search for **Honda EV** and pick your car.

The card shows battery and range (with your charge target marked on the bar),
charging status, last check time, climate start/stop with a temperature
stepper, lock/unlock (unlock asks to confirm), flash lights, a refresh button
and tire pressures. Tap the battery, status or a tire to open its history.

YAML version:

```yaml
type: custom:honda-ev-card
device_id: <your car's device id>
show_controls: true   # optional
show_tires: true      # optional
```

## How often it checks the car

Each check asks the car to wake its modem and report in. Checking every
minute around the clock could drain the 12 V battery, so the default is
**every 30 minutes**. Change it any time with the **Update interval**
setting on the device page (or the integration's **Configure** button).
Set it to **0** to only update when you press **Refresh**. After any
command, the integration checks again about 30 and 90 seconds later.

If the car doesn't answer (asleep or no signal), the last known values
stay on screen and the next check tries again.

## Climate status that gets stuck on

Honda's servers sometimes keep reporting climate as on after a remote
session has ended. To keep **Climate running** accurate, an "on" report is
only believed for the **Climate session length** (default **60 minutes**,
Honda's documented remote start limit) after the session starts. A session
starts when you press **Start climate** or use the `start_climate` action,
or at the first "on" report after an "off" one (for example, a start from
the Honda app). Once the time is up, Climate and Climate running show off
without waking the car. Pressing Start again starts a new session.

Change the length with the integration's **Configure** button. Set it to
**0** to always show what Honda reports.

Climate running also has two attributes with Honda's own report:
`reported_status` (for example `ON` or `OFF`) and `reported_on` (`true` or
`false`). If `reported_on` is still `true` before you start the car, you
can press **Stop climate** first so the next "on" report is a fresh one.

## Privacy

Your HondaLink password and PIN are stored in Home Assistant's config
entry, like any other account integration. The PIN is never written to
the log.

## License

MIT. See [LICENSE](LICENSE). Includes code adapted from Logue,
Copyright (c) 2024 Logue App Contributors.
