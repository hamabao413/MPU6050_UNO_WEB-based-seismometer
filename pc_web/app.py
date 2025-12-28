\
# -*- coding: utf-8 -*-
# MPU6050 UNO USB -> PC Web Seismograph v1.0.0
#
# - 讀取 Arduino UNO 序列輸出（支援兩種格式）：
#   1) 本包 Arduino Sketch 的格式：
#      aX = ... | aY = ... | aZ = ... | tmp = 36.53 | gX = ... | gY = ... | gZ = ...
#      以及事件行：
#      *** QUake Event *** #N | strength(g) = ... | t(ms) = ...
#   2) CSV（若你日後改為 CSV，也能相容）：
#      t_ms,ax,ay,az,gx,gy,gz,tempC,strength_g
#
# - 以 SSE（Server-Sent Events）推送到瀏覽器
# - 前端用 Canvas 畫「捲動波形」（地震儀）
#
# 版本：v1.0.0

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import threading
import time
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple

import serial
import serial.tools.list_ports
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles

APP_VERSION = "v1.1.1"

ACC_LSB_PER_G = 16384.0  # ±2g
LINE_RE = re.compile(
    r"aX\s*=\s*(?P<ax>-?\d+)\s*\|\s*aY\s*=\s*(?P<ay>-?\d+)\s*\|\s*aZ\s*=\s*(?P<az>-?\d+)\s*\|\s*tmp\s*=\s*(?P<tmp>-?\d+(?:\.\d+)?)\s*\|\s*gX\s*=\s*(?P<gx>-?\d+)\s*\|\s*gY\s*=\s*(?P<gy>-?\d+)\s*\|\s*gZ\s*=\s*(?P<gz>-?\d+)"
)
EVENT_RE = re.compile(
    r"\*\*\*\s*QUake\s*Event\s*\*\*\*\s*#(?P<n>\d+)\s*\|\s*strength\(g\)\s*=\s*(?P<strength>-?\d+(?:\.\d+)?)\s*\|\s*t\(ms\)\s*=\s*(?P<tms>\d+)"
)

@dataclass
class Sample:
    ts_iso: str
    rx_ms: int
    t_ms: int
    ax: int
    ay: int
    az: int
    gx: int
    gy: int
    gz: int
    temp_c: float
    ax_g: float
    ay_g: float
    az_g: float
    mag_g: float
    strength_g: float

@dataclass
class Event:
    ts_iso: str
    t_ms: int
    n: int
    strength_g: float

class Broadcaster:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: Set["queue.Queue[str]"] = set()

    def add(self) -> "queue.Queue[str]":
        q: "queue.Queue[str]" = queue.Queue(maxsize=5000)
        with self._lock:
            self._clients.add(q)
        return q

    def remove(self, q: "queue.Queue[str]") -> None:
        with self._lock:
            self._clients.discard(q)

    def publish(self, payload: Dict) -> None:
        msg = "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
        with self._lock:
            clients = list(self._clients)
        for q in clients:
            try:
                q.put_nowait(msg)
            except queue.Full:
                try:
                    _ = q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    pass

def list_ports() -> List[Tuple[str, str]]:
    out = []
    for p in serial.tools.list_ports.comports():
        desc = f"{p.description}"
        if p.manufacturer:
            desc += f" | {p.manufacturer}"
        if p.hwid:
            desc += f" | {p.hwid}"
        out.append((p.device, desc))
    return out

def auto_pick_port() -> Optional[str]:
    ports = list(serial.tools.list_ports.comports())
    if not ports:
        return None

    preferred_keywords = ["Arduino", "CH340", "CP210", "USB-SERIAL", "Silicon Labs", "wch.cn", "FTDI"]
    for p in ports:
        text = " ".join([str(p.description or ""), str(p.manufacturer or ""), str(p.hwid or "")]).lower()
        for kw in preferred_keywords:
            if kw.lower() in text:
                return p.device
    return ports[0].device

def parse_line_to_sample(line: str, t0_monotonic: float) -> Optional[Sample]:
    m = LINE_RE.search(line)
    if not m:
        if "," in line:
            parts = [x.strip() for x in line.strip().split(",")]
            if len(parts) >= 9:
                try:
                    t_ms = int(float(parts[0]))
                    ax = int(parts[1]); ay = int(parts[2]); az = int(parts[3])
                    gx = int(parts[4]); gy = int(parts[5]); gz = int(parts[6])
                    temp_c = float(parts[7])
                    strength_g = float(parts[8])
                    ax_g = ax / ACC_LSB_PER_G
                    ay_g = ay / ACC_LSB_PER_G
                    az_g = az / ACC_LSB_PER_G
                    mag_g = (ax_g**2 + ay_g**2 + az_g**2) ** 0.5
                    return Sample(
                        ts_iso=datetime.now().isoformat(timespec="milliseconds"),
                        rx_ms=int(time.time()*1000),
                        t_ms=t_ms,
                        ax=ax, ay=ay, az=az, gx=gx, gy=gy, gz=gz,
                        temp_c=temp_c,
                        ax_g=ax_g, ay_g=ay_g, az_g=az_g,
                        mag_g=mag_g,
                        strength_g=strength_g,
                    )
                except Exception:
                    return None
        return None

    ax = int(m.group("ax"))
    ay = int(m.group("ay"))
    az = int(m.group("az"))
    gx = int(m.group("gx"))
    gy = int(m.group("gy"))
    gz = int(m.group("gz"))
    temp_c = float(m.group("tmp"))

    ax_g = ax / ACC_LSB_PER_G
    ay_g = ay / ACC_LSB_PER_G
    az_g = az / ACC_LSB_PER_G
    mag_g = (ax_g**2 + ay_g**2 + az_g**2) ** 0.5
    strength_g = abs(mag_g - 1.0)

    t_ms = int((time.monotonic() - t0_monotonic) * 1000)

    return Sample(
        ts_iso=datetime.now().isoformat(timespec="milliseconds"),
        rx_ms=int(time.time()*1000),
        t_ms=t_ms,
        ax=ax, ay=ay, az=az, gx=gx, gy=gy, gz=gz,
        temp_c=temp_c,
        ax_g=ax_g, ay_g=ay_g, az_g=az_g,
        mag_g=mag_g,
        strength_g=strength_g,
    )

def parse_line_to_event(line: str) -> Optional[Event]:
    m = EVENT_RE.search(line)
    if not m:
        return None
    return Event(
        ts_iso=datetime.now().isoformat(timespec="milliseconds"),
        t_ms=int(m.group("tms")),
        n=int(m.group("n")),
        strength_g=float(m.group("strength")),
    )

class SerialWorker:
    def __init__(self, port: str, baud: int, broadcaster: Broadcaster, record: bool = False) -> None:
        self.port = port
        self.baud = baud
        self.bc = broadcaster
        self.record = record

        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ser: Optional[serial.Serial] = None

        self._t0 = time.monotonic()
        self._last_rx_monotonic = self._t0
        self._rx_lines = 0
        self._rx_bytes = 0

        self._csv_fp = None
        self._csv_path = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="SerialWorker", daemon=True)
        self._thread.start()

    def stats(self) -> Dict:
        now = time.monotonic()
        age_ms = int((now - self._last_rx_monotonic) * 1000)
        elapsed_s = max(1e-6, now - self._t0)
        lps = self._rx_lines / elapsed_s
        bps = self._rx_bytes / elapsed_s
        return {
            "port": self.port,
            "baud": self.baud,
            "age_ms": age_ms,
            "rx_lines": self._rx_lines,
            "rx_bytes": self._rx_bytes,
            "lines_per_s": round(lps, 2),
            "bytes_per_s": round(bps, 2),
            "recording": bool(self._csv_fp),
            "csv_path": self._csv_path,
        }

    def _open_csv(self) -> None:
        if not self.record:
            return
        os.makedirs("logs", exist_ok=True)
        name = datetime.now().strftime("logs/samples_%Y%m%d_%H%M%S.csv")
        self._csv_path = os.path.abspath(name)
        self._csv_fp = open(name, "w", encoding="utf-8", newline="\n")
        self._csv_fp.write("ts_iso,t_ms,ax,ay,az,gx,gy,gz,temp_c,ax_g,ay_g,az_g,mag_g,strength_g\n")
        self._csv_fp.flush()

    def _run(self) -> None:
        try:
            self._ser = serial.Serial(self.port, self.baud, timeout=0.1)
        except Exception as e:
            self.bc.publish({"type": "status", "level": "error", "message": f"無法開啟序列埠 {self.port}: {e}"})
            return

        try:
            self._ser.reset_input_buffer()
        except Exception:
            pass
        self.bc.publish({"type": "status", "level": "info", "message": f"序列埠已開啟：{self.port} @ {self.baud}"})
        self._open_csv()

        while not self._stop.is_set():
            try:
                raw = self._ser.readline()
                if not raw:
                    continue
                self._rx_bytes += len(raw)
                line = raw.decode(errors="ignore").strip()
                if not line:
                    continue

                self._rx_lines += 1
                self._last_rx_monotonic = time.monotonic()

                ev = parse_line_to_event(line)
                if ev:
                    self.bc.publish({"type": "event", "event": asdict(ev)})
                    continue

                s = parse_line_to_sample(line, self._t0)
                if s:
                    self.bc.publish({"type": "sample", "sample": asdict(s)})
                    if self._csv_fp:
                        self._csv_fp.write(
                            f"{s.ts_iso},{s.t_ms},{s.ax},{s.ay},{s.az},{s.gx},{s.gy},{s.gz},"
                            f"{s.temp_c:.2f},{s.ax_g:.6f},{s.ay_g:.6f},{s.az_g:.6f},{s.mag_g:.6f},{s.strength_g:.6f}\n"
                        )
                        if (self._rx_lines % 50) == 0:
                            self._csv_fp.flush()
                    continue

                self.bc.publish({"type": "log", "line": line})

            except Exception as e:
                self.bc.publish({"type": "status", "level": "error", "message": f"序列讀取錯誤：{e}"})
                time.sleep(0.3)

def build_app(worker: SerialWorker, bc: Broadcaster) -> FastAPI:
    app = FastAPI(title="UNO Web Seismograph", version=APP_VERSION)

    static_dir = os.path.join(os.path.dirname(__file__), "static")
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/favicon.ico")
    def favicon():
        # 避免瀏覽器自動抓 favicon 造成 404（不影響功能）
        return Response(status_code=204)

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        with open(os.path.join(static_dir, "index.html"), "r", encoding="utf-8") as f:
            return f.read()

    @app.get("/api/ports", response_class=JSONResponse)
    def api_ports():
        return {"ports": [{"device": d, "desc": desc} for d, desc in list_ports()]}

    @app.get("/api/stats", response_class=JSONResponse)
    def api_stats():
        return {"stats": worker.stats(), "version": APP_VERSION}

    @app.get("/events")
    async def sse_events(request: Request):
        q = bc.add()
        bc.publish({"type": "hello", "version": APP_VERSION, "server_time": datetime.now().isoformat(timespec="seconds")})

        async def gen():
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        msg = q.get(timeout=0.05)
                        yield msg
                    except queue.Empty:
                        yield "event: ping\ndata: {}\n\n"
            finally:
                bc.remove(q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return app

def main() -> None:
    parser = argparse.ArgumentParser(description="UNO USB -> Web Seismograph")
    parser.add_argument("--port", default="", help="指定序列埠（例如 COM5；留空自動挑選）")
    parser.add_argument("--baud", type=int, default=115200, help="鮑率（需與 Arduino 一致）")
    parser.add_argument("--host", default="127.0.0.1", help="Web host")
    parser.add_argument("--http_port", type=int, default=8008, help="Web port")
    parser.add_argument("--record", action="store_true", help="是否將解析到的 sample 另存 CSV 到 logs/ 下")
    args = parser.parse_args()

    port = args.port.strip()
    if not port:
        port = auto_pick_port() or ""
        if not port:
            print("[ERR] 找不到任何序列埠。請先插上 Arduino UNO。")
            return

    bc = Broadcaster()
    worker = SerialWorker(port=port, baud=args.baud, broadcaster=bc, record=args.record)
    worker.start()

    app = build_app(worker, bc)

    import uvicorn
    print(f"[OK] Web 伺服器啟動： http://{args.host}:{args.http_port}/")
    print(f"[INFO] 使用序列埠：{port} @ {args.baud}")
    print("[INFO] 你可用 --port COMx 指定正確埠；或用 /api/ports 查看列表。")
    uvicorn.run(app, host=args.host, port=args.http_port, log_level="info")

if __name__ == "__main__":
    main()
