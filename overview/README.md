# OVERVIEW//GHOST

An EVE Online–style **overview** for **EVE Frontier**, shown as a small always-on-top window over the game.

EVE Frontier has no overview. This app reads what your ship can see through **Ghost Protocol**, CCP's official API for outside programs, which ships with the game. It does not read game memory, inject input or touch network traffic. Everything it does goes through Ghost Protocol, and only after you click **Allow** in the game.

## What it shows

- Everything your HUD labels around you, nearest first: distance, name (for player ships, the pilot's name; an empty ship shows its owner), type, group, how fast it's closing or opening, and its bearing.
- Tabs: **Places** (your saved spots), **General**, **Combat**, **PvP** (player ships only), **Sigs** (signatures, remembered ships and [remembered signatures](#remembered-signatures)), **Mining**, **Loot**, **Structures**, and **Collidable**. Collidable lists every hull within 20 km you could fly into, including ruins and set dressing the game never labels, with their size.
- **Find shade** takes you to the far side of the nearest big rock or structure within 150 km (Leaping there when it's more than 20 km away, preferring big asteroids over small or drifting things), on the side away from the sun, to cool off. With a collidable row selected it hides behind that one instead (also in the right-click menu). On arrival it compares the outside temperature before and after.
- Leap braking is measured on every Leap: while the ship speeds up, the app works out how far it will drift (heavier ships and full holds drift further) and lets go in time. Hops too short to measure go by how far this ship drifted before.
- Closes itself when the game closes, and never keeps Ghost Protocol running while no game is up (it runs from the game's folder, which can get in the way of the launcher).
- **Fire** keeps every weapon firing at your active target until it dies or you press **Cease fire**. With no active target it fires at the row you selected, no lock needed, and **Fire at this** in the right-click menu picks any row. It won't fire at anything of yours or your tribe's, assemblies included. A gun that can't point at the target from where it's mounted stays quiet until it can, and when none can, it tells you which way to turn. Crude Matter Extractors and the Material Analyzer aren't used as weapons. It holds fire while one of them is in the line of fire, in front of the target or behind it. The salvage lasers do the same. The game doesn't always say who owns another player's empty assembly: then it asks for a second press, and doesn't shoot past it until you've done that. This covers shots fired by the app, not the ones you fire by hand. Lasers and other hit-scan guns aim at the target's center, or a little ahead when it's crossing, and beams are held and follow it. Railgun slugs take time to arrive, so it watches how the target moves for a couple of seconds and aims ahead of it. It holds the slugs while something solid is in the way.
- **Point at** (right-click menu) draws an orange line in space from your ship to the object for 10 seconds, following it if it moves, so you can find it with the camera (no API turns the camera). It needs the game's "Let programs draw debug lines" setting under External Programs, and the `ui` permission (press Pair with game once).
- The first time the exe runs it puts a **GHOST SUITE** shortcut on your desktop. Delete it if you don't want it; it won't come back.
- Invisible scenery (unnamed set dressing, Dungeon Decor) is hidden from every tab.
- Player ships stay listed after a d-scan resolves them. When one drops back to a signature blob, its row stays, tagged **on sig**, on the matching blob, or **last seen** with its last known distance. It stays up to 10 minutes after it was last placed. Right-click a signature to d-scan it with a 5° cone.
- Ships that are targeting you are pinned to the top in orange, and ships attacking you blink red. Locked targets and your active target are marked.
- **Loadouts** (button on the Combat and All tabs, next to Reload guns): right click to save the guns you have on under a name, and to pick one. Left click switches between the picked loadout and the one before it: guns, spots, Handling Rooms, Racks and ammo. Only what differs moves. It starts at once, Stop ends it between two guns. A fit you never saved is kept as Last fit. Loadouts belong to the ship they were saved on.
- **Switch guns** (Hub, Settings): takes your mining lasers off and puts another weapon from your hold on, or back again: right where the old ones are, on one side (you pick which), top and bottom, left and right, or back to their old spots (once it has taken them off). Under Take off, pick which guns make way: any pair on the ship, or all of a kind; the rest stay as they are. It fits the Rack from your hold if none is fitted, links Rack, Handling Room, guns and Fire Control, switches them on and loads the ammo. The first press shows the plan, the second does it. Stop ends it between two guns.
- **Mined**, a list in the same place while you mine: each laser cycle where the game logs it (rifts), each new pile of ore your lasers cut loose from a rock, and the exact units as they come aboard. On the right the total per ore and units a minute. A pile shows its units only once it is aboard. The **Mined** and **Hits** buttons switch between the two lists, **Clear** empties both.
- **Damage out** and **Damage in**, two lists under the buttons: every hit you land and take, newest first, with the weapon or how hard it hit, and that enemy's running total on the right. Hits that smash or wreck you are marked red. The totals run from when you logged in, or from the last **Clear**. It reads the game's own combat log in `Documents\Frontier\logs\Gamelogs`, which names enemies but doesn't number them, so enemies with the same name share one total. **Hide** folds the lists away.
- Range buttons, a text filter, and columns you sort by clicking their headers.
- **Columns**: pick which ones show and in what order, with the button next to **Filter** or a right-click on a header. They are the ones EVE Online has, as far as Frontier has the facts: Icon, Distance, Name, Type, Tribe (EVE's Corporation), Size, Velocity, Radial Velocity, Transversal Velocity and Angular Velocity, plus Group and Bearing. Drag a header's right edge to resize a column, double-click it to fit the text. The app works out the speeds from where things were over the last few seconds, so they settle after about 4 seconds and stay blank for slow things far away.
- **Sites**: every site in this system your ship can cast to, such as Drifting Annex, Vestiges or Tallyport, with its distance, type, temperature and whether you have been there. **Cast to** shows the charge time and fuel first; press it again to go. **Everything** adds planets, moons, Lagrange points and gates. **Columns** works here too.

## What it can do

Select a row and the buttons that fit it show along the bottom. **More**, or a **right-click** on the row, opens a menu with every option for it:

| Action | What it does |
|---|---|
| Lock / Unlock / Make active | The same as the game's targeting |
| Approach | Flies all the way up to it, hull to hull, at normal speed. It uses the game's Approach. NPCs and other pilots can't be Approached, so the app steers there by hand instead |
| Orbit 5 / 10 / 20 / 50 km | Circles the object (Ghost Protocol has no orbit command, so the app steers the ship itself). Keeps circling if you hold Leap |
| Leap to, stop 2 / 10 / 30 km short | For anything 20 km or more away (Cycle 8 has no warp): lines up, holds Leap, lets go in time to brake, then flies the rest |
| Autopilot | Shows up when you have a route set on the star map. Flies it: casts to just outside each gate and jumps, until you arrive. The line at the top shows the next system and the jumps left, and the next gate is marked NEXT in the list. It stops by itself when fuel would drop under 15%, a cast has any chance of not arriving whole (near the sun it goes around instead), a gate asks something first, or you press Stop or take the controls. Every cast burns fuel. **Where no stargates lead all the way**, the first press works out the best way: gates where they help, and casts between systems for the rest. It shows how many casts that is and the Torches (or fuel) they take, and the second press goes. It uses whichever reaches farther, Torches laid from your hold or the fitted ones, and splits a gap that is too wide into several casts. If it needs more casts than it showed you (one extra is fine, for a landing just outside the system), it stops and asks again. It remembers the gates your star map has shown it, so it gets better at this as you travel |
| Cast to 10 to 100 km (right-click menu) | Lands you that far from anything in the system, place or signature. It shows the charge time and fuel first, then **Cast** goes. Under 400 km it Leaps there at once instead |
| Cast to gate | Select a stargate 1,000 km or more away (or right-click it). The first press shows the game's charge time and fuel, the second one casts. You land a few km from the gate, the way the autopilot does. It gets clear of a hull right next to you first, goes around the sun with an extra cast when the straight way isn't safe, and warns you when the cast has any chance of not arriving whole. **Stop** cancels it while it's still charging |
| Set torches (on the hub's **Settings** page) | Moves three Cast Torches (fitted ones first, then any in your hold) to the spots where a cast burns the least fuel with the whole ship inside the bubble. The first press works it out (about 12 seconds) and shows where they'd go and the fuel, but changes nothing. The button then lights up as **Move torches** (or **Fit torches** when none are on) for 2 minutes: press it to do it, one at a time, in about a minute. A fourth Torch goes to your hold, because it can spoil the aim. New spots work with every Torch set to **into the hull**, which is how a new Torch starts. A Torch you have flipped stays flipped when it moves; if the bubble comes out different, it tells you to check. **Now** plans for what your ship weighs now, which burns the least. **Full hold** plans for the room left in your hold filled with the heaviest ore (Noble), so you can still cast home after mining; every cast burns a bit more. Do it again after adding, removing or rolling a Section. It doesn't work while you're docked or casting. Finish any change you have open in the fitting view first. **Stop** ends it between two Torches |
| Dock (right-click menu) | Docks at a ship or structure with your **Docking Clamp**, or in your own Refuge. It never uses Section ports, so it can't connect Assemblies. Leaps first when it's 20 km or more away, flies to about 50 m in your own view, then lets the game's docking take over (that part always switches to the game's Docking Cam). **Stop** cancels it |
| Reload guns | **Click:** refills every online Charge Rack and gun with what it is set to. **Right-click:** a list of every lens and ammo type aboard that fits something on your ship, with how many you have and where they go. Your pick goes into every rack and gun that takes it: a rack set to something else is switched, and its old spares go back to cargo. Both top up propellant and Coolant in every online rack, also the racks that don't take your pick, starting with the one whose Coolant tank is lowest. Says what was missing |
| Fire salvage lasers (right-click menu) | On a wreck or its Salvageable Debris: holds your Cutting Lasers on the debris until it's cut up, then switches them off by itself, no lock needed. Your other guns stay quiet. Then Scoop picks up the pieces. Pick it again to stop |
| Scoop, within the km you type | Flies to every loose pile in that range, nearest first, and takes it: mined ore, salvage, cut debris pieces, loose modules, and your own deployed turrets (Field Sentry). Other people's turrets, cans, wrecks and debris that hasn't been cut yet are left alone. Stops when the hold is full, when you press **Stop**, or when you take the controls, and says which it was. Hover the button to read how the last run ended |
| Mine, with **One rock** or **Keep going** | Flies to the selected asteroid, cuts it with every Cutting Laser and takes the ore. **Keep going** moves on to the next rock of the same family, on the grid or [remembered](#remembered-rocks), within 300 km. See [Mining](#mining) |
| Scoop it (right-click menu) | Fetches just that one thing, up to 100 km away: a loose pile, a turret, or everything in a can or wreck |
| Your own controls | Fly the ship yourself at any time: whatever the app was flying (Leap, Orbit, Scoop, Mine, docking, casts, the autopilot) ends within about a second and it gives no more orders, not even to brake. Let go of a Leap and it stays off. A cast that has already left can't be called back, and **GTFO** goes on: press **Stop** for that |
| Stop | Stops everything at once: guns, salvage and mining lasers, and any Leap, Orbit, Scoop, docking or cast that can still be stopped. It acts the moment you press it, on a connection of its own, and never waits for another command. The ship still coasts until it has slowed down |

### GTFO

The red **GTFO** button at the bottom is an emergency cast to open space. It drops whatever the app was doing, then casts straight ahead, so there's no turn to wait for. It goes at least 100,000 km, and near a star far enough that you land somewhere cold, because a short hop there leaves you in the open sun. If the sun is straight ahead, it turns to a cold spot first, which takes longer. It goes 50,000 or 30,000 km if your ship can't manage more. The countdown shows next to it. After the charge the game forms the Aperture, which can take longer than the charge itself: expect 25 to 40 seconds in all on a large ship. Pressing the button again cancels, but only during the charge. If your Emitters are still settling from the last cast, it waits for them first. It needs a Cast Vector Controller and Emitters online, and does nothing while you're docked.

Tick **Auto on hostile** to have it go off by itself when a pilot or tribe on your hostile list shows up on grid. It reacts to someone arriving, not to hostiles already there when you start the app, and only for the character the overview is following. The app reads the grid every 2 seconds, and it can only react to pilots your ship has resolved. The setting is remembered.

### Saved places

The **Places** tab keeps spots in space. Type a name, add a note if you like, and press **Save here** to save where your ship is. Or right-click any object in the other tabs and pick **Save its spot to Places**. A place is a fixed point: it doesn't follow a ship or anything that drifts.

Places in your current system show their live distance, with **Go to** and **Point at**. **Go to** flies there when it's under 20 km, Leaps up to 400 km, and beyond that **casts** (the game's hop) to 2 km short of it, then flies the last bit. Before a cast, the button shows the charge time and fuel, and you press it again to go. **Stop** cancels a cast while it's still charging. If the ship can't cast, it Leaps when the place is within 2,000 km, or tells you why it can't go. Places in other systems have **Add to route**, which adds their system to the end of your route.

**Cast toward** is for places in other star systems, however far away. It casts as far as your ship can along the straight line to the place's system and lands in open space between the stars; press it again there for the next cast. Once the system is in range it casts into it, and adds it to your route because the game only casts into the last system of a route. The first press shows the distance, the Torches or fuel it takes and about how many casts are left, and the second one casts. It uses laid Torches (a Torch Ejector and Torches in the hold) or fitted ones, whichever reaches farther, and waits for the Capacitors to fill. It warns you when you don't have the Torches or fuel to get all the way, so you don't strand yourself, and when a cast into a system may not arrive whole. **Stop** cancels it while it's still charging. A place saved in open space can't be a target, because it isn't on the star map.

**Sharing one place:** press **Copy** and send the code to a tribemate. They paste it into the box in their own Places tab and press **Add**. A whole message with several codes works too. A code looks like this:

```
[place] Quiet rock | 30000001 Some System | 120000 -45000 900000 | good shade
```

**Sharing a tribe list:** pin codes in a Discord channel and type `/sync-places`. Everyone who has set the list's address and the **tribe key** under **Tribe list** gets those places, marked ◆, and the list is read again every 5 minutes. To set it up, see [discord-sync](../discord-sync/README.md#tribe-places).

Your places are kept in `places.json` in `%LOCALAPPDATA%\GhostSuite\GhostOverview`. The tribe key is kept there too, in `places-sync.json`, as plain text. The tribe's places are never written to disk.

### Remembered signatures

The app remembers every scan signature it sees, per solar system: its title, how many objects it holds, its bars, where it is and when it was last seen. When a signature turns into a real object, the entry says what it became, for example **C03VK = Deep Spar**. The name comes back with the signature when the scan wears off, so you don't have to scan it again.

They are in the **Sigs** tab, under the live signatures: the ones in your system with the distance from where you are now, then your other systems. **resolved now** means the object is on your overview at the moment; otherwise the tag says how long ago the signature was last seen. **Point at** draws a line toward the spot. **Forget** removes one entry, and **Clear system** or **Clear** removes a whole system's; both ask for a second press. Right-click an entry and pick **Save its spot to Places** to keep it as a place, named after what it turned out to be; that works for other systems too. To drop a wrong name from a live signature, right-click it and pick **Forget what it is**.

The game doesn't say which object a signature became, so the app works it out from what appears at its spot as it goes away. The wording says how sure it is:

- **= Deep Spar**: it appeared at that exact spot while the app was watching.
- **likely Deep Spar**: it appeared close by, or the signature now has another title than when it was identified.
- **one of: …**: more than one thing appeared there.
- **includes …**: a group, of which only some objects are known.

A group gets a new title when objects join or leave it. Entries aren't removed when a rock is mined out or a site goes away, so check how old they are. They're kept in `signatures.json` in `%LOCALAPPDATA%\GhostSuite\GhostOverview`, only on your PC, up to 3,000 of them.

### Remembered rocks

The app remembers every asteroid and rift the overview lists, per solar system: its name, where it is, when it was last seen, and what your Material Analyzer found in it. They are in the **Mining** tab under the rocks on your grid, under **Remembered**, with **Go to** and **Mine**. Right-click one for **Point at**, **Save** (to Places) and **Forget**. **Go to** ends 5 km from the rock. It casts when the rock is over 400 km away: the first press shows the charge time, the fuel and any danger from the sun, the second one casts. Closer rocks it Leaps or flies to. A scanned rock on your grid shows what it holds in the Type column.

A rock is taken off the list when you are within 15 km of its spot and it isn't there any more. One that someone else mined out stays listed until you go and look. Everything is kept in `rocks-seen.json` in `%LOCALAPPDATA%\GhostSuite\GhostOverview`, only on your PC, up to 8,000 rocks.

### Mining

**Mine** needs a Cutting Laser with a lens, fitted and online. It leaps to the rock when it's far, sits 250 to 500 m from the nearest part of it, where the rock hides you from most sides, closes in again as the rock gets eaten, keeps every laser on the same spot and moves them together when it's cut through, and lets the lasers cool and the capacitor recover when they need to. The harpoon takes 5 to 8 seconds a pile, so it falls behind the lasers. They cut on until what's aboard and what's floating around you cover the shopping list or fill the hold, or the rock is mined out. Then one big scoop picks up the ore within 8 km.

It reads the rock's shape from the game and aims where there is rock left. If the game gives no shape, it tries spots on the side facing you.

Near a star it works from shade. It casts straight into the shadow behind the rock, and moves behind something else if that's close and has a free line to the rock. When the ship gets hot it flies to the nearest shade, cools off and goes back for the rest, up to six times. It only casts out when there is no shade. At 30 health it uses a Homeostatic Inoculation from the hold, and without one it stays out of the heat. It also stays out while the game answers too slowly.

With a Material Analyzer fitted it scans the section the lasers are cutting, moves along when they move on, and looks around that section once it's fully read. The lasers aim by what it finds. When it mines for Craft, it leaves a rock once half of it, or the whole side it can see, is analyzed and less than 5% of that is what the list needs. A rock you picked yourself is always finished.

When an NPC comes within 50 km or locks you, it switches the lasers off, flies behind the nearest rock, out of the NPC's sight, and stays there. It moves around the rock when the NPC does, and goes back to mining when it's gone. If the NPC is still there after 10 minutes, it gives up and leaves the ship there. With nothing to hide behind within 5 km it casts out at once, before the first shot. When the ship is too hot to cast, it Leaps away first. NPCs that were near before you started are up to you: then it won't start, but it doesn't cast out either.

Otherwise it only casts out when something shoots you, your hull takes damage, or another player shows up on grid. Tribemates, friendly pilots and players who were there when you pressed Mine don't count, unless one of the last locks you. It then casts straight ahead without turning first, as far as it takes to land somewhere cold. If that way leads to the sun or into a rock, it turns to a cold spot instead. Expect about half a minute: the game itself takes most of that. Rocks within 3 km of each other count as one asteroid: **One rock** cuts all of them.

With **Keep going** or **Mine for Craft** it also travels: first to rocks it remembers anywhere in the system, then to sites it hasn't seen, but only where the sun is mild. It can't resolve signatures, so a new site counts as empty when no rock shows up by itself.

**Map its materials** (right-click a rock) sweeps your Material Analyzer over the rock and notes what each spot added. It starts on the side facing you, then flies round to the other sides to finish the scan, still scanning on the way, and picks up a half-done scan where it left off. The analyzer reads a patch about 100 m wide and 150 m deep at a time, so the map is that rough, and it takes a few seconds a spot. After that, the menu offers **Only cut** (it digs up to 150 m or more through whatever lies on top, and only that ore comes aboard: the rest stays floating) with the rock's materials, and Mine for Craft goes for the parts with the ore you need first. It still has to cut some of the other materials to get there. It works for materials under 1% too: it goes for the spots with the most of it, tells you how much other rock to expect, and stops when none has come up for a while. Mine for Craft only picks scanned rocks with at least 10% of what you need, so start on a trace by hand.

Every rock it works on goes into a log: what it gave, how long it took, which beams hit and why it ended. **What your rocks gave**, at the bottom of the Mining tab, adds that up per kind of rock, best first. It's kept in `mining-log.jsonl` next to the remembered rocks, only on your PC.

It stops by itself, lasers first, when the hold is full, when something attacks you, when another player shows up, when your hull takes damage, or when you take the controls. It won't leap to another rock with less than 20% fuel. It never cuts while something of yours or your tribe's is in the line of fire. Rifts are remembered, but not mined.

### Rock scans

Scan an asteroid with your Material Analyzer, then press **Send rock scan** in the **Mining** tab (or right-click the rock). It takes the selected rock, or the nearest one you've analyzed, and shows the line it's about to send. **Send it** sends it to The Saints' Map. You need to be connected with your key: press **Saints** at the top.

It says what the rock is made of, the materials' variants with their main contents, how much of it you analyzed, its size and the system, never where in the system. Pieces of a Shocked rock you've analyzed go together. While you're connected, scans of 5% or more also go by themselves a few minutes after you stop; the button is for sending one right away, or one under 5%.

### Known hostiles

Keep a list of pilots you want warned about. When one of them comes on grid, a red **HOSTILE ON GRID** bar blinks across the top with their name and distance, an alarm sounds (turn it off with **Sound on/off**), and their row is pinned near the top in red. The alarm goes off once per pilot: someone who leaves and comes back doesn't set it off again. It starts over when you come back to a grid yourself: after docking, changing system or moving more than 1,000 km. **Ack** stops the blinking until someone new shows up. The **Hostiles** tab lists only them.

**Alarm sounds:** one sound when a hostile comes on grid, another when 2 or more are on grid at once. Both come built in. To use your own, open **Hostile list**, press **Choose…** next to Arrival or 2+ on grid and pick an .mp3, .m4a, .wav or .ogg (up to 5 MB). **Default** goes back to the built-in one, **Test** plays it, and the alarm volume sets how loud (25-100%). Your files are kept in `%LOCALAPPDATA%\GhostSuite\GhostOverview` as `alarm-arrival.*` / `alarm-swarm.*`.

Right-click a pilot and choose **Mark hostile** (or **Remove from hostiles**), or press **Hostile list** to edit the list. It has two boxes: **Pilots** (one name per line) and **Tribes** (a tribe name or ticker per line; every member counts). Case is ignored. In the overview a flagged pilot carries a **KOS pilot** or **KOS tribe** tag, and the alarm bar says which tribe set it off. The list is a plain text file, `hostiles.txt` in `%LOCALAPPDATA%\GhostSuite\GhostOverview`, so a tribe can share one list by pasting it in. It matches on the pilot's name. To flag a whole tribe, add a line **tribe: Name** or **tribe: TICKER**, or right-click one of its pilots and choose **Mark whole tribe hostile**.

**Shared list:** a tribe can keep one list for everyone. Paste its web address into **Shared list URL** in the Hostiles editor and press **Use**. It's a plain text file, one name per line, with tribes as **tribe: Name** lines. Any public text file works, like a GitHub file or a gist. The overview reads it every 5 minutes and adds it to your own list, and the status next to the box says how many names it has and when it was last read. If a read fails, it keeps the last good copy. Shared names carry a slanted **KOS** tag and can't be removed from the right-click menu: change them at the source. Empty the box and press **Use** to stop. To feed the file from a pinned message in your Discord, with a `/sync-enemies` command and no always-on bot, see [discord-sync](../discord-sync/README.md).

### Tribes

The game hides another player's tribe, but Cycle 8 keeps every pilot on the public Sui chain, and CCP's public World API names the tribes. So each pilot's row shows their tribe ticker, like **[ABCD] Some Pilot** (hover for the full name), and your own tribe's pilots are shown in green. If a pilot shows **[…]** their tribe is still being looked up, **[?]** means the chain has no record of them yet, and **[!]** means the look-up failed and will be tried again in 5 minutes (hover for details). When you save the list, every tribe line is checked against CCP's tribe list: one that matches no tribe name or ticker is pointed out, with close matches you can click to swap in. Each pilot is looked up once and remembered for 6 hours (`tribes.json` next to the hostile list). The look-up reads only public data and never touches the game.

The window never catches your mouse while you look around in the game. It only takes the mouse once the cursor has rested on it for a quarter of a second, so sweeping across it, fast or slow, goes straight to the game, and so does a drag that starts in the game. The **Pass-thru** button (or **Ctrl+Alt+O**) makes the window ignore the mouse completely. To turn that off, rest the cursor on the **THROUGH** badge in the title bar, or press the keys again.

The title bar sets how see-through the window is (click the % button to step through 100 / 90 / 75 / 60%). Drag the title bar to move the window and any edge or corner to resize it. It remembers where you left it.

## Getting it

The overview is part of **GHOST SUITE**: see the [main page](../README.md) for the download, pairing and permissions.

The app reads the game every 2 seconds and checks collision hulls less often, scanning a smaller area in heavy sites where that scan is slow, so it stays light on the client. It closes when the game closes.

## Several game clients

If you run more than one game client, a button for each logged-in character appears in the title bar. With **Follow window** on (it is by default), the overview shows whichever game window is in front: click into another client and it switches, on any display. Clicking anything that isn't a game window changes nothing. You can also click a character's button; that holds until you click into a game window again. With **Follow window** off, it stays on the character you pick, remembers your pick, follows that character after a relog, and switches to another client if it logs off. Leap, Find shade, Orbit, Scoop, GTFO, Fire and Point at keep running on the character they started on when you switch: each runs on its own connection to that client. A character with something still running gets an amber **●** on its button (hover it to see what it's doing), and Fire on a character you aren't viewing keeps shooting at that character's own active target. **Auto on hostile** only watches the character being shown. Pair each character once: select it, press **Pair with game**, and click **Allow** in that character's game window.

## Notes

- Orbit at Leap speed is experimental. Small orbits may swing wider than the distance you picked.
- Settings, a travel log and a log of your Railgun shots (`shots.jsonl`) live in `%LOCALAPPDATA%\GhostSuite\GhostOverview`. They stay on your PC.
- A fan project. It is not made by or affiliated with CCP Games. EVE Frontier and Ghost Protocol belong to CCP.

## Credits

- Arrival alarm: notification sound from [Pixabay](https://pixabay.com/) (Pixabay Content License).
- 2+ alarm: made by Straelyn.
