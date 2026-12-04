#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ARK 4.9 compat for SukiSU: source fixes + a small set of safe header shims.

Only well-understood headers are shimmed; anything else that looks missing is
reported but never replaced, because a bogus empty stub can break the whole
kernel build (learned the hard way: include/linux/limits.h -> PATH_MAX).
"""
import os, sys

NL = chr(10)

SHIMS = {
    "linux/compiler_types.h": "#include <linux/compiler.h>" + NL,
    "linux/minmax.h": "#include <linux/kernel.h>" + NL,
    "linux/version.h": "#include <generated/uapi/linux/version.h>" + NL,
    "linux/hex.h": ("#ifndef __ARK_HEX_H" + NL + "#define __ARK_HEX_H" + NL +
                    "#include <linux/types.h>" + NL +
                    "int hex_to_bin(char ch);" + NL +
                    "int hex2bin(u8 *dst, const char *src, size_t count);" + NL +
                    "#endif" + NL),
}

def index_headers(ksrc):
    idx = set()
    for rel in ("include", "arch/arm64/include", "include/generated", "arch/arm64/include/generated"):
        base = os.path.join(ksrc, rel)
        if not os.path.isdir(base):
            continue
        for root, _, files in os.walk(base):
            for f in files:
                idx.add(os.path.relpath(os.path.join(root, f), base).replace(os.sep, "/"))
    return idx

def collect(ksu):
    used = {}
    for root, _, files in os.walk(ksu):
        for f in files:
            if not f.endswith((".c", ".h")):
                continue
            p = os.path.join(root, f)
            for line in open(p, errors="ignore"):
                s = line.strip()
                if s.startswith("#include <linux/") and s.endswith(">"):
                    used.setdefault("linux/" + s[len("#include <linux/"):-1], set()).add(os.path.relpath(p, ksu))
    return used

def uapi_exists(ksrc, name):
    # "linux/foo.h" may live in include/uapi/linux/foo.h
    for rel in ("include/uapi", "arch/arm64/include/uapi", "include", "arch/arm64/include"):
        if os.path.exists(os.path.join(ksrc, rel, name)):
            return True
    return False

def main(ksrc, ksu):
    # 1. source-level fixes
    sh = os.path.join(ksu, "kernel", "hook", "syscall_hook.h")
    if os.path.exists(sh):
        s = open(sh).read()
        anchor = "extern syscall_fn_t *ksu_syscall_table;"
        if "ARK49_SYSCALL_FN_T" not in s and anchor in s:
            add = ("#if defined(__aarch64__)" + NL +
                   "typedef long (*syscall_fn_t)(const struct pt_regs *); /* ARK49_SYSCALL_FN_T */" + NL +
                   "#endif" + NL + NL)
            open(sh, "w").write(s.replace(anchor, add + anchor, 1))
            print("  ark49: syscall_fn_t typedef added", flush=True)
    ic = os.path.join(ksu, "kernel", "core", "init.c")
    if os.path.exists(ic):
        out, n = [], 0
        for line in open(ic).read().splitlines(True):
            if line.strip().startswith("MODULE_IMPORT_NS"):
                out.append(line[:len(line) - len(line.lstrip())] +
                           "/* ARK49_MODINSTALL: MODULE_IMPORT_NS is 5.5+ only */" + NL)
                n += 1
            else:
                out.append(line)
        if n:
            open(ic, "w").write("".join(out))
            print("  ark49: MODULE_IMPORT_NS neutralised x%d" % n, flush=True)

    # 2. safe header shims only
    used = collect(os.path.join(ksu, "kernel"))
    idx = index_headers(ksrc)
    made, unknown = [], []
    for name in sorted(used):
        if name in idx or uapi_exists(ksrc, name):
            continue
        if name in SHIMS:
            dst = os.path.join(ksrc, "include", name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, "w").write(SHIMS[name])
            made.append(name)
            print("  ark49: shim %s" % name, flush=True)
        else:
            unknown.append(name)
    print("  ark49: index=%d used=%d shimmed=%d unknown=%s" % (len(idx), len(used), len(made), unknown), flush=True)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
