# SysSentinel

*Monitor. Protect. Recover.*

SysSentinel is a desktop application for Windows and Mac that helps identify which programs are using the most CPU, memory,
disk and network. It covers normal applications, Linux systems in WSL, Docker containers and virtual machines, all in one
dashboard.

![Overview screen](docs/overview.png)

## Features

- Live view of CPU, memory, disk and network usage
- Identifies heavy, stuck or leftover processes
- Stop, restart or slow down a process or container, with confirmation first
- Start, save or shut down virtual machines: VMware, VirtualBox, Hyper-V and, on a Mac, Parallels
- Disk space map: see which folders and files fill a drive, including Linux and Docker
- System details such as temperatures, processor speed, every graphics card, drives and network status
- Usage history and alerts, with optional voice announcements
- Optional desktop panel with the main readings, a floating panel on a Mac
- Two display styles: Glass and Robot

| System | Robot style |
| --- | --- |
| ![System screen](docs/system.png) | ![Robot style](docs/robot.png) |

| Disk space | Virtual machines |
| --- | --- |
| ![Disk space screen](docs/disk-space.png) | ![Virtual machines screen](docs/virtual-machines.png) |

The screenshots show the hardware of the maker's own desktop. The programs, containers, virtual machines and addresses in them are sample data.

## Download

Get the program from the [latest release](https://github.com/pvseshu/SysSentinel/releases/latest):

| For | File |
| --- | --- |
| Windows 10 or 11, 64-bit | `SysSentinel-<version>-Windows.exe` |
| Mac with an Apple chip (M1 or newer), macOS 13 or newer | `SysSentinel-<version>-Mac-AppleSilicon.dmg` |

The program needs no Python and no installation of anything else. On Windows it is one file: put it anywhere and open it. On
a Mac, open the `.dmg` and drag SysSentinel to Applications. The first time, follow
[Open it the first time](#open-it-the-first-time) below.

## Getting started

You need Windows 10 or 11, or macOS 13 or newer. WSL, Docker and virtual machines are optional: a screen only appears
when this computer has something for it.

### Run from source

With Python 3.10 or newer:

```
git clone https://github.com/pvseshu/SysSentinel.git
cd SysSentinel
run.bat             on Windows
bash run.sh         on a Mac
```

The first run creates a virtual environment and installs PySide6 and psutil.

### Build the program

| On | Command | Result |
| --- | --- | --- |
| Windows | `powershell -ExecutionPolicy Bypass -File build.ps1` | `dist\SysSentinel.exe` |
| Mac | `bash build_mac.sh` | `dist/SysSentinel-arm64.dmg` (Apple chip) |

Each system can only build its own program. The workflow in `.github/workflows/build.yml` builds both on GitHub, when
started by hand or for a version tag.

### Open it the first time

The programs are not signed with a paid certificate, so both systems warn once about an unknown developer:

- **Windows:** in the blue window, choose *More info*, then *Run anyway*.
- **Mac:** open the `.dmg` and drag SysSentinel to Applications. Open it and close the warning. Then go to *System Settings >
  Privacy & Security* and choose *Open Anyway*. If macOS says the app "is damaged and can't be opened", that is the same
  warning in another form. Run this once in Terminal, then open it again:
  `xattr -dr com.apple.quarantine /Applications/SysSentinel.app`

At its first start the program asks whether it should start automatically when you sign in. It then runs in the background,
and you open it from its icon next to the clock. Windows may place that icon behind the **^** arrow; drag it out to keep it in
view. An amber or red light on the icon means that processor, memory or disk is close to its limit. To exit, right-click the
icon and choose *Quit*. You can change all of this in Settings.

Settings, history and logs are in `%LOCALAPPDATA%\SysSentinel`, or `~/Library/Application Support/SysSentinel` on a Mac. When
run from source, they are in the project folder.

Only one copy runs at a time: opening it again shows the one that is open.

## The screens

The four tiles at the top (processor, memory, disk, network) are always visible.

| Screen | What it shows |
| --- | --- |
| **Overview** | All RAM as a glass tube, with the WSL part opened into a second tube: NiFi, ClickHouse and the rest by name. Without WSL and Docker the second tube shows the largest apps. Below it: the items with the highest usage, every processor thread, and what needs attention. Click anything to go to it. |
| **Windows** or **Mac** | One row per app; click the arrow to see its processes. Python and Node processes are named by script and project. |
| **Ubuntu** | Processes inside WSL, with NiFi and NiFi Registry recognized by name. It carries the name of your Linux system, or *Linux* if you have several. Windows only. |
| **Docker** | Containers with status, CPU, memory, network and disk. Stopped ones are behind a button. |
| **Virtual** | Virtual machines with status, CPU, memory and what they were given. Shut them down, save them or start them. |
| **System** | Processor with its speed and the load of every thread, all graphics cards, memory, temperatures, drives (also USB and cloud drives), network speed, ping and addresses. |
| **Disk space** | What fills a drive: folders and files as blocks, the largest files, and the space used by Linux, Docker and virtual machines. |
| **History** | CPU, memory and the top five items, for the last hour. Turn on *Keep 7 days of history on this computer* in Settings for longer. |

### Select a program to see its details

![A selected program with its details on the right](docs/details.png)

Click a row, and the right side shows everything about it: processor and memory over the last minutes, how long it has been
running, and why it was flagged. The buttons below stop it or slow it down, and always ask first. It works the same way for
Linux processes, containers and virtual machines. Right-click a row for more, and double-click an app to see its processes.

### See what fills a drive

![Disk space screen](docs/disk-space.png)

Choose a drive on the **Disk space** screen and press *Scan*. One million files take about 15 seconds on a fast SSD, and
longer on a hard disk. You can use the other screens meanwhile.

- The larger a block, the more space it takes. Click a folder to look inside, and use the path above the map to go back.
- Blue is for programs and files, gray for the system, orange for Linux, aqua for Docker and magenta for virtual machines. A
  folder has the color of what takes most of its space.
- *Largest files* lists the 100 largest files of the drive.
- *Systems on this drive* shows the disk files of Linux, Docker and virtual machines, and how much is in use inside the ones
  that are running.
- *Show in File Explorer* (*Show in Finder* on a Mac) opens the place of the selected item.

A scan only reads names and sizes. SysSentinel never changes, moves or deletes a file. Space that your account is not allowed
to see appears as *Other space in use*. Files that are only in the cloud count as zero. On a Mac, macOS may ask for permission
to read folders such as Documents during the first scan. You can refuse. Calendars, reminders and contacts are never looked
into, and opened `.dmg` files are not listed as drives.

### Settings and About

![Settings and About screens](docs/settings.png)

Both are at the bottom of the side bar. *Settings* has the automatic start, the desktop panel (*Show on desktop*, or *Show the
floating panel* on a Mac), alerts and limits. *About* has the version, the links and a report for problems.

### Good to know

In **Needs attention** on the Overview, click a line for its details, or press its **Stop** button.

Two kinds of color:

- **Where something runs:** blue is Windows or the Mac, orange is WSL, aqua is Docker, magenta is a virtual machine.
- **How full, busy or hot it is:** cyan, then amber from 75%, then red from 90%. Change both limits in Settings. The faint
  amber and red stretches on each gauge show where they start. Temperatures have their own limits: processor 85 and 95 °C,
  graphics card 80 and 90, SSD 70 and 80, hard disk 55 and 65. Ping turns amber at 60 ms and red at 150 ms.
- **Memory on a Mac** is different: macOS fills the memory on purpose, so 80% is normal there. The color and the alert follow
  what macOS itself reports about its memory, not only the percentage.

The number of a single app, process or container turns amber at three quarters of its alert limit and red above it.

Keys: `Ctrl+1` to `Ctrl+8` switch screens (`Cmd` on a Mac), `Ctrl+F` searches, `Ctrl+P` freezes the tables, `F5` refreshes,
`Delete` stops the selected row (after asking).

## Glass or robot

*Robot style* in the side bar turns the rounded glass into robot armor: plates with rivets and lights, gauges like a
camera eye, bars made of energy cells. *Glass style* turns it back. Only shapes change: every screen, button and number is
the same, and the choice is remembered.

The robot style adds a face to the side bar. It is a real gauge: blue eyes mean all is well, narrow amber eyes mean that
processor, memory or disk passed the first limit, and angry red ones the second. The line below it says which one. The
three lights on its forehead are processor, memory and disk, and its mouth shows the last processor readings.

## The voice

When an alert comes, the app also says it: what happens, how much, and what it means. For example: "Attention. Memory is
almost full. 93 percent is in use. The largest user is click house server in Docker, with 12 gigabytes."

- In the robot style its mouth moves while it talks. Click the face to hear how the computer is doing; click again to stop.
- If an alert goes on, a short reminder follows every 15 minutes, and the full explanation once an hour. Several alerts at
  once become one announcement.
- It waits while a game, full-screen video or presentation runs, and while the screen is locked. Afterwards it speaks if the
  trouble is still there. A call in a normal window is not noticed, so switch the voice off for that.
- Nothing pops up on the screen. *Also show desktop notifications* in Settings adds a notification;
  a click on it opens the details.
- Turn it off with *Read alerts aloud* in Settings, or *Voice* in the menu of the tray icon. *Play sample* in Settings plays a
  sample.

It is the voice built into Windows or macOS. It works offline and sends nothing anywhere. To change it, choose another one in
the speech settings of the system. On a Mac only the locked screen is noticed, not a full-screen video.

## The desktop panel

<img src="docs/desktop-panel.png" alt="Desktop panel" width="300">

A small panel in the top right corner of the desktop, with the main readings always in view. It is off by default. Turn it on
with *Show on desktop*, either in Settings or on the System screen. Drag it anywhere. Right-click it to keep it above other
windows, to close it, or to quit the app. While the panel is on, closing the main window leaves the app running.

On a Mac it is called the **floating panel** (*Floating panel* on the System screen and in Settings). It floats above your
windows on every Space, next to full-screen apps too, and stays out of Command-Tab. Its heading is the name of the Mac as
set in System Settings, such as "Seshu's MacBook Air", with the kind of Mac below it when the name does not already say it.
Temperatures that macOS does not report are left out instead of showing empty readings. It comes in two
sizes: right-click it and choose *Small* for processor, memory, graphics, the startup disk and the network only. The same
choice is in Settings.

## Flags

- **Constantly busy:** a program has kept at least one processor core busy for 10 minutes without a break. One core is only
  about 3% of a 32-thread computer, so this is easy to miss in the CPU column. It can also be real work, such as a
  video export. The voice says it once for each such program, if alerts are on.
- **Port conflict:** two programs listen on the same port. Docker's own port forwarding does not count.
- **Possibly left over:** a Python, Node or Java program older than 2 days that has been almost idle the whole time, a
  `python -` waiting for input for over an hour, or a shell whose parent is gone.
- **Growing memory use:** memory rose steadily by more than 150 MB and 25% within 10 minutes.

## Safety

- Windows core processes, `vmmem*`, Linux core processes and the app itself can never be stopped. The rule is in
  `monitor/actions.py`, below the user interface, so no button can get around it.
- A virtual machine is asked to shut down properly. Switching it off at once is a separate menu entry with its own warning.
- Every action asks first and names the target. Cancel is always the default. NiFi, ClickHouse and the databases show
  an extra warning with a box to tick. Explorer asks twice.
- Just before acting, the app checks that the process is still the one you saw, because PIDs are reused.
- Every action is written to `logs\actions_<yyyymmdd>.log`.
- Without administrator rights everything is visible, and what cannot be controlled says why. *Run as administrator*
  in the side bar restarts the app with those rights.

## What the numbers mean

- **CPU** is always a share of the whole machine, as in Task Manager. `docker stats` counts one core as 100%, so its
  numbers are larger.
- **Memory** of Windows programs is the private working set, as in Task Manager. On a Mac it is the same number as in
  Activity Monitor for your own programs; for those of the system it is the resident size. This size includes what macOS has
  compressed or moved to the disk, so all programs together can be larger than the memory. The tube on the Overview shows what
  really is in memory: apps, compressed memory, macOS and what is available.
- **Ubuntu** (or any other Linux in WSL) is the sum of its processes. `free` inside it is not used: it describes the whole WSL virtual machine,
  Docker included.
- **Processor temperature** comes from HWiNFO, because Windows does not give it to normal programs. HWiNFO has to be
  running, with the value ticked under *Sensor settings > HWiNFO Gadget*. Drive temperatures come from Windows. On a Mac with
  an Apple chip the temperatures come from its own sensors; an Intel Mac does not share them.
- **Processor speed** is the current speed, as in Task Manager. A Mac does not report it.
- **Graphics cards** of every brand are read from Windows itself. A card without memory of its own shows the shared memory. A
  computer without a graphics card shows more about the processor instead.
- **Drives** include USB drives while they are plugged in. Cloud drives such as Google Drive are shown by name. They are left
  out of the Disk space screen, because their files are not on this computer.
- **Ping** goes to 1.1.1.1. **Public address** is asked from a name server (OpenDNS, or Cloudflare if that fails) every
  15 minutes. One tick in Settings turns both off.
- The System readings are only taken while the System screen or the desktop panel is showing.
- **Read and Write** of Windows programs include network and pipes, because Windows counts them together.
- While a WSL system runs, reading it every 5 seconds also keeps it awake. A stopped one is never started by the app.
- **Hyper-V** only answers administrators and members of *Hyper-V Administrators*. The Virtual screen says so if needed.

## What goes online

SysSentinel sends nothing about you, your files or your programs. It goes online for three things only, and each can be
turned off in Settings:

- **Ping** to 1.1.1.1, to measure the connection.
- **Public address**, asked from a name server (OpenDNS, or Cloudflare if that fails) every 15 minutes.
- **An anonymous count of users**, once a day, so the maker knows how many people use the program. It goes to
  [GoatCounter](https://www.goatcounter.com) and holds only `/windows/1.0.1` or `/mac/1.0.1`: the system and the version.
  No name, no ID and nothing that follows a computer from day to day. It starts only after the first-start window, which
  mentions it, and never when the program runs from source. Turn it off with *Count this computer in the anonymous user
  count*.

The first two share one tick: *Measure the ping and look up the public address*.

## Problems and ideas

Open *About* at the bottom of the side bar and press *Copy report*. Then paste it into a new
[issue](https://github.com/pvseshu/SysSentinel/issues) and describe what happened. The report holds no names of programs,
people, computers or networks, and nothing is sent by itself.

## License

Made by Venkata Sesharao Puvvada (Seshu). Free to use, change and share under the [MIT license](LICENSE). The parts made by
others are listed in [THIRD-PARTY.md](THIRD-PARTY.md).

## Code

```
app.py              start
monitor/            data and actions, no user interface
  host.py           Windows or Mac; native.py, single.py and system.py pick their _win or _mac file from it
  native.py         all processes of this computer in one call
  windows.py        grouping, rates, flags
  wsl.py docker.py  Linux systems in WSL, and containers
  vms.py            virtual machines
  busy.py           finds programs that never rest
  system.py         temperatures, drives, ping, addresses (graphics_win.py: graphics cards)
  space.py          searches a drive, in a process of its own
  actions.py        stop, restart, priority, protected list, action log
  history.py        samples, SQLite, alerts
  count.py          the anonymous daily count of users
  single.py         one copy at a time
  about.py          version and problem report
  errors.py         error log
  startup.py        start with the computer
  voice.py          the words of the voice (ui/speaker.py plays them)
ui/                 PySide6 screens
tests/              venv\Scripts\python -m unittest discover tests
tools/make_icon.py  makes the icon from tools/logo.png
tools/check_flow.py the whole app end to end, off-screen
tools/check_exe.py  opens and closes the built program
```

The small symbols on a Mac are from Microsoft's Fluent UI System Icons (MIT, see `assets/icons-LICENSE.txt`).
