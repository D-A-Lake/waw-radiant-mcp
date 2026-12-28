# waw-radiant-mcp

An MCP server that lets Claude make zombies maps for Call of Duty: World at War on PC. It writes ordinary
`.map` files, checks them, draws a plan of them, compiles them with the official mod tools, installs them as a
mod, and can start the game and read back what went wrong.

It is not a plug-in for Radiant. It works on the same files, so a map can be opened in Radiant at any time:
save it there, then go on here.

## What it needs

- Windows, and the game from Steam
- The official World at War mod tools, versions 1.0 to 1.4 (step 2)
- Python 3.10 or newer, with "Add python.exe to PATH" ticked when installing it. No packages.
- About 10 GB of free space while installing the tools, about 4 GB afterwards
- Claude Code, or another program that can use MCP servers

Nothing from the game or the tools is part of this project. The split-screen mod is not needed, and may be installed.

## Setting it up

**1. Start the game once** from Steam, make a profile when it asks for one, and close it. No online account is needed.

**2. Install the mod tools.** This project does not include them or link to them. You need these two official packages:

| Package | Size | MD5 |
| --- | --- | --- |
| Mod tools 1.4, `CodWaW_ModTools_v1.4.zip`: holds 1.0, 1.1, 1.2, 1.2.1 and 1.4 | 2.96 GB | `11171a0fb6bcf40ef1b9b4b12540c781` |
| Mod tools 1.3, `CoD_WW_MODTOOLS_1.3.zip`: missing from the other one | 48 MB | `7da884821f2380d3b9585b3e26d4c386` |

The programs in them are not signed, so compare the MD5 before unpacking: `Get-FileHash -Algorithm MD5 <file>` in PowerShell.

Unpack both somewhere else. Then copy **what is inside** each of these folders into the game's folder (in Steam:
right-click the game > Manage > Browse local files), one after the other, and answer "replace" when Windows asks:

1. `CoD_WW_MODTOOLS`
2. `CoDWaW - Mod Tools Package 1.1`
3. `CoD_WW_MODTOOLS_1.2`
4. `CoD_WW_MODTOOLS_1.2.1`
5. `CoD_WW_MODTOOLS_1.3`
6. `CoD_WW_MODTOOLS_1.4`

The order matters: later ones replace files of earlier ones. None of them replaces a file of the game itself.

The tools' own notes also say to press "Converter" in `bin\Launcher.exe` once. Maps made here come out the same without
it. Do it (about 4 minutes) if you want to use Radiant and the other tools for more than that.

**3. Get this project** (`git clone`, or Code > Download ZIP on GitHub) and add it to Claude Code. Use the real path of `run.py`:

```
claude mcp add --scope user waw-map -- python "C:\path\to\waw-radiant-mcp\run.py"
```

If the game is not in Steam's usual place, say where it is:

```
claude mcp add --scope user waw-map -e "WAW_GAME=D:\SteamLibrary\steamapps\common\Call of Duty World at War" -- python "C:\path\to\waw-radiant-mcp\run.py"
```

Any other MCP client: command `python`, argument the path of `run.py`.

**4. Start Claude Code anew and ask: *Is the World at War map tool ready?*** It lists what is still missing. The first time
that is one step it does itself: copying the scripts and sounds the tools lack out of your own copy of the game.

**5. Ask for a map**, for example: *make a small World at War zombies map with two rooms, a door for 750 between
them, the mystery box in the second room and Juggernog behind a power switch. Then open it so I can play.*

Claude asks before it opens the game or the tools' game window. Finished maps are in the mods folder below.

| Variable | Meaning | If not set |
| --- | --- | --- |
| `WAW_GAME` | the game's folder | Steam's usual place |
| `WAW_MODS` | where mods are installed | `%LOCALAPPDATA%\Activision\CoDWaW\mods` |
| `WAW_MAP_WORK` | notes, earlier versions, logs, finished files | `work` in this folder |

## Tools

- **Look:** `status`, `find_assets`, `map_overview`, `list_entities`, `render_map`, `check_map`
- **Build the place:** `new_map`, `add_room`, `add_doorway`, `add_window`, `add_box`, `cut_box`
- **Fill it:** `set_start`, `add_mystery_box`, `add_perk`, `add_wall_weapon`, `add_power_switch`, `light_room`,
  `add_path_nodes`
- **Anything else:** `add_entity`, `set_entity`, `delete_entities`, `set_options`, `undo`
- **Finish:** `copy_game_files` (once), `build_map`, `play_map`

## What it takes care of

- It changes only maps it made itself. A name that is in use anywhere in the game folder or the mods is refused.
- Every change keeps the version before; `undo` goes back up to 60 steps.
- A script or zone file changed by hand is not written over. The build says which ones it left alone.
- Connecting paths, reflections and playing open a game window. A map needs the first two before it is finished. The tools' descriptions tell Claude to ask
  first, and `play_map` refuses without `person_agreed`. That is a reminder to Claude, not a lock.
- `play_map` puts the player's settings back afterwards, also after a run that was cut off, and closes only the game
  it started. With `views` it visits places in the map, can buy doors there, and takes a picture of each.
- The compilers report success even for broken maps, so their output is read instead.

## Guns on walls

`add_wall_weapon` sells any gun from a wall, with your price, ammo price and name in the prompt. 21 guns have a chalk
outline in the game. For every other gun one is drawn automatically from its model: the tool traces the gun from the
side, runs a rounded line around it and gives it a chalk grain. The picture is made on your computer and stored as
`raw/images/wmm_<model>_chalk_c.iwi`.

This also works for guns of your own: put the weapon file into `raw/weapons/sp` and its converted models into `raw`,
then ask for it by its file name. Making the model itself is a job for Maya or Blender and the tools' Asset Manager. The
barrel must point along the model's x axis, as in the game's guns. If a model cannot be read, the gun itself hangs on
the wall instead.

## Limits

- Rooms are boxes. Slopes, curves and terrain have to be made in Radiant.
- One mystery box, which does not move. No dogs, traps, teleporters or zones.
- Doors slide down into the floor.
- About 100 sounds stay silent: spoken lines and announcer calls that are in none of the game's zombies files.

## Missing sounds and scripts

The mod tools come without many sounds (boards, footsteps, machines) and without some scripts of the later zombies
maps. `copy_game_files` takes them from the packed files of your own copy of the game and puts them into `raw`, once
for all maps. It never replaces a file, keeps a list of what it added, and takes exactly that away again with
`remove`. They are the game's own files: for maps made on your computer, not for passing on.

## Tried and not tried

Tried in the game with a map of two rooms: power switch, door to buy, wall weapon, Juggernog, mystery box and
Pack-a-Punch all sell what they should without script errors; zombies come through the first room's window and reach
the player, and come to the windows behind a bought door; paths and reflections are built. Every `.map` file of the mod tools under 3 MB (383) is read and written
back with the same content.

Also tried: wall guns at a price of one's own, with a drawn outline, the game's outline or the gun itself on the wall,
and a gun the game does not know (a copy of an official weapon file under a new name, not a new model).

Not tried yet: buying ammo from those walls, the other three perks, power-ups, more than one player, later rounds, `full_light`, and listening to the sounds.

Tried with Claude Code: asked in plain words for three rooms with two doors, Claude made the map with these tools alone,
tested it in the game, moved a machine that stood in front of a window and tested again. That took 7 minutes. Placing
something in front of a window or doorway is refused since then, and so are lamps as blinding as the ones it chose.

The setup above was tried with a fresh copy of the game and the tools, as far as building a map; the game itself was not
started from that copy.

## Tests

```
python -m unittest discover tests
```

They need neither the game nor the tools.

## Licence

MIT, see [LICENSE](LICENSE). It covers this project's own code only, not the game, its files or the mod tools. This project
is not made, supported or approved by Activision or Treyarch.
