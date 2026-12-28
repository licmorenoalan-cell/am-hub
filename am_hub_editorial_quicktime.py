"""Bounded, local envelope check for conventional self-contained MOV videos.

This is not a media decoder or transcoder. Keep the original bytes and MIME;
browser codec support remains independent. Reject external reference movies,
fragmented/unknown structures and inconsistent sample tables rather than
guessing or relabeling a QuickTime file as MP4.
"""
from struct import error as StructError, unpack_from

MAX_QUICKTIME_BYTES = 25 * 1024 * 1024
MAX_BOXES = 4096
MAX_SAMPLES = 250_000
QUICKTIME_MIME = "video/quicktime"
VIDEO_CODECS = {
    b"avc1", b"avc3", b"hvc1", b"hev1", b"mp4v", b"jpeg", b"mjpa", b"mjpb",
    b"apch", b"apcn", b"apcs", b"apco", b"ap4h", b"ap4x", b"aprn", b"aprh",
    b"dvcp", b"dvc ", b"dvpp", b"dvh1", b"dvhe", b"av01", b"vp09",
    b"raw ", b"rle ",
}


def _need(ok):
    if not ok:
        raise ValueError("quicktime_unverified")


def _u32(raw, at):
    return unpack_from(">I", raw, at)[0]


def _u64(raw, at):
    return unpack_from(">Q", raw, at)[0]


def quicktime_brand(payload):
    """Recognize a declared QuickTime brand without treating it as validity."""
    if len(payload) < 16 or payload[4:8] != b"ftyp":
        return False
    size = _u32(payload, 0)
    header = 8
    if size == 1 and len(payload) >= 24:
        size, header = _u64(payload, 8), 16
    end = min(size, len(payload))
    if end < header + 8:
        return False
    return (payload[header:header+4] == b"qt  " or
            any(payload[i:i+4] == b"qt  " for i in range(header+8, min(end, header+256)-3, 4)))


class _Reader:
    def __init__(self, raw):
        self.raw = raw
        self.box_count = 0

    def boxes(self, lo, hi, *, top=False):
        result = []
        while lo < hi:
            _need(hi-lo >= 8)
            size, kind = unpack_from(">I4s", self.raw, lo)
            header = 8
            if size == 1:
                _need(hi-lo >= 16)
                size, header = _u64(self.raw, lo+8), 16
            elif size == 0:
                _need(top and kind == b"mdat")
                size = hi-lo
            _need(header <= size <= hi-lo)
            self.box_count += 1
            _need(self.box_count <= MAX_BOXES)
            result.append((kind, lo+header, lo+size))
            lo += size
        return result

    def one(self, boxes, kind):
        matches = [(lo, hi) for k, lo, hi in boxes if k == kind]
        _need(len(matches) == 1)
        return matches[0]

    def children(self, boxes, kind):
        return self.boxes(*self.one(boxes, kind))

    def full_entries(self, box, width):
        lo, hi = box
        _need(hi-lo >= 8 and self.raw[lo:lo+4] == b"\0"*4)
        count = _u32(self.raw, lo+4)
        _need(0 < count <= MAX_SAMPLES and hi-lo == 8+count*width)
        return count, lo+8

    def references(self, media):
        ref = self.one(self.children(media, b"dinf"), b"dref")
        lo, hi = ref
        _need(hi-lo >= 8 and self.raw[lo:lo+4] == b"\0"*4)
        entries = self.boxes(lo+8, hi)
        _need(0 < len(entries) == _u32(self.raw, lo+4))
        for kind, start, end in entries:
            # Full box with the self-contained flag and no URL/path payload.
            _need(kind in (b"url ", b"alis") and end-start == 4
                  and self.raw[start:end] == b"\0\0\0\1")
        return len(entries)

    def track(self, track, ranges):
        self.one(track, b"tkhd")
        mdia = self.children(track, b"mdia")
        self.one(mdia, b"mdhd")
        lo, hi = self.one(mdia, b"hdlr")
        _need(hi-lo >= 24)
        video = self.raw[lo+8:lo+12] == b"vide"
        minf = self.children(mdia, b"minf")
        refs = self.references(minf)
        tables = self.children(minf, b"stbl")
        lo, hi = self.one(tables, b"stsd")
        _need(hi-lo >= 8 and self.raw[lo:lo+4] == b"\0"*4)
        descriptions = self.boxes(lo+8, hi)
        _need(0 < len(descriptions) == _u32(self.raw, lo+4))
        for kind, start, end in descriptions:
            _need(end-start >= 8 and 1 <= unpack_from(">H", self.raw, start+6)[0] <= refs)
            if video:
                _need(kind in VIDEO_CODECS and end-start >= 78)
                width, height = unpack_from(">HH", self.raw, start+24)
                _need(0 < width <= 16384 and 0 < height <= 16384)
        # Check all tracks' sample bytes (not just video): no offsets into
        # metadata, outside the upload or into an external referenced file.
        lo, hi = self.one(tables, b"stsz")
        _need(hi-lo >= 12 and self.raw[lo:lo+4] == b"\0"*4)
        fixed, samples = unpack_from(">II", self.raw, lo+4)
        _need(0 < samples <= MAX_SAMPLES and hi-lo == 12+(0 if fixed else samples*4))
        size_at = lo+12
        if video:
            time_count, time_at = self.full_entries(self.one(tables, b"stts"), 8)
            timed_samples = duration = 0
            for i in range(time_count):
                count, delta = unpack_from(">II", self.raw, time_at+8*i)
                _need(count > 0 and delta > 0)
                timed_samples += count
                duration += count*delta
            _need(timed_samples == samples and duration > 0)
        sc_count, sc_at = self.full_entries(self.one(tables, b"stsc"), 12)
        offset_kind = [kind for kind, _, _ in tables if kind in (b"stco", b"co64")]
        _need(len(offset_kind) == 1)
        offset_width = 4 if offset_kind[0] == b"stco" else 8
        chunks, at = self.full_entries(self.one(tables, offset_kind[0]), offset_width)
        mappings = []
        for i in range(sc_count):
            first, count, desc = unpack_from(">III", self.raw, sc_at+12*i)
            _need((first == 1 if i == 0 else first > mappings[-1][0]) and first <= chunks
                  and 0 < count <= samples and 1 <= desc <= len(descriptions))
            mappings.append((first,count))
        consumed = 0
        mapping = 0
        # Prevent pathological O(chunks * number_of_mdat) work: at most one
        # conventional media-data box is accepted by the envelope check.
        data_lo, data_hi = ranges[0]
        for chunk in range(1,chunks+1):
            if mapping+1 < len(mappings) and mappings[mapping+1][0] == chunk:
                mapping += 1
            count = mappings[mapping][1]
            _need(consumed+count <= samples)
            offset = (_u32 if offset_width == 4 else _u64)(self.raw, at+(chunk-1)*offset_width)
            if fixed:
                total = fixed*count
            else:
                total = 0
                for i in range(consumed,consumed+count):
                    size = _u32(self.raw,size_at+i*4)
                    _need(size > 0)
                    total += size
            _need(total > 0 and data_lo <= offset < data_hi and total <= data_hi-offset)
            consumed += count
        _need(consumed == samples)
        return video


def valid_quicktime(payload):
    try:
        _need(type(payload) is bytes and 0 < len(payload) <= MAX_QUICKTIME_BYTES and quicktime_brand(payload))
        reader = _Reader(payload)
        top = reader.boxes(0,len(payload),top=True)
        _need(top[0][0] == b"ftyp" and all(k in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"uuid")
                                             for k,_,_ in top))
        lo, hi = reader.one(top,b"ftyp")
        _need(8 <= hi-lo <= 256 and (hi-lo)%4 == 0)
        lo, hi = reader.one(top,b"mdat")
        _need(lo < hi)
        movie = reader.children(top,b"moov")
        _need(not any(k in (b"rmra", b"cmov", b"mvex") for k,_,_ in movie))
        reader.one(movie,b"mvhd")
        tracks = [reader.boxes(start,end) for k,start,end in movie if k == b"trak"]
        _need(0 < len(tracks) <= 16)
        # Do not skip validation of audio/timecode tracks after finding video.
        results = [reader.track(track,[(lo,hi)]) for track in tracks]
        return any(results)
    except (ValueError, IndexError, TypeError, OverflowError, StructError):
        return False
