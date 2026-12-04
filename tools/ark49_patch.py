#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ARK 4.9 compat patches for SukiSU kernel driver."""
import os, re, sys

def patch_syscall_hook(p):
    s = open(p).read()
    if "ARK49_SYSCALL_FN_T" in s:
        print("  ark49: syscall_fn_t already patched")
        return
    anchor = "extern syscall_fn_t *ksu_syscall_table;"
    if anchor not in s:
        print("  ark49: ANCHOR MISSING in", p)
        return
    nl = chr(10)
    add = ("#if defined(__aarch64__)" + nl +
           "typedef long (*syscall_fn_t)(const struct pt_regs *); /* ARK49_SYSCALL_FN_T */" + nl +
           "#endif" + nl + nl)
    s = s.replace(anchor, add + anchor, 1)
    open(p, "w").write(s)
    print("  ark49: syscall_fn_t typedef added")

def patch_init(p):
    s = open(p).read()
    if "ARK49_MODINSTALL" in s:
        print("  ark49: MODULE_IMPORT_NS already patched")
        return
    out = []
    n = 0
    for line in s.splitlines(True):
        if "MODULE_IMPORT_NS" in line and line.strip().startswith("MODULE_IMPORT_NS"):
            indent = line[:len(line) - len(line.lstrip())]
            out.append(indent + "/* ARK49_MODINSTALL: MODULE_IMPORT_NS is 5.5+ only */" + chr(10))
            n += 1
        else:
            out.append(line)
    open(p, "w").write("".join(out))
    print("  ark49: MODULE_IMPORT_NS neutralised x%d" % n)

def main(ksu):
    sh = os.path.join(ksu, "kernel", "hook", "syscall_hook.h")
    ic = os.path.join(ksu, "kernel", "core", "init.c")
    if os.path.exists(sh):
        patch_syscall_hook(sh)
    if os.path.exists(ic):
        patch_init(ic)

if __name__ == "__main__":
    main(sys.argv[1])
