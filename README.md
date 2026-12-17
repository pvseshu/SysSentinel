# SysSentinel

*Monitor. Protect. Recover.*

SysSentinel is a Windows desktop application that helps identify which programs are using the most CPU, memory, disk and
network. It covers Windows applications, processes running inside Ubuntu (WSL) and Docker containers, all in one dashboard.

![Overview screen](docs/overview.png)

## Features

- Live view of CPU, memory, disk and network usage
- Identifies heavy, stuck or leftover processes
- Stop, restart or slow down a process or container, with confirmation first
- System details such as temperatures, drives and network status
- Usage history and alerts, with optional voice announcements
- Optional desktop panel that sits in the top right corner of the screen
- Two display styles: Glass and Robot

| System | Robot style |
| --- | --- |
| ![System screen](docs/system.png) | ![Robot style](docs/robot.png) |

The screenshots use sample data.

## Getting started

You need Windows 10 or 11 and Python 3. It was developed on Windows 11 with Python 3.14. WSL and Docker are optional; the
WSL system has to be named `Ubuntu`.

```
git clone https://github.com/pvseshu/SysSentinel.git
cd SysSentinel
run.bat
```

The first run creates a virtual environment and installs PySide6 and psutil.

To build a single `SysSentinel.exe` that runs without Python:

```
powershell -ExecutionPolicy Bypass -File build.ps1
```

The program is created in the `dist` folder. Only one copy runs at a time: opening it again shows the one that is open.

## The screens

The four tiles at the top (processor, memory, disk, network) are always visible.

| Screen | What it shows |
| --- | --- |
| **Overview** | All RAM as a glass tube, with the WSL part opened into a second tube: NiFi, ClickHouse and the rest by name. Below it: the heaviest items anywhere, every processor thread, and what needs attention. Click anything to go to it. |
| **Windows** | One row per app; click the arrow to see its processes. Python and Node processes are named by script and project. |
| **Ubuntu** | Processes inside Ubuntu, with NiFi and NiFi Registry recognised by name. |
| **Docker** | Containers with status, CPU, memory, network and disk. Stopped ones are behind a button. |
| **History** | CPU, memory and the five heaviest items, for the last hour. Turn on *Keep 7 days of history* in Settings for longer. |
| **System** | Processor, memory, graphics card, temperatures, drives, network speed, ping and addresses. |

In **Needs attention** on the Overview, click a line for its details, or press its **Stop** button.

Two kinds of colour:

- **Where something runs:** blue is Windows, orange is Ubuntu, aqua is Docker.
- **How full, busy or hot it is:** cyan, then amber from 75%, then red from 90%. Change both limits in Settings. The faint
  amber and red stretches on each gauge show where they start. Temperatures have their own limits: processor 85 and 95 °C,
  graphics card 80 and 90, SSD 70 and 80, hard disk 55 and 65. Ping turns amber at 60 ms and red at 150 ms.

The number of a single app, process or container turns amber at three quarters of its alert limit and red above it.

Keys: `Ctrl+1` to `Ctrl+6` switch screens, `Ctrl+F` searches, `Ctrl+P` holds the tables still, `F5` refreshes,
`Delete` stops the selected row (after asking).

## Glass or robot

*Robot style* in the side bar turns the rounded glass into robot armour: plates with rivets and lights, gauges like a
camera eye, bars made of energy cells. *Glass style* turns it back. Only shapes change: every screen, button and number is
the same, and the choice is remembered.

The robot style adds a face to the side bar. It is a real gauge: blue eyes mean all is well, narrow amber eyes mean that
processor, memory or disk passed the first limit, and angry red ones the second. The line below it says which one. The
three lights on its forehead are processor, memory and disk, and its mouth shows the last processor readings.

## The voice

When an alert comes, the app also says it: what happens, how much, and what it means. For example: "Attention. Memory is
almost full. 93 percent is in use. The biggest user is click house server in Docker, with 12 gigabytes."

- In the robot style its mouth moves while it talks. Click the face to hear how the computer is doing; click again to stop.
- If an alert goes on, a short reminder follows every 15 minutes, and the full explanation once an hour. Several alerts at
  once become one announcement.
- It waits while a game, full-screen video or presentation runs, and while the screen is locked. Afterwards it speaks if the
  trouble is still there. A call in a normal window is not noticed, so switch the voice off for that.
- Nothing pops up on the screen. *Also show a message in the corner of the screen* in Settings adds a Windows notification;
  a click on it opens the details.
- Switch it off with *Say alerts out loud* in Settings, or *Voice* in the menu of the tray icon. *Hear it* in Settings plays a
  sample.

It is the voice built into Windows. It works offline and sends nothing anywhere. To change it, choose another one in the
Windows speech settings.

## The desktop panel

<img src="docs/desktop-panel.png" alt="Desktop panel" width="300">

A small panel in the top right corner of the desktop, with the main readings always in view. It is off until you want it: press *Show on desktop* on the System screen, or tick *Show the system panel on my desktop* in
Settings. Drag it anywhere. Right-click it to keep it above other windows, to close it, or to quit the app. While the
panel is on, closing the main window leaves the app running.

## Flags

- **Stuck busy:** a program has kept at least one processor core busy for 10 minutes without a break. One core is only
  about 3% of a 32-thread computer, so this is easy to miss in the CPU column. It can also be real work, such as a
  video export. The voice says it once for each such program, if alerts are on.
- **Port clash:** two programs listen on the same port. Docker's own port forwarding does not count.
- **Leftover:** a Python, Node or Java program older than 2 days that has been almost idle the whole time, a
  `python -` waiting for input for over an hour, or a shell whose parent is gone.
- **Growing:** memory rose steadily by more than 150 MB and 25% within 10 minutes.

## Safety

- Windows core processes, `vmmem*`, Linux core processes and the app itself can never be stopped. The rule is in
  `monitor/actions.py`, below the user interface, so no button can get around it.
- Every action asks first and names the target. Cancel is always the default. NiFi, ClickHouse and the databases show
  an extra warning with a box to tick. Explorer asks twice.
- Just before acting, the app checks that the process is still the one you saw, because PIDs are reused.
- Every action is written to `logs\actions_<yyyymmdd>.log`.
- Without administrator rights everything is visible, and what cannot be controlled says why. *Run as administrator*
  in the side bar restarts the app with those rights.

## What the numbers mean

- **CPU** is always a share of the whole machine, as in Task Manager. `docker stats` counts one core as 100%, so its
  numbers are larger.
- **Memory** of Windows programs is the private working set, as in Task Manager.
- **Ubuntu** is the sum of its processes. `free` inside Ubuntu is not used: it describes the whole WSL virtual machine,
  Docker included.
- **Processor temperature** comes from HWiNFO, because Windows does not give it to normal programs. HWiNFO has to be
  running, with the value ticked under *Sensor settings > HWiNFO Gadget*. Drive temperatures come from Windows.
- **Ping** goes to 1.1.1.1. **Public address** is asked from a name server (OpenDNS, or Cloudflare if that fails) every
  15 minutes. One tick in Settings turns both off.
- The System readings are only taken while the System screen or the desktop panel is showing.
- **Read and Write** of Windows programs include network and pipes, because Windows counts them together.
- While Ubuntu runs, reading it every 5 seconds also keeps it awake. A stopped Ubuntu is never started by the app.

## Code

```
app.py              start
monitor/            data and actions, no user interface
  native.py         all Windows processes in one call
  windows.py        grouping, rates, flags
  wsl.py docker.py  Ubuntu and containers
  busy.py           finds programs that never rest
  system.py         temperatures, drives, ping, addresses
  actions.py        stop, restart, priority, protected list, action log
  history.py        samples, SQLite, alerts
  single.py         one copy at a time
  voice.py          the words of the voice (ui/speaker.py plays them)
ui/                 PySide6 screens
tests/              venv\Scripts\python -m unittest discover tests
tools/make_icon.py  makes the icon from tools/logo.png
tools/check_flow.py the whole app end to end, off-screen
tools/check_exe.py  opens and closes the built program
```
