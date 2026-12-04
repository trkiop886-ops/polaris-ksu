#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ARK 4.9 compat: patch SukiSU driver sources + provision missing headers.

Runs inside the CI right after the KSU driver is linked into drivers/kernelsu.
Everything is derived from the *checked out* kernel tree, so it never guesses.
"""
import os, sys

NL = chr(10)

MAP = {
    "linux/compiler_types.h": "#include <linux/compiler.h>" + NL,
    "linux/minmax.h": "#include <linux/kernel.h>" + NL,
    "linux/version.h": "#include <generated/uapi/linux/version.h>" + NL,
    "linux/hex.h": ("#ifndef __ARK_HEX_H" + NL + "#define __ARK_HEX_H" + NL +
                    "#include <linux/types.h>" + NL +
                    "int hex_to_bin(char ch);" + NL +
                    "int hex2bin(u8 *dst, const char *src, size_t count);" + NL +
                    "char *bin2hex(char *dst, const void *src, size_t count);" + NL +
                    "#endif" + NL),
    "linux/unaligned.h": "#include <asm-generic/unaligned.h>" + NL,
    "linux/set_memory.h": "#include <asm/set_memory.h>" + NL,
}

def collect_headers(ksrc):
    roots = ["include", "arch/arm64/include", "include/generated", "include/generated/uapi"]
    if os.path.isdir(os.path.join(ksrc, "arch/arm64/include/generated")):
        roots.append("arch/arm64/include/generated")
    have = set()
    for rel_base in roots:
        base = os.path.join(ksrc, rel_base)
        if not os.path.isdir(base):
            continue
        for root, _, files in os.walk(base):
            for f in files:
                rel = os.path.relpath(os.path.join(root, f), base)
                have.add(rel.replace(os.sep, "/"))
    return have

def ksu_includes(ksu):
    used = {}
    for root, _, files in os.walk(ksu):
        for f in files:
            if not f.endswith((".c", ".h")):
                continue
            p = os.path.join(root, f)
            try:
                lines = open(p, errors="ignore").read().splitlines()
            except OSError:
                continue
            for line in lines:
                s = line.strip()
                if s.startswith("#include <linux/") and s.endswith(">"):
                    name = "linux/" + s[len("#include <linux/"):-1]
                    used.setdefault(name, set()).add(os.path.relpath(p, ksu))
    return used

def provision(ksrc, have, used):
    made = []
    for name in sorted(used):
        if name in have:
            continue
        dst = os.path.join(ksrc, "include", name)
        if os.path.exists(dst):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        body = MAP.get(name)
        if body is None:
            guard = "__ARK_STUB_" + name.upper().replace("/", "_").replace(".", "_").replace("-", "_")
            body = "#ifndef %s%s#define %s%s#endif%s" % (guard, NL, guard, NL, NL)
            print("  ark49: STUB %s (used by %s)" % (name, sorted(used[name])[:2]))
        else:
            print("  ark49: shim %s (used by %s)" % (name, sorted(used[name])[:2]))
        open(dst, "w").write(body)
        made.append(name)
    return made

def fix_syscall_fn_t(ksu):
    p = os.path.join(ksu, "hook", "syscall_hook.h")
    if not os.path.exists(p):
        return
    s = open(p).read()
    if "ARK49_SYSCALL_FN_T" in s:
        return
    anchor = "extern syscall_fn_t *ksu_syscall_table;"
    if anchor not in s:
        print("  ark49: syscall_fn_t anchor missing")
        return
    add = ("#if defined(__aarch64__)" + NL +
           "typedef long (*syscall_fn_t)(const struct pt_regs *); /* ARK49_SYSCALL_FN_T */" + NL +
           "#endif" + NL + NL)
    open(p, "w").write(s.replace(anchor, add + anchor, 1))
    print("  ark49: syscall_fn_t typedef added")

def fix_module_import_ns(ksu):
    p = os.path.join(ksu, "core", "init.c")
    if not os.path.exists(p):
        return
    out = []
    n = 0
    for line in open(p).read().splitlines(True):
        if line.strip().startswith("MODULE_IMPORT_NS"):
            indent = line[:len(line) - len(line.lstrip())]
            out.append(indent + "/* ARK49_MODINSTALL: MODULE_IMPORT_NS is 5.5+ only */" + NL)
            n += 1
        else:
            out.append(line)
    if n:
        open(p, "w").write("".join(out))
        print("  ark49: MODULE_IMPORT_NS neutralised x%d" % n)

def main(ksrc, ksu):
    fix_syscall_fn_t(ksu)
    fix_module_import_ns(ksu)
    have = collect_headers(ksrc)
    used = ksu_includes(ksu)
    made = provision(ksrc, have, used)
    print("  ark49: headers known=%d used=%d shimmed=%d" % (len(have), len(used), len(made)))

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
