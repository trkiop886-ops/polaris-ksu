#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""inject_boot.py —— 把新的内核镜像（Image.gz-dtb）塞进原厂 boot.img，生成可直接
`fastboot flash boot` 的镜像。支持 header v0 / v1 / v2（polaris 是 v1，A-only）。

用法:
    python3 tools/inject_boot.py base/boot.img Image.gz-dtb dist/boot-polaris-sukisu.img

说明:
  * 只替换 kernel 段，ramdisk / second / recovery_dtbo / dtb 段原样保留，
    所以 LineageOS 的 first-stage init、cmdline、页面大小都不变。
  * 末尾的 AVB footer 不会写回新镜像：本 ROM 的 vbmeta 已把 verification 关掉，
    校验不会再比对 boot 的 hash；若刷到未改 vbmeta 的官方包上会进不去系统。
"""
import hashlib
import struct
import sys

HDR_FIXED = 8 + 7 * 4  # magic + 7 u32


def align(n, page):
    return (n + page - 1) // page * page


def parse_header(hdr):
    if hdr[:8] != b'ANDROID!':
        sys.exit('not an Android boot image (magic=%r)' % hdr[:8])
    (ks, ka, rs, ra, ss, sa, tags) = struct.unpack('<7I', hdr[8:36])
    page = struct.unpack('<I', hdr[36:40])[0]
    hv = struct.unpack('<I', hdr[40:44])[0]
    if page not in (2048, 4096, 8192, 16384):
        sys.exit('unexpected page_size %d' % page)
    dtbo_size = dtb_size = 0
    if hv >= 1:
        dtbo_size = struct.unpack('<I', hdr[1632:1636])[0]
        dtb_size = struct.unpack('<I', hdr[1648:1652])[0]
    if hv >= 3:
        sys.exit('header v3 (vendor_boot) not supported — use the AnyKernel3 zip instead')
    return dict(ks=ks, rs=rs, ss=ss, page=page, hv=hv,
                dtbo=dtbo_size, dtb=dtb_size)


def split(d, h):
    p = h['page']
    off = p
    out = {}
    for name, size in (('kernel', h['ks']), ('ramdisk', h['rs']), ('second', h['ss']),
                       ('dtbo', h['dtbo']), ('dtb', h['dtb'])):
        out[name] = d[off:off + size]
        off += align(size, p)
    out['tail_off'] = off
    return out


def build(base, kernel, h):
    p = h['page']
    hdr = bytearray(base[:p])
    struct.pack_into('<I', hdr, 8, len(kernel))          # kernel_size
    if len(hdr) >= 608:
        digest = hashlib.sha1(kernel + h['sec']['ramdisk'] + h['sec']['second']).digest()
        hdr[576:596] = digest                             # legacy id field
    img = bytearray(hdr)
    for name in ('kernel', 'ramdisk', 'second', 'dtbo', 'dtb'):
        blob = kernel if name == 'kernel' else h['sec'][name]
        if not blob:
            continue
        img += blob
        img += b'\x00' * (align(len(blob), p) - len(blob))
    return bytes(img)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    base_path, kern_path, out_path = sys.argv[1:4]
    base = open(base_path, 'rb').read()
    kernel = open(kern_path, 'rb').read()
    h = parse_header(base[:2048])
    h['sec'] = split(base, h)
    print('base      : %s (%d B, header v%d, page %d)' % (base_path, len(base), h['hv'], h['page']))
    print('  kernel  : %d B' % h['ks'])
    print('  ramdisk : %d B' % h['rs'])
    print('  second  : %d B, recovery_dtbo: %d B, dtb: %d B' % (h['ss'], h['dtbo'], h['dtb']))
    print('new kernel: %d B (%+d)' % (len(kernel), len(kernel) - h['ks']))
    if h['page'] and align(len(kernel), h['page']) > align(64 << 20, h['page']):
        sys.exit('kernel too large for a 64 MiB boot partition')

    out = build(base, kernel, h)
    open(out_path, 'wb').write(out)

    # ---- read back and verify
    rb = open(out_path, 'rb').read()
    h2 = parse_header(rb[:2048])
    s2 = split(rb, h2)
    ok = (s2['kernel'] == kernel and s2['ramdisk'] == h['sec']['ramdisk']
          and h2['rs'] == h['rs'] and h2['hv'] == h['hv'])
    print('output    : %s (%d B)' % (out_path, len(rb)))
    print('verify    : kernel=%s ramdisk=%s header=%s' % (
        'OK' if s2['kernel'] == kernel else 'FAIL',
        'OK' if s2['ramdisk'] == h['sec']['ramdisk'] else 'FAIL',
        'OK' if (h2['hv'] == h['hv'] and h2['page'] == h['page']) else 'FAIL'))
    if not ok:
        sys.exit(1)
    print('sha256    : %s' % hashlib.sha256(rb).hexdigest())


if __name__ == '__main__':
    main()
