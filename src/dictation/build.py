# -*- coding: utf-8 -*-
"""词表 → 音频。对应 SOP 第 6 节。"""
from __future__ import annotations

import random
import time
from pathlib import Path

from . import normalize, tts, wordlist
from .batch import Batch


LABELS = {1: "读一遍", 2: "读两遍", 3: "读三遍"}

# 听写方式：en_zh 英文→中文（默认）；en_only 只读英文；zh_en 中文→英文
MODES = {
    "en_zh": "英文 → 中文",
    "en_only": "只读英文",
    "zh_en": "中文 → 英文",
}

MODE_FILE = {"en_zh": "", "en_only": "听英写英", "zh_en": "听中写英"}


def _parts_for(entries, mapping, gaps, rounds: int, mode: str) -> list[Path]:
    """按听写方式重复 rounds 遍，拼出片段序列。entries 为 (英文, 中文)。"""
    parts: list[Path] = []
    for spoken, meaning in entries:
        en = mapping[(spoken, "en")]
        zh = mapping[(meaning, "zh")] if mode != "en_only" else en

        if mode == "en_only":
            for turn in range(rounds):
                if turn:
                    parts.append(gaps["rounds"])
                parts += [en, gaps["word"]]
        elif mode == "zh_en":
            for turn in range(rounds):
                if turn:
                    parts.append(gaps["rounds"])
                # 中文读完留书写时间，再报英文答案
                parts += [zh, gaps["word"], en]
            parts.append(gaps["word"])
        else:
            for turn in range(rounds):
                if turn:
                    parts.append(gaps["rounds"])
                parts += [en, gaps["en_zh"], zh]
            parts.append(gaps["word"])
    return parts


def _script_line(spoken: str, meaning: str, rounds: int, mode: str) -> str:
    if mode == "en_only":
        return " -> ".join([spoken] * rounds)
    if mode == "zh_en":
        return " -> ".join([meaning, spoken] * rounds)
    return " -> ".join([spoken, meaning] * rounds)


def run(batch: Batch, cfg: dict, name: str | None = None, quiet: bool = False,
        rounds: int | None = None, speed: float = 1.0, mode: str = "en_zh",
        shuffle: bool = False, star_only: bool = False,
        pages: list[str] | None = None, seq_range: tuple[int, int] | None = None,
        gaps_ms: dict | None = None) -> dict:
    if mode not in MODES:
        raise RuntimeError(f"不支持的听写方式：{mode}")

    cfg = dict(cfg)
    if gaps_ms:
        cfg["gaps_ms"] = {**cfg.get("gaps_ms", {}), **gaps_ms}

    rows = wordlist.read(batch.wordlist_path)
    audio_rows = [r for r in rows if r.in_audio]
    if star_only:
        audio_rows = [r for r in audio_rows if r.star]
    if pages:
        wanted = set(pages)
        audio_rows = [r for r in audio_rows if r.source in wanted]
    if seq_range:
        low, high = seq_range
        audio_rows = [r for r in audio_rows if low <= r.seq <= high]
    if shuffle:
        random.shuffle(audio_rows)
    if not audio_rows:
        raise RuntimeError("没有可朗读的词条（检查状态、星标、页码或序号范围）")

    entries = [(tts.say(r.word, cfg), r.meaning) for r in audio_rows]

    started = time.time()
    pairs: list[tuple[str, str]] = []
    for spoken, meaning in entries:
        pairs.append((spoken, "en"))
        if mode != "en_only":
            pairs.append((meaning, "zh"))

    def progress(done: int, total: int) -> None:
        if not quiet:
            print(f"  合成语音 {done}/{total}", end="\r", flush=True)

    mapping = tts.synth_pairs(pairs, batch.cache_dir, cfg, progress=progress, speed=speed)
    if not quiet:
        print(" " * 40, end="\r")
    gaps = tts.prepare_gaps(batch.cache_dir, cfg)

    batch_name = name or batch.name
    batch.out_dir.mkdir(parents=True, exist_ok=True)
    targets = [rounds] if rounds in LABELS else [1, 2]

    outputs: list[tuple[str, str]] = []
    files: list[Path] = []
    for count in targets:
        label = LABELS[count]
        file_part = f"{MODE_FILE[mode]}_{label}" if MODE_FILE[mode] else label
        out = batch.out_dir / f"{batch_name}_{file_part}.mp3"
        size = tts.concat(_parts_for(entries, mapping, gaps, count, mode), out)
        outputs.append((f"{MODES[mode]}，{label}",
                        f"{out.name}（{size / 1024 / 1024:.2f} MB，约 {size / 6000 / 60:.1f} 分钟）"))
        files.append(out)

    script_file = batch.out_dir / f"{batch_name}_脚本.txt"
    repeat = max(targets)
    lines = [_script_line(spoken, meaning, repeat, mode) for spoken, meaning in entries]
    script_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    pronounced = sorted(
        {
            f"{r.word} → {spoken}"
            for r, (spoken, _) in zip(audio_rows, entries)
            if spoken.lower() != r.word.lower()
        }
    )
    info = {
        "count": len(audio_rows),
        "outputs": outputs,
        "files": [str(p) for p in files],
        "script": str(script_file),
        "rounds": max(targets),
        "speed": speed,
        "mode": mode,
        "shuffle": shuffle,
        "seconds": time.time() - started,
        "skipped": len(rows) - len(audio_rows),
        "pronounced": pronounced,
    }
    normalize.append_audio_report(batch.report_path, info)
    return info
