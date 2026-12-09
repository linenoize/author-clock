# Author clock on a Nook

The Nook version is a small Android app. It carries the quotes, the downloaded
covers and the fonts inside it, and only uses Wi-Fi for the weather. It starts
by itself when the Nook boots and keeps the screen on, so leave the Nook
plugged in.

> Status: tested on a real GlowLight Plus 7.8" (BNRV700, Android 4.4.2). The
> Nook Tablet path has not been tried on a device.

## Build the app (on the PC)

Needs Docker Desktop running. Run the cover download first
(`python -m authorclock covers`) if you have not, so the covers are packed in.

```powershell
.\build-apk.ps1
```

The result is `android\build\author-clock.apk`. It starts with the settings in
`config.toml`: the town for the weather, units, typeface, drop cap, hanging
quotes, ornament, night hours, literary dates and no-repeats. All of these can
then be changed on the Nook itself (see "Options" below), so there is no need
to rebuild for them. Only NSFW quotes and the night hours themselves (start,
end, how often the quote changes) are fixed when the app is built. The first
build downloads about 1 GB of build tools.

## Nook GlowLight Plus 7.8" (model BNRV700, e-ink)

This Nook runs Android 4.4 and accepts apps over USB without rooting.

1. On the Nook: **Settings > About**, then tap the Nook picture at the top of
   the page quickly, many times, until a developer page opens.
2. Open **Android Development Settings** and tick **USB debugging**.
3. Plug the Nook into the PC. If the PC shows it as a drive, eject the drive
   (leave the cable in). On the Nook, allow debugging when asked.
4. On the PC:

   ```powershell
   adb devices            # the Nook should be listed as "device"
   .\build-apk.ps1 -Install
   ```

The clock opens straight away and again after every restart. The stock Nook
has no app list, so to open it by hand use:

```powershell
adb shell am start -n org.authorclock/.ClockActivity
```

### Options

Long-press anywhere on the clock. Changes show as soon as you tap **OK** and are
kept after a restart or an app update. Scroll the list for the rest.

![The options on the Nook: Screen, Page and Quotes sections with check boxes and a typeface choice](../mockups/nook-options.png)

| Section | Option |
|---|---|
| Screen | Portrait; white text on black (for LCD screens); the hourly flash |
| Page | Typeface: Baskerville, Garamond or Caslon; large first letter (drop cap); quotation marks hanging in the margin; the small ornament above the book's name; the small time in figures in the top-right corner (12- or 24-hour as the Nook is set, or 24-hour with `clock_24h` in `config.toml`) |
| Quotes | No repeats; authors' birthdays and bookish days; quiet hours (shown with their times) |
| Weather… | The town and Fahrenheit or Celsius (below) |

A fresh install starts with the choices in `config.toml`. Once the options have
been saved with **OK**, the Nook keeps its own choices, and a rebuilt app no
longer changes them. Quiet hours turned off in `config.toml` can still be turned on here;
they then run from 22:00 to 07:00.

Things to know:

- **Sideways by default.** The clock is drawn landscape, so stand the Nook on
  its side, or tick **Portrait** in the options.
- **Weather town.** Long-press the screen, tap **Weather…**, and type a town
  and state (`Portland Maine`, `Portland ME`) or a ZIP code. The Nook looks it
  up over Wi-Fi and remembers it, also after a restart or an app update. The
  same box switches between Fahrenheit and Celsius; leave the town empty for
  no weather. Until it is changed, the town from `config.toml` is used.
- **Moving house.** After a move, join the new Wi-Fi (Nook button, then
  Settings), set the time zone there if it changed, restart the Nook so the
  clock comes back, and set the weather town as above.
- **Hourly flash.** Once an hour the screen goes black for a moment to clear
  e-ink ghosting. Turn it off in the options if you dislike it.
- **Battery.** The screen is kept awake, so the battery lasts days, not weeks.
- **Clock and time zone** come from the Nook's own settings.
- **Home screen (optional, riskier).** `adb shell pm enable org.authorclock/.Home`
  lets you choose the clock as the home screen. Some of these Nooks are
  reported to hang at boot when the home screen is replaced without root, so
  this is off unless you turn it on. Undo with `pm disable`.
- **Trying a time.** To see the quote for a given minute, and optionally a
  drop cap, without waiting:
  `adb shell am start -n org.authorclock/.ClockActivity --es time 07:00 --ez drop_cap true`.
  The real time returns at the next minute. Any on/off option works the same
  way (`--ez night false`, `--ez literary_dates false`...) until the app
  restarts or the options are saved.
- **Hanging quotation marks** apply at the start of a paragraph on the Nook
  (the Pi and laptop also hang them at the start of any line).
- To remove the app: `adb uninstall org.authorclock`.

## Nook Tablet (model BNTV250, 7" colour LCD)

The stock software (Android 2.3, version 1.4.1 and later) refuses apps that do
not come from Barnes & Noble, so the app cannot simply be installed. Two ways:

- **Boot a newer Android from a microSD card** (recommended). The Nook Tablet
  starts from the card when one is in the slot, and its built-in software is
  left untouched. CyanogenMod builds for the Nook Tablet ("acclaim") are
  documented on the XDA Nook Tablet forum. Once it is running, turn on USB
  debugging in the normal Android developer settings and run
  `.\build-apk.ps1 -Install`.
- **Root the stock software**, then install with adb. The app is built to run
  on Android 2.3, but that old system is the least certain target.

On the tablet, long-press the screen and tick **White text on black** and
untick the hourly flash; an LCD needs neither e-ink setting. In Android's
developer settings also tick **Stay awake** (while charging).
