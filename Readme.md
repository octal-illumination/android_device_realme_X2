# Device configuration for Realme X2

> **Note:** All documentation and code in this project are purely AI-generated.

The realme X2 (codenamed _"RMX{ 1991, 1991CN, 1992, 1993 }"_) is a mid-range smartphone from realme.
It was announced & released in September 2019.

## Device specifications

Basic   | Spec Sheet
-------:|:-------------------------
SoC     | Qualcomm SDM730 Snapdragon 730G (SM6150)
CPU     | Octa-core (2x2.2 GHz Kryo 470 Gold & 6x1.8 GHz Kryo 470 Silver)
GPU     | Adreno 618
Memory  | 4/6/8 GB RAM
Shipped Android Version | 9.0 with ColorOS 6.1
Storage | 64/128/256GB UFS 2.1
Battery | Non-removable Li-Po 4000 mAh battery
Display | 1080 x 2340 pixels, 20:9 ratio, 6.4 inches, Super AMOLED
Rear Camera  | 64MP (wide) / 8MP (telephoto) / 2MP (ultrawide) / 2MP (depth)
Front Camera | 32MP

## Building (LineageOS 24.0 / Android 17)

This tree targets the **`lineage-24.0`** branch only (see `roms/BUILD_TARGET`). The project
wraps the Lineage manifest overlay, device/vendor/kernel repos, signing keys and add-ons in the
RMX1992 workspace; on the build host, use the sanctioned sync + build scripts:

```bash
# On ServerHive: sync the pinned tree, apply build-tree patches and add-ons
~/shbuild.sh ~/sync.sh los24sync
# userdebug build
~/shbuild.sh ~/build.sh x2build
# release user variant (isolated OUT_DIR=out-user)
~/shbuild.sh ~/build-user.sh x2build-user
```

- Build-tree patches live in `roms/lineage/manifests/patches/` and are applied after every sync.
- Release signing keys are read from the untracked `vendor/lineage-priv/keys/` directory.
- Optional features (RealmeParts, GameSpace, selective crDroid Settings) come from
  `rmx1992-feature-addons`; the root stack (KernelSU-Next/SUSFS) comes from
  `rmx1992-root-addons`. `device.mk` inherits `vendor/rmx1992/addons/*.mk` when present.
- Proprietary blobs are listed in `proprietary-files.txt`; the modern extract-utils flow is
  `./extract-files.py` (regenerate makefiles with `./setup-makefiles.py`). Do not run it without a
  matching vendor dump; the current blob list is aligned with the F.26 stock dump.
- Legacy Qualcomm GPS/location `Android.mk` chains are intentionally retained (they still carry
  modules without Soong equivalents); `rootdir/Android.mk` was empty and has been removed.

## Device picture
![realme X2](https://www.gizmochina.com/wp-content/uploads/2019/09/Realme-X2-2.jpg "realme X2 in blue")
