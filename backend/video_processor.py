import subprocess
from pathlib import Path
from datetime import datetime


class VideoProcessor:
    def __init__(self, processed_dir: Path):
        self.processed_dir = processed_dir
        self.processed_dir.mkdir(exist_ok=True)

    def _run(self, cmd, timeout=600):
        print("🎬 FFmpeg:", " ".join(cmd[:8]))
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if res.returncode != 0:
            raise RuntimeError(res.stderr[-1000:])
        return res

    def process_single(self, input_path: Path, start_time=None, end_time=None,
                       aspect_ratio="9:16", speed=1.0) -> Path:
        sizes = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
        w, h = sizes.get(aspect_ratio, (1080, 1920))
        out = self.processed_dir / f"single_{datetime.now():%Y%m%d_%H%M%S}_{input_path.stem}.mp4"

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
        if speed != 1.0:
            filters.append(f"setpts={1/speed}*PTS")

        cmd += ["-vf", ",".join(filters)]
        if speed != 1.0:
            cmd += ["-af", f"atempo={min(max(speed, 0.5), 2.0)}"]

        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                "-c:a", "aac", "-pix_fmt", "yuv420p", str(out)]
        self._run(cmd)
        return out

    def montage(self, video_paths: list, music_path: Path = None,
                music_volume=0.35, keep_original_audio=False,
                width=1080, height=1920, fps=30) -> Path:
        if not video_paths:
            raise ValueError("No videos")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        final = self.processed_dir / f"montage_{stamp}.mp4"

        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            normalized = []
            for i, src in enumerate(video_paths):
                n = tmp / f"norm_{i:03d}.mp4"
                vf = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={fps}"
                cmd = ["ffmpeg", "-y", "-i", str(src), "-vf", vf,
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                       "-c:a", "aac", "-pix_fmt", "yuv420p", str(n)]
                self._run(cmd)
                normalized.append(n)

            if len(normalized) == 1:
                merged = tmp / "merged.mp4"
                normalized[0].rename(merged)
            else:
                merged = tmp / "merged.mp4"
                list_file = tmp / "list.txt"
                with open(list_file, "w") as f:
                    f.write("ffconcat version 1.0\n")
                    for p in normalized:
                        f.write(f"file '{str(p).replace(chr(92), '/')}'\n")
                cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                       "-i", str(list_file), "-c", "copy", str(merged)]
                self._run(cmd)

            if music_path and music_path.exists():
                if keep_original_audio:
                    fc = f"[1:a]volume={music_volume}[m];[0:a][m]amix=inputs=2:duration=first[a]"
                    cmd = ["ffmpeg", "-y", "-i", str(merged), "-stream_loop", "-1",
                           "-i", str(music_path), "-filter_complex", fc,
                           "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
                           "-shortest", str(final)]
                else:
                    fc = f"[1:a]volume={music_volume}[m]"
                    cmd = ["ffmpeg", "-y", "-i", str(merged), "-stream_loop", "-1",
                           "-i", str(music_path), "-filter_complex", fc,
                           "-map", "0:v", "-map", "[m]", "-c:v", "copy", "-c:a", "aac",
                           "-shortest", str(final)]
                self._run(cmd)
            else:
                cmd = ["ffmpeg", "-y", "-i", str(merged), "-c", "copy", str(final)]
                self._run(cmd)
        return final