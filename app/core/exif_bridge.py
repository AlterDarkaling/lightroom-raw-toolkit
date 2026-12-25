from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape, unescape as xml_unescape

from app.core.platform_paths import (
    COMPANION_IMAGE_EXTENSIONS,
    DEFAULT_RAW_EXTENSIONS,
    RAW_MIME_TYPES,
)

RATING_PERCENT_MAP: dict[int, int] = {1: 1, 2: 25, 3: 50, 4: 75, 5: 99}


_ALLOWED_ET_HOSTS = frozenset({"exiftool.org", "www.exiftool.org", "sourceforge.net", "downloads.sourceforge.net"})


def subprocess_no_window_kwargs() -> dict[str, object]:
    """Suppress console window flashes when launching subprocesses from GUI on Windows."""
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return {"creationflags": flags}
    return {}


def exiftool_env(exiftool_path: Path | None = None) -> dict[str, str]:
    """Build subprocess environment ensuring relocatable PERL5LIB for bundled macOS/Linux ExifTool."""
    env = os.environ.copy()
    if os.name != "nt" and exiftool_path is not None:
        lib_dir = Path(exiftool_path).resolve().parent / "lib"
        if lib_dir.is_dir():
            existing = env.get("PERL5LIB", "")
            env["PERL5LIB"] = f"{lib_dir}{os.pathsep}{existing}" if existing else str(lib_dir)
    return env


def _format_argfile_path(path: Path) -> str:
    """Format an absolute path safely for ExifTool -@ argfile."""
    s = str(path.resolve()) if not path.is_absolute() else str(path)
    if "\n" in s or "\r" in s:
        raise ValueError(f"Unsupported newline in filename for ExifTool: {s!r}")
    if s.startswith(("-", "#", " ", "\t")):
        esc = s.replace("\\", "\\\\").replace("\t", "\\t")
        return f"#[CSTR]{esc}"
    return s


def run_exiftool_stdin(
    exiftool_path: Path,
    options: list[str],
    paths: list[Path],
    timeout: float = 300.0,
    cancel_flag: Callable[[], bool] | None = None,
    binary_stdout: bool = False,
) -> subprocess.CompletedProcess:
    """Invoke ExifTool via UTF-8 stdin (-@ -) with -- separator and cancel polling."""
    lines = ["-charset", "filename=UTF8", *options, "--"]
    for p in paths:
        lines.append(_format_argfile_path(p))
    payload = ("\n".join(lines) + "\n").encode("utf-8")

    proc = subprocess.Popen(
        [str(exiftool_path), "-@", "-"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=exiftool_env(exiftool_path),
        **subprocess_no_window_kwargs(),
    )
    import time as _time

    deadline = _time.monotonic() + timeout
    out_bytes = b""
    err_bytes = b""
    try:
        assert proc.stdin is not None
        try:
            proc.stdin.write(payload)
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
        if cancel_flag is None:
            out_bytes, err_bytes = proc.communicate(timeout=timeout)
        else:
            # Poll with short slices so cancellation stops hung ExifTool immediately.
            while True:
                if cancel_flag():
                    proc.kill()
                    out_bytes, err_bytes = proc.communicate()
                    raise InterruptedError("ExifTool cancelled")
                rem = deadline - _time.monotonic()
                if rem <= 0:
                    proc.kill()
                    proc.communicate()
                    raise subprocess.TimeoutExpired(proc.args, timeout)
                try:
                    out_bytes, err_bytes = proc.communicate(timeout=min(0.15, rem))
                    break
                except subprocess.TimeoutExpired:
                    continue
    except Exception:
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.communicate(timeout=2)
            except Exception:
                pass
        raise

    if binary_stdout:
        return subprocess.CompletedProcess(proc.args, proc.returncode, out_bytes, err_bytes)
    return subprocess.CompletedProcess(
        proc.args,
        proc.returncode,
        out_bytes.decode("utf-8", errors="replace"),
        err_bytes.decode("utf-8", errors="replace"),
    )


def resolve_exiftool_path(project_root: Path, explicit_path: str | None = None) -> Path | None:
    """Locate exiftool executable across repo tools/, PATH, and macOS Homebrew locations."""
    if explicit_path:
        p = Path(explicit_path)
        return p if p.is_file() else None

    exe_name = "exiftool.exe" if os.name == "nt" else "exiftool"
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.extend([Path(meipass) / "tools" / exe_name, Path(meipass) / exe_name])
        candidates.extend([
            exe_dir / "tools" / exe_name,
            exe_dir / exe_name,
            exe_dir.parent / "Resources" / "tools" / exe_name,
        ])
    candidates.extend([
        Path(project_root) / "tools" / exe_name,
        Path(project_root) / exe_name,
        Path(project_root).parent / exe_name,
    ])
    if os.name == "nt":
        candidates.append(Path(project_root) / "tools" / "exiftool(-k).exe")
    else:
        candidates.extend([
            Path("/opt/homebrew/bin/exiftool"),
            Path("/usr/local/bin/exiftool"),
            Path("/usr/bin/exiftool"),
        ])

    for c in candidates:
        if c.is_file():
            return c

    which_et = shutil.which("exiftool")
    if which_et:
        return Path(which_et)
    return None


def _validate_et_download_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme.lower() != "https":
        raise RuntimeError(f"Refusing non-HTTPS ExifTool download URL: {url}")
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_ET_HOSTS and not host.endswith(".sourceforge.net"):
        raise RuntimeError(f"Refusing untrusted ExifTool download host: {host}")
    return url.strip()


def _safe_extract_zip(zip_path: Path, extract_dir: Path) -> None:
    """Extract ZIP members only if their resolved target remains strictly inside extract_dir."""
    base = extract_dir.resolve()
    base.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            member_path = (base / info.filename).resolve()
            if not member_path.is_relative_to(base):
                raise RuntimeError(f"Unsafe ZIP entry path rejected: {info.filename}")
        zf.extractall(base)


def _fetch_expected_sha256(filename: str) -> str | None:
    """Look up official SHA-256 digest from exiftool.org/checksums.txt when published."""
    try:
        req = urllib.request.Request("https://exiftool.org/checksums.txt", headers={"User-Agent": "curl/8.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            txt = resp.read().decode("utf-8", errors="ignore")
        fn_lower = filename.lower()
        for line in txt.splitlines():
            m = re.match(r"^\s*SHA2-256\(([^)]+)\)\s*=\s*([0-9a-fA-F]{64})\s*$", line)
            if m and m.group(1).strip().lower() == fn_lower:
                return m.group(2).lower()
            m2 = re.match(r"^\s*([0-9a-fA-F]{64})\s+\*?(\S+)\s*$", line)
            if m2 and Path(m2.group(2).strip()).name.lower() == fn_lower:
                return m2.group(1).lower()
    except Exception:
        return None
    return None


def install_exiftool_windows(
    target_dir: Path,
    zip_path: Path | None = None,
    progress_cb: Callable[[str], None] | None = None,
    expected_sha256: str | None = None,
) -> tuple[Path, str]:
    """Download/extract official Windows 64-bit ExifTool archive into target_dir."""
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lrt_et_inst_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        use_zip = zip_path
        dl_name = ""
        if use_zip is None:
            if progress_cb:
                progress_cb("Checking exiftool.org...")
            download_url = ""
            try:
                req = urllib.request.Request("https://exiftool.org/", headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    html = resp.read().decode("utf-8", errors="ignore")
                m = re.search(r'href="(https://[^"]*exiftool[^"]*64\.zip[^"]*)"', html, re.IGNORECASE)
                if m:
                    download_url = _validate_et_download_url(m.group(1))
            except Exception:
                pass
            if not download_url:
                req = urllib.request.Request("https://exiftool.org/ver.txt", headers={"User-Agent": "curl/8.0"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    ver_str = resp.read().decode("utf-8", errors="ignore").strip()
                if not ver_str or not re.match(r"^\d+(\.\d+)+$", ver_str):
                    raise RuntimeError("Failed to read valid ExifTool version from exiftool.org")
                download_url = f"https://sourceforge.net/projects/exiftool/files/exiftool-{ver_str}_64.zip/download"

            download_url = _validate_et_download_url(download_url)
            m_name = re.search(r"(exiftool-[0-9.]+_64\.zip)", download_url, re.IGNORECASE)
            dl_name = m_name.group(1) if m_name else ""

            if progress_cb:
                progress_cb(f"Downloading {download_url}")
            dl_zip = tmp_dir / "exiftool_64.zip"
            dl_req = urllib.request.Request(download_url, headers={"User-Agent": "curl/8.0"})
            with urllib.request.urlopen(dl_req, timeout=120) as resp, dl_zip.open("wb") as fh:
                shutil.copyfileobj(resp, fh)
            if dl_zip.stat().st_size < 102400 or dl_zip.read_bytes()[:2] != b"PK":
                raise RuntimeError("Downloaded ExifTool file is not a valid ZIP archive")

            want_sha = expected_sha256.lower() if expected_sha256 else (_fetch_expected_sha256(dl_name) if dl_name else None)
            if not want_sha:
                raise RuntimeError(f"Could not verify SHA-256 checksum for {dl_name or download_url}")
            got_sha = hashlib.sha256(dl_zip.read_bytes()).hexdigest().lower()
            if got_sha != want_sha:
                raise RuntimeError(f"ExifTool SHA-256 mismatch: expected {want_sha}, got {got_sha}")
            use_zip = dl_zip
        elif expected_sha256:
            got_sha = hashlib.sha256(use_zip.read_bytes()).hexdigest().lower()
            if got_sha != expected_sha256.lower():
                raise RuntimeError(f"ExifTool SHA-256 mismatch: expected {expected_sha256}, got {got_sha}")

        if not use_zip.is_file():
            raise RuntimeError("ExifTool archive not found")
        if use_zip.read_bytes()[:2] != b"PK":
            raise RuntimeError("ExifTool archive is not a valid ZIP file")

        extract_dir = tmp_dir / "extract"
        _safe_extract_zip(use_zip, extract_dir)

        found_exe: Path | None = None
        for pattern in ("exiftool(-k).exe", "exiftool.exe"):
            matches = list(extract_dir.rglob(pattern))
            if matches:
                found_exe = matches[0]
                break
        if found_exe is None:
            raise RuntimeError("exiftool executable not found inside archive")

        dest_exe = target / "exiftool.exe"
        shutil.copy2(found_exe, dest_exe)
        et_files_src = found_exe.parent / "exiftool_files"
        if et_files_src.is_dir():
            et_files_dst = target / "exiftool_files"
            if et_files_dst.exists():
                shutil.rmtree(et_files_dst)
            shutil.copytree(et_files_src, et_files_dst)

        proc = subprocess.run(
            [str(dest_exe), "-ver"],
            capture_output=True,
            text=True,
            timeout=15,
            env=exiftool_env(dest_exe),
            **subprocess_no_window_kwargs(),
        )
        version_str = proc.stdout.strip() if proc.returncode == 0 else "installed"
        return dest_exe, version_str


def merge_rating(current: int | None, new_val: int) -> int:
    """Fail-safe priority: confirmed rated (>=1) > unreadable (-1) > unrated (0)."""
    if current is None:
        return int(new_val)
    cur = int(current)
    nv = int(new_val)
    if cur >= 1 or nv >= 1:
        return max(cur, nv)
    if cur == -1 or nv == -1:
        return -1
    return 0


def _percent_to_stars(pct: int) -> int:
    if pct >= 88:
        return 5
    if pct >= 63:
        return 4
    if pct >= 38:
        return 3
    if pct >= 13:
        return 2
    if pct >= 1:
        return 1
    return 0


def parse_exiftool_rating_obj(
    obj: dict | None,
    protect_color_labels: bool = False,
    protect_edited_xmp: bool = False,
) -> int:
    """Extract normalized star rating (1..5), 0 unrated, or -1 if unreadable/error."""
    if not isinstance(obj, dict):
        return -1
    if obj.get("Error") or obj.get("ExifTool:Error"):
        return -1
    if not (obj.get("FileType") or obj.get("File:FileType")):
        return -1

    best = 0
    for key, val in obj.items():
        if re.search(r"(^|:)(Label|ColorClass)$", key, re.IGNORECASE):
            if protect_color_labels:
                vals = val if isinstance(val, list) else [val]
                for v in vals:
                    s = str(v).strip().lower() if v is not None else ""
                    if s and s not in ("none", "0", "no label"):
                        best = max(best, 1)
            continue
        if re.search(r"(^|:)(HasSettings|HasCrop)$", key, re.IGNORECASE):
            if protect_edited_xmp:
                vals = val if isinstance(val, list) else [val]
                for v in vals:
                    if v is True or str(v).strip().lower() in ("true", "yes", "1"):
                        best = max(best, 1)
            continue
        if not re.search(r"(^|:)(Rating|StarRating|RatingPercent|Pick|PickLabel)$", key):
            continue
        vals = val if isinstance(val, list) else [val]
        for v in vals:
            if v is None:
                continue
            try:
                iv = int(float(str(v).strip()))
            except (TypeError, ValueError):
                continue
            if re.search(r"(^|:)Pick$", key, re.IGNORECASE):
                if iv == 1 and best < 1:
                    best = 1
            elif re.search(r"(^|:)PickLabel$", key, re.IGNORECASE):
                # digiKam / darktable: 3 = Accepted/Picked (0=None, 1=Rejected, 2=Pending)
                if iv == 3 and best < 1:
                    best = 1
            elif re.search(r"(^|:)RatingPercent$", key, re.IGNORECASE):
                mapped = _percent_to_stars(iv)
                if mapped > best:
                    best = mapped
            else:
                if iv >= 1 and iv > best:
                    best = iv
    return best


def get_file_rating_map(
    file_paths: list[Path],
    exiftool_path: Path,
    batch_size: int = 250,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_flag: Callable[[], bool] | None = None,
    protect_color_labels: bool = False,
    protect_edited_xmp: bool = False,
) -> dict[Path, int]:
    """Read star/pick/label ratings for files using ExifTool -fast -json batches."""
    result: dict[Path, int] = {}
    if not file_paths:
        return result

    total = len(file_paths)
    for start in range(0, total, batch_size):
        if cancel_flag and cancel_flag():
            break
        slice_paths = file_paths[start : start + batch_size]
        if progress_cb:
            progress_cb(min(start + len(slice_paths), total), total)

        parsed: list[dict] | None = None
        try:
            proc = run_exiftool_stdin(
                exiftool_path,
                [
                    "-fast",
                    "-q",
                    "-json",
                    "-a",
                    "-G1",
                    "-FileType",
                    "-Rating",
                    "-RatingPercent",
                    "-StarRating",
                    "-Pick",
                    "-PickLabel",
                    "-Label",
                    "-ColorClass",
                    "-HasSettings",
                    "-HasCrop",
                ],
                slice_paths,
                timeout=300,
                cancel_flag=cancel_flag,
            )
            if proc.returncode <= 1 and proc.stdout.strip():
                loaded = json.loads(proc.stdout)
                parsed = loaded if isinstance(loaded, list) else [loaded]
        except InterruptedError:
            break
        except Exception:
            parsed = None

        count_ok = parsed is not None and len(parsed) == len(slice_paths)
        for idx, fp in enumerate(slice_paths):
            if not count_ok:
                result[fp] = -1
            else:
                result[fp] = parse_exiftool_rating_obj(
                    parsed[idx],  # type: ignore[index]
                    protect_color_labels=protect_color_labels,
                    protect_edited_xmp=protect_edited_xmp,
                )

    return result


def sidecar_belongs_to_raw(
    xmp_path: Path, raw_path: Path, folder_files_lower: dict[str, Path]
) -> bool | None:
    """Return True if XMP belongs to raw_path, False if JPG/other, None if unreadable."""
    try:
        text = xmp_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    raw_file = raw_path.name
    raw_ext = raw_path.suffix.lower()
    raw_ext_bare = raw_ext.lstrip(".").upper()
    allowed_mimes = RAW_MIME_TYPES.get(raw_ext, ())

    says_raw = False
    if raw_ext_bare and re.search(rf'SidecarForExtension="{re.escape(raw_ext_bare)}"', text, re.IGNORECASE):
        says_raw = True
    if re.search(rf'RawFileName="{re.escape(xml_escape(raw_file))}"', text, re.IGNORECASE) or re.search(
        rf'RawFileName="{re.escape(raw_file)}"', text, re.IGNORECASE
    ):
        says_raw = True
    for mime in allowed_mimes:
        if re.search(rf'dc:format="{re.escape(mime)}"', text, re.IGNORECASE) or re.search(
            rf"<dc:format>\s*{re.escape(mime)}\s*</dc:format>", text, re.IGNORECASE
        ):
            says_raw = True
            break

    says_other = False
    m = re.search(r'SidecarForExtension="([^"]+)"', text, re.IGNORECASE)
    if m and m.group(1).upper() != raw_ext_bare:
        says_other = True
    m = re.search(r'dc:format="([^"]+)"', text, re.IGNORECASE)
    if m and m.group(1).strip().lower() not in allowed_mimes:
        says_other = True
    m = re.search(r"<dc:format>([^<]+)</dc:format>", text, re.IGNORECASE)
    if m and m.group(1).strip().lower() not in allowed_mimes:
        says_other = True
    m = re.search(r'RawFileName="([^"]+)"', text, re.IGNORECASE)
    if m and not xml_unescape(m.group(1)).lower().endswith(raw_ext):
        says_other = True

    if says_other and not says_raw:
        return False
    if says_raw:
        return True

    base_lower = raw_path.stem.lower()
    for ext in COMPANION_IMAGE_EXTENSIONS:
        if (base_lower + ext) in folder_files_lower:
            return False
    # Multiple RAWs sharing the same stem (e.g. .ARW + .DNG) must not claim a generic .xmp.
    for ext in DEFAULT_RAW_EXTENSIONS:
        if ext != raw_ext and (base_lower + ext) in folder_files_lower:
            return False
    return True


def sidecar_belongs_to_companion(
    xmp_path: Path, img_path: Path, dir_files_lower: dict[str, Path]
) -> bool | None:
    """Return True if XMP is safe for JPG/HEIF sidecar ownership, False if RAW conflict, None if unreadable."""
    try:
        text = xmp_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    img_file = img_path.name
    img_ext_l = img_path.suffix.lower()
    if img_ext_l in (".hif", ".heic"):
        ext_pat = r"(HIF|HEIC)"
        allowed_mimes = ("image/heif", "image/heic")
        ext_end_pat = r"\.(hif|heic)$"
    else:
        ext_pat = r"(JPG|JPEG)"
        allowed_mimes = ("image/jpeg",)
        ext_end_pat = r"\.(jpg|jpeg)$"

    says_img = False
    if re.search(rf'SidecarForExtension="{ext_pat}"', text, re.IGNORECASE):
        says_img = True
    if re.search(rf'RawFileName="{re.escape(xml_escape(img_file))}"', text, re.IGNORECASE) or re.search(
        rf'RawFileName="{re.escape(img_file)}"', text, re.IGNORECASE
    ):
        says_img = True
    for mime in allowed_mimes:
        if re.search(rf'dc:format="{re.escape(mime)}"', text, re.IGNORECASE) or re.search(
            rf"<dc:format>\s*{re.escape(mime)}\s*</dc:format>", text, re.IGNORECASE
        ):
            says_img = True
            break

    says_other = False
    m = re.search(r'SidecarForExtension="([^"]+)"', text, re.IGNORECASE)
    if m and not re.match(rf"^{ext_pat}$", m.group(1), re.IGNORECASE):
        says_other = True
    m = re.search(r'dc:format="([^"]+)"', text, re.IGNORECASE)
    if m and m.group(1).strip().lower() not in allowed_mimes:
        says_other = True
    m = re.search(r"<dc:format>([^<]+)</dc:format>", text, re.IGNORECASE)
    if m and m.group(1).strip().lower() not in allowed_mimes:
        says_other = True
    m = re.search(r'RawFileName="([^"]+)"', text, re.IGNORECASE)
    if m and not re.search(ext_end_pat, xml_unescape(m.group(1)), re.IGNORECASE):
        says_other = True

    if says_other and not says_img:
        return False
    if says_img:
        return True

    base_lower = img_path.stem.lower()
    other_comps = {e for e in COMPANION_IMAGE_EXTENSIONS if e not in ((".hif", ".heic") if img_ext_l in (".hif", ".heic") else (".jpg", ".jpeg"))}
    for ext in list(DEFAULT_RAW_EXTENSIONS) + list(other_comps):
        if (base_lower + ext) in dir_files_lower:
            return False
    return True


def sidecar_belongs_to_jpg(
    xmp_path: Path, jpg_path: Path, dir_files_lower: dict[str, Path]
) -> bool | None:
    """Return True if XMP is safe for JPG sidecar ownership, False if RAW/HIF conflict, None if unreadable."""
    return sidecar_belongs_to_companion(xmp_path, jpg_path, dir_files_lower)


def write_ratings_to_jpgs(
    items_by_rating: dict[int, list[Path]],
    exiftool_path: Path,
    batch_size: int = 500,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_flag: Callable[[], bool] | None = None,
) -> list[tuple[Path, str]]:
    """Embed XMP:Rating, EXIF:Rating, EXIF:RatingPercent into JPGs while preserving mtime (-P)."""
    failures: list[tuple[Path, str]] = []
    total = sum(len(v) for v in items_by_rating.values())
    done = 0

    for rating, paths in sorted(items_by_rating.items()):
        pct = RATING_PERCENT_MAP.get(rating, 0)
        jpg_paths = [p for p in paths if p.suffix.lower() not in (".hif", ".heic")]
        heif_paths = [p for p in paths if p.suffix.lower() in (".hif", ".heic")]
        groups = [
            (jpg_paths, [f"-XMP:Rating={rating}", f"-EXIF:Rating={rating}", f"-EXIF:RatingPercent={pct}"]),
            (heif_paths, [f"-XMP:Rating={rating}", f"-EXIF:Rating={rating}"]),
        ]
        for target_paths, tag_args in groups:
            for start in range(0, len(target_paths), batch_size):
                if cancel_flag and cancel_flag():
                    return failures
                slice_paths = target_paths[start : start + batch_size]
                try:
                    proc = run_exiftool_stdin(
                        exiftool_path,
                        ["-P", "-overwrite_original", *tag_args],
                        slice_paths,
                        timeout=300,
                        cancel_flag=cancel_flag,
                    )
                    if proc.returncode != 0:
                        err = (proc.stderr or proc.stdout or f"exit={proc.returncode}").strip()
                        for p in slice_paths:
                            failures.append((p, err))
                except InterruptedError:
                    return failures
                except Exception as exc:
                    for p in slice_paths:
                        failures.append((p, str(exc)))
                done += len(slice_paths)
                if progress_cb:
                    progress_cb(done, total)

    return failures


def write_xmp_sidecar(
    xmp_path: Path, rating: int, jpg_name: str, is_existing: bool, exiftool_path: Path
) -> None:
    """Create a fresh JPG-owned XMP sidecar or update Rating on an existing JPG-owned XMP."""
    if is_existing:
        proc = run_exiftool_stdin(
            exiftool_path,
            ["-P", "-overwrite_original", f"-XMP:Rating={rating}"],
            [xmp_path],
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or f"exit={proc.returncode}").strip())
        return

    esc_name = xml_escape(jpg_name, {'"': "&quot;"})
    ext_l = Path(jpg_name).suffix.lower()
    ext_bare = ext_l.lstrip(".").upper() or "JPG"
    mime = "image/heif" if ext_l == ".hif" else ("image/heic" if ext_l == ".heic" else "image/jpeg")
    xml = (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Adobe XMP Core 7.0">\n'
        ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '  <rdf:Description rdf:about=""\n'
        '    xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
        '    xmlns:aux="http://ns.adobe.com/exif/1.0/aux/"\n'
        '    xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
        '    xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"\n'
        f'   dc:format="{mime}"\n'
        f'   aux:SidecarForExtension="{ext_bare}"\n'
        f'   crs:RawFileName="{esc_name}"\n'
        f'   xmp:Rating="{int(rating)}"/>\n'
        " </rdf:RDF>\n"
        "</x:xmpmeta>\n"
    )
    xmp_path.write_text(xml, encoding="utf-8")


def write_raw_xmp_rating(
    raw_path: Path,
    rating: int,
    exiftool_path: Path | None = None,
) -> Path:
    """Create or update RAW-owned .xmp sidecar rating (0..5) without altering RAW bytes."""
    r = max(0, min(5, int(rating)))
    folder_files_lower: dict[str, Path] = {}
    try:
        for p in raw_path.parent.iterdir():
            if p.is_file():
                folder_files_lower[p.name.lower()] = p
    except OSError:
        pass

    stem_xmp = folder_files_lower.get(f"{raw_path.stem.lower()}.xmp") or raw_path.with_suffix(".xmp")
    raw_ext_xmp = folder_files_lower.get(f"{raw_path.name.lower()}.xmp") or raw_path.with_name(f"{raw_path.name}.xmp")

    target_xmp = stem_xmp
    if stem_xmp.is_file():
        owns = sidecar_belongs_to_raw(stem_xmp, raw_path, folder_files_lower)
        if owns is False or owns is None:
            target_xmp = raw_ext_xmp

    if target_xmp.is_file():
        if exiftool_path is not None and exiftool_path.is_file():
            proc = run_exiftool_stdin(
                exiftool_path,
                ["-P", "-overwrite_original", f"-XMP:Rating={r}"],
                [target_xmp],
                timeout=30,
            )
            if proc.returncode == 0:
                return target_xmp
            raise RuntimeError((proc.stderr or proc.stdout or f"exit={proc.returncode}").strip())
        # Regex update fallback when ExifTool isn't provided (preserve mtime and validate structure)
        orig_stat = target_xmp.stat()
        txt = target_xmp.read_text(encoding="utf-8")
        if re.search(r'xmp:Rating="[^"]*"', txt):
            new_txt = re.sub(r'xmp:Rating="[^"]*"', f'xmp:Rating="{r}"', txt)
        elif re.search(r"<xmp:Rating>\s*[^<]*\s*</xmp:Rating>", txt):
            new_txt = re.sub(r"<xmp:Rating>\s*[^<]*\s*</xmp:Rating>", f"<xmp:Rating>{r}</xmp:Rating>", txt)
        elif re.search(r"<rdf:Description\b", txt):
            if "xmlns:xmp=" not in txt:
                new_txt = re.sub(
                    r"(<rdf:Description\b[^>]*)(/?>)",
                    rf'\1 xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating="{r}"\2',
                    txt,
                    count=1,
                )
            else:
                new_txt = re.sub(r"(<rdf:Description\b[^>]*)(/?>)", rf'\1 xmp:Rating="{r}"\2', txt, count=1)
        else:
            raise RuntimeError(f"Unsupported XMP structure (missing rdf:Description): {target_xmp}")
        target_xmp.write_text(new_txt, encoding="utf-8")
        try:
            os.utime(target_xmp, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))
        except OSError:
            pass
        return target_xmp

    ext_l = raw_path.suffix.lower()
    ext_bare = ext_l.lstrip(".").upper() or "RAW"
    mimes = RAW_MIME_TYPES.get(ext_l, ())
    mime = mimes[0] if mimes else f"image/x-{ext_bare.lower()}"
    esc_name = xml_escape(raw_path.name, {'"': "&quot;"})
    xml = (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Adobe XMP Core 7.0">\n'
        ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '  <rdf:Description rdf:about=""\n'
        '    xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
        '    xmlns:aux="http://ns.adobe.com/exif/1.0/aux/"\n'
        '    xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
        '    xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"\n'
        f'   dc:format="{mime}"\n'
        f'   aux:SidecarForExtension="{ext_bare}"\n'
        f'   crs:RawFileName="{esc_name}"\n'
        f'   xmp:Rating="{r}"/>\n'
        " </rdf:RDF>\n"
        "</x:xmpmeta>\n"
    )
    target_xmp.write_text(xml, encoding="utf-8")
    return target_xmp
