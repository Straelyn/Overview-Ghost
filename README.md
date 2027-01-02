<p align="center"><img src="icon.png" width="128" alt=""></p>

# GHOST SUITE

[OVERVIEW//GHOST](overview/README.md) and [CRAFT//GHOST](https://github.com/Straelyn/Craft-Ghost) for **EVE Frontier** in one app: one download, one pairing, one update.

It works through **Ghost Protocol**, CCP's official API for outside programs, which ships with the game. It does not read game memory, inject input or touch network traffic. Everything it does in the game goes through Ghost Protocol, and only after you click **Allow** in the game.

## What's in it

- **The overview:** a small always-on-top window over the game that lists what is around you, with targeting, Leap, casts, Scoop, saved places, a hostile alarm and more. The full list is in the [OVERVIEW//GHOST guide](overview/README.md).
- **The hub:** press **Craft** in the overview's title bar. It opens in its own window, with these pages:
  - **Home:** your jobs, build queue, cargo, fuel and what's left to mine at a glance.
  - **Build:** plans everything you queue, runs it on your ship's facilities and tells you which ore to mine. The full list is in the [CRAFT//GHOST guide](https://github.com/Straelyn/Craft-Ghost#readme).
  - **Cargo:** every container on your ship and what's in it. Drag stacks between them, split, merge or jettison them, and take things from storage, cans and wrecks within reach. Matching stacks show as one row that opens. Smart Storage Units are look only.
  - **Industry:** every facility, with its own buttons to start, pause, stop and collect jobs. Set one to **Leave alone** and builds never touch it.
  - **Shipyard (with a picture of your ship that shows where the next Section goes):** paste a ship's link from the Saints Forge Fitting Tool and it builds that ship joined to yours, Sections first and then the modules. A ship too big for that is built in pieces. Once everything you haven't ignored is fitted, it detaches the piece by itself, and when all pieces are done it boards the first one and docks and merges the others. To do that part yourself, pick **I do it** under **Shipyard > Settings**. It also shows how long each part takes, what is missing and what is still to mine. Experimental: detaching, boarding and joining by itself has not been tried in the real game yet, so stay and watch it.
  - **Records** and **Settings:** what your rocks gave, Set torches, distances, the hostile list and alarm, and the Saints link.

## What the two do together

- **Rocks you need are marked.** Press **Plan** in Craft, and the overview marks the rocks that hold ore from your shopping list, with how much you still need. A green row is mostly that ore. A tag without the green is an alternative, or a rock with only a small part of it. What you mine comes off the number. It goes by the kind of rock, not by a scan, and rifts aren't marked.
- **Mine for Craft.** The overview remembers the rocks you've seen, and Craft's shopping list shows the ones that hold what you're short on, nearest first, in other systems too. **Mine** next to **Build queue** (or **Mine for Craft** in the overview's Mining tab) mines the matching rocks around you one after the other until the list is covered or the hold is full. How it mines and when it stops is in the [guide](overview/README.md#mining). Mining is new and experimental: it has had little time in the real game: stay at the controls while it runs.
- **One pairing.** Press **Pair with game** once per character and both parts work.
- **Less load on the game.** While Craft is idle, it uses the overview's connection instead of opening its own.
- **Saved queues:** in Craft, **Saved** keeps a queue under a name, so you can load it again or add it to the one you have.
- **Saints (optional, for members of The Saints):** sends the systems you find, what's in them, the rocks you scan with the Material Analyzer and what you mine, with Mine or by hand, to the tribe's Map at thesaintsforge.com. It also sends your ship, hold, bases, place and route, which only you can see there. Nothing is read or sent until you paste a key from the site, and you can switch it off at any time. It waits while your ship is busy.
- **Closing Craft only hides it,** so a build keeps going. The Craft button shows a ● while it's busy; hover it to see what it's doing. Closing the overview closes everything, and asks for a second press if Craft is busy.

## Getting started

1. In the game, open **Settings > GHOST PROTOCOL** and tick **Allow external programs**.
2. Run the game **Windowed** or **Borderless**. Exclusive fullscreen draws over every other window.
3. Close OVERVIEW//GHOST and CRAFT//GHOST if you have them open. Ghost Suite won't start beside them, so two copies never control the same ship.
4. Download **GhostSuite.exe** from [Releases](../../releases) and run it. If your browser or antivirus blocks the exe, take **GhostSuite.zip** instead: extract the whole folder, keep its files together, and run `GhostSuite.exe` inside.
5. Press **Pair with game** and click **Allow** in the game.

Windows may warn that the exe is from an unknown publisher, because it isn't code-signed. If you'd rather not run it, use the Python source below.

**Coming from the separate overview?** It updates itself into Ghost Suite, under the file name it already has. Press **Pair with game** once afterwards.

**Coming from the separate apps?** The first time it starts, it copies your settings from them: hostile list, saved places, queue and window spots. The separate apps and their settings are left as they are. It's a new program to the game, so you do need to pair it once.

It pairs as `ghost-suite` and asks for these permissions:

| Permission | Used for |
|---|---|
| observe | Reading the grid, your ship, your targets and your cargo |
| nav | Approach, Orbit, Leap flights, casts, flying to piles, adding a system to your route |
| combat | Lock, Unlock, Make active, Fire |
| ship | The Leap module, d-scans, Reload guns, Refuel all, a Homeostatic Inoculation while mining |
| ui | Point at: drawing the line in space |
| cargo | Taking loose piles into your hold, and jettisoning leftover minerals when a finished job won't fit |
| industry | Running jobs on your printers, processors and assemblers, and mining |

## Updates

The app updates itself from this repo's newest release. When it starts, it downloads the new version, checks it against the SHA-256 checksum GitHub publishes, swaps it in and restarts. While it runs, it checks every 3 hours and shows an **Update** button instead of restarting on you. It won't update in the middle of a Craft task. The zip version updates the same way. (`GhostOverview.exe` in a release is the same app, there for copies of the old overview to update from.)

To turn this off, start it with `--no-update`, or put an empty file `no-auto-update.txt` in `%LOCALAPPDATA%\GhostSuite`. All its settings are in that folder too.

## Running from source

Needs Windows and Python 3:

```powershell
py -m pip install pywebview
py app.py
```

`py build.py` builds the exe and the zip (it needs `pyinstaller`). The `overview` and `craft` folders are copies of the two apps; `loader.py` runs them side by side and `suite.py` joins them.

## Notes

- A fan project. It is not made by or affiliated with CCP Games. EVE Frontier and Ghost Protocol belong to CCP.
- Arrival alarm: notification sound from [Pixabay](https://pixabay.com/) (Pixabay Content License). 2+ alarm: made by Straelyn.
- MIT license.
