#
# Copyright (C) 2022 The LineageOS Project
#
# SPDX-License-Identifier: Apache-2.0
#


DEVICE_PATH := device/realme/X2

# ANT+
BOARD_ANT_WIRELESS_DEVICE := "qualcomm-hidl"

# APEX
DEXPREOPT_GENERATE_APEX_IMAGE := true

TARGET_OTA_ASSERT_DEVICE := RMX1991,RMX1991CN,RMX1992,RMX1993

# Architecture
TARGET_ARCH := arm64
TARGET_ARCH_VARIANT := armv8-2a-dotprod
TARGET_CPU_ABI := arm64-v8a
TARGET_CPU_ABI2 :=
TARGET_CPU_VARIANT := cortex-a55

TARGET_2ND_ARCH := arm
TARGET_2ND_ARCH_VARIANT := armv8-2a
TARGET_2ND_CPU_ABI := armeabi-v7a
TARGET_2ND_CPU_ABI2 := armeabi
TARGET_2ND_CPU_VARIANT_RUNTIME := cortex-a76
TARGET_2ND_CPU_VARIANT := cortex-a55

# Audio
AUDIO_FEATURE_ENABLED_AAC_ADTS_OFFLOAD := true
AUDIO_FEATURE_ENABLED_AUDIOSPHERE := true
AUDIO_FEATURE_ENABLED_COMPRESS_VOIP := true
AUDIO_FEATURE_ENABLED_EXTENDED_COMPRESS_FORMAT := true
AUDIO_FEATURE_ENABLED_EXTN_FORMATS := true
AUDIO_FEATURE_ENABLED_FM_POWER_OPT := true
AUDIO_FEATURE_ENABLED_HDMI_SPK := true
AUDIO_FEATURE_ENABLED_INSTANCE_ID := true
AUDIO_FEATURE_ENABLED_PROXY_DEVICE := true
BOARD_SUPPORTS_SOUND_TRIGGER := true
USE_CUSTOM_AUDIO_POLICY := 1

# Board init
TARGET_RECOVERY_DEVICE_MODULES := libinit_x2

# Bootloader
# REVERTED 2026-10-28 (audit round 2). These two were added by commit b494a38 "match official
# LOS sm6150-common (Miatoll)" but Miatoll uses BOARD_KERNEL_IMAGE_NAME := Image.gz (DTB packed
# separately via mkbootimg --dtb). OUR kernel is Image.gz-dtb: arch/arm64/boot/Makefile builds
# Image-dtb/Image.gz-dtb by APPENDING $(DTB_OBJS) into the image (QCOM style). Setting
# BOARD_INCLUDE_DTB_IN_BOOTIMG therefore packs the DTB a SECOND time via --dtb, and it was not
# part of the fork baseline that shipped A16. BOARD_KERNEL_SEPARATED_DTBO (dtbo.img) is
# pre-existing and unaffected. Guarded by lint rule C62.
TARGET_BOOTLOADER_BOARD_NAME := sm6150
TARGET_NO_BOOTLOADER := true

# Display
BOARD_USES_ADRENO := true
USE_OPENGL_RENDERER := true
TARGET_GRALLOC_HANDLE_HAS_RESERVED_SIZE := true
TARGET_HAS_HDR_DISPLAY := true
TARGET_HAS_WIDE_COLOR_DISPLAY := true
TARGET_USES_HWC2 := true
TARGET_USES_DRM_PP := true

# Display density
TARGET_SCREEN_DENSITY := 480

# Filesystem
TARGET_FS_CONFIG_GEN := $(DEVICE_PATH)/config.fs

# GPS
BOARD_VENDOR_QCOM_GPS_LOC_API_HARDWARE := default
LOC_HIDL_VERSION := 4.0

# Kernel
BOARD_KERNEL_BASE := 0x00000000
BOARD_KERNEL_CMDLINE := console=ttyMSM0,115200n8 androidboot.hardware=qcom androidboot.console=ttyMSM0 androidboot.memcg=1 lpm_levels.sleep_disabled=1 msm_rtb.filter=0x237 service_locator.enable=1 swiotlb=1 androidboot.usbcontroller=a600000.dwc3 earlycon=msm_geni_serial,0x880000 loop.max_part=7
BOARD_KERNEL_CMDLINE += androidboot.fstab_suffix=qcom
BOARD_KERNEL_IMAGE_NAME := Image.gz-dtb
BOARD_KERNEL_PAGESIZE := 4096
BOARD_KERNEL_SEPARATED_DTBO := true
BOARD_KERNEL_OFFSET := 0x00008000
BOARD_KERNEL_TAGS_OFFSET := 0x00000100
BOARD_RAMDISK_OFFSET := 0x01000000
TARGET_KERNEL_SOURCE := kernel/realme/sm6150
TARGET_KERNEL_CONFIG := X2_defconfig
# NOTE (2026-11-06, octal-illumination): supply the cross-compile prefix. This 4.14 kernel's
# top Makefile only derives clang --target (and --prefix) when CROSS_COMPILE is non-empty
# (Makefile: "ifneq ($(CROSS_COMPILE),) CLANG_TRIPLE ?= $(CROSS_COMPILE); CLANG_FLAGS +=
# --target=..."). Without it, KBUILD_AFLAGS/CFLAGS carry no --target and every .S assembly
# (vdso gettimeofday.S/note.S/sigreturn.S: .req rejected, 'svc' invalid, invalid register
# names) is fed to the HOST assembler — while .c compiles happen to slip through. With
# LLVM_IAS=1 the integrated assembler does the real work; the GNU prefix is only consulted
# for --target/--prefix derivation (host aarch64-linux-gnu- binutils verified present).
# Verified on the build host: with CROSS_COMPILE=aarch64-linux-gnu- the vdso objects assemble
# clean; without, they fail exactly as in build 8 (x2build-20261105_233810).
KERNEL_CROSS_COMPILE := CROSS_COMPILE=aarch64-linux-gnu-
# NOTE (2026-11-06, octal-illumination): pin REMOVED — it was derived from a wrong conclusion
# (the A16 log's clang-r563880c hits were not kernel-compile commands; "broken .inst" absence
# there shows the A16 kernel used a different toolchain path). Reproduced on the host: EVERY
# clang in the prebuilts (r547379..r596125) rejects this kernel's arm64 asm identically, so the
# real fix is the kernel asm itself (patches 0003/0004, recorded in the manifests repo patches/).
BOARD_BOOTIMG_HEADER_VERSION := 1

BOARD_MKBOOTIMG_ARGS := --ramdisk_offset $(BOARD_RAMDISK_OFFSET)
BOARD_MKBOOTIMG_ARGS += --tags_offset $(BOARD_KERNEL_TAGS_OFFSET)
BOARD_MKBOOTIMG_ARGS += --kernel_offset $(BOARD_KERNEL_OFFSET)
BOARD_MKBOOTIMG_ARGS += --header_version $(BOARD_BOOTIMG_HEADER_VERSION)

# FM
BOARD_HAS_QCA_FM_SOC := "cherokee"
BOARD_HAVE_QCOM_FM := true

# HIDL
DEVICE_FRAMEWORK_COMPATIBILITY_MATRIX_FILE := \
    $(DEVICE_PATH)/configs/hidl/device_framework_compatibility_matrix.xml
DEVICE_MANIFEST_FILE := $(DEVICE_PATH)/manifest.xml
DEVICE_MATRIX_FILE += $(DEVICE_PATH)/compatibility_matrix.xml

# Media
TARGET_USES_ION := true

# OTA package
TARGET_OTA_ALLOW_NON_AB := true
AB_OTA_UPDATER := false

# Partitions
BOARD_BOOTIMAGE_PARTITION_SIZE := 67108864
BOARD_DTBOIMG_PARTITION_SIZE := 25165824
BOARD_RECOVERYIMAGE_PARTITION_SIZE := 100663296
BOARD_CACHEIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_CACHEIMAGE_PARTITION_SIZE := 268435456
BOARD_USERDATAIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_FLASH_BLOCK_SIZE := 262144 # (BOARD_KERNEL_PAGESIZE * 64)
BOARD_USES_METADATA_PARTITION := true

# Partitions - Physical (device GPT: NO super — system/vendor/odm are physical
# partitions; system_ext/product fold into the system image as folders, exactly
# like stock F.26. Verified: firmware-images-inventory.md §3 GPT census + stock
# fstab (2026-10-28 queue-time audit). NEVER reintroduce retrofit-dynamic config —
# this device cannot boot it (no super metadata support on the stock bootloader).
# Sizes = the device's own factory rawprogram census (F.26 rawprogram0.xml,
# firmware-images-inventory.md §3): system 5,557,452 KB, vendor 1,802,240 KB.
# The previous 4320133120/1631584256 values were inherited-undersized and would
# cap system.img below what the real partition holds.
BOARD_SYSTEMIMAGE_PARTITION_SIZE := 5690830848
BOARD_SYSTEMIMAGE_PARTITION_TYPE := ext4
BOARD_VENDORIMAGE_PARTITION_SIZE := 1845493760
BOARD_VENDORIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_ODMIMAGE_PARTITION_SIZE := 268435456
BOARD_ODMIMAGE_FILE_SYSTEM_TYPE := ext4

TARGET_COPY_OUT_VENDOR := vendor
TARGET_COPY_OUT_ODM := odm

# A16 board_config.mk:741: if TARGET_COPY_OUT_PRODUCT is 'product', a separate product image
# (or prebuilt image) is MANDATORY — the fold-in needs the copy-out redirected into the system
# tree instead. system/product + system/system_ext reproduce the stock F.26 layout byte-for-byte
# (system_ext/product are folders inside system.img; the GPT has no such slots).
TARGET_COPY_OUT_PRODUCT := system/product
TARGET_COPY_OUT_SYSTEM_EXT := system/system_ext
# No BOARD_{PRODUCT,SYSTEM_EXT}IMAGE_FILE_SYSTEM_TYPE: the copy-out redirect above (system/product,
# system/system_ext) is what folds system_ext/product content INTO system.img as folders — exactly
# like stock F.26 (there are no system_ext/product partitions in the GPT). Setting the FS types
# forces separate product.img/system_ext.img builds that need partition sizes no partition exists
# for (build_image KeyError: partition_size, build 20261102_094027).
BOARD_SYSTEMIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_VENDORIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_ODMIMAGE_FILE_SYSTEM_TYPE := ext4
TARGET_COPY_OUT_VENDOR := vendor
TARGET_COPY_OUT_ODM := odm

# Platform
BOARD_USES_QCOM_HARDWARE := true
TARGET_BOARD_PLATFORM := sm6150
TARGET_BOARD_PLATFORM_GPU := qcom-adreno618

# Power
TARGET_TAP_TO_WAKE_NODE := "/proc/touchpanel/double_tap_enable"

# Properties
TARGET_ODM_PROP += $(DEVICE_PATH)/odm.prop
TARGET_PRODUCT_PROP += $(DEVICE_PATH)/product.prop
TARGET_SYSTEM_PROP += $(DEVICE_PATH)/system.prop
TARGET_VENDOR_PROP += $(DEVICE_PATH)/vendor.prop

# Recovery
TARGET_RECOVERY_FSTAB := $(DEVICE_PATH)/rootdir/etc/fstab.qcom
TARGET_RECOVERY_PIXEL_FORMAT := RGBX_8888
TARGET_USERIMAGES_USE_EXT4 := true
TARGET_USERIMAGES_USE_F2FS := true
TARGET_USERIMAGES_SPARSE_EXT_DISABLED := false
TARGET_USES_MKE2FS := true

# Releasetools
TARGET_RELEASETOOLS_EXTENSIONS := $(DEVICE_PATH)

# RIL
ENABLE_VENDOR_RIL_SERVICE := true
TARGET_PROVIDES_QTI_TELEPHONY_JAR := true
TARGET_USES_PRE_UPLINK_FEATURES_NETMGRD := true

# Security patch level
VENDOR_SECURITY_PATCH := $(PLATFORM_SECURITY_PATCH)

# Sepolicy
TARGET_SEPOLICY_DIR := msmsteppe
include device/qcom/sepolicy_vndr/SEPolicy.mk
BOARD_VENDOR_SEPOLICY_DIRS += $(DEVICE_PATH)/sepolicy/vendor

# UDFPS
TARGET_USES_FOD_ZPOS := true

# SurfaceFlinger
TARGET_USE_AOSP_SURFACEFLINGER := true

# Verified Boot
BOARD_AVB_ENABLE := true
BOARD_AVB_MAKE_VBMETA_IMAGE_ARGS += --set_hashtree_disabled_flag
BOARD_AVB_MAKE_VBMETA_IMAGE_ARGS += --flags 3
BOARD_AVB_RECOVERY_KEY_PATH := external/avb/test/data/testkey_rsa4096.pem
BOARD_AVB_RECOVERY_ALGORITHM := SHA256_RSA4096
BOARD_AVB_RECOVERY_ROLLBACK_INDEX := 1
BOARD_AVB_RECOVERY_ROLLBACK_INDEX_LOCATION := 1

# Wi-Fi
# NOTE (link failure, 2026-10-31): BOARD_WLAN_CHIP is REQUIRED by lineage-23.2's
# hardware/qcom/wlan soong_config (namespace qcom_wifi / board_wlan_chip). Without it the
# `conditions_default` (legacy) branch is selected, and the resulting libwifi-hal link fails
# with: undefined symbol: cld80211_get_nl_socket_ctx. wcn7760 is the variant whose definition
# self-consistently links libcld80211 + libpasn without requiring external bsp_dir config.
# (BOARD_WLAN_DEVICE=qcwcn is still what AOSP's libwifi-hal soong_config reads.)
BOARD_WLAN_CHIP := wcn7760
BOARD_WLAN_DEVICE := qcwcn
BOARD_HOSTAPD_DRIVER := NL80211
BOARD_HOSTAPD_PRIVATE_LIB := lib_driver_cmd_$(BOARD_WLAN_DEVICE)
BOARD_WPA_SUPPLICANT_DRIVER := NL80211
BOARD_WPA_SUPPLICANT_PRIVATE_LIB := lib_driver_cmd_$(BOARD_WLAN_DEVICE)
QC_WIFI_HIDL_FEATURE_DUAL_AP := true
WIFI_DRIVER_DEFAULT := qca_cld3
WIFI_DRIVER_STATE_CTRL_PARAM := "/dev/wlan"
WIFI_DRIVER_STATE_OFF := "OFF"
WIFI_DRIVER_STATE_ON := "ON"
WIFI_HIDL_FEATURE_AWARE := true
WIFI_HIDL_FEATURE_DUAL_INTERFACE := true
WIFI_HIDL_UNIFIED_SUPPLICANT_SERVICE_RC_ENTRY := true
WPA_SUPPLICANT_VERSION := VER_0_8_X

# Release AVB signing (P1-1, 2026-12-29): project-owned 4096-bit AVB key when present in the build
# tree at vendor/lineage-priv/keys/avb.pem (untracked; never committed — LineageOS private-key
# convention; Soong fsgen requires key paths inside the source tree). CI/clean checkouts fall back
# to the platform test key so the build still works.
ifneq ($(wildcard vendor/lineage-priv/keys/avb.pem),)
BOARD_AVB_KEY_PATH := vendor/lineage-priv/keys/avb.pem
BOARD_AVB_ALGORITHM := SHA256_RSA4096
BOARD_AVB_RECOVERY_KEY_PATH := vendor/lineage-priv/keys/avb.pem
BOARD_AVB_RECOVERY_ALGORITHM := SHA256_RSA4096
endif

# Inherit from the proprietary version
include vendor/realme/X2/BoardConfigVendor.mk

# NOTE (2026-11-07, octal-illumination): CORRECTED - the previous text here claimed libdav1d.so.4 had
# been "converted to a real cc_prebuilt_library_shared module (libdav1d_odm)". That conversion was
# ATTEMPTED AND REVERTED (vendor commit "X2: revert libdav1d_odm - filename_from_src is not a cc property;
# keep the cited copy instead"): soong's cc_prebuilt_library_shared installs "<stem>.so" and has no
# filename_from_src, so it cannot produce the versioned name libdav1d.so.4 that the shipped OEM
# libavcodec.so declares in DT_NEEDED. The PRODUCT_COPY_FILES entry in vendor/realme/X2-vendor.mk is
# therefore still the mechanism, and it stays permitted ONLY because it is cited with evidence in
# roms/common/tools/ref/elf-copy-exceptions.txt (gate C104). Still open, as that citation records: replace
# the OEM libavcodec, or add a versioned-lib module type to soong.
BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES := true
