#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ARK 4.9 compat for SukiSU driver."""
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
    "linux/sched/signal.h": "#include <linux/sched.h>" + NL,
    "linux/sched/task.h": "#include <linux/sched.h>" + NL,
    "linux/sched/task_stack.h": "#include <linux/sched.h>" + NL,
    "linux/sched/user.h": "#include <linux/sched.h>" + NL,
    "linux/pgtable.h": "#include <asm/pgtable.h>" + NL,
    "linux/unaligned.h": "#include <asm/unaligned.h>" + NL,
}

NOFAULT = ("#ifndef ARK49_NOFAULT_INC" + NL +
           "#define ARK49_NOFAULT_INC" + NL +
           "extern long strncpy_from_user(char *dst, const char __user *src, long count);" + NL +
           "extern unsigned long copy_from_user(void *to, const void __user *from, unsigned long n);" + NL +
           "static inline long strncpy_from_user_nofault(void *dst, const void __user *src, size_t n)" + NL +
           "{" + NL +
           "	return strncpy_from_user((char *)dst, (const char __user *)src, (long)n);" + NL +
           "}" + NL +
           "static inline long copy_from_user_nofault(void *dst, const void __user *src, size_t n)" + NL +
           "{" + NL +
           "	return copy_from_user(dst, src, n) ? -(long)n : (long)n;" + NL +
           "}" + NL +
           "#endif" + NL)

def find(root, suffix):
    for dirpath, _, files in os.walk(root):
        for f in files:
            p = os.path.join(dirpath, f)
            if p.endswith(suffix):
                return p
    return None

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

def inject_nofault(ksu):
    n = 0
    for root, _, files in os.walk(ksu):
        for f in files:
            if not f.endswith((".c", ".h")):
                continue
            fp = os.path.join(root, f)
            try:
                txt = open(fp, errors="ignore").read()
            except OSError:
                continue
            if "ARK49_NOFAULT_INC" in txt:
                continue
            if "strncpy_from_user_nofault" not in txt and "copy_from_user_nofault" not in txt:
                continue
            i = txt.rfind("#include")
            if i < 0:
                continue
            j = txt.find(NL, i)
            if j < 0:
                j = len(txt) - 1
            open(fp, "w").write(txt[:j + 1] + NL + NOFAULT + txt[j + 1:])
            n += 1
    print("  ark49: nofault injected into %d sources" % n, flush=True)

def main(ksrc, ksu):
    sh = find(ksu, "hook/syscall_hook.h")
    if sh:
        s = open(sh).read()
        anchor = "extern syscall_fn_t *ksu_syscall_table;"
        if "ARK49_SYSCALL_FN_T" not in s and anchor in s:
            add = ("#if defined(__aarch64__)" + NL +
                   "typedef long (*syscall_fn_t)(const struct pt_regs *); /* ARK49_SYSCALL_FN_T */" + NL +
                   "#endif" + NL + NL)
            open(sh, "w").write(s.replace(anchor, add + anchor, 1))
            print("  ark49: syscall_fn_t typedef added", flush=True)
    else:
        print("  ark49: syscall_hook.h NOT FOUND", flush=True)

    ic = find(ksu, "core/init.c")
    if ic:
        out, k = [], 0
        for line in open(ic).read().splitlines(True):
            if line.strip().startswith("MODULE_IMPORT_NS"):
                out.append(line[:len(line) - len(line.lstrip())] +
                           "/* ARK49_MODINSTALL: 5.5+ only */" + NL)
                k += 1
            else:
                out.append(line)
        if k:
            open(ic, "w").write("".join(out))
            print("  ark49: MODULE_IMPORT_NS neutralised x%d" % k, flush=True)

    inject_nofault(ksu)

    used = collect(ksu)
    idx = index_headers(ksrc)
    made, unknown = [], []
    for name in sorted(used):
        if name in idx:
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
