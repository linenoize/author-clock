# Author clock

A clock that tells the time with a quote from a book: every minute a Raspberry Pi
Zero draws a passage that mentions the current time on a Waveshare 7.5" e-paper
panel, with the time phrase in bold and the book and author underneath.
The same clock also runs on a Nook e-reader and on an old laptop.

![The clock on a Nook GlowLight Plus at 8:44, set in Garamond with a drop cap, the book's cover on the left and the weather at the bottom](mockups/nook-garamond-drop-cap.png)

*On a Nook GlowLight Plus (a screenshot from the device). Below: the Pi's
800×480 black-and-white e-paper version of a minute later, rendered with
`authorclock preview`.*

![The 8:44 quote from Borges as drawn for the 800×480 e-paper panel](mockups/pi-e-paper-render.png)

Each minute's quote comes from a collection of about 3,600 passages. Around it:
the book's cover when one has been downloaded, the weather, authors' birthdays,
a choice of three typefaces, a drop cap, hanging quotation marks, and quiet
hours at night.

## Hardware

- Raspberry Pi Zero W / Zero WH / Zero 2 W. It needs Wi-Fi: a Pi has no battery
  clock and gets the time (and the weather) from the network. (A plain Zero with no "W" won't do
  without a USB Wi-Fi dongle or an RTC module.)
- Waveshare 7.5" e-paper panel + e-Paper Driver HAT Rev2.3.

Before powering on:

| Switch on the HAT | Position | Why |
|---|---|---|
| Display Config | **B** | 0.47 Ω setting, required for the 7.5" panels |
| Interface Config | **0** | 4-line SPI, which the driver uses |

Seat the HAT on the 40-pin header and slide the panel's ribbon cable into the
HAT's connector (lift the latch, contacts facing the board, press the latch down).
The ribbon is fragile where it meets the glass; don't crease it.

## Setting up the SD card

1. Install [Raspberry Pi Imager](https://www.raspberrypi.com/software/) 2.x and choose:
   - Device: your Pi Zero model
   - OS: **Raspberry Pi OS (other) → Raspberry Pi OS Lite (32-bit)**. This runs on
     every Zero; on a Zero 2 W the 64-bit Lite is fine too.
   - In the customisation step set: hostname `authorclock`, a username and
     password, your Wi-Fi network and country, **your time zone**, and enable SSH.
2. Write the card. Imager ejects it when done; take it out and re-insert it so
   Windows shows the `bootfs` drive.
3. In PowerShell, from this folder:

   ```powershell
   .\prepare-sd.ps1
   ```

   This only copies the clock into `bootfs\author-clock`.
4. Put the card in the Pi and power it on. The first boot takes a few minutes on a Zero.
5. Log in and run the installer (about 5–10 minutes on a Zero W):

   ```
   ssh <username>@authorclock.local
   sudo bash /boot/firmware/author-clock/deploy/install.sh
   sudo reboot
   ```

After the reboot the panel shows the first quote within a minute or so of the
Pi getting on Wi-Fi.

## Settings

Edit `/opt/author-clock/config.toml` on the Pi, then
`sudo systemctl restart author-clock`. The ones you are most likely to want:

- `driver`: which 7.5" panel you have. The default `epd7in5_V2` is the 800×480
  black/white panel with a "V2" sticker on the back. The file lists the others.
- `refresh`: `fast` (default, ~1.5 s with one flash), `full` (~4 s, several
  flashes, cleanest) or `partial` (no flash, but ghosting; experimental).
- `rotate = 180` if the picture is upside down in your frame.
- `[weather] location`: e.g. `"Portland, Maine"`. Adds a small icon (sun,
  moon, cloud, fog, drizzle, rain, sleet, snow or storm) and `34° · H 38° L 27°`
  at the bottom left, from Open-Meteo (free, no account). Empty means no
  weather. `units` is `fahrenheit` or `celsius`.
- `show_time` (on by default): the time in figures, small, in the top-right
  corner, for a quick glance. `clock_24h = true` gives `21:41` rather than `9:41`.
  At night it shows the minute the quote is for, so it moves in the same steps.
- `allow_nsfw`: the collection flags some quotes as not safe for work; set to
  `false` to skip them.
- `typeface`: `baskerville` (default), `garamond` or `caslon`.
- `drop_cap = true`: a large first letter on quotes long enough to wrap around
  one. `hanging_quotes` (opening quotation marks sit in the margin) and
  `ornament` (a small rule above the credit) are on by default.
- `[night]`: quiet hours, `22:00` to `07:00` as shipped. During them the quote
  changes every `refresh_minutes` (5) instead of every minute, the hourly
  flashing refresh is skipped, and NSFW quotes are left out. Set `start` and
  `end` to `""` to turn night mode off.
- `no_repeats`: a minute's quotes take turns, so the same one does not come up
  two days running. Minutes with a single quote still repeat.

## Literary dates

On an author's birthday, or a bookish day such as Bloomsday, the bottom-left
corner takes turns each minute between the weather and a small calendar page
showing the date (DEC over 9), with "Born on this day in 1882" above
"Virginia Woolf". Other days read "On this day" above the line. The calendar and
caption are there so the name is not taken for the author of the quote. Try it with
`python -m authorclock preview --date 12-09`. The list is `authorclock/data/literary_dates.csv`
(`MM-DD|text`). Add your own lines above the marker line in that file. The
birthdays below it come from Wikidata and are rebuilt with:

```powershell
.\.venv\Scripts\python -m authorclock dates
```

Names shared by several writers are skipped rather than guessed, so about half
the collection's authors have a birthday listed. Turn the feature off with
`literary_dates = false`.

## Book covers

When a cover picture is stored for a quote's book, it is drawn to the left of
the quote; otherwise the quote uses the full width. Covers come from Open
Library and are downloaded once, on the PC, before the card is prepared:

```powershell
.\.venv\Scripts\python -m authorclock covers
```

That takes about an hour for the whole collection (it is deliberately gentle on
Open Library), can be stopped and re-run, and finds a cover for most but not all
books. The pictures land in `authorclock\covers` and travel to the Pi with
`prepare-sd.ps1`. They are not kept in git. Set `show_covers = false` to turn
thumbnails off.

Covers downloaded by an earlier version were small. `covers --upgrade` fetches
them again at Open Library's large size, which matters most on a sharp screen
like the Nook's.

## Other devices

- **Laptop or old PC:** boots straight to the clock, full screen. See
  [docs/laptop.md](docs/laptop.md).
- **Nook (GlowLight Plus 7.8", Nook Tablet):** an Android app built from the
  same quotes, covers and settings. Being a touch screen, it can also change
  them on the device: long-press the clock to switch typeface, drop cap,
  hanging quotes, ornament, birthdays, quiet hours, no-repeats and the weather
  town. See [docs/nook.md](docs/nook.md).

The Pi's panel and the laptop have no touch screen, so there the settings stay
in `config.toml`.

## Checking and troubleshooting

```
journalctl -u author-clock -f              # what the clock is doing
sudo systemctl stop author-clock           # stop it (blanks the panel)
authorclock show --time 13:37              # draw one quote and exit
authorclock show --refresh partial         # try a refresh mode
authorclock clear
sudo systemctl start author-clock
```

Stop the service before using `authorclock show`/`clear`; only one program can
hold the panel's pins at a time.

| Symptom | Try |
|---|---|
| Nothing ever draws, log hangs at "e-Paper busy" | Ribbon not fully seated; Display Config not on B; Interface Config not on 0 |
| `No such file or directory: /dev/spidev0.0` | SPI not enabled yet: `sudo reboot` after the installer |
| Garbage, very faint, or washed-out image | `driver = "epd7in5_V2_old"` (panels sold before Sept 2023), or flip Display Config |
| Panel stuck on "Waiting for the network to set the clock…" | Wi-Fi isn't connecting; check with `nmcli device status` |
| Right quotes, wrong hour | Time zone: `sudo timedatectl set-timezone America/New_York` |
| Quote changes a few seconds late/early | Adjust `lead_seconds` |

## Trying it without the hardware

```powershell
python -m venv .venv; .\.venv\Scripts\pip install pillow pytest
.\.venv\Scripts\python -m authorclock preview --time 13:37 --out preview.png
.\.venv\Scripts\python -m pytest
```

## Credits and licences

- Quotes: [literature-clock](https://github.com/JohannesNE/literature-clock) by
  Johannes Enevoldsen, after Jaap Meijers' e-reader clock; CC BY-NC-SA 2.5
  (non-commercial use only).
- Panel drivers in `authorclock/waveshare_epd`: Waveshare, MIT-style licence in each file.
- Fonts: Libre Baskerville, EB Garamond and Libre Caslon Text, each under the SIL
  Open Font License (`authorclock/fonts/OFL-*.txt`).
- Author birthdays: Wikidata (CC0). Covers: Open Library.
