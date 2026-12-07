"""Copy selected pages of a SCANNED PDF (one JPEG image per page) into a new PDF.

Usage: python -I tools/pdf_scan_pages.py <source.pdf> <target.pdf> <page,page,...>   (1-based)
The source file is only read. Image data (DCT/JPEG) is copied byte-for-byte; MediaBox and /Rotate
of each page are preserved. Refuses PDFs whose pages are not a single DCT image (use a real PDF tool then).
"""
import hashlib
import os
import re
import sys


def obj(data, num):
    m = re.search(rb"(?<!\d)%d 0 obj\s*(.*?)endobj" % num, data, re.S)
    if not m:
        sys.exit(f"object {num} not found")
    return m.group(1)


def ref(body, key):
    m = re.search(rb"/" + key + rb"\s*(\[\s*)?(\d+)\s+0\s+R", body)
    return int(m.group(2)) if m else None


def page_image(data, page_num):
    page = obj(data, page_num)
    res = obj(data, ref(page, b"Resources"))
    im = ref(res, b"Im0")
    if im is None:
        sys.exit("unsupported page: no /Im0 image")
    body = obj(data, im)
    head, _, rest = body.partition(b"stream")
    if b"/DCTDecode" not in head:
        sys.exit("unsupported page: image is not DCT/JPEG")
    rest = rest.lstrip(b"\r\n")
    raw = rest[:rest.rindex(b"endstream")].rstrip(b"\r\n")
    w = int(re.search(rb"/Width\s+(\d+)", head).group(1))
    h = int(re.search(rb"/Height\s+(\d+)", head).group(1))
    cs = re.search(rb"/ColorSpace\s*/(\w+)", head).group(1).decode()
    mb = re.search(rb"/MediaBox\s*\[([^\]]+)\]", page).group(1).split()
    rot = re.search(rb"/Rotate\s+(\d+)", page)
    return {"raw": raw, "w": w, "h": h, "cs": cs, "mb": [float(x) for x in mb], "rotate": int(rot.group(1)) if rot else 0}


def main(src, dst, pages):
    data = open(src, "rb").read()
    kids = re.search(rb"/Type\s*/Pages.*?/Kids\s*\[([^\]]+)\]", data, re.S).group(1)
    page_nums = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", kids)]
    imgs = [page_image(data, page_nums[p - 1]) for p in pages]

    objs = []  # list of bytes, object i+1
    def add(b):
        objs.append(b); return len(objs)
    catalog = add(b"")
    pages_id = add(b"")
    kid_ids = []
    for im in imgs:
        x0, y0, x1, y1 = im["mb"]
        img_id = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /BitsPerComponent 8 /ColorSpace /%s "
                     b"/Filter /DCTDecode /Length %d >>\nstream\n" % (im["w"], im["h"], im["cs"].encode(), len(im["raw"]))
                     + im["raw"] + b"\nendstream")
        content = b"q %.3f 0 0 %.3f %.3f %.3f cm /Im0 Do Q" % (x1 - x0, y1 - y0, x0, y0)
        c_id = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        kid_ids.append(add(b"<< /Type /Page /Parent %d 0 R /Rotate %d /MediaBox [%.3f %.3f %.3f %.3f] "
                           b"/Resources << /XObject << /Im0 %d 0 R >> /ProcSet [/PDF /ImageC] >> /Contents %d 0 R >>"
                           % (pages_id, im["rotate"], x0, y0, x1, y1, img_id, c_id)))
    objs[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
    objs[pages_id - 1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kid_ids), b" ".join(b"%d 0 R" % k for k in kid_ids))

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, b in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + b + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, xref)
    if os.path.abspath(dst) == os.path.abspath(src):
        sys.exit("refusing to overwrite the source")
    open(dst, "wb").write(out)
    for p, im in zip(pages, imgs):
        print(f"page {p}: {im['w']}x{im['h']} {im['cs']} rotate={im['rotate']} jpeg_sha256={hashlib.sha256(im['raw']).hexdigest()[:16]}")
    print(f"written {dst} ({len(out)} bytes)")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2], [int(x) for x in sys.argv[3].split(",")])
