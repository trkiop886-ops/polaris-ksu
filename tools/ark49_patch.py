#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ARK 4.9 compat for SukiSU driver (self-healing at build time)."""
import os, sys

NL = chr(10)
Q = chr(34)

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

NOFAULT = ("#include <linux/types.h>" + NL + "#ifndef ARK49_NOFAULT_INC" + NL +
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

UNTAGGED = (NL + "#ifndef ARK49_UNTAGGED" + NL + "#define ARK49_UNTAGGED" + NL +
            "#define untagged_addr(a) ((unsigned long)(a))" + NL + "#endif" + NL)

LSM_STUB = ("#include <linux/lsm_hooks.h>" + NL +
            "#include <linux/errno.h>" + NL +
            "#include " + Q + "hook/lsm_hook.h" + Q + NL + NL +
            "/* ARK49: 4.9 security_hook_list uses struct list_head, 5.x uses hlist." + NL +
            " * LSM hooking feature is disabled here; selinux-hide becomes no-op. */" + NL +
            "int ksu_lsm_hook(struct ksu_lsm_hook *hook) { return -EOPNOTSUPP; }" + NL +
            "void ksu_lsm_unhook(struct ksu_lsm_hook *hook) { }" + NL +
            "int ksu_register_lsm_hook(struct ksu_lsm_hook *hook) { return -EOPNOTSUPP; }" + NL +
            "void ksu_unregister_lsm_hook(struct ksu_lsm_hook *hook) { }" + NL +
            "void ksu_lsm_hook_init(void) { }" + NL +
            "void ksu_lsm_hook_exit(void) { }" + NL)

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

def inject_after_last_include(path, block):
    """Prepend the compat block to the file. Prepending is location-proof:
    the per-file 'last include' heuristic missed cases where a later include
    sits after the call site."""
    txt = open(path, errors="ignore").read()
    open(path, "w").write(block + txt)
    return True

def walk_sources(ksu):
    for root, _, files in os.walk(ksu):
        for f in files:
            if f.endswith((".c", ".h")):
                yield os.path.join(root, f)

ARK49_ALIAS = (
    "#ifndef ARK49_ALIAS_INC" + NL +
    "#define ARK49_ALIAS_INC" + NL +
    "extern long strncpy_from_user(char *dst, const char __user *src, long count);" + NL +
    "static inline long ark49_strncpy_nofault(void *d, const void __user *s, size_t n)" + NL +
    "{" + NL +
    "	return strncpy_from_user((char *)d, (const char __user *)s, (long)n);" + NL +
    "}" + NL +
    "#define strncpy_from_user_nofault ark49_strncpy_nofault" + NL +
    "#endif" + NL)

def alias_nofault(ksu):
    n = 0
    for fp in walk_sources(ksu):
        try:
            t = open(fp, errors="ignore").read()
        except OSError:
            continue
        if "ARK49_ALIAS_INC" in t or "strncpy_from_user_nofault" not in t:
            continue
        open(fp, "w").write(ARK49_ALIAS + t)
        n += 1
        print("  ark49: alias in " + fp, flush=True)
    return n

def patch_sources(ksu):
    n_nf = n_ut = 0
    for fp in walk_sources(ksu):
        try:
            txt = open(fp, errors="ignore").read()
        except OSError:
            continue
        if ("strncpy_from_user_nofault" in txt or "copy_from_user_nofault" in txt) and "ARK49_NOFAULT_INC" not in txt:
            if inject_after_last_include(fp, NL + NOFAULT):
                n_nf += 1
        txt2 = open(fp, errors="ignore").read()
        if "untagged_addr(" in txt2 and "ARK49_UNTAGGED" not in txt2:
            if inject_after_last_include(fp, UNTAGGED):
                n_ut += 1
    print("  ark49: nofault x%d untagged x%d" % (n_nf, n_ut), flush=True)

def stub_lsm(ksu):
    fp = find(ksu, "hook/lsm_hook.c")
    if not fp or not os.path.exists(fp):
        print("  ark49: lsm_hook.c not found", flush=True)
        return
    txt = open(fp, errors="ignore").read()
    if "pprev" in txt or "hlist" in txt:
        open(fp, "w").write(LSM_STUB)
        print("  ark49: lsm_hook.c stubbed (5.x security_hook_list)", flush=True)
    else:
        print("  ark49: lsm_hook.c left as-is", flush=True)

def patch_uaccess(ksrc):
    p = os.path.join(ksrc, "include", "linux", "uaccess.h")
    if not os.path.exists(p):
        print("  ark49: uaccess.h missing", flush=True); return
    txt = open(p, errors="ignore").read()
    if "ARK49_NOFAULT_INC" in txt:
        return
    open(p, "a").write(NL + NOFAULT)
    print("  ark49: nofault appended to include/linux/uaccess.h", flush=True)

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
    ic = find(ksu, "core/init.c")
    if ic:
        out, k = [], 0
        for line in open(ic).read().splitlines(True):
            if line.strip().startswith("MODULE_IMPORT_NS"):
                out.append(line[:len(line) - len(line.lstrip())] + "/* ARK49_MODINSTALL: 5.5+ only */" + NL)
                k += 1
            else:
                out.append(line)
        if k:
            open(ic, "w").write("".join(out))
            print("  ark49: MODULE_IMPORT_NS neutralised x%d" % k, flush=True)

    pass  # ARK49: uaccess patch disabled
    pass  # ARK49: nofault handled by build.sh sed shim
    patch_sources(ksu)
    stub_lsm(ksu)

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
