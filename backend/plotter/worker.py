"""Isolated NextDraw process. The estimate action never opens a serial port."""
import json
import os
import sys
import time
from pathlib import Path

from nextdraw import NextDraw
from nextdrawcore import homing, serial_utils
from nextdrawcore.nextdraw import NextDraw as CoreNextDraw
from serial.tools import list_ports

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.plotter.notifications import notify_completion


def publish(path, value):
    pending = path.with_suffix(".part")
    pending.write_text(json.dumps(value), encoding="utf-8")
    pending.replace(path)


def main():
    action, file, profile, result = sys.argv[1:]
    svg, result = Path(file), Path(result)
    settings = json.loads(Path(profile).read_text(encoding="utf-8"))
    progress = result.with_suffix(".progress.json")
    job = NextDraw()
    job.plot_setup(str(svg))
    for key, value in settings.items():
        setattr(job.options, key, value)
    job.options.preview = action == "estimate"
    job.options.rendering = 0
    job.options.report_time = False
    job.options.progress = False
    if not job.options.preview:
        ports = [p.device for p in list_ports.comports() if (p.vid, p.pid) == (0x4D8, 0xFD92)]
        requested = os.environ.get("KIOSK_PLOTTER_PORT")
        if requested:
            ports = [port for port in ports if port == requested]
        if len(ports) != 1:
            publish(result, {"error": "Connect one NextDraw and verify the selected USB port."})
            return
        job.options.port = ports[0]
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
        publish(result, {"error": str(error), "resume": resume_name, "elapsed_seconds": round(time.monotonic() - started, 2)})


if __name__ == "__main__":
    main()
