"""Upload helper for "pio run -t upload" (extra_scripts in platformio.ini).

The firmware has no USB serial port, so PlatformIO's usual 1200 bps reset
can't start the bootloader. Before avrdude runs, this script picks the port:
  - a running Caterina bootloader (the board has just been reset);
  - else a running Leonardo sketch with a serial port (the stock sketch, at
    the first flash), reset into the bootloader by opening it at 1200 bps;
  - else it asks to reset the board (RST to GND) and waits for the
    bootloader's port.
With --upload-port PORT (or upload_port in platformio.ini) it opens that port
at 1200 bps, unless it already is the bootloader.
"""
import re
import sys
import time

from platformio.public import list_serial_ports

Import("env")  # noqa: F821 - SCons

WAIT_S = 60  # for the bootloader's port
BOOTLOADER_IDS = {"2341:0036", "2A03:0036"}  # Caterina of the Leonardo
SKETCH_IDS = {"2341:8036", "2A03:8036"}  # Leonardo sketches with a serial port


def serial_ports():
    """{port: "VID:PID"} of the serial ports, "" for ports without a USB ID."""
    ports = {}
    for port in list_serial_ports():
        match = re.search(r"VID:PID=([0-9A-Fa-f]{4}):([0-9A-Fa-f]{4})", port.get("hwid", ""))
        ports[port["port"]] = "%s:%s" % (match.group(1).upper(), match.group(2).upper()) if match else ""
    return ports


def wait_for_new_port(before):
    """A port that appears or changes its USB ID, known bootloaders first."""
    deadline = time.time() + WAIT_S
    previous = before
    while time.time() < deadline:
        time.sleep(0.25)
        current = serial_ports()
        new = [port for port, usb_id in current.items() if previous.get(port) != usb_id]
        if new:
            return ([port for port in new if current[port] in BOOTLOADER_IDS] or new)[0]
        previous = current
    return None


def find_bootloader(env):
    port = env.subst("$UPLOAD_PORT")
    ports = serial_ports()
    if port:
        if ports.get(port) in BOOTLOADER_IDS:
            return port
    else:
        running = [p for p, usb_id in ports.items() if usb_id in BOOTLOADER_IDS]
        if len(running) == 1:
            return running[0]
        sketches = [p for p, usb_id in ports.items() if usb_id in SKETCH_IDS]
        if len(sketches) == 1:
            port = sketches[0]

    if port:
        print("Resetting %s into the bootloader (1200 bps)..." % port)
        env.TouchSerialPort(port, 1200)
        print("Waiting %d s for the bootloader; if nothing happens, connect RST to GND "
              "for a moment" % WAIT_S)
    else:
        print("Reset the board now: connect RST to GND for a moment (or press its reset "
              "button). Waiting %d s for the bootloader..." % WAIT_S)
    return wait_for_new_port(ports)


def before_upload(source, target, env):  # pylint: disable=unused-argument
    port = find_bootloader(env)
    if not port:
        sys.stderr.write("Error: the bootloader's serial port did not appear, see README.md\n")
        env.Exit(1)
    time.sleep(0.5)  # let the OS finish setting up the port; the bootloader waits 8 s
    print("Bootloader port: %s" % port)
    env.Replace(UPLOAD_PORT=port)
    env.Append(UPLOADERFLAGS=["-P", "$UPLOAD_PORT"])


env.AddPreAction("upload", before_upload)  # noqa: F821
