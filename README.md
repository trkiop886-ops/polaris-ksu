# ARK · polaris (Xiaomi MIX 2S) 4.9.337 内核云编译 · 内置 KernelSU

给 `lineage-22.2-20261119-nightly-polaris-signed.zip` 这套 ROM 用的内核编译仓库。
点一次 GitHub Actions，拿到可以直接刷的 boot。

产出三样东西：

| 文件 | 用途 |
|---|---|
| `ARK-polaris-kernel-*.zip` | AnyKernel3 包，OrangeFox/TWRP 里直接刷，保留原 ramdisk |
| `boot-polaris-sukisu.img` | 原厂 boot.img 注入新内核，`fastboot flash boot` 用 |
| `Image.gz-dtb` / `final.config` / `build-info.txt` | 内核本体、最终配置、构建溯源 |

---

## 1. 为什么 root 驱动用 `backslashxx/KernelSU` 而不是 `SukiSU-Nova`

底包内核是 **4.9.337**（`boot.img` 里 UTS 实测 `4.9.337-perf-gaa8adfe9bf21`），不是 GKI。

- KernelSU/SukiSU 的 **LKM 模式只支持 GKI 2.0（5.10+）**，4.9 根本没有 `vendor_boot` 可塞 `kernelsu.ko`；
- `SukiSU-Nova/SukiSU-Nova` 当前主线（v3.0.0）是围绕 KMI/GKI 构建的，4.9 上编不过；
- `backslashxx/KernelSU` 是 KernelSU v3.3.1 的 legacy 分支，Kconfig 里写明 **3.10 ~ 7.1 实测**，自带 `lsm_hook`、`sys_call_table` tampering、`<4.14` 的 bprm 兼容层，管理器协议与官方 KernelSU 一致。

所以默认 `KSU_REPO=backslashxx/KernelSU`。真要试 SukiSU，在 Actions 页面把 `ksu_repo` 改成 `SukiSU-Nova/SukiSU-Nova`、`ksu_ref` 改成 `v3.0.0`，编不过就退回默认值。

## 2. 用法（3 步）

1. GitHub 新建一个空仓库（public/private 都行，Actions 免费额度够）；
2. 把本目录**全部内容**推上去（含 `.github/`、`scripts/`、`configs/`、`tools/`、`base/`）；
3. 仓库 → Actions → `build-polaris-ksu` → Run workflow → 参数保持默认 → 等 25~45 分钟 → 下载 artifact。

```bash
git init && git add -A && git commit -m "polaris ksu kernel builder"
git remote add origin git@github.com:YOU/polaris-ksu.git
git push -u origin main
```

## 3. 默认参数（都是 Actions 表单里可改的）

| 输入 | 默认值 | 说明 |
|---|---|---|
| `kernel_repo` | `LineageOS/android_kernel_xiaomi_sdm845` | 与底包内核同源（4.9.337），`arch/arm64/boot/dts/vendor/qcom` 里有 polaris |
| `kernel_ref` | `lineage-22.2` | 与 ROM 分支一致 |
| `ksu_repo` / `ksu_ref` | `backslashxx/KernelSU` / `master` | 见上节 |
| `localversion` | `-perf-gaa8adfe9bf21` | 底包 `uname -r` 原样；不是必须，但保持和 ROM 一致省心 |
| `config_file` | `configs/polaris-stock.config` | 从底包 boot.img 的 `IKCFG_ST` 段原样 dump 出来的 5256 行 `.config`（= `vendor/xiaomi/mi845_defconfig` + `vendor/xiaomi/polaris.config` 合并结果） |
| `jobs` | `4` | 并行数 |

`configs/` 里两个配置：

- `polaris-stock.config`：官方底包内核的完整 `.config`（**默认**），`vendor/xiaomi/mi845_defconfig`（`CONFIG_LOCALVERSION="-perf"`）+ `vendor/xiaomi/polaris.config` 合并后的结果；
- `polaris-hayasaka.config`：当前 `out/ARK-OTA-polaris-lite.zip` 里那颗 `4.9.337-Hayasaka/ea4f7547` 内核的 `.config`，两者差 118 行。要沿用旧内核的调参就换这个 + 把 `localversion` 改成 `-Hayasaka/ea4f7547`。

## 4. 构建脚本做了什么（`scripts/build.sh`）

```
0/9 拉 AOSP 4.9 binutils（aarch64 + arm，LineageOS lineage-19.1 分支）+ 系统 clang
1/9 拉内核源码（--depth=1，按 kernel_ref 取）
2/9 拉 KernelSU 驱动，手工做 setup.sh 的三件事：
      ln -s ../../KernelSU/kernel drivers/kernelsu
      echo 'obj-$(CONFIG_KSU) += kernelsu/' >> drivers/Makefile
      sed -i '/^endmenu/i source "drivers/kernelsu/Kconfig"' drivers/Kconfig
    （不走上游 setup.sh：它默认从 git.zako.shirkneko.top 拉代码，CI 里不可靠）
3/9 用 configs/polaris-stock.config 打底，scripts/config 改 8 个键，olddefconfig 收敛
4/9 make ARCH=arm64 CC=clang CLANG_TRIPLE=aarch64-linux-gnu- Image.gz-dtb
    （CONFIG_BUILD_ARM64_APPENDED_DTB_IMAGE=y，产出 Image.gz-dtb）
5/9 解压产物里的 gzip，断言 "Linux version" 行的后缀 == localversion
6/9 组 AnyKernel3：devicecheck=polaris、BLOCK=/dev/block/bootdevice/by-name/boot、
    IS_SLOT_DEVICE=0、do.modules=0、PATCH_VBMETA_FLAG=0 → zip
7/9 有 base/boot.img 就顺手生成 fastboot 用的 boot-polaris-sukisu.img
8/9 dist/ 汇总 + sha256
```

改的 8 个配置键：

| 键 | 值 | 原因 |
|---|---|---|
| `LOCALVERSION_AUTO` | n | 别让 `setlocalversion` 再拼 `-g<sha>` |
| `LOCALVERSION` | `-perf-gaa8adfe9bf21` | 与底包 `uname -r` 一致 |
| `MODVERSIONS` | n | 底包 `/vendor`、`/product` 里 **0 个 .ko**（实测 `grep -c vermagic=` = 0+0），关掉只减负担 |
| `KPROBES` | y | KernelSU 的 `config KSU` 依赖 `KPROBES`，sdm845 默认没开 |
| `KSU` | y | 内置驱动，非 LKM |
| `KSU_DEBUG` | n | |
| `KSU_HACK_ARM64_BRANCH_LINK` | y | sucompat 用 ARM64 bl 改写，官方注明 4.4+ 推荐；装不上时自动退回 syscall table |
| `DEBUG_INFO` / `DEBUG_INFO_DWARF4` / `GDB_SCRIPTS` | n | 少 2 GB 编译时间和体积，不影响 ABI |
| `CC_WERROR` | n | 底包开着 `-Werror`，换编译器版本后旧代码告警会变错误，关掉 |
| `IKCONFIG` / `IKCONFIG_PROC` | y | 编完能从 `/proc/config.gz` 反查配置 |

`olddefconfig` 之后脚本会断言 `CONFIG_KSU=y` 还在，掉了就直接 FATAL 退出，不会白编一小时。

## 5. 刷入

**A. recovery（推荐）**：手机进 OrangeFox（`OrangeFox-R11.1_4-polaris.img`）→ 安装 → 选 `ARK-polaris-kernel-*.zip` → 刷完重启。

**B. fastboot**：
```bash
fastboot flash boot boot-polaris-sukisu.img
fastboot reboot
```
> `PATCH_VBMETA_FLAG=0` 是因为本 ROM 的 `vbmeta.img` 已经 `--disable-verification`。
> 如果你要刷到**未改 vbmeta** 的官方包上，先 `fastboot --disable-verification --disable-verity flash vbmeta vbmeta.img`。

**C. 并进 OTA**（把 root 直接做进侧载包，不再需要 Magisk）：
```bash
cp dist/boot-polaris-sukisu.img work_lite/boot.img
cd /sdcard/Download/Lark
ARK_WORK=work_lite ARK_DST=out/ARK-OTA-polaris-lite-ksu.zip python3 bld/repack.py
```
（`work_lite/` 里已经有 `vbmeta.img`、`product.new.dat.br`、`product.transfer.list`、`updater-script`，repack 只替换这 5 个条目。）

**刷完自检**：
```bash
uname -r                 # 应含 -perf-gaa8adfe9bf21
su -c id                 # 管理器授权后返回 uid=0
cat /proc/config.gz | gunzip | grep -E 'CONFIG_(KSU|KPROBES)='
dmesg | grep -i kernelsu
```

## 6. 管理器 APK

内核侧协议跟着 `backslashxx/KernelSU` 走（KernelSU v3.3.1+）。
现在 ROM 里预置的 `SukiSU管理器` 与它协议不匹配，装 **KernelSU 官方管理器**（或该 fork 的 release 管理器）才能授权。
不匹配的表现是：管理器能装、打开显示"未安装/未获取 root"。

## 7. 校验数据（本地已核）

| 对象 | 值 |
|---|---|
| 底包 boot.img | `lineage-22.2-…signed.zip` 内 `boot.img`，header v1、page 4096、kernel 25,829,239 B、ramdisk 1,704,159 B |
| 底包内核 UTS | `4.9.337-perf-gaa8adfe9bf21`，Android clang r536225（12701618）编译，`CONFIG_LTO_NONE=y` |
| 底包 defconfig | 设备树写的是 `vendor/xiaomi/mi845_defconfig`（内含 `CONFIG_LOCALVERSION="-perf"`）+ `vendor/xiaomi/polaris.config` |
| `base/boot.img`（本仓库内） | 底包 boot.img 去掉末尾 AVB 填充后的 27,541,504 B 版本，sha256 `eee778d92180963b02d6255640f48a0e09fca083814fc697498690d33b4602f7` |
| `inject_boot.py` | 已用"原 kernel 回灌"做过回归：输出 27,541,504 B，kernel/ramdisk/header 三项 `OK` |
| 底包模块 | `/vendor` 0 个 `vermagic=`、`/product` 0 个 → 全内置，改内核不涉及 .ko 重签 |
| `.config` 来源 | 底包 boot.img 内 `IKCFG_ST…IKCFG_ED` 段解压，5256 行，sha256 `6fd22969…7ed4b1a586` |
| SukiSU 主线 | v3.0.0（2026-11-15），Kconfig 依赖 `KPROBES && EXT4_FS`，按 GKI/KMI 组织 |
| backslashxx/KernelSU | KernelSU v3.3.1+93 commits，Kconfig 注明 `3.10 ~ 7.1`，`KSU` 依赖 `!CPU_BIG_ENDIAN && SECURITY_SELINUX` |

## 8. 已知限制

- **只在云上编译，未在 polaris 真机验证**；本地只能证明配置收敛、产物结构、AnyKernel3 装载路径正确。
- 4.9 上没有 KernelSU 的 LKM 形态，root 只能内置进内核；换内核 = 换 boot.img，OTA 升级会覆盖，需要重刷。
- 编译器用 Ubuntu 22.04 的 clang 14（底包是 Android clang r536225/clang 18）。4.9 的代码对 clang 15+ 收严的告警不友好，14 反而稳；要完全对齐就把 `CLANG_BIN` 指到 r536225 的 `bin/clang`。
- 内核源码用 `lineage-22.2` 当前 HEAD，与底包编译时的 commit 不完全同一版本（`gaa8adfe9bf21` 已不在仓库历史里，应是 force-push 过），所以不是逐字节重现；配置、DTB、defconfig 都是同一套。
- 若 `CONFIG_KSU` 被 olddefconfig 吃掉，看 artifact 里 `build-log-*` 的 `--- kernel log ---` 段（脚本会打印所有含 KSU 的行）。