"""Attachments: what a file is, and what each model can be given of it."""
import json, mimetypes, re, shutil, subprocess, unicodedata
from pathlib import Path

MAX_FILE = 200 * 1024 * 1024
INLINE = 60_000  # characters of a text put into the prompt; a longer one the models open themselves
MAX_IMAGE = 3_500_000
FRAMES = 8
SHOWN = {".png", ".jpg", ".jpeg", ".gif", ".webp"}  # images both models take as they are
KINDS = {
    "image": SHOWN | {".heic", ".heif", ".bmp", ".tif", ".tiff"},
    "audio": {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".aiff"},
    "video": {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"},
    "pdf": {".pdf"},
    "office": {".doc", ".docx", ".rtf", ".odt"},
    "text": set(
        ".txt .md .csv .tsv .json .jsonl .yaml .yml .toml .ini .xml .html .htm .css .js .mjs .ts .tsx .jsx"
        " .py .go .rs .swift .kt .java .c .h .cpp .cs .rb .php .sh .sql .log .srt .vtt .tex .svg .vue".split()
    ),
}
PDF_TEXT = """ObjC.import('PDFKit');
function run(argv){const d=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
return d.isNil()?'':ObjC.unwrap(d.string)||''}"""


def kind(name):
    suffix = Path(name).suffix.lower()
    return next((label for label, group in KINDS.items() if suffix in group), "other")


def safe_name(name, folder):
    """A plain file name that is not taken yet."""
    name = unicodedata.normalize("NFC", name.replace("\\", "/").split("/")[-1])
    name = re.sub(r'[\x00-\x1f<>:"|?*]', "_", name).lstrip(".").strip() or "file"
    stem, suffix = Path(name).stem[:80], Path(name).suffix[:12]
    result, number = stem + suffix, 2
    while (folder / result).exists():
        result, number = f"{stem}-{number}{suffix}", number + 1
    return result


def tool(*cmd, timeout=600):
    """Output of a helper program, or None when it is absent or fails."""
    if not shutil.which(cmd[0]):
        return None
    try:
        done = subprocess.run(
            [str(part) for part in cmd],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def prepare(path):
    """Make the derived files once, right after the upload. They sit in `.<name>/` beside the original."""
    side = path.parent / ("." + path.name)
    side.mkdir(exist_ok=True)
    what = kind(path.name)
    if what == "image":
        if path.suffix.lower() not in SHOWN or path.stat().st_size > MAX_IMAGE:
            target = side / "image.jpg"
            if tool("sips", "-s", "format", "jpeg", "-Z", 2000, path, "--out", target) is None:
                shrink = "scale='min(2000,iw)':-2"
                tool("ffmpeg", "-y", "-i", path, "-vf", shrink, "-frames:v", 1, target)
    elif what in ("audio", "video"):
        tool("ffmpeg", "-y", "-i", path, "-vn", "-ac", 1, "-ar", 16000, side / "sound.wav")
        if what == "video":
            shape = f"fps={FRAMES / duration(path):.6f},scale='min(1000,iw)':-2"
            target = side / "frame-%02d.jpg"
            tool("ffmpeg", "-y", "-i", path, "-vf", shape, "-frames:v", FRAMES, target)
    elif what in ("pdf", "office"):
        if what == "pdf":
            text = tool("pdftotext", "-layout", path, "-")
            text = text or tool("osascript", "-l", "JavaScript", "-e", PDF_TEXT, path)
        else:
            text = tool("textutil", "-convert", "txt", "-stdout", path)
        if text and text.strip():
            (side / "text.txt").write_bytes(text)


def duration(path):
    """Seconds, from what ffmpeg prints about its input: ffprobe is not always installed with it."""
    try:
        shown = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=60,
        ).stderr.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return FRAMES
    found = re.search(r"Duration: (\d+):(\d+):([\d.]+)", shown)
    if not found:
        return FRAMES
    hours, minutes, seconds = found.groups()
    return max(int(hours) * 3600 + int(minutes) * 60 + float(seconds), 0.1)


def describe(path):
    return {"name": path.name, "kind": kind(path.name), "size": path.stat().st_size}


def parts(folder, name, hears, *, text_only=False):
    """The attachment as a model gets it. `hears` says whether this model takes sound."""
    path, side, what = folder / name, folder / ("." + name), kind(name)
    note = f"[Attached file: {name}]"
    if not path.is_file():
        return [("text", note + " The file is no longer there.")]
    if text_only and what in ("image", "audio", "video"):
        return [("text", note + " This participant receives text only. The media is unavailable.")]
    if what == "image":
        ready = side / "image.jpg"
        shown = ready if ready.is_file() else path
        if shown.suffix.lower() in SHOWN and shown.stat().st_size <= MAX_IMAGE:
            return [("text", note), ("image", shown)]
        return [("text", note + " This image could not be converted. Say that you cannot see it.")]
    if what in ("audio", "video"):
        frames, sound = sorted(side.glob("frame-*.jpg")), side / "sound.wav"
        found = [("text", note)]
        if frames:
            found = [("text", f"{note} {len(frames)} frames taken evenly from the video:")]
            found += [("image", frame) for frame in frames]
        if sound.is_file() and hears:
            found += [("text", f"The sound of {name}:"), ("audio", sound)]
        elif sound.is_file() or what == "audio" or not frames:
            deaf = f"You cannot hear or play {name}. Say so."
            found.append(("text", deaf))
        return found
    text = path if what == "text" else side / "text.txt"
    if text.is_file():
        body = text.read_text(encoding="utf-8", errors="replace")
        if len(body) <= INLINE:
            title = json.dumps(name, ensure_ascii=False)
            return [("text", f"{note}\n<file name={title}>\n{body}\n</file>")]
        if text_only:
            return [("text", f"{note} First {INLINE} characters only:\n{body[:INLINE]}")]
        where = text.relative_to(folder)
        long = f"It is long ({len(body)} characters). Read it in the current folder: {where}"
        return [("text", f"{note} {long}")]
    if text_only:
        return [("text", note + " No text available.")]
    lost = "Its text could not be extracted; the file is in the current folder. If you cannot open it, say so."
    return [("text", f"{note} {lost}")]


def mime(name):
    """The type to show a file with in the page; None means it is only downloaded."""
    guess = mimetypes.guess_type(name)[0] or ""
    if kind(name) in ("image", "audio", "video") and "svg" not in guess:
        return guess if guess.split("/")[0] in ("image", "audio", "video") else None
    return None
