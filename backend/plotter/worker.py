"""Isolated NextDraw process. The estimate action never opens a serial port."""
import json
import sqlite3
import sys
import time
from pathlib import Path

from nextdraw import NextDraw
from nextdrawcore import homing, serial_utils
from nextdrawcore.nextdraw import NextDraw as CoreNextDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.plotter.notifications import notify_completion
from backend.plotter.connection import connected_port
from backend.server.store import Store
from backend.analytics.events import DRIVER_CODES


class KioskNextDraw(NextDraw):
    """Read kiosk controls through the driver's software pause check during motion."""

    def monitor_controls(self, database, job_id, result_name):
        self.kiosk_control = (Store(database, timeout=.05), job_id, result_name)
        self.next_control_check = 0
        self.kiosk_pause = False

    def receive_pause_request(self):
        if super().receive_pause_request():
            return True
        control = getattr(self, "kiosk_control", None)
        if control is None or time.monotonic() < self.next_control_check:
            return False
        self.next_control_check = time.monotonic() + .15
        store, job_id, result_name = control
        try:
            row = store.get(job_id)
        except sqlite3.Error:
            return False
        if row and row["state"] == "drawing":
            detail = row["detail"]
            self.kiosk_pause = detail.get("driver_result") == result_name and detail.get("control") in (
                "pause", "stop", "retake")
        return self.kiosk_pause


def publish(path, value):
    pending = path.with_suffix(".part")
    pending.write_text(json.dumps(value), encoding="utf-8")
    pending.replace(path)


def main():
    action, file, profile, result, *control = sys.argv[1:]
    svg, result = Path(file), Path(result)
    settings = json.loads(Path(profile).read_text(encoding="utf-8"))
    progress = result.with_suffix(".progress.json")
    job = KioskNextDraw()
    if control:
        job.monitor_controls(*control, result.name)
    job.plot_setup(str(svg))
    for key, value in settings.items():
        setattr(job.options, key, value)
    job.options.preview = action == "estimate"
    job.options.rendering = 0
    job.options.report_time = False
    job.options.progress = False
    if not job.options.preview:
        port = connected_port()
        if port is None:
            publish(result, {"error": "Connect one NextDraw and verify the selected USB port.",
                             "error_code": "plotter_disconnected"})
            return
        job.options.port = port
        job.options.port_config = 2
        if action == "resume":
            job.options.mode = "res_plot"
        for error in ("connect", "disconnect", "button", "keyboard", "power", "homing"):
            setattr(job.errors, error, True)

        original = CoreNextDraw.plot_polyline
        last = None

        def checkpoint(core, item):
            nonlocal last
            original(core, item)
            now = time.monotonic()
            if core.options.preview or core.plot_status.stopped or (last is not None and now - last < 45):
                return
            serial_utils.exhaust_queue(core)
            actual = core.machine.query_steps()
            planned = homing.xy_to_step_pos(core, core.pen.phys.xpos, core.pen.phys.ypos)
            if actual is not None and max(abs(a - b) for a, b in zip(actual, planned)) <= 3:
                last = now
                publish(progress, {"ink_mm": round(core.plot_status.stats.down_travel_inch * 25.4, 3),
                                   "steps": actual})

        CoreNextDraw.plot_polyline = checkpoint
    started = time.monotonic()
    try:
        job.plot_run()
        warnings = job.warnings.return_text_list()
        if warnings and job.options.preview:
            raise ValueError("The pen plan does not fit the configured plotter.")
        if job.time_estimate <= 0 or job.pen_lifts <= 0:
            raise ValueError("The plotter did not return a valid pen plan.")
        if not job.options.preview and not job.fw_version_string:
            raise ValueError("The driver did not confirm the physical run.")
        elapsed = round(time.monotonic() - started, 2)
        publish(result, {"seconds": round(job.time_estimate, 2), "elapsed_seconds": elapsed, "pen_lifts": job.pen_lifts,
                         "ink_m": round(job.distance_pendown, 4)})
        if not job.options.preview:
            notify_completion(svg, elapsed)
    except (Exception, KeyboardInterrupt) as error:
        resume_name = None
        if not job.options.preview and job.document is not None:
            node = job.document.getroot().find("{https://bantam.tools/nd}plotdata")
            if node is not None and int(node.get("pause_dist", "-1")) >= 0:
                resume = result.with_suffix(".resume.svg")
                pending = resume.with_suffix(".part")
                job.document.write(str(pending), encoding="utf-8", xml_declaration=True)
                pending.replace(resume)
                resume_name = resume.name
        code = getattr(job.errors, "code", None)
        publish(result, {"error": str(error), "resume": resume_name,
                         # Allowlisted driver code for analytics (104 lost USB, 105 lost power, ...); text stays local.
                         "error_code": DRIVER_CODES.get(code, "plot_interrupted") if not job.options.preview else None,
                         "controlled": getattr(job, "kiosk_pause", False) and job.errors.code in (102, 103),
                         "elapsed_seconds": round(time.monotonic() - started, 2)})


if __name__ == "__main__":
    main()
