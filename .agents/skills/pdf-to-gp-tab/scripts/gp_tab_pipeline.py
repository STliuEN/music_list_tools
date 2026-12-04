"""Reusable GuitarProMCP (guitarpromcp.p8 v1) builder, validator, sanitizer, and packager.

Library usage (in per-track transcription scripts):
    from gp_tab_pipeline import (
        GUITAR_TUNING, BASS_TUNING, mb, rest, midi_beat, tab_beat, bar, whole_rest, validate_chunk
    )

CLI usage 1 — merge per-track JSON files (recommended one-shot workflow):
    python gp_tab_pipeline.py merge-tracks \
        --base-export base_export.json \
        --track-map "0=fixed_vocal.json,1=fixed_gt1.json,2=fixed_gt2.json,3=fixed_synth.json,4=fixed_piano.json,5=fixed_bass.json,6=fixed_drums.json" \
        --master-bars master_bars.json \
        --out-dir ./import_chunks \
        --max-bytes 70000 \
        [--add-vocal-preview]

CLI usage 2 — merge multi-track batch chunks (for incremental append from a breakpoint):
    python gp_tab_pipeline.py prepare-import \
        --batches batch_1.json batch_2.json \
        --tracks "Vocal,E.Guitar I,E.Guitar II,Other I (Synth.),Other II (Piano),Bass,Drums" \
        --start-bar 20 \
        --out-dir ./import_chunks \
        --max-bytes 70000
"""
from __future__ import annotations

import argparse
import json
from fractions import Fraction
from pathlib import Path
from typing import Any

GUITAR_TUNING = [40, 45, 50, 55, 59, 64]  # string 0=E2 (6th) .. 5=E4 (1st)
BASS_TUNING = [28, 33, 38, 43]            # string 0=E1 (4th) .. 3=G2 (1st)
BASS_5_TUNING = [23, 28, 33, 38, 43]      # 5-string bass B0..G2


def mb(
    section: str | tuple[str, str] | None = None,
    key_acc: int = 0,
    major: bool = True,
    ts: tuple[int, int] = (4, 4),
    double_bar: bool = False,
    repeat_start: bool = False,
    repeat_end: bool = False,
    repeat_count: int = 0,
) -> dict[str, Any]:
    label = f"{'M' if major else 'm'}" + ("#" * key_acc if key_acc >= 0 else "b" * (-key_acc))
    sec_obj = None
    if section is not None:
        sec_obj = {"name": section[0], "text": section[1]} if isinstance(section, tuple) else {"name": section, "text": ""}
    return {
        "alternate_endings": [],
        "directions": [],
        "double_bar": double_bar,
        "free_time": False,
        "key_signature": {"accidentals": key_acc, "major": major, "native_label": label},
        "repeat_count": repeat_count,
        "repeat_end": repeat_end,
        "repeat_start": repeat_start,
        "section": sec_obj,
        "time_signature": {"denominator": ts[1], "numerator": ts[0]},
    }


def _beat_duration(b: dict[str, Any]) -> Fraction:
    base = Fraction(4, b["denominator"])
    dots = b.get("dots", 0)
    if dots == 1:
        base *= Fraction(3, 2)
    elif dots == 2:
        base *= Fraction(7, 4)
    tup = b.get("tuplets", {}).get("primary", {})
    if tup.get("enabled"):
        base *= Fraction(tup["normal"], tup["actual"])
    return base


def rest(denom: int, dots: int = 0, tuplet: tuple[int, int] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"denominator": denom, "rest": True}
    if dots:
        out["dots"] = dots
    if tuplet:
        out["tuplets"] = {"primary": {"actual": tuplet[0], "enabled": True, "normal": tuplet[1]}}
    return out


def midi_beat(
    denom: int,
    midis: list[int],
    dots: int = 0,
    lyric: str | None = None,
    tie_o: bool = False,
    tie_d: bool = False,
    accent: bool = False,
    text: str = "",
    tuplet: tuple[int, int] | None = None,
) -> dict[str, Any]:
    notes = []
    for m in midis:
        n: dict[str, Any] = {"midi": m}
        if tie_o or tie_d:
            tie = {}
            if tie_o:
                tie["origin"] = True
            if tie_d:
                tie["destination"] = True
            n["tie"] = tie
        if accent:
            n["effects"] = {"accent": True}
        notes.append(n)
    out: dict[str, Any] = {"denominator": denom, "notes": notes}
    if dots:
        out["dots"] = dots
    if lyric:
        out["lyrics"] = [{"line": 0, "text": lyric}]
    if text:
        out["text"] = text
    if tuplet:
        out["tuplets"] = {"primary": {"actual": tuplet[0], "enabled": True, "normal": tuplet[1]}}
    return out


def tab_beat(
    denom: int,
    sf_list: list[tuple[int, int]],
    tuning: list[int] = GUITAR_TUNING,
    dots: int = 0,
    tie_o: bool = False,
    tie_d: bool = False,
    pm: bool = False,
    dead: bool = False,
    accent: bool = False,
    text: str = "",
    tuplet: tuple[int, int] | None = None,
) -> dict[str, Any]:
    notes = []
    for s, f in sf_list:
        n: dict[str, Any] = {"string": s, "fret": f}
        if tie_o or tie_d:
            n["midi"] = tuning[s] + f
            tie = {}
            if tie_o:
                tie["origin"] = True
            if tie_d:
                tie["destination"] = True
            n["tie"] = tie
        eff = {}
        if pm:
            eff["palm_mute"] = True
        if dead:
            eff["dead"] = True
        if accent:
            eff["accent"] = True
        if eff:
            n["effects"] = eff
        notes.append(n)
    out: dict[str, Any] = {"denominator": denom, "notes": notes}
    if dots:
        out["dots"] = dots
    if text:
        out["text"] = text
    if tuplet:
        out["tuplets"] = {"primary": {"actual": tuplet[0], "enabled": True, "normal": tuplet[1]}}
    return out


def bar(v0: list[dict[str, Any]], v1: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    voices = [{"beats": v0}]
    if v1:
        voices.append({"beats": v1})
    return {"voices": voices}


def whole_rest() -> dict[str, Any]:
    return bar([rest(1)])


def validate_chunk(chunk: dict[str, Any], expected_bars: int) -> bool:
    mbs = chunk["master_bars"]
    if len(mbs) != expected_bars:
        raise ValueError(f"Expected {expected_bars} master_bars, got {len(mbs)}")
    for tname, tbars in chunk["tracks"].items():
        if len(tbars) != expected_bars:
            raise ValueError(f"Track {tname}: expected {expected_bars} bars, got {len(tbars)}")
        for idx, b in enumerate(tbars):
            ts = mbs[idx]["time_signature"]
            target = Fraction(ts["numerator"] * 4, ts["denominator"])
            for vi, v in enumerate(b["voices"]):
                if not v["beats"]:
                    continue
                total = sum(_beat_duration(bt) for bt in v["beats"])
                if total != target:
                    raise ValueError(f"Track {tname} bar {idx} voice {vi}: duration {total} != {target}")
    return True


def _compact_note(n: dict[str, Any], is_tab: bool, tuning: list[int] | None = None) -> dict[str, Any] | None:
    eff = n.get("effects", {})
    if eff.get("dead"):
        return None
    out: dict[str, Any] = {}
    if is_tab and "string" in n and "fret" in n:
        out["string"] = n["string"]
        out["fret"] = n["fret"]
        if n.get("tie", {}).get("origin") or n.get("tie", {}).get("destination"):
            if "midi" in n:
                out["midi"] = n["midi"]
            elif tuning:
                out["midi"] = tuning[n["string"]] + n["fret"]
    elif "midi" in n:
        out["midi"] = n["midi"]
    else:
        return None
    tie = n.get("tie", {})
    if tie.get("origin") and tie.get("destination"):
        out["tie"] = {"destination": True}
    elif tie.get("origin") or tie.get("destination"):
        out["tie"] = {k: True for k in ("origin", "destination") if tie.get(k)}
    safe_eff = {k: True for k in ("palm_mute", "accent") if eff.get(k)}
    if safe_eff:
        out["effects"] = safe_eff
    return out


def _compact_beat(b: dict[str, Any], is_tab: bool, is_drums: bool = False, tuning: list[int] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"denominator": b["denominator"]}
    if b.get("dots"):
        out["dots"] = b["dots"]
    if b.get("rest"):
        out["rest"] = True
    else:
        kept = [cn for n in b.get("notes", []) if (cn := _compact_note(n, is_tab, tuning)) is not None]
        if kept:
            if is_drums:
                kept.sort(key=lambda x: x["midi"])
            out["notes"] = kept
        else:
            out["rest"] = True
    if not out.get("rest") and b.get("lyrics"):
        out["lyrics"] = [{"line": l.get("line", 0), "text": l["text"].replace('"', "")} for l in b["lyrics"]]
    if b.get("text"):
        out["text"] = b["text"]
    tup = b.get("tuplets", {}).get("primary", {})
    if tup.get("enabled"):
        out["tuplets"] = {"primary": tup}
    return out


def _clean_ties_in_track_slice(bars: list[dict[str, Any]], is_tab: bool) -> None:
    for vi in range(2):
        prev_notes: dict[tuple[Any, ...], dict[str, Any]] = {}
        for b in bars:
            if vi >= len(b["voices"]):
                prev_notes = {}
                continue
            for bt in b["voices"][vi]["beats"]:
                if bt.get("rest") or not bt.get("notes"):
                    for pn in prev_notes.values():
                        if "tie" in pn and "origin" in pn["tie"]:
                            del pn["tie"]["origin"]
                            if not pn["tie"]:
                                del pn["tie"]
                    prev_notes = {}
                    continue
                cur_notes: dict[tuple[Any, ...], dict[str, Any]] = {}
                for n in bt["notes"]:
                    key = ("s", n["string"], n["fret"]) if "string" in n else ("m", n["midi"])
                    cur_notes[key] = n
                    if n.get("tie", {}).get("destination"):
                        if key not in prev_notes or not prev_notes[key].get("tie", {}).get("origin"):
                            del n["tie"]["destination"]
                            if not n["tie"]:
                                del n["tie"]
                if not is_tab:
                    has_dest = any(n.get("tie", {}).get("destination") for n in cur_notes.values())
                    has_untied = any(not n.get("tie", {}).get("destination") for n in cur_notes.values())
                    if has_dest and has_untied:
                        for n in cur_notes.values():
                            if "tie" in n and "destination" in n["tie"]:
                                del n["tie"]["destination"]
                                if not n["tie"]:
                                    del n["tie"]
                for pk, pn in prev_notes.items():
                    if pn.get("tie", {}).get("origin"):
                        if pk not in cur_notes or not cur_notes[pk].get("tie", {}).get("destination"):
                            del pn["tie"]["origin"]
                            if not pn["tie"]:
                                del pn["tie"]
                prev_notes = cur_notes
        for pn in prev_notes.values():
            if "tie" in pn and "origin" in pn["tie"]:
                del pn["tie"]["origin"]
                if not pn["tie"]:
                    del pn["tie"]


def _build_vocal_preview(vocal_bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Optional single-line main melody preview track (highest MIDI note of voice 0 + lyrics)."""
    out = []
    for b in vocal_bars:
        v0 = []
        for bt in b["voices"][0]["beats"]:
            nb = json.loads(json.dumps(bt))
            if not nb.get("rest") and nb.get("notes"):
                nb["notes"] = [max(nb["notes"], key=lambda n: n["midi"])]
            v0.append(nb)
        out.append({"voices": [{"beats": v0}]})
    return out


def _pack_chunks(
    mbs: list[dict[str, Any]],
    compacted_tracks: list[list[dict[str, Any]]],
    is_tab_flags: list[bool],
    out_dir: Path,
    prefix: str,
    max_bytes: int,
    start_bar: int = 0,
    first_chunk_headers: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
    tempo_points: list[dict[str, Any]] | None = None,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    n = len(mbs)
    pos = 0
    idx = 0 if first_chunk_headers is not None else 1
    while pos < n:
        step = 20
        while True:
            end = min(pos + step, n)
            is_replace = first_chunk_headers is not None and pos == 0
            chunk_tracks = []
            for ti in range(len(compacted_tracks)):
                bars = json.loads(json.dumps(compacted_tracks[ti][pos:end]))
                _clean_ties_in_track_slice(bars, is_tab_flags[ti])
                if is_replace:
                    h = first_chunk_headers[ti]
                    stave: dict[str, Any] = {"bars": bars}
                    if h.get("tuning"):
                        stave["tuning"] = h["tuning"]
                    t_obj: dict[str, Any] = {"name": h["name"], "instrument_type": h["instrument_type"], "staves": [stave]}
                    if h.get("short_name"):
                        t_obj["short_name"] = h["short_name"]
                    if "source_track" in h:
                        t_obj["source_track"] = h["source_track"]
                    chunk_tracks.append(t_obj)
                else:
                    chunk_tracks.append({"staves": [{"bars": bars}]})
            spec: dict[str, Any] = {
                "schema": "guitarpromcp.p8",
                "version": 1,
                "master_bars": mbs[pos:end],
                "tracks": chunk_tracks,
            }
            if is_replace:
                if metadata:
                    spec["metadata"] = metadata
                if tempo_points:
                    spec["tempo_points"] = tempo_points
            raw = json.dumps(spec, ensure_ascii=False, separators=(",", ":"))
            if len(raw.encode("utf-8")) <= max_bytes or step <= 4:
                break
            step = max(4, step - 4)
        out_path = out_dir / f"{prefix}_{idx}.json"
        out_path.write_text(raw, encoding="utf-8")
        mode_lbl = "replace" if (first_chunk_headers is not None and pos == 0) else "append"
        print(f"{out_path.name} ({mode_lbl}): global bars {start_bar + pos}..{start_bar + end - 1} ({end - pos} bars, {len(raw.encode('utf-8')):,} bytes)")
        pos = end
        idx += 1


def merge_tracks_cli(args: argparse.Namespace) -> None:
    base_data = json.loads(Path(args.base_export).read_text(encoding="utf-8"))
    base_spec = base_data.get("spec", base_data)
    mb_raw = json.loads(Path(args.master_bars).read_text(encoding="utf-8"))
    mbs_in = mb_raw["master_bars"] if isinstance(mb_raw, dict) else mb_raw

    sections, double_bars, mbs = [], [], []
    for bi, m in enumerate(mbs_in):
        if m.get("section"):
            sections.append({"bar": bi, "section": m["section"]})
        if m.get("double_bar"):
            double_bars.append(bi)
        mbs.append({"time_signature": m["time_signature"], "key_signature": m["key_signature"]})

    track_files: dict[int, Path] = {}
    for item in args.track_map.split(","):
        k, v = item.split("=", 1)
        track_files[int(k.strip())] = Path(v.strip())

    headers, raw_tracks, is_tab_flags, is_drum_flags, tunings = [], [], [], [], []
    for ti, src_t in enumerate(base_spec["tracks"]):
        if ti not in track_files:
            raise ValueError(f"Missing track {ti} ({src_t.get('name')}) in --track-map")
        tdata = json.loads(track_files[ti].read_text(encoding="utf-8"))
        bars = tdata["bars"] if isinstance(tdata, dict) else tdata
        if len(bars) != len(mbs):
            raise ValueError(f"Track {ti}: {len(bars)} bars != {len(mbs)} master_bars")
        h: dict[str, Any] = {"name": src_t["name"], "instrument_type": src_t["instrument_type"]}
        if src_t.get("short_name"):
            h["short_name"] = src_t["short_name"]
        tuning = src_t["staves"][0].get("tuning")
        if tuning:
            h["tuning"] = tuning
        headers.append(h)
        raw_tracks.append(bars)
        is_tab_flags.append(bool(tuning))
        is_drum_flags.append(src_t.get("instrument_type") == "drumKit")
        tunings.append(tuning)

    if args.add_vocal_preview:
        headers.append({"name": "Vocal (Preview)", "short_name": "Voc.P", "instrument_type": "acousticPiano", "source_track": 0})
        raw_tracks.append(_build_vocal_preview(raw_tracks[0]))
        is_tab_flags.append(False)
        is_drum_flags.append(False)
        tunings.append(None)

    compacted = []
    for ti, tbars in enumerate(raw_tracks):
        cbars = []
        for bi, b in enumerate(tbars):
            voices = [
                {"beats": [_compact_beat(bt, is_tab_flags[ti], is_drum_flags[ti], tunings[ti]) for bt in v["beats"]]}
                for vi, v in enumerate(b["voices"][:2])
                if v["beats"] or vi == 0
            ]
            ts = mbs[bi]["time_signature"]
            target = Fraction(ts["numerator"] * 4, ts["denominator"])
            for vi, v in enumerate(voices):
                dur = sum(_beat_duration(bt) for bt in v["beats"])
                if dur != target:
                    raise ValueError(f"Track {ti} bar {bi} v{vi}: {dur} != {target}")
            cbars.append({"voices": voices})
        compacted.append(cbars)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if getattr(args, "single_spec_out", None):
        single_tracks = []
        for ti, cbars in enumerate(compacted):
            t_obj = dict(headers[ti]) if ti < len(headers) else {}
            t_obj["staves"] = [{"bars": cbars}]
            single_tracks.append(t_obj)
        single_spec = {
            "schema": "guitarpromcp.p8",
            "version": 1,
            "master_bars": mbs,
            "tracks": single_tracks,
        }
        if base_spec.get("metadata"):
            single_spec["metadata"] = base_spec["metadata"]
        if base_spec.get("tempo_points"):
            single_spec["tempo_points"] = base_spec["tempo_points"]
        sp = Path(args.single_spec_out)
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps(single_spec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"Wrote single-file spec ({sp.stat().st_size} bytes) to {sp}")
    else:
        _pack_chunks(
            mbs=mbs,
            compacted_tracks=compacted,
            is_tab_flags=is_tab_flags,
            out_dir=out_dir,
            prefix="chunk",
            max_bytes=args.max_bytes,
            first_chunk_headers=headers,
            metadata=base_spec.get("metadata"),
            tempo_points=base_spec.get("tempo_points"),
        )
    (out_dir / "sections_to_apply.json").write_text(
        json.dumps({"sections": sections, "double_bars": double_bars}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Validated {len(compacted)} tracks x {len(mbs)} bars; wrote sections_to_apply.json ({len(sections)} sections)")


def prepare_import_cli(args: argparse.Namespace) -> None:
    track_names = [t.strip() for t in args.tracks.split(",")]
    all_mbs, sections, double_bars = [], [], []
    all_tracks: list[list[dict[str, Any]]] = [[] for _ in track_names]
    global_bar = args.start_bar
    for bp in [Path(p) for p in args.batches]:
        chunk = json.loads(bp.read_text(encoding="utf-8"))
        validate_chunk(chunk, len(chunk["master_bars"]))
        for bi, m in enumerate(chunk["master_bars"]):
            if m.get("section"):
                sections.append({"bar": global_bar + bi, "section": m["section"]})
            if m.get("double_bar"):
                double_bars.append(global_bar + bi)
            all_mbs.append({"time_signature": m["time_signature"], "key_signature": m["key_signature"]})
        global_bar += len(chunk["master_bars"])
        for ti, tname in enumerate(track_names):
            is_tab = any(k in tname.lower() for k in ("guitar", "bass"))
            is_drums = "drum" in tname.lower()
            for b in chunk["tracks"][tname]:
                voices = [
                    {"beats": [_compact_beat(bt, is_tab, is_drums) for bt in v["beats"]]}
                    for vi, v in enumerate(b["voices"][:2])
                    if v["beats"] or vi == 0
                ]
                all_tracks[ti].append({"voices": voices})

    is_tab_flags = [any(k in tn.lower() for k in ("guitar", "bass")) for tn in track_names]
    out_dir = Path(args.out_dir)
    _pack_chunks(all_mbs, all_tracks, is_tab_flags, out_dir, prefix="big", max_bytes=args.max_bytes, start_bar=args.start_bar)
    (out_dir / "sections_to_apply.json").write_text(
        json.dumps({"sections": sections, "double_bars": double_bars}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="GuitarProMCP PDF-to-GP pipeline helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_mt = sub.add_parser("merge-tracks", help="Merge per-track JSONs into <=70KB replace+append chunks")
    p_mt.add_argument("--base-export", required=True, help="Baseline gp_export_json file for track headers/metadata/tempo")
    p_mt.add_argument("--track-map", required=True, help="Comma-separated index=path pairs, e.g. 0=vocal.json,1=gt1.json,...")
    p_mt.add_argument("--master-bars", required=True, help="JSON file with list of master_bars (or {'master_bars': [...]})")
    p_mt.add_argument("--out-dir", required=True)
    p_mt.add_argument("--max-bytes", type=int, default=70000)
    p_mt.add_argument("--add-vocal-preview", action="store_true", help="Optional: add extra single-line Vocal (Preview) track")
    p_mt.add_argument("--single-spec-out", default="", help="Write full song as one UTF-8 JSON for GuitarProMCP spec_path (skips <=70KB chunking)")

    p_prep = sub.add_parser("prepare-import", help="Merge multi-track batch chunks for gp_import_json(append)")
    p_prep.add_argument("--batches", nargs="+", required=True)
    p_prep.add_argument("--tracks", required=True)
    p_prep.add_argument("--start-bar", type=int, default=0)
    p_prep.add_argument("--out-dir", required=True)
    p_prep.add_argument("--max-bytes", type=int, default=70000)

    args = parser.parse_args()
    if args.cmd == "merge-tracks":
        merge_tracks_cli(args)
    else:
        prepare_import_cli(args)


if __name__ == "__main__":
    main()
