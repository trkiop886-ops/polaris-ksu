#!/usr/bin/env bash
# =============================================================================
# ARK polaris (Xiaomi MIX 2S / sdm845) kernel builder
#   - base config  = configs/polaris-stock.config  (extracted from the stock
#                    boot.img shipped in lineage-22.2-20261119-nightly-polaris)
#   - root         = KernelSU driver built INTO the kernel (no LKM, 4.9 safe)
#   - output       = AnyKernel3 flashable zip + Image.gz-dtb + boot.img
# =============================================================================
set -euo pipefail

: "${KERNEL_REPO:=LineageOS/android_kernel_xiaomi_sdm845}"
: "${KERNEL_REF:=lineage-22.2}"
: "${KSU_REPO:=SukiSU-Nova/SukiSU-Nova}"
: "${KSU_REF:=v3.0.0}"
: "${LOCALVERSION:=-perf-gaa8adfe9bf21}"
: "${JOBS:=$(nproc)}"

ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=${WORK:-$ROOT/work}
KSRC=$WORK/kernel
OUT=$WORK/out
TC=$ROOT/toolchain
AK3=$WORK/AnyKernel3
DIST=$ROOT/dist
: "${CONFIG_FILE:=$ROOT/configs/polaris-stock.config}"
mkdir -p "$WORK" "$DIST" "$TC"

log() { printf '\n=== %s ===\n' "$*"; }
die() { printf '\n[FATAL] %s\n' "$*" >&2; exit 1; }

# -----------------------------------------------------------------------------
log "0/9 toolchain (clang + GNU binutils from AOSP 4.9 prebuilts)"
# -----------------------------------------------------------------------------
# 编译器用 clang（底包也是 clang 编的），binutils/as/ld/objcopy 用 AOSP 4.9 prebuilts，
# clang 会通过 --prefix=$(CROSS_COMPILE) 调它们。
TC64=$TC/aarch64-linux-android-4.9
TC32=$TC/arm-linux-androideabi-4.9
fetch_tc() { # repo dir prefix
  if [ ! -x "$2/bin/$3-gcc" ]; then
    rm -rf "$2.tmp"
    git init -q "$2.tmp"
    git -C "$2.tmp" remote add origin "https://github.com/$1"
    git -C "$2.tmp" fetch -q --depth=1 origin lineage-19.1
    git -C "$2.tmp" checkout -q FETCH_HEAD
    rm -rf "$2"
    mv "$2.tmp" "$2"
  fi
}
fetch_tc LineageOS/android_prebuilts_gcc_linux-x86_aarch64_aarch64-linux-android-4.9 "$TC64" aarch64-linux-android
fetch_tc LineageOS/android_prebuilts_gcc_linux-x86_arm_arm-linux-androideabi-4.9 "$TC32" arm-linux-androideabi
# 内核 Makefile 会用 `which $(CROSS_COMPILE)elfedit` 推 binutils 目录，
# 把 prebuilts 塞进 PATH，elfedit 缺失时 --prefix 也能落到正确的 as/ld。
export PATH="$TC64/bin:$TC32/bin:$PATH"
echo "as: $(command -v aarch64-linux-android-as || echo MISSING)"
echo "ld: $(command -v aarch64-linux-android-ld || echo MISSING)"
echo "elfedit: $(command -v aarch64-linux-android-elfedit || echo MISSING)"
: "${CLANG_BIN:=clang}"
command -v "$CLANG_BIN" > /dev/null || die "clang not found (apt-get install -y clang)"
"$CLANG_BIN" --version | head -2

# -----------------------------------------------------------------------------
log "1/9 kernel source $KERNEL_REPO@$KERNEL_REF"
# -----------------------------------------------------------------------------
if [ ! -d "$KSRC/.git" ]; then
  mkdir -p "$KSRC"
  git -C "$KSRC" init -q
  git -C "$KSRC" remote add origin "https://github.com/$KERNEL_REPO"
  git -C "$KSRC" fetch -q --depth=1 origin "$KERNEL_REF"
  git -C "$KSRC" checkout -q FETCH_HEAD
fi
KCOMMIT=$(git -C "$KSRC" rev-parse --short=8 HEAD)
KREL=$(sed -n 's/^\(VERSION\|PATCHLEVEL\|SUBLEVEL\) *= *//p' "$KSRC/Makefile" | paste -sd. -)
echo "kernel commit : $KCOMMIT"
echo "kernel release: $KREL"

# -----------------------------------------------------------------------------
log "2/9 KernelSU driver $KSU_REPO@$KSU_REF"
# -----------------------------------------------------------------------------
KSU=$WORK/KernelSU
if [ ! -d "$KSU/.git" ]; then
  mkdir -p "$KSU"
  git -C "$KSU" init -q
  git -C "$KSU" remote add origin "https://github.com/$KSU_REPO"
  git -C "$KSU" fetch -q --depth=1 origin "$KSU_REF"
  git -C "$KSU" checkout -q FETCH_HEAD
fi
SUCOMMIT=$(git -C "$KSU" rev-parse --short=8 HEAD)
echo "ksu commit    : $SUCOMMIT"

# hook it into drivers/ exactly like kernel/setup.sh does, but without
# depending on the vendor git host that upstream setup.sh clones from.
[ -d "$KSU/kernel" ] || die "$KSU_REPO has no kernel/ dir"
rm -rf "$KSRC/drivers/kernelsu"; cp -r "$KSU/kernel" "$KSRC/drivers/kernelsu"  # ARK49-COPY real copy, no symlink ambiguity
grep -q 'kernelsu' "$KSRC/drivers/Makefile" \
  || printf '\nobj-$(CONFIG_KSU) += kernelsu/\n' >> "$KSRC/drivers/Makefile"
grep -q 'drivers/kernelsu/Kconfig' "$KSRC/drivers/Kconfig" \
  || sed -i '/^endmenu/i source "drivers/kernelsu/Kconfig"' "$KSRC/drivers/Kconfig"
tail -3 "$KSRC/drivers/Makefile" | sed 's/^/  mk: /'
python3 "$ROOT/tools/ark49_patch.py" "$KSRC" "$KSRC/drivers/kernelsu" || true
F="$KSRC/drivers/kernelsu/feature/sucompat.c"
if [ -f "$F" ]; then
  if ! grep -q "ARK49-SED" "$F"; then
    printf '#include <linux/types.h>
#ifndef ARK49-SED
#define ARK49-SED
extern long strncpy_from_user(char *dst, const char __user *src, long count);
#define strncpy_from_user_nofault(d,s,n) strncpy_from_user((char *)(d), (const char __user *)(s), (long)(n))
#endif
' | cat - "$F" > "$F.new" && mv "$F.new" "$F"
  fi
  echo "ARK49-SED lines:"; grep -n "ARK49-SED\|strncpy_from_user_nofault" "$F" | head -4
  echo "ARK49-SED head:"; sed -n '1,8p' "$F"
fi
echo "ARK49-PROBE $(grep -c ARK49 $KSRC/drivers/kernelsu/feature/sucompat.c) $(realpath $KSRC/drivers/kernelsu/feature/sucompat.c)"; head -2 "$KSRC/drivers/kernelsu/feature/sucompat.c"; grep -n "strncpy_from_user_nofault" "$KSU/kernel/feature/sucompat.c" | head -3

# -----------------------------------------------------------------------------
log "3/9 kernel config (stock config + ARK overrides)"
# -----------------------------------------------------------------------------
mkdir -p "$OUT"
echo "base config   : $CONFIG_FILE"
cp "$CONFIG_FILE" "$OUT/.config"
CFG="$KSRC/scripts/config"
run_cfg() { bash "$CFG" --file "$OUT/.config" "$@"; }

# --- 版本串保持与底包一致（底包 /vendor /product 里 0 个 .ko，纯一致性问题）
run_cfg -d LOCALVERSION_AUTO
run_cfg --set-str LOCALVERSION "$LOCALVERSION"
# --- 没有任何外部模块要加载，关掉 CRCs 生成
run_cfg -d MODVERSIONS
# --- KernelSU 的 config KSU 依赖 KPROBES，sdm845 默认没开
run_cfg -e KPROBES
run_cfg -e KSU
run_cfg -d KSU_DEBUG
# --- sucompat hook: backslashxx uses ARM64 bl rewrite; SukiSU has no such symbol
case "$KSU_REPO" in
  *backslashxx*) run_cfg -e KSU_HACK_ARM64_BRANCH_LINK ;;
esac
# --- pin KSU_VERSION: CI cannot reach the gitea API, version falls back to 30000
KSU_VMAKE=""
case "$KSU_REPO" in
  *SukiSU*) KSU_VMAKE="KSU_VERSION=${KSU_VERSION_PIN:-35000}" ;;
esac
# --- 去掉 debug info：少 ~2 GB 产物、省 20 分钟，不影响 ABI
run_cfg -d DEBUG_INFO
run_cfg -d DEBUG_INFO_DWARF4
run_cfg -d GDB_SCRIPTS
# --- 底包开着 CONFIG_CC_WERROR=y，换编译器版本后旧代码的告警会变成错误，关掉
run_cfg -d CC_WERROR
run_cfg -e IKCONFIG
run_cfg -e IKCONFIG_PROC

make -C "$KSRC" O="$OUT" ARCH=arm64 olddefconfig > "$WORK/olddefconfig.log" 2>&1 \
  || { tail -40 "$WORK/olddefconfig.log"; die "olddefconfig failed"; }
echo "--- effective config ---"
grep -E '^(# )?CONFIG_(LOCALVERSION|LOCALVERSION_AUTO|MODVERSIONS|MODULE_SIG|KPROBES|KSU|SECCOMP|SECURITY_SELINUX|SMP|PREEMPT|MODULE_UNLOAD|DEBUG_INFO|BUILD_ARM64_APPENDED_DTB_IMAGE)(=| is not set)' "$OUT/.config" || true
grep -E '^(# )?CONFIG_KSU' "$OUT/.config" || true
if ! grep -q '^CONFIG_KSU=y' "$OUT/.config"; then
  echo "--- ksu related lines ---"
  grep -n -i 'KSU\|kernelsu' "$OUT/.config" | head -20 || true
  die "CONFIG_KSU did not survive olddefconfig (driver Kconfig not merged?)"
fi

# -----------------------------------------------------------------------------
log "3.5/9 preflight: compile KSU driver only (fast fail)"
# -----------------------------------------------------------------------------
if ! make -C "$KSRC" O="$OUT" ARCH=arm64 -j"$JOBS"   CC="$CLANG_BIN" CLANG_TRIPLE=aarch64-linux-gnu-   CROSS_COMPILE="$TC64/bin/aarch64-linux-android-"   CROSS_COMPILE_ARM32="$TC32/bin/arm-linux-androideabi-"   KBUILD_BUILD_USER=ark KBUILD_BUILD_HOST=polaris   LOCALVERSION= $KSU_VMAKE   -k drivers/kernelsu/ > "$WORK/ksu.log" 2>&1; then
  grep -n "error:" "$WORK/ksu.log" | head -40; echo "--- total errors: $(grep -c "error:" "$WORK/ksu.log") ---"; tail -20 "$WORK/ksu.log"
  die "KSU driver preflight failed"
fi
if ! grep -q "kernelsu" "$WORK/ksu.log"; then
  echo "--- ksu.log ---"; tail -20 "$WORK/ksu.log"
  die "preflight compiled nothing"
fi
echo "preflight OK ($(grep -c 'CC ' "$WORK/ksu.log" 2>/dev/null || echo 0) objects)"

# -----------------------------------------------------------------------------
log "4/9 build Image.gz-dtb  (jobs=$JOBS)"
# -----------------------------------------------------------------------------
START=$(date +%s)
if ! make -C "$KSRC" O="$OUT" ARCH=arm64 -j"$JOBS" \
  CC="$CLANG_BIN" CLANG_TRIPLE=aarch64-linux-gnu- \
  CROSS_COMPILE="$TC64/bin/aarch64-linux-android-" \
  CROSS_COMPILE_ARM32="$TC32/bin/arm-linux-androideabi-" \
  KBUILD_BUILD_USER=ark KBUILD_BUILD_HOST=polaris \
  LOCALVERSION= $KSU_VMAKE \
  Image.gz-dtb > "$WORK/build.log" 2>&1; then
  echo "--- last 80 lines of $WORK/build.log ---"
  tail -80 "$WORK/build.log"
  die "kernel build failed"
fi
echo "--- last 15 lines ---"
tail -15 "$WORK/build.log"
IMG=$OUT/arch/arm64/boot/Image.gz-dtb
[ -s "$IMG" ] || IMG=$OUT/arch/arm64/boot/Image.gz
[ -s "$IMG" ] || die "build finished without Image.gz(-dtb)"
echo "image  : $IMG ($(stat -c%s "$IMG") bytes, $(( $(date +%s) - START ))s)"

# -----------------------------------------------------------------------------
log "5/9 verify UTS release inside the built kernel"
# -----------------------------------------------------------------------------
python3 - "$IMG" "$LOCALVERSION" <<'PY'
import sys, zlib
path, want = sys.argv[1], sys.argv[2]
raw = open(path, 'rb').read()
d = zlib.decompressobj(16 + zlib.MAX_WBITS)
blob = d.decompress(raw)
print('decompressed image: %d bytes (trailing dtb %d bytes)' % (len(blob), len(d.unused_data)))
i = blob.find(b'Linux version ')
if i < 0:
    sys.exit('FAIL: no Linux version banner in decompressed kernel')
banner = blob[i:i + 120].decode('latin1')
print('UTS:', banner)
f = banner.split()
rel = f[2] if len(f) > 2 else ''
expect = '4.9.337' + want
if rel != expect:
    sys.exit('FAIL: uname token %r != %r (double suffix or wrong base)' % (rel, expect))
print('OK: uname ==', expect)
PY

# -----------------------------------------------------------------------------
log "6/9 pack AnyKernel3 zip"
# -----------------------------------------------------------------------------
if [ ! -d "$AK3/.git" ]; then
  git init -q "$AK3"
  git -C "$AK3" remote add origin https://github.com/osm0sis/AnyKernel3
  git -C "$AK3" fetch -q --depth=1 origin master
  git -C "$AK3" checkout -q FETCH_HEAD
fi
# polaris is A-only, boot = /dev/block/bootdevice/by-name/boot, header v1
sed -i "s|^kernel.string=.*|kernel.string=ARK polaris $KREL ($KSU_REPO)|" "$AK3/anykernel.sh"
sed -i 's|^do.devicecheck=.*|do.devicecheck=1|' "$AK3/anykernel.sh"
sed -i 's|^device.name1=.*|device.name1=polaris|' "$AK3/anykernel.sh"
sed -i 's|^device.name2=.*|device.name2=|' "$AK3/anykernel.sh"
sed -i 's|^device.name3=.*|device.name3=|' "$AK3/anykernel.sh"
sed -i 's|^device.name4=.*|device.name4=|' "$AK3/anykernel.sh"
sed -i 's|^do.modules=.*|do.modules=0|' "$AK3/anykernel.sh"
sed -i 's|^BLOCK=.*|BLOCK=/dev/block/bootdevice/by-name/boot;|' "$AK3/anykernel.sh"
sed -i 's|^IS_SLOT_DEVICE=.*|IS_SLOT_DEVICE=0;|' "$AK3/anykernel.sh"
sed -i 's|^PATCH_VBMETA_FLAG=.*|PATCH_VBMETA_FLAG=0;|' "$AK3/anykernel.sh"
grep -nE '^(kernel.string|do.devicecheck|device.name1|do.modules|BLOCK|IS_SLOT_DEVICE|PATCH_VBMETA_FLAG)=' "$AK3/anykernel.sh" | sed 's/^/  ak3: /'
rm -f "$AK3"/Image* "$AK3"/zImage*
cp "$IMG" "$AK3/$(basename "$IMG")"
TAG="${KREL}-ksu-${KCOMMIT}-$(date +%Y%m%d)"
ZIP=$DIST/ARK-polaris-kernel-$TAG.zip
rm -f "$ZIP"
( cd "$AK3" && zip -r9 -q "$ZIP" . -x '.git/*' '.github/*' )
unzip -l "$ZIP" | grep -E 'Image|anykernel.sh|update-binary' | sed 's/^/  zip: /' || true

# -----------------------------------------------------------------------------
log "7/9 boot.img for fastboot (optional, needs base/boot.img)"
# -----------------------------------------------------------------------------
if [ -f "$ROOT/base/boot.img" ]; then
  python3 "$ROOT/tools/inject_boot.py" "$ROOT/base/boot.img" "$IMG" "$DIST/boot-polaris-sukisu.img"
else
  echo "base/boot.img not found -> skipped (flash the AnyKernel3 zip instead)"
fi

# -----------------------------------------------------------------------------
log "8/9 dist"
# -----------------------------------------------------------------------------
cp "$IMG" "$DIST/Image.gz-dtb"
cp "$OUT/.config" "$DIST/final.config"
{
  echo "kernel_repo   = $KERNEL_REPO"
  echo "kernel_ref    = $KERNEL_REF"
  echo "kernel_commit = $KCOMMIT"
  echo "ksu_repo      = $KSU_REPO"
  echo "ksu_ref       = $KSU_REF"
  echo "ksu_commit    = $SUCOMMIT"
  echo "localversion  = $LOCALVERSION"
  echo "ksu_version   = ${KSU_VMAKE:-auto}"
  echo "built         = $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "image_bytes   = $(stat -c%s "$IMG")"
} > "$DIST/build-info.txt"
cat "$DIST/build-info.txt"
sha256sum "$DIST"/* | sed 's/^/  /'

# -----------------------------------------------------------------------------
log "9/9 done"
# -----------------------------------------------------------------------------
ls -l "$DIST"
