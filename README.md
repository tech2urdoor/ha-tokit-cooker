<img src="custom_components/tokit_induction_cooker/brand/icon.png" alt="" width="96" align="right">

# TOKIT Induction Cooker for Home Assistant

Read and control a TOKIT Induction Cooker Pro from Home Assistant over your own network. The TOKIT
app is needed once, to put the cooker on your Wi-Fi. After that there is no app, account or cloud in
it. It's a community project and is [not affiliated with TOKIT](#disclaimer).

> [!WARNING]
> **Status: early, and run on one cooker only.** On an Induction Cooker Pro (TCL02M-3A, firmware
> 2.2.0_0002), with a pot of water heating and the cooker's internet access blocked, every control
> was pressed in Home Assistant with 0.4.1 and worked: power level, target temperature, pause,
> resume, stop and `Mute`. Following a change of address and Reconfigure with a new token have run
> against a simulated cooker only. The table under [What has been seen](#what-has-been-seen) keeps
> score.
>
> **The cooker can't be set up without the TOKIT app.** That was tried on the real cooker, and it
> locks you out of it. [What was tried, and why it can't work](docs/setup-without-the-app.md).

**It can't start the heat, and that is the cooker's doing.** A start command over the network only
wakes the cooker and selects a mode. It then waits for a press on its own button before it heats.
Once someone has pressed it, everything else can be done from Home Assistant.

## What you get

| Entity | What it is |
|---|---|
| `Status` | Off, idle, cooking, cooking with timer, scheduled or paused |
| `Heating` | On while it is cooking |
| `Temperature`, `Target temperature` | In °C. See the note on [idle readings](docs/protocol.md#traps) |
| `Power level` | 0 to 99, the cooker's own scale |
| `Time remaining`, `Cooking time` | In minutes |
| `Connected` | Whether the cooker answers on the network. Off while it is switched off at the wall. Diagnostic |
| `Fault`, `Problem` | No pan, mains voltage too high or low, surface or electronics too hot, sensor faults, coil disconnected |
| `Power level` and `Target temperature` controls | A slider and a box. They work only while the cooker is cooking or paused, and refuse otherwise |
| `Stop`, `Pause`, `Resume` buttons | Stop ends the cook and leaves the cooker idle. It doesn't switch it off |
| `Mute` switch | On, the cooker stops beeping for commands. Under the device's configuration |
| `tokit_induction_cooker.select_mode` action | Wakes the cooker and selects hotpot, steam or boil, stir fry, fry, or soup or congee. The cooker then waits for its button |

Three more diagnostic sensors (`Detailed status`, `Program type`, `Phase`) are there but disabled.

Anything the cooker answers without a value for shows as unknown, never as off or as no fault.

It reads the cooker every 10 seconds, and every 5 while it is cooking or paused. After a command
it reads at once, and once more two seconds later.

Unplugged or switched off at the wall, the cooker answers nothing. Home Assistant still sets it up, from what it
remembered last time, and shows it as unavailable with `Connected` off, rather than failing and retrying. It reads it
every 30 seconds until it answers again. Only a cooker Home Assistant has never seen has to be on to be set up.

For a message when a cook ends, a stop after a set time, or a warning when the hob has been left on,
see [Automations](docs/automations.md). Home Assistant does those itself, so they work without the
app or the cloud.

## What it doesn't do

- **Start the heat.** See above.
- **Switch the cooker on or off.** There's no command for it. `select_mode` does wake it from off.
- **Recipes and stepped programs.** The cooker has commands for them, but their data format isn't
  understood.
- **Scheduling.** Not looked at.
- **Other models.** Setup refuses any model but `chunmi.ihcooker.cbhw`, on purpose: the same command
  numbers can mean something else on a different hob. If you have another one,
  [say so](#report-your-cooker).

## Safety

It's a hob, and this lets software change how hard it heats. What stands between that and a
mistake:

- The cooker won't heat until someone presses its button, whatever is sent to it. This integration
  doesn't try to get around that and won't.
- The power and temperature controls refuse unless the cooker is already cooking or paused, so
  neither can be the first thing sent.
- The target temperature is capped at 200 °C. The built-in modes use 155 to 199.
- Selecting a mode is an action, not a switch, so nothing can turn it on as part of a group or a
  scene. The one switch, `Mute`, writes the beeper setting and nothing else.

An automation can still raise the power of something that is already cooking. Think about that
before you write one, and prefer automations that only lower the heat, pause or stop.

## Getting the cooker ready

Home Assistant needs two things: the cooker's address on your network, and its **token**, a
32-character key every device of this family has.

1. **Set the cooker up in the TOKIT app**, if it isn't already. This is the one step that needs the
   app and an account. The cooker makes itself a new token whenever it's put on a Wi-Fi network, and
   only the app is told what it is. There's
   [no way round that](docs/setup-without-the-app.md).
2. **[Read the token from an Android phone](docs/token.md)** that has the app.
3. **Give the cooker a fixed address** in your router.

After that the app has no part in it. You'd need it again only if the cooker's Wi-Fi were set up
afresh, because that changes the token.

## Install

Needs Home Assistant 2025.6 or newer. With a real cooker it has been run on 2026.10 and 2026.11. With a
simulated one the tests pass on 2025.6, 2026.10 and 2026.12.

If you already have release 0.2.0 or older, read [Coming from 0.2.0 or older](#coming-from-020-or-older) first.

### With HACS

1. In HACS, open the menu, choose **Custom repositories**, and add
   `https://github.com/tech2urdoor/ha-tokit-cooker` as an **Integration**.
2. Find **TOKIT Induction Cooker** in HACS and download it.
3. Restart Home Assistant.

Home Assistant 2026.11 replaced HACS with its own Marketplace. It takes the same custom repository.

### By hand

Copy `custom_components/tokit_induction_cooker` into the `custom_components` folder of your Home Assistant
configuration, then restart.

### Then

**Settings → Devices & services → Add integration → TOKIT Induction Cooker**, and give it the
address and the token. Home Assistant may also find the cooker by itself, and then its form comes
with the address filled in and needs only the token.

If the token ever changes, open the cooker under **Devices & services**, choose **Reconfigure** from
its menu, and give it the new one. If the cooker's address changes, Home Assistant follows
it once the cooker answers at the new one. Otherwise it keeps the old address and says so in its log.

For a bug report, **Download diagnostics** on the same page gives the cooker's model, firmware and
last readings. The token, the addresses and your Wi-Fi's name are left out of it.

### Coming from 0.2.0 or older

Release 0.3.0 renamed the integration from `tokit_cooker` to `tokit_induction_cooker`. An
integration for a TOKIT rice cooker already used the old name, and Home Assistant allows one
integration per name. Home Assistant sees the renamed one as a new integration, so the cooker has to
be removed and added again:

1. Have the cooker's token to hand. Removing the cooker from Home Assistant throws its copy away.
2. Under **Settings → Devices & services**, delete the cooker from the old integration.
3. Install this release. Home Assistant 2026.11's Marketplace won't update across the change of
   name: it says to uninstall the repository and install it again, and uninstalling removes the old
   folder. HACS wasn't tried. By hand, delete the old `custom_components/tokit_cooker` folder.
4. Restart Home Assistant and add the cooker again, as under [Then](#then). If Home Assistant has
   found the cooker by itself after the restart, use the form it offers: adding it by hand is
   refused while that one is open.

The action is now `tokit_induction_cooker.select_mode`, so change any automation or script that
calls the old one. Nothing else about the entities was renamed. On the one cooker this was done
with, every entity came back under the id it had before, and its history carried on.

## Keeping it local

Nothing in this integration talks to anything but the cooker. The cooker is another matter: on
Wi-Fi with internet access it still calls its maker's cloud by itself. To stop that, block its
internet access at your router and leave it reachable on your network.

On the one cooker blocked so far, it kept doing everything Home Assistant told it, and
two things changed:

- **It left the Wi-Fi and rejoined about every 15 minutes**, without restarting. Each time it
  missed a read. From 0.4.1 a missed read keeps the last reading for up to 30 seconds, so the
  entities don't flicker to unavailable.
- **Its main status field stopped changing.** It said off through a whole cook. Up to 0.4.0 that
  is what Home Assistant showed, and the power and temperature controls refused to work. From
  0.4.1 the status comes from the cooker's finer working status, which kept up.

The block stops the TOKIT app reaching the cooker, and nothing in Home Assistant needs the app once
it has the token. The app is needed again only if the cooker's Wi-Fi is ever set up afresh, which
gives it a new token: lift the block, set it up in the app, [read the new
token](docs/token.md), give it to Home Assistant with **Reconfigure**, and put the block back.

## What has been seen

"Seen" means on a real cooker, the one in the status box.

| | Seen | How |
|---|---|---|
| Reading status, temperature, target, power level and time | Yes | In Home Assistant: through cooks with 0.3.0, and with 0.4.1 through a cook behind the block |
| Selecting each of the five modes | Yes | Hotpot from Home Assistant, all five from a script |
| The cooker waiting for its button after a mode is selected | Yes | Every time |
| Power level and target temperature while heating | Yes | Pressed in Home Assistant 0.4.1. Each change showed about 2 seconds later |
| Pause, resume and stop while heating | Yes | Pressed in Home Assistant 0.4.0 and 0.4.1. With 0.4.1 the status followed each one |
| Power and temperature refused while idle | Yes | In Home Assistant, and the cooker itself refuses too |
| Reading the token from the phone, and again after the cooker was set up afresh | Yes | Both times with version 1.5.2 of the app |
| Setup without the app | No | It can't work. The cooker makes a new token when it's given Wi-Fi details, and shows it to nothing on the network |
| Home Assistant finding the cooker by itself | Yes | After a restart of Home Assistant 2026.11, with the address filled in |
| Home Assistant following a change of address | No | Run against a simulated cooker only |
| Reconfigure with a new token | No | Run against a simulated cooker only |
| The `Mute` switch | Yes | On, the cooker stayed quiet when a mode was selected and stopped from Home Assistant. Off, the same commands beeped |
| Fault reporting | No | No fault has happened yet |
| Unknown, not off or no fault, for something the cooker won't answer | No | Run against a simulated cooker only |
| Setting up while the cooker is switched off at the wall | No | Run against a simulated cooker only |
| Working with the cooker's internet access blocked | Yes | A month on: read for up to 25 hours on end and through six cooks in a week, with one drop of about five minutes shortly after it was switched on. Every control was pressed in the first hour. With the two changes under [Keeping it local](#keeping-it-local) |
| The status read right while the main status field is stuck | Yes | With 0.4.1, through a whole cook |

## Report your cooker

If you have this model, an [issue](https://github.com/tech2urdoor/ha-tokit-cooker/issues) saying
what worked and what didn't, with the firmware version from the device page, is the most useful
thing you can send. If you have a different TOKIT or Chunmi hob, open one with the model name setup
showed you when it refused.

## Docs

- [Reading the token from a cooker set up in the app](docs/token.md)
- [Automations](docs/automations.md): a message when a cook ends, a stop after a set time, a warning
  when it's been left on
- [Setting it up without the app](docs/setup-without-the-app.md): why it can't be done
- [The protocol](docs/protocol.md): what the cooker understands, and the traps

To run the tests: `python tests/test_miio.py` needs only `cryptography`, and `pytest` needs
`pytest-homeassistant-custom-component`. Neither touches a real cooker: they talk to a pretend one
in [tests/fake_cooker.py](tests/fake_cooker.py).

## Disclaimer

This project is not affiliated with, endorsed by, or supported by TOKIT, Chunmi or Xiaomi. Their
names are used here only to say which cooker this works with. No code, text or artwork of theirs is
included. The protocol was worked out for interoperability.

It's offered as is, under the [MIT licence](LICENSE), with no warranty. It sends commands to a
cooking appliance you own, which could affect the appliance or its warranty. Don't leave a hob
unattended because software is watching it.
