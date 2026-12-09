"""
Модуль обработки видео через FFmpeg.
Поддерживает: обрезку, форматы, музыку, mute original.
"""
import subprocess
import tempfile
from pathlib import Path
from datetime import datetime


class VideoProcessor:
    def __init__(self, processed_dir: Path):
        self.processed_dir = processed_dir
        self.processed_dir.mkdir(exist_ok=True)

    def _run(self, cmd, timeout=600):
        print("🎬 FFmpeg:", " ".join(cmd[:8]), "...")
        try:
            res = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout,
                encoding="utf-8", errors="replace"
            )
            if res.returncode != 0:
                raise RuntimeError(res.stderr[-2000:])
            return res
        except FileNotFoundError:
            raise RuntimeError("FFmpeg не найден. Проверь PATH (ffmpeg -version).")

    def _normalize(self, src: Path, dst: Path,
                   width=1080, height=1920, fps=30):
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={fps}"
        )
        cmd = [
            "ffmpeg", "-y", "-i", str(src),
            "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "128k",
            "-pix_fmt", "yuv420p",
            str(dst)
        ]
        self._run(cmd)

    def _concat(self, parts: list, dst: Path):
        list_file = dst.with_suffix(".txt")
        with open(list_file, "w", encoding="utf-8") as f:
            f.write("ffconcat version 1.0\n")
            for p in parts:
                safe = str(p).replace("\\", "/")
                f.write(f"file '{safe}'\n")
        cmd = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-c", "copy", str(dst)
        ]
        self._run(cmd)
        list_file.unlink(missing_ok=True)

    def _overlay_music(self, video: Path, music: Path, dst: Path,
                       music_volume=0.35, music_offset=0.0,
                       keep_original_audio=False):
        """Накладывает музыку с задержкой и регулировкой громкости."""
        if keep_original_audio:
            # Микшируем оригинальный звук + музыку
            if music_offset >= 0:
                filter_complex = (
                    f"[1:a]adelay={int(music_offset*1000)}|{int(music_offset*1000)},"
                    f"volume={music_volume}[m];"
                    f"[0:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]"
                )
            else:
                filter_complex = (
                    f"[1:a]atrim=start={-music_offset},asetpts=PTS-STARTPTS,"
                    f"volume={music_volume}[m];"
                    f"[0:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]"
                )
            cmd = [
                "ffmpeg", "-y",
                "-i", str(video),
                "-stream_loop", "-1", "-i", str(music),
                "-filter_complex", filter_complex,
                "-map", "0:v", "-map", "[a]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                "-shortest", str(dst)
            ]
        else:
            # Только музыка, без оригинального звука
            if music_offset >= 0:
                filter_complex = (
                    f"[1:a]adelay={int(music_offset*1000)}|{int(music_offset*1000)},"
                    f"volume={music_volume}[m]"
                )
            else:
                filter_complex = (
                    f"[1:a]atrim=start={-music_offset},asetpts=PTS-STARTPTS,"
                    f"volume={music_volume}[m]"
                )
            cmd = [
                "ffmpeg", "-y",
                "-i", str(video),
                "-stream_loop", "-1", "-i", str(music),
                "-filter_complex", filter_complex,
                "-map", "0:v", "-map", "[m]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                "-shortest", str(dst)
            ]
        self._run(cmd)

    def process_single(self, input_path: Path,
                       start_time=None, end_time=None,
                       aspect_ratio="9:16",
                       music_path: Path = None,
                       music_volume: float = 0.35,
                       music_offset: float = 0.0,
                       mute_original: bool = False) -> Path:
        """
        Обработка одного видео с возможностью наложения музыки.
        """
        sizes = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
        w, h = sizes.get(aspect_ratio, (1080, 1920))

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = self.processed_dir / f"single_{stamp}_{input_path.stem}.mp4"

        # Шаг 1: Обрезка + ресайз + (опционально) без звука
        temp = self.processed_dir / f"temp_{stamp}_{input_path.stem}.mp4"

        cmd = ["ffmpeg", "-y"]
        if start_time is not None:
            cmd += ["-ss", str(start_time)]
        if end_time is not None:
            cmd += ["-to", str(end_time)]
        cmd += ["-i", str(input_path)]

        filters = [
            f"scale={w}:{h}:force_original_aspect_ratio=decrease",
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black",
            "setsar=1"
        ]
        cmd += ["-vf", ",".join(filters)]

        if mute_original:
            cmd += ["-an"]  # убираем оригинальный звук
        else:
            cmd += ["-c:a", "aac", "-b:a", "128k"]

        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                "-pix_fmt", "yuv420p", str(temp)]
        self._run(cmd)

        # Шаг 2: Накладываем музыку (если есть)
        if music_path and music_path.exists():
            self._overlay_music(
                video=temp,
                music=music_path,
                dst=out,
                music_volume=music_volume,
                music_offset=music_offset,
                keep_original_audio=not mute_original
            )
            temp.unlink(missing_ok=True)
        else:
            # Просто переименовываем temp → out
            temp.rename(out)

        return out

    def montage(self, video_paths: list,
                music_path: Path = None,
                music_volume=0.35,
                keep_original_audio=False,
                width=1080, height=1920, fps=30) -> Path:
        if not video_paths:
            raise ValueError("Нет видео для монтажа")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        final = self.processed_dir / f"montage_{stamp}.mp4"
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            normalized = []
            for i, src in enumerate(video_paths):
                n = tmp / f"norm_{i:03d}.mp4"
                self._normalize(src, n, width, height, fps)
                normalized.append(n)
            if len(normalized) == 1:
                merged = tmp / "merged.mp4"
                normalized[0].rename(merged)
            else:
                merged = tmp / "merged.mp4"
                self._concat(normalized, merged)
            if music_path and music_path.exists():
                self._overlay_music(merged, music_path, final,
                                    music_volume, 0.0, keep_original_audio)
            else:
                cmd = ["ffmpeg", "-y", "-i", str(merged), "-c", "copy", str(final)]
                self._run(cmd)
        return final