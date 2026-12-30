# Manual 38: A battery Bob can read

> **Status:** written before the parts arrived, and tested with a pretend battery board only. **It has not yet been tried on a real one.** Go through
> the first-time checks at the end before you rely on it.

With the **Waveshare UPS HAT (E)** under the Pi, Bob runs on four rechargeable cells and knows how full they are. He says when he is running low, and
switches the Pi off cleanly before the battery is empty, so an empty battery can't damage his memory card. Plug in the charger and he starts again.

It is off until you set it up. Without the board, nothing changes.

## What you need

- A Waveshare **UPS HAT (E)**. It fits a Pi 4B, 3B+ or 5, and presses against the Pi's pins from below, so the wires on top stay where they are.
- Four **21700 lithium cells**: flat top, 70 mm long, no protection circuit of their own (the board has one). All four the same model, bought new together.
  They aren't in the box.
- A **USB-C "PD" charger of 30 W or more**, and an ordinary USB-C cable. It goes into the board, not into the Pi.

## Lithium cells: please read this part

- **The right way round.** The board marks + and −. A cell the wrong way round can ruin the board. If the warning light comes on, **don't plug in the
  charger**: take the cells out and check them.
- Put them in one at a time, in the order **V1, V2, V3, V4**, with the board's switch at OFF.
- Carry spare cells in a case. Loose cells touching keys or each other can burn.
- Don't use a cell with a dent or a torn wrapper. Never mix old and new, or different kinds.
- Keep them away from children. Charge him where you'd notice, not under a bed or on a sofa.
- Hot, swollen or smelling: switch off, unplug the charger, and leave him somewhere nothing can burn.

## Setting it up

1. Shut Bob down (`/shutdown`) and unplug the Pi's power.
2. Fit the board under the Pi with its screws, then the cells. Leave the Pi's own USB-C socket empty: **power him from the board only**.
3. A new set of cells gives no power until it is woken: plug the charger into the board, or press its BOOT button. Then slide the switch to ON.
4. On the Pi, switch I2C on once: `sudo raspi-config`, Interface Options, I2C, Yes, then reboot.
5. Check the Pi sees the board: `sudo apt install -y i2c-tools && i2cdetect -y 1`. A `2d` should appear in the table.
6. Install its library: `~/bob/.venv/bin/pip install smbus2` (a fresh `./install.sh` does this too).
7. In `config.local.toml`:
   ```toml
   [battery]
   enabled = true
   ```
8. Restart Bob and type `/battery`.

**The motors:** leave them on the power bank to begin with. A motor starting up can pull the Pi's 5 volts down and restart it.

## What he does

| When | What happens |
|---|---|
| always | the level is in `/battery`, `/check`, the status line, the web dashboard, and the app (Status, and the first screen) |
| 20%, or a weak cell | he says "My battery is low", once, and sends an alert if you use them (manual 23) |
| empty | he says he will switch off unless you plug him in |
| empty for a minute, and nothing charging it | the wheels stop, he says goodbye, and the Pi powers off cleanly |
| the charger is plugged in after that | he starts by himself, about a minute later |

"Empty" means the weakest cell is below 3.15 volts. The percentage never switches him off, because the board has to learn it: **it is only right after a few
full charges.** And if he can't read the board, or its numbers make no sense, he says so and stays on.

He keeps quiet in sleep mode and while muted, but alerts still go to your phone. If you set your own `notify` list in `config.local.toml`, add `"battery"`
to it. Switching the Pi off needs the same permission as `/shutdown` (`./install_power.sh`, manual 21).

Claude is told how full the battery is, and can't change any of this.

**While the charging cable is in, don't let him drive.** Nothing stops the wheels yet: Claude is asked not to, but that is only a request. Use `/motion off`,
and keep off the stick.

## Starting him again after `/shutdown`

- Charger **not** in: plug it in. (Half a minute after `/shutdown` the board cuts his power, so he doesn't use up the battery.)
- Charger already in: slide the board's switch OFF, then ON.

## Settings (`[battery]`)

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | read the board |
| `bus`, `address` | 1, 0x2D | where the board is on I2C |
| `warn_percent` | 20.0 | say the battery is low at this many percent (5 to 60)... |
| `warn_cell_v` | 3.4 | ...or when the weakest cell is below this many volts (3.2 to 3.8) |
| `shutdown` | true | switch the Pi off before the battery is empty. With `false` he only warns, and the board cuts the power without asking him |
| `empty_cell_v` | 3.15 | empty = the weakest cell is below this many volts (3.0 to 3.5)... |
| `empty_for_s` | 60.0 | ...for this many seconds, with nothing charging it (20 to 300) |
| `say` | true | say the warnings out loud too |

## The first time: check these

1. `/battery` shows four cells between 3.0 and 4.2 V, and all within 0.1 V of each other.
2. Plug in the charger: it says "charging" within a few seconds. Unplug it: "running on the battery".
3. `/shutdown`, then `/shutdown confirm`, with the charger out. The Pi goes off, and its lights go out about half a minute later.
4. Plug in the charger. He starts by himself.
5. Once, stay near him while he runs all the way down. He should warn you, then say goodbye and switch off.

## If something is wrong

| What you see | What to do |
|---|---|
| "can't read the battery board" | is I2C on? Does `i2cdetect -y 1` show `2d`? The pins under the Pi may not touch well: take the board off and fit it again |
| "No module named 'smbus2'" | step 6 above |
| "something else answers at 0x2d" | another part uses that address, or it isn't the (E) version of the board |
| "one cell is weaker than the others" | charge him fully once. If it stays, replace all four |
| No power at all with new cells | plug in the charger or press BOOT, then slide the switch OFF and ON |
| He starts again by himself after switching off | the charger is in, but gives less than he uses: try a stronger one, and another cable |
