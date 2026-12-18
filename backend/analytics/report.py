"""Private kiosk analytics report. Run on the Pi over SSH; there is no HTTP route for it.

    python -m backend.analytics.report --since 2026-12-01 --until 2026-12-31
    python -m backend.analytics.report --csv            # writes CSVs under <data>/analytics-exports/
    python -m backend.analytics.report --verify         # integrity checks
    python -m backend.analytics.report --prune          # apply KIOSK_ANALYTICS_RETENTION_DAYS now

Live totals (Gemini + real plotter) and simulation totals are always reported separately.
"""
import argparse
import csv
import json
import math
import os
import sqlite3
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from .events import KINDS, clean, default_data_root, error_code, group_bucket, mode_name, prune, retention_days

FUNNEL = ("setup", "pace", "style", "caption", "creating", "drawing", "done")
# Failure categories are derived from allowlisted codes only, never from message text.
CATEGORY = {"plotter_disconnected": "usb", "plotter_connect_failed": "usb", "plotter_usb_lost": "usb",
            "plotter_power_lost": "power", "plotter_homing_failed": "plotter", "plot_interrupted": "plotter",
            "plotter_button_pause": "plotter", "plot_keyboard_interrupt": "plotter",
            "network_unavailable": "network", "screening_unavailable": "local_screening",
            "invalid_photo": "local_screening", "estimate_failed": "svg_estimate", "job_error": "other",
            "other": "other"}


def category(code):
    return CATEGORY.get(code) or ("gemini_api" if code.startswith("gemini_") else "other")
JOB_FIELDS = ("estimate_seconds", "actual_seconds", "gemini_seconds", "svg_prepare_seconds", "svg_estimate_seconds",
              "simulated", "error_code", "pen_lifts")


def stats(values):
    values = sorted(v for v in values if isinstance(v, (int, float)))
    if not values:
        return {"n": 0}
    p95 = values[min(len(values) - 1, math.ceil(0.95 * len(values)) - 1)]
    return {"n": len(values), "avg": round(statistics.fmean(values), 2), "median": round(statistics.median(values), 2),
            "p95": round(p95, 2), "min": round(values[0], 2), "max": round(values[-1], 2)}


def histogram(values, edges):
    counts = Counter()
    for value in values:
        label = next((f"<{edge}" for edge in edges if value < edge), f">={edges[-1]}")
        counts[label] += 1
    return dict(counts)


def day_bounds(since, until):
    start = datetime.strptime(since, "%Y-%m-%d").timestamp() if since else 0
    end = (datetime.strptime(until, "%Y-%m-%d") + timedelta(days=1)).timestamp() if until else time.time() + 86_400
    return start, end


def load_events(path, start, end):
    if not Path(path).is_file():
        return []
    db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        rows = db.execute("SELECT * FROM events WHERE at >= ? AND at < ? ORDER BY at", (start, end)).fetchall()
    finally:
        db.close()
    return [{**dict(row), "data": json.loads(row["data"])} for row in rows]


def load_jobs(path, start, end):
    """Read job timings and outcomes. Only allowlisted fields leave this function (no captions or words)."""
    if not Path(path).is_file():
        return []
    db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        rows = db.execute("SELECT id,state,payload,detail,created,updated FROM jobs WHERE created >= ? AND created < ?",
                          (start, end)).fetchall()
    finally:
        db.close()
    jobs = []
    for key, state, payload, detail, created, updated in rows:
        payload, detail = json.loads(payload), json.loads(detail)
        captured, dispatched = payload.get("photo_captured_at_ms"), detail.get("gemini_dispatched_at_ms")
        started = payload.get("experience_started_ms")
        job = {"id": key, "state": state, "created": created, "updated": updated,
               "mode": mode_name(payload.get("generation"), payload.get("plotting")),
               "style": payload.get("style"), "paper_size": payload.get("paper_size"),
               "orientation": payload.get("orientation"), "subjects": payload.get("subjects"),
               "group_bucket": group_bucket(payload.get("subject_count")),
               "capture_to_gemini_seconds": round((dispatched - captured) / 1000, 2)
               if isinstance(captured, int) and isinstance(dispatched, int) and dispatched >= captured else None,
               "visit_seconds": round(updated - started / 1000, 2)
               if state == "complete" and isinstance(started, int) and updated >= started / 1000 else None}
        job.update({name: detail.get(name) for name in JOB_FIELDS})
        job["error_code"] = error_code(job["error_code"])
        jobs.append(job)
    return jobs


def visitor_metrics(events, jobs_by_id):
    visits = defaultdict(lambda: {"events": [], "stages": set(), "jobs": []})
    for event in events:
        if event["origin"] == "client" and event["visit_id"]:
            visits[event["visit_id"]]["events"].append(event)
    started = {key: visit for key, visit in visits.items()
               if any(e["kind"] == "session_start" for e in visit["events"])}
    stage_ms = defaultdict(list)
    funnel, dropoff, sources, outcomes, reasons = Counter(), Counter(), Counter(), Counter(), Counter()
    previews, selected, actions, end_reasons = Counter(), Counter(), Counter(), Counter()
    subjects, buckets, papers = Counter(), Counter(), Counter()
    attempts_per_visit, retakes_per_visit, durations, distinct_previews = [], [], [], []
    for visit in started.values():
        kinds = Counter(e["kind"] for e in visit["events"])
        last_stage = "landing"
        for e in visit["events"]:
            d = e["data"]
            if e["kind"] == "stage":
                visit["stages"].add(d.get("stage"))
                last_stage = d.get("stage", last_stage)
                if d.get("from_stage") and "from_ms" in d:
                    stage_ms[d["from_stage"]].append(d["from_ms"] / 1000)
            elif e["kind"] == "capture_attempt":
                sources[d.get("source", "unknown")] += 1
            elif e["kind"] == "capture_result":
                outcomes[(d.get("source", "unknown"), d.get("outcome", "unknown"))] += 1
                if d.get("outcome") != "accepted":
                    reasons[d.get("reason", "other")] += 1
            elif e["kind"] == "style_preview":
                previews[d.get("style", "unknown")] += 1
            elif e["kind"] == "job_submit":
                selected[d.get("style", "unknown")] += 1
                subjects[d.get("subjects", "unknown")] += 1
                buckets[d.get("group_bucket", "1" if d.get("subjects") == "single" else "unknown")] += 1
                papers[f"{d.get('paper_size', '?')} {d.get('orientation', '?')}"] += 1
                if e["job_id"]:
                    visit["jobs"].append(e["job_id"])
            elif e["kind"] == "job_action":
                actions[d.get("action", "unknown")] += 1
            elif e["kind"] == "session_end":
                end_reasons[d.get("reason", "unknown")] += 1
                durations.append(d["duration_ms"] / 1000) if "duration_ms" in d else None
                last_stage = d.get("last_stage", last_stage)
        for stage in FUNNEL:
            if stage in visit["stages"]:
                funnel[stage] += 1
        if not visit["jobs"]:
            dropoff[last_stage] += 1
        attempts_per_visit.append(kinds["capture_attempt"])
        retakes_per_visit.append(kinds["retake"])
        distinct_previews.append(len({e["data"].get("style") for e in visit["events"] if e["kind"] == "style_preview"}))
    completed_visits = sum(1 for v in started.values()
                           if any(jobs_by_id.get(j, {}).get("state") == "complete" for j in v["jobs"]))
    return {
        "sessions_started": len(started),
        "visits_with_job": sum(1 for v in started.values() if v["jobs"]),
        "visits_with_successful_drawing": completed_visits,
        "stage_reached": {stage: funnel[stage] for stage in FUNNEL},
        "dropoff_last_stage_without_job": dict(dropoff),
        "seconds_in_stage": {stage: stats(values) for stage, values in stage_ms.items()},
        "capture_attempts_by_source": dict(sources),
        "capture_results": {f"{s}/{o}": n for (s, o), n in outcomes.items()},
        "capture_rejection_reasons": dict(reasons),
        "capture_attempts_per_visit": stats(attempts_per_visit),
        "retakes_total": sum(retakes_per_visit),
        "retakes_by_trigger": dict(Counter(e["data"].get("trigger", "unknown") for v in started.values()
                                           for e in v["events"] if e["kind"] == "retake")),
        "retakes_per_visit": stats(retakes_per_visit),
        "solo_group_jobs": dict(subjects),
        "group_size_bucket_jobs": dict(buckets),
        "paper_orientation_jobs": dict(papers),
        "style_previews": dict(previews),
        "distinct_styles_previewed_per_visit": stats(distinct_previews),
        "style_selected": dict(selected),
        "distinct_styles_selected": len([s for s in selected if s != "unknown"]),
        "controls_used": dict(actions),
        "session_end_reasons": dict(end_reasons),
        "visit_seconds_from_screen": stats(durations),
        "page_loads": sum(1 for e in events if e["kind"] == "page_load"),
        "page_reloads_restoring_job": sum(1 for e in events if e["kind"] == "page_load" and e["data"].get("restored")),
        "camera_unavailable": sum(1 for e in events if e["kind"] == "camera_unavailable"),
        "connection_prompts": dict(Counter(e["data"].get("prompt") for e in events if e["kind"] == "connection_prompt")),
    }


def operational_metrics(events, jobs):
    state_events = defaultdict(list)
    for event in events:
        if event["kind"] == "job_state" and event["job_id"]:
            state_events[event["job_id"]].append(event)
    failures, recoveries, categories, controls = Counter(), Counter(), Counter(), Counter()
    queue_seconds, stage_seconds = [], defaultdict(list)
    for key, items in state_events.items():
        items.sort(key=lambda e: e["at"])
        entered = {}
        for e in items:
            d = e["data"]
            old, new = d.get("from_state"), d.get("state")
            if old == new and d.get("control"):
                controls[d["control"]] += 1
                continue
            if old in entered:
                stage_seconds[old].append(e["at"] - entered.pop(old))
            entered[new] = e["at"]
            if new in ("failed", "interrupted"):
                code = d.get("error_code", "other")
                failures[f"{old or '?'} -> {new}: {code}"] += 1
                categories[category(code)] += 1
            if old in ("failed", "interrupted", "paused", "needs_pen") and new in ("queued", "ready"):
                recoveries[f"{old} -> {new}"] += 1
        first_queued = next((e["at"] for e in items if e["data"].get("state") == "queued"), None)
        first_creating = next((e["at"] for e in items if e["data"].get("state") == "creating"), None)
        if first_queued is not None and first_creating is not None and first_creating >= first_queued:
            queue_seconds.append(first_creating - first_queued)
    gemini = [e for e in events if e["kind"] == "gemini_call"]
    gemini_seconds = lambda outcome=None: [e["data"]["duration_ms"] / 1000 for e in gemini if "duration_ms" in e["data"]
                                           and (outcome is None or e["data"].get("outcome") == outcome)]
    screening = [e for e in events if e["kind"] == "screening"]
    complete = [j for j in jobs if j["state"] == "complete"]
    ratios = [j["actual_seconds"] / j["estimate_seconds"] for j in complete
              if j.get("actual_seconds") and j.get("estimate_seconds")]
    errors = [j["actual_seconds"] - j["estimate_seconds"] for j in complete
              if j.get("actual_seconds") is not None and j.get("estimate_seconds") is not None]
    by_style = defaultdict(Counter)
    for job in jobs:
        by_style[job["style"] or "unknown"]["started"] += 1
        by_style[job["style"] or "unknown"][job["state"]] += 1
    recovered = sum(1 for key, items in state_events.items()
                    if any(e["data"].get("state") in ("failed", "interrupted") for e in items)
                    and any(j["id"] == key and j["state"] == "complete" for j in jobs))
    return {
        "jobs_started": len(jobs),
        "jobs_by_final_state": dict(Counter(j["state"] for j in jobs)),
        "successful_drawings": len(complete),
        "jobs_by_style": {style: dict(counts) for style, counts in by_style.items()},
        "failures_by_stage_and_cause": dict(failures),
        "failures_by_category": dict(categories),
        "recovery_actions": dict(recoveries),
        "jobs_recovered_after_failure": recovered,
        "plot_controls_applied": dict(controls),
        "service_starts": sum(1 for e in events if e["kind"] == "service_start"),
        "screening_checks": dict(Counter(e["data"].get("outcome") for e in screening)),
        "screening_rejections": dict(Counter(e["data"].get("reason") for e in screening
                                             if e["data"].get("outcome") != "accepted")),
        "screening_seconds": stats([e["data"]["duration_ms"] / 1000 for e in screening if "duration_ms" in e["data"]]),
        "gemini_calls": len(gemini),
        "gemini_outcomes": dict(Counter(e["data"].get("outcome") for e in gemini)),
        "gemini_errors": dict(Counter(e["data"].get("error_code") for e in gemini if e["data"].get("error_code"))),
        "gemini_seconds_all": stats(gemini_seconds()),
        "gemini_seconds_success": stats(gemini_seconds("success")),
        "gemini_seconds_failure": stats(gemini_seconds("failure")),
        "gemini_seconds_histogram": histogram(gemini_seconds(), (10, 20, 40, 60, 120)),
        "capture_to_gemini_seconds": stats([j["capture_to_gemini_seconds"] for j in jobs]),
        "svg_prepare_seconds": stats([j["svg_prepare_seconds"] for j in jobs]),
        "svg_estimate_seconds": stats([j["svg_estimate_seconds"] for j in jobs]),
        "queue_wait_seconds": stats(queue_seconds),
        "seconds_in_job_state": {state: stats(values) for state, values in stage_seconds.items()},
        "plot_actual_seconds": stats([j["actual_seconds"] for j in complete]),
        "plot_estimate_seconds": stats([j["estimate_seconds"] for j in complete]),
        "plot_actual_over_estimate": stats(ratios),
        "plot_actual_minus_estimate_seconds": stats(errors),
        "visit_seconds_start_to_complete": stats([j["visit_seconds"] for j in complete]),
    }


def build(data_root, since=None, until=None):
    start, end = day_bounds(since, until)
    events = load_events(Path(data_root) / "analytics.sqlite3", start, end)
    jobs = load_jobs(Path(data_root) / "jobs.sqlite3", start, end)
    report = {"generated": datetime.now().isoformat(timespec="seconds"), "since": since, "until": until, "modes": {}}
    for mode in ("live", "simulation"):
        mode_events = [e for e in events if e["mode"] == mode]
        mode_jobs = [j for j in jobs if j["mode"] == mode]
        jobs_by_id = {j["id"]: j for j in mode_jobs}
        report["modes"][mode] = {"visitor": visitor_metrics(mode_events, jobs_by_id),
                                 "operational": operational_metrics(mode_events, mode_jobs)}
    return report, events, jobs


def flatten(report):
    for mode, sections in report["modes"].items():
        for section, metrics in sections.items():
            for metric, value in metrics.items():
                if isinstance(value, dict):
                    for group, inner in value.items():
                        if isinstance(inner, dict):
                            for key, number in inner.items():
                                yield mode, section, metric, f"{group}.{key}", number
                        else:
                            yield mode, section, metric, group, inner
                else:
                    yield mode, section, metric, "", value


def write_csv(folder, report, events, jobs):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    with (folder / "summary.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(("mode", "section", "metric", "group", "value"))
        writer.writerows(flatten(report))
    with (folder / "events.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(("id", "kind", "time", "visit_id", "job_id", "origin", "mode", "data"))
        for e in events:
            writer.writerow((e["id"], e["kind"], datetime.fromtimestamp(e["at"]).isoformat(timespec="milliseconds"),
                             e["visit_id"] or "", e["job_id"] or "", e["origin"], e["mode"],
                             json.dumps(e["data"], sort_keys=True)))
    with (folder / "jobs.csv").open("w", newline="", encoding="utf-8") as output:
        names = list(jobs[0]) if jobs else ["id"]
        writer = csv.DictWriter(output, fieldnames=names)
        writer.writeheader()
        writer.writerows(jobs)
    for name in ("summary.csv", "events.csv", "jobs.csv"):
        try:
            os.chmod(folder / name, 0o600)
        except OSError:
            pass
    return folder


def verify(data_root):
    path = Path(data_root) / "analytics.sqlite3"
    events = load_events(path, 0, time.time() + 86_400)
    problems = []
    styles = {e["data"]["style"] for e in events if "style" in e["data"]}
    for e in events:
        if e["kind"] not in KINDS:
            problems.append(f"{e['id']}: unknown kind {e['kind']}")
            continue
        raw = dict(e["data"])
        if clean(e["kind"], raw, styles) != raw:
            problems.append(f"{e['id']}: fields outside the allowlist")
    ids = [e["id"] for e in events]
    duplicates = len(ids) - len(set(ids))
    return {"events": len(events), "kinds": dict(Counter(e["kind"] for e in events)),
            "duplicate_ids": duplicates, "allowlist_problems": problems[:20], "ok": not problems and not duplicates}


def text(report):
    lines = [f"Custom Katte kiosk analytics | generated {report['generated']} | "
             f"{report['since'] or 'start'} to {report['until'] or 'today'}"]
    for mode, sections in report["modes"].items():
        lines.append(f"\n===== {mode.upper()} (not combined with the other mode) =====")
        for section, metrics in sections.items():
            lines.append(f"\n-- {section}")
            for metric, value in metrics.items():
                lines.append(f"{metric}: {json.dumps(value, sort_keys=True)}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--since", help="first local date, YYYY-MM-DD")
    parser.add_argument("--until", help="last local date, YYYY-MM-DD (inclusive)")
    parser.add_argument("--data-dir", type=Path, help="kiosk data folder (default: KIOSK_DATA_DIR)")
    parser.add_argument("--csv", nargs="?", const="", metavar="FOLDER", help="write summary/events/jobs CSV files")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument("--verify", action="store_true", help="check stored events against the allowlist")
    parser.add_argument("--prune", action="store_true", help="delete events older than the retention period now")
    args = parser.parse_args(argv)
    root = args.data_dir or default_data_root()
    if args.prune:
        print(f"Removed {prune(root / 'analytics.sqlite3', retention_days())} events older than {retention_days()} days.")
    if args.verify:
        result = verify(root)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    report, events, jobs = build(root, args.since, args.until)
    print(json.dumps(report, indent=2) if args.json else text(report))
    if args.csv is not None:
        folder = Path(args.csv) if args.csv else root / "analytics-exports" / datetime.now().strftime("%Y%m%d-%H%M%S")
        print(f"\nCSV written to {write_csv(folder, report, events, jobs)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
