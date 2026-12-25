from __future__ import annotations

import io
import struct
import subprocess
import threading
from pathlib import Path

from PIL import Image

from app.core.exif_bridge import subprocess_no_window_kwargs

_MAX_IFD_VISITED = 40
_MAX_TAG_COUNT = 256
_MAX_SCAN_BOX_BYTES = 8 * 1024 * 1024
_EXIF_CACHE_LOCK = threading.Lock()
_EXIF_SUMMARY_CACHE: dict[tuple[str, int, int], str] = {}

_TYPE_SIZES = {
    1: 1,   # BYTE
    2: 1,   # ASCII
    3: 2,   # SHORT
    4: 4,   # LONG
    5: 8,   # RATIONAL
    6: 1,   # SBYTE
    7: 1,   # UNDEFINED
    8: 2,   # SSHORT
    9: 4,   # SLONG
    10: 8,  # SRATIONAL
    11: 4,  # FLOAT
    12: 8,  # DOUBLE
}


def _read_at(fh, offset: int, size: int, file_size: int) -> bytes:
    if offset < 0 or size <= 0 or offset >= file_size:
        return b""
    fh.seek(offset)
    return fh.read(min(size, file_size - offset))


def _unpack_ints(data: bytes, fmt_char: str, endian: str, count: int) -> list[int]:
    unit = 2 if fmt_char in ("H", "h") else (4 if fmt_char in ("I", "i") else 1)
    n = min(count, len(data) // unit)
    if n <= 0:
        return []
    return list(struct.unpack(f"{endian}{n}{fmt_char}", data[: n * unit]))


def _trim_jpeg_payload(buf: bytes) -> bytes | None:
    if len(buf) < 4096 or buf[:3] != b"\xff\xd8\xff":
        return None
    eoi = buf.rfind(b"\xff\xd9")
    if eoi > 256:
        return buf[: eoi + 2]
    return buf


def _scan_tiff_ifds(fh, file_size: int) -> tuple[list[tuple[int, int]], int]:
    """Scan TIFF/EXIF IFDs (IFD0, SubIFDs, Nikon preview, Panasonic tags) for JPEG spans."""
    hdr = _read_at(fh, 0, 16, file_size)
    if len(hdr) < 8:
        return [], 1

    if hdr[:2] == b"II":
        endian = "<"
    elif hdr[:2] == b"MM":
        endian = ">"
    else:
        return [], 1

    magic = struct.unpack(f"{endian}H", hdr[2:4])[0]
    if magic not in (42, 0x55):  # Standard TIFF (42) or Panasonic RW2 (0x55)
        return [], 1
    first_ifd = struct.unpack(f"{endian}I", hdr[4:8])[0]

    candidates: list[tuple[int, int]] = []
    orientation = 1
    visited: set[int] = set()
    queue: list[tuple[int, int]] = [(first_ifd, 0)]  # (ifd_offset, base_offset)

    while queue and len(visited) < _MAX_IFD_VISITED:
        off, base = queue.pop(0)
        if off <= 0 or off >= file_size or off in visited:
            continue
        visited.add(off)

        cnt_bytes = _read_at(fh, off, 2, file_size)
        if len(cnt_bytes) < 2:
            continue
        num_entries = struct.unpack(f"{endian}H", cnt_bytes)[0]
        if num_entries <= 0 or num_entries > _MAX_TAG_COUNT:
            continue

        entries_raw = _read_at(fh, off + 2, num_entries * 12 + 4, file_size)
        if len(entries_raw) < num_entries * 12:
            continue

        tag_values: dict[int, list[int]] = {}
        for i in range(num_entries):
            e_off = i * 12
            tag, ftype, count, val_raw = struct.unpack(
                f"{endian}HHII", entries_raw[e_off : e_off + 12]
            )
            tsize = _TYPE_SIZES.get(ftype, 0)
            if tsize == 0 or count <= 0:
                continue
            total_bytes = tsize * count
            if ftype in (1, 7) and total_bytes >= 4096:
                candidates.append((base + val_raw, total_bytes))
                continue

            val_bytes = entries_raw[e_off + 8 : e_off + 12] if total_bytes <= 4 else _read_at(fh, base + val_raw, min(total_bytes, 4096), file_size)
            if ftype in (3, 4):
                fc = "H" if ftype == 3 else "I"
                tag_values[tag] = _unpack_ints(val_bytes, fc, endian, count)
            elif ftype in (8, 9):
                fc = "h" if ftype == 8 else "i"
                tag_values[tag] = _unpack_ints(val_bytes, fc, endian, count)

        if 0x0112 in tag_values and tag_values[0x0112]:
            ov = tag_values[0x0112][0]
            if 1 <= ov <= 8 and orientation == 1:
                orientation = ov

        # Preview / JPEGInterchangeFormat pairs
        for off_tag, len_tag in ((0x0201, 0x0202), (0x0111, 0x0117), (0x0144, 0x0145)):
            offs = tag_values.get(off_tag)
            lens = tag_values.get(len_tag)
            if offs and lens and len(offs) == 1 and len(lens) == 1:
                p_off, p_len = base + offs[0], lens[0]
                if 4096 <= p_len <= file_size and 0 < p_off < file_size:
                    candidates.append((p_off, p_len))

        # Recurse into SubIFDs (0x014A), ExifIFD (0x8769), Nikon Preview IFD (0x0011)
        for sub_tag in (0x014A, 0x8769, 0x0011):
            for sub_off in tag_values.get(sub_tag, ()):
                if sub_off > 0:
                    queue.append((base + sub_off, base))

        if len(entries_raw) >= num_entries * 12 + 4:
            next_ifd = struct.unpack(
                f"{endian}I", entries_raw[num_entries * 12 : num_entries * 12 + 4]
            )[0]
            if next_ifd > 0:
                queue.append((base + next_ifd, base))

    return candidates, orientation


def _extract_cr3_prvw(fh, file_size: int) -> bytes | None:
    """Scan Canon CR3 ISO-BMFF top-level moov/uuid boxes for PRVW embedded JPEG."""
    visited = 0
    max_boxes = 4096

    def _walk(start: int, end: int, depth: int) -> bytes | None:
        nonlocal visited
        if depth > 4:
            return None
        pos = start
        best: bytes | None = None
        while pos + 8 <= end:
            visited += 1
            if visited > max_boxes:
                break
            hdr = _read_at(fh, pos, 16, file_size)
            if len(hdr) < 8:
                break
            box_size = struct.unpack(">I", hdr[:4])[0]
            box_type = hdr[4:8]
            hdr_len = 8
            if box_size == 1 and len(hdr) >= 16:
                box_size = struct.unpack(">Q", hdr[8:16])[0]
                hdr_len = 16
            elif box_size == 0:
                box_size = end - pos
            if box_size < hdr_len or pos + box_size > end:
                break

            payload_start = pos + hdr_len
            payload_len = box_size - hdr_len
            if box_type == b"PRVW" and 4096 <= payload_len <= _MAX_SCAN_BOX_BYTES:
                data = _read_at(fh, payload_start, payload_len, file_size)
                soi = data.find(b"\xff\xd8\xff")
                if soi >= 0:
                    trimmed = _trim_jpeg_payload(data[soi:])
                    if trimmed is not None and (best is None or len(trimmed) > len(best)):
                        best = trimmed
            elif box_type in (b"moov", b"trak", b"mdia", b"minf", b"uuid"):
                sub_start = payload_start + 16 if box_type == b"uuid" else payload_start
                if sub_start < pos + box_size:
                    hit = _walk(sub_start, pos + box_size, depth + 1)
                    if hit is not None and (best is None or len(hit) > len(best)):
                        best = hit
            pos += box_size
        return best

    return _walk(0, file_size, 0)


def extract_embedded_jpeg_with_orientation(raw_path: Path) -> tuple[bytes, int] | None:
    """Extract largest valid embedded JPEG preview from TIFF-based RAW or Canon CR3 without spawning ExifTool."""
    try:
        st = raw_path.stat()
        file_size = st.st_size
        if file_size < 512:
            return None
        with raw_path.open("rb") as fh:
            head = fh.read(16)
            if len(head) < 12:
                return None

            # Canon CR3 ISO BMFF container
            if head[4:8] == b"ftyp" and b"crx" in head[8:16].lower():
                fh.seek(0)
                cr3_jpg = _extract_cr3_prvw(fh, file_size)
                if cr3_jpg is not None:
                    return cr3_jpg, 1
                return None

            fh.seek(0)
            candidates, orientation = _scan_tiff_ifds(fh, file_size)
            if not candidates:
                return None

            best_large: bytes | None = None
            best_any: bytes | None = None
            # Deduplicate and cap candidates (largest first) to prevent amplification on malformed TIFFs.
            deduped = sorted(
                {(off, length) for off, length in candidates if 4096 <= length <= 24 * 1024 * 1024 and 0 <= off < file_size},
                key=lambda item: item[1],
                reverse=True,
            )[:32]
            for off, length in deduped:
                probe = _read_at(fh, off, 3, file_size)
                if probe != b"\xff\xd8\xff":
                    continue
                raw_buf = _read_at(fh, off, length, file_size)
                trimmed = _trim_jpeg_payload(raw_buf)
                if trimmed is None:
                    continue
                if best_any is None or len(trimmed) > len(best_any):
                    best_any = trimmed
                if len(trimmed) >= 16384 and (best_large is None or len(trimmed) > len(best_large)):
                    best_large = trimmed
                    break

            chosen = best_large or best_any
            if chosen is None:
                return None
            return chosen, orientation
    except OSError:
        return None


def extract_embedded_jpeg(raw_path: Path) -> bytes | None:
    """Extract embedded JPEG bytes cleanly from a RAW file when present."""
    res = extract_embedded_jpeg_with_orientation(raw_path)
    return res[0] if res is not None else None


def _fmt_exposure(val) -> str:
    try:
        if isinstance(val, tuple) and len(val) == 2 and val[1]:
            num, den = float(val[0]), float(val[1])
            sec = num / den
        else:
            sec = float(val)
        if sec <= 0:
            return ""
        if sec >= 1.0:
            return f"{sec:.1f}".rstrip("0").rstrip(".") + "s"
        recip = round(1.0 / sec)
        return f"1/{recip}s" if recip >= 2 else f"{sec:.2f}s"
    except Exception:
        s = str(val).strip()
        return s if s else ""


def _fmt_fnumber(val) -> str:
    try:
        if isinstance(val, tuple) and len(val) == 2 and val[1]:
            f = float(val[0]) / float(val[1])
        else:
            f = float(val)
        if f <= 0:
            return ""
        return f"f/{f:g}"
    except Exception:
        return ""


def _fmt_focal(val) -> str:
    try:
        if isinstance(val, tuple) and len(val) == 2 and val[1]:
            mm = float(val[0]) / float(val[1])
        else:
            mm = float(val)
        if mm <= 0:
            return ""
        return f"{round(mm)}mm" if abs(mm - round(mm)) < 0.2 else f"{mm:.1f}mm"
    except Exception:
        return ""


def _read_pillow_exif_summary(img_source: Path | bytes) -> str:
    try:
        ctx = Image.open(io.BytesIO(img_source)) if isinstance(img_source, (bytes, bytearray)) else Image.open(img_source)
        with ctx as im:
            ex = im.getexif()
            if not ex:
                return ""
            ifd = ex.get_ifd(0x8769) if hasattr(ex, "get_ifd") else {}
            parts: list[str] = []
            sh = _fmt_exposure(ifd.get(0x829A) or ex.get(0x829A))
            ap = _fmt_fnumber(ifd.get(0x829D) or ex.get(0x829D))
            iso = ifd.get(0x8827) or ifd.get(0x8833) or ex.get(0x8827)
            fl = _fmt_focal(ifd.get(0x920A) or ex.get(0x920A))
            model = str(ex.get(0x0110) or "").strip()
            if sh:
                parts.append(sh)
            if ap:
                parts.append(ap)
            if iso:
                iso_v = iso[0] if isinstance(iso, (tuple, list)) and iso else iso
                parts.append(f"ISO {iso_v}")
            if fl:
                parts.append(fl)
            if model:
                parts.append(model)
            return " · ".join(parts)
    except Exception:
        return ""


def read_exif_summary(
    path: Path,
    exiftool_path: Path | None = None,
    companion_paths: tuple[Path, ...] = (),
) -> str:
    """Return concise one-line camera exposure metadata (Shutter · f/ · ISO · Focal · Model), cached."""
    try:
        st = path.stat()
        ck = (str(path).lower(), st.st_mtime_ns, st.st_size)
    except OSError:
        return ""

    with _EXIF_CACHE_LOCK:
        hit = _EXIF_SUMMARY_CACHE.get(ck)
        if hit is not None:
            return hit

    summary = ""
    for cand in (*companion_paths, path):
        if cand.is_file() and cand.suffix.lower() in (".jpg", ".jpeg", ".tif", ".tiff", ".webp"):
            summary = _read_pillow_exif_summary(cand)
            if summary:
                break

    if not summary and path.is_file() and path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
        emb = extract_embedded_jpeg_with_orientation(path)
        if emb is not None:
            summary = _read_pillow_exif_summary(emb[0])

    if not summary and exiftool_path is not None:
        target = next((c for c in (*companion_paths, path) if c.is_file()), path)
        try:
            from app.core.exif_bridge import run_exiftool_stdin

            proc = run_exiftool_stdin(
                exiftool_path,
                ["-fast", "-q", "-T", "-ExposureTime", "-FNumber", "-ISO", "-FocalLength", "-Model"],
                [target],
                timeout=8,
            )
            if proc.returncode <= 1 and proc.stdout.strip():
                cols = [c.strip() for c in proc.stdout.rstrip("\r\n").split("\t")]
                labels: list[str] = []
                if len(cols) >= 1 and cols[0] not in ("", "-"):
                    labels.append(f"{cols[0]}s" if not cols[0].endswith("s") else cols[0])
                if len(cols) >= 2 and cols[1] not in ("", "-"):
                    labels.append(f"f/{cols[1]}" if not cols[1].lower().startswith("f/") else cols[1])
                if len(cols) >= 3 and cols[2] not in ("", "-"):
                    labels.append(f"ISO {cols[2]}")
                if len(cols) >= 4 and cols[3] not in ("", "-"):
                    labels.append(cols[3].replace(" ", ""))
                if len(cols) >= 5 and cols[4] not in ("", "-"):
                    labels.append(cols[4])
                summary = " · ".join(labels)
        except Exception:
            pass

    with _EXIF_CACHE_LOCK:
        if len(_EXIF_SUMMARY_CACHE) > 2000:
            _EXIF_SUMMARY_CACHE.clear()
        _EXIF_SUMMARY_CACHE[ck] = summary
    return summary
