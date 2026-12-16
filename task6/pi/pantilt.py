#!/usr/bin/env python3
"""
pantilt.py - shared library for the task6 pan-tilt mount (Raspberry Pi Pico 2 W firmware).

- SimDevice: software stand-in for the firmware (same text protocol), for tests without hardware
- Link:      serial link with reader thread, request/response and heartbeat
- PanTilt:   high-level API used by the tools: aim(az, el), laser(on), park(), relax()

Directions: az = azimuth in degrees, 0 = straight ahead, positive = right;
            el = elevation in degrees, 0 = horizontal, 90 = straight up.
"""
import re
import threading
import time

HEARTBEAT_S = 0.3
SLEW_DEG_PER_S = 180.0   # firmware slew-rate limit (MAX_SPEED_DEG_PER_S)
SETTLE_S = 0.35          # extra time for the servo to settle after arriving


# --------------------------------------------------------------------------- #
class SimDevice:
    """Minimal software stand-in for the firmware, same text protocol."""

    PAN_MIN, PAN_MAX, PAN_PARK = 5.0, 175.0, 103.0
    TILT_MIN, TILT_MAX, TILT_PARK = 78.0, 165.0, 78.0
    TILT_ZENITH, TILT_HORIZON, PAN_AHEAD, PAN_DIR = 78.0, 165.0, 103.0, 1.0

    def __init__(self):
        self.pan, self.tilt, self.laser = self.PAN_PARK, self.TILT_PARK, False
        self._out = []
        self._lock = threading.Lock()
        self._out.append("task6 pan-tilt ready (SIMULATOR)")

    def write(self, data: bytes):
        for line in data.decode().splitlines():
            self._handle(line.strip().upper())

    def _reply(self, s):
        with self._lock:
            self._out.append(s)

    def _handle(self, cmd):
        t = cmd.split()
        if not t:
            return
        clamp = lambda v, lo, hi: max(lo, min(hi, v))
        try:
            if t[0] == "PING":
                self._reply("PONG")
            elif t[0] == "PAN" and len(t) == 2:
                self.pan = clamp(float(t[1]), self.PAN_MIN, self.PAN_MAX); self._reply(f"OK PAN {self.pan:.1f}")
            elif t[0] == "TILT" and len(t) == 2:
                self.tilt = clamp(float(t[1]), self.TILT_MIN, self.TILT_MAX); self._reply(f"OK TILT {self.tilt:.1f}")
            elif t[0] == "MOVE" and len(t) == 3:
                self.pan = clamp(float(t[1]), self.PAN_MIN, self.PAN_MAX)
                self.tilt = clamp(float(t[2]), self.TILT_MIN, self.TILT_MAX)
                self._reply(f"OK MOVE {self.pan:.1f} {self.tilt:.1f}")
            elif t[0] == "AIM" and len(t) == 3:
                az, el = float(t[1]), max(0.0, min(90.0, float(t[2])))
                self.pan = clamp(self.PAN_AHEAD + self.PAN_DIR * az, self.PAN_MIN, self.PAN_MAX)
                self.tilt = clamp(self.TILT_HORIZON + el / 90 * (self.TILT_ZENITH - self.TILT_HORIZON),
                                  self.TILT_MIN, self.TILT_MAX)
                az = (self.pan - self.PAN_AHEAD) / self.PAN_DIR
                el = (self.tilt - self.TILT_HORIZON) / (self.TILT_ZENITH - self.TILT_HORIZON) * 90
                az, el = round(az, 1) + 0.0, round(el, 1) + 0.0   # no "-0.0"
                self._reply(f"OK AIM {az:.1f} {el:.1f} pan={self.pan:.1f} tilt={self.tilt:.1f}")
            elif t[0] == "LASER" and len(t) == 2 and t[1] in ("ON", "OFF"):
                self.laser = t[1] == "ON"; self._reply(f"OK LASER {t[1]}")
            elif t[0] == "PARK":
                self.laser, self.pan, self.tilt = False, self.PAN_PARK, self.TILT_PARK; self._reply("OK PARK")
            elif t[0] == "SWEEP":
                self.laser = False; self._reply("OK SWEEP")
            elif t[0] == "STATUS":
                self._reply(f"STATUS pan={self.pan:.1f} tilt={self.tilt:.1f} "
                            f"laser={'ON' if self.laser else 'OFF'} "
                            f"target_pan={self.pan:.1f} target_tilt={self.tilt:.1f}")
            elif t[0] == "WD" and len(t) == 2:
                self._reply(f"OK WD {max(250, min(10000, int(t[1])))}")
            else:
                self._reply(f"ERR unknown or malformed command: {cmd}")
        except ValueError:
            self._reply(f"ERR unknown or malformed command: {cmd}")

    def readline(self) -> bytes:
        time.sleep(0.01)
        with self._lock:
            if self._out:
                return (self._out.pop(0) + "\n").encode()
        return b""

    def close(self):
        pass


# --------------------------------------------------------------------------- #
class Link:
    """Serial link with a reader thread, a response queue and a heartbeat."""

    def __init__(self, dev, echo=True):
        self.dev = dev
        self.echo = echo
        self.lines = []
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.running = True
        self.heartbeat_on = True
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._heartbeat, daemon=True).start()

    def _reader(self):
        while self.running:
            raw = self.dev.readline()
            if not raw:
                continue
            line = raw.decode(errors="replace").strip()
            if not line:
                continue
            with self.lock:
                self.lines.append(line)
                del self.lines[:-200]          # keep the buffer bounded
            if self.echo and line != "PONG":
                print(f"  <- {line}")

    def _heartbeat(self):
        while self.running:
            if self.heartbeat_on:
                self.send("PING", quiet=True)
            time.sleep(HEARTBEAT_S)

    def send(self, cmd, quiet=False):
        if not quiet and self.echo:
            print(f"  -> {cmd}")
        with self.write_lock:
            self.dev.write((cmd + "\n").encode())

    def ask(self, cmd, expect_prefix, timeout=1.0):
        """Send a command and wait for a reply starting with expect_prefix."""
        with self.lock:
            self.lines = [l for l in self.lines if l == "PONG"]  # drop stale replies
        t0 = time.time()
        self.send(cmd)
        while time.time() - t0 < timeout:
            with self.lock:
                for i, l in enumerate(self.lines):
                    if l.startswith(expect_prefix) or l.startswith("ERR"):
                        self.lines.pop(i)
                        return l, (time.time() - t0) * 1000
            time.sleep(0.005)
        return None, timeout * 1000

    def close(self):
        try:
            self.send("PARK")
            time.sleep(0.2)
        finally:
            self.running = False
            time.sleep(0.05)
            self.dev.close()


# --------------------------------------------------------------------------- #
class OutOfReach(Exception):
    """The firmware clamped the requested direction: the mount cannot point there."""


class PanTilt:
    """High-level access to the mount. Use as a context manager so it always parks."""

    def __init__(self, port=None, sim=False, baud=115200, echo=False):
        if sim:
            self.dev = SimDevice()
        elif port:
            import serial
            self.dev = serial.Serial(port, baud, timeout=0.1)
            time.sleep(1.5)                 # the board may reset when the port opens
            self.dev.reset_input_buffer()
        else:
            raise ValueError("give a serial port or sim=True")
        self.is_sim = sim
        self.link = Link(self.dev, echo=echo)
        self.az, self.el = None, None       # last reached direction (unknown at start)
        reply, _ = self.link.ask("PING", "PONG", timeout=2.0)
        if reply != "PONG":
            self.link.close()
            raise ConnectionError("no answer from the pan-tilt firmware (check the port)")

    # -- commands ---------------------------------------------------------- #
    def _ask(self, cmd, prefix, timeout=1.0):
        reply, _ = self.link.ask(cmd, prefix, timeout)
        if reply is None:
            raise TimeoutError(f"no reply to {cmd!r}")
        if reply.startswith("ERR"):
            raise RuntimeError(f"{cmd!r} -> {reply}")
        return reply

    def aim(self, az, el, wait=True, strict=False, tol=0.3):
        """Point at (az, el). Returns the direction actually reached (after clamping).
        strict=True raises OutOfReach if the firmware had to clamp."""
        reply = self._ask(f"AIM {az:.2f} {el:.2f}", "OK AIM")
        m = re.match(r"OK AIM (-?[\d.]+) (-?[\d.]+)", reply)
        r_az, r_el = float(m.group(1)), float(m.group(2))
        if strict and (abs(r_az - az) > tol or abs(r_el - el) > tol):
            raise OutOfReach(f"wanted az={az:.1f} el={el:.1f}, mount reaches az={r_az:.1f} el={r_el:.1f}")
        if wait:
            self.wait_arrival(r_az, r_el)
        self.az, self.el = r_az, r_el
        return r_az, r_el

    def wait_arrival(self, az, el):
        """Sleep long enough for the slew-rate-limited servos to arrive and settle."""
        if self.is_sim:
            return
        if self.az is None:
            dist = 90.0                     # unknown start: assume a long move
        else:
            # tilt moves 87 servo deg for 90 elevation deg; pan 1:1
            dist = max(abs(az - self.az), abs(el - self.el))
        time.sleep(dist / SLEW_DEG_PER_S + SETTLE_S)

    def laser(self, on):
        self._ask(f"LASER {'ON' if on else 'OFF'}", "OK LASER")

    def park(self):
        self._ask("PARK", "OK PARK")
        self.az, self.el = None, None

    def relax(self):
        self._ask("RELAX", "OK RELAX")
        self.az, self.el = None, None

    def close(self):
        try:
            self.laser(False)
        except Exception:
            pass
        self.link.close()                   # sends PARK

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
